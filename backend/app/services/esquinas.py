"""Ubicar en el mapa una dirección de La Plata escrita como cruce de calles.

En el casco (y en City Bell, Gonnet, Villa Elisa, etc.) las calles son números y
una dirección se da por el cruce: "5 y 45", "5 esq. 45", "5 e/ 45 y 46". Nominatim
no ubica cruces, y `geocode.geocode` los rechaza a propósito porque devolvería el
centro de toda la calle.

El punto sale de una tabla local de cruces de Gran La Plata (app/data, generada
desde OpenStreetMap con scripts/generar_esquinas.py): cada cruce es un nodo que
comparten dos calles numeradas. Local a propósito: el Overpass público se cae
seguido y la cuadrícula casi no cambia.

- "5 y 45": el cruce de la 5 y la 45 (avenidas de doble mano dan varios nodos
  pegados: se promedian).
- "5 e/ 45 y 46": el medio de la cuadra, entre las dos esquinas (si OSM no tiene
  una de las dos, la otra: media cuadra de error no mueve los comparables).
- La misma esquina existe en varias localidades (5 y 45: casco y Villa Elisa): la
  localidad escrita elige; sin localidad, el casco. Si igual queda más de una, o
  ninguna, devuelve None: un punto inventado arruina los comparables.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

LatLng = tuple[float, float]
# (lat, lng, nombres de las calles que se cruzan ahí: {"Calle 5", "Calle 45"})
Cruce = tuple[float, float, frozenset[str]]
Indice = dict[frozenset[str], list[Cruce]]

DATOS = Path(__file__).resolve().parents[1] / 'data' / 'esquinas_gran_la_plata.json.gz'

# Nodos de la misma esquina (avenidas de doble mano, rotondas) quedan a menos de esto.
_MISMA_ESQUINA_M = 150.0
# "e/ 45 y 46": las dos esquinas tienen que ser de la misma cuadra.
_CUADRA_MAX_M = 400.0
_RADIO_LOCALIDAD_M = 4000.0

# Centros aproximados. Sin localidad se asume el casco: es lo que el equipo quiere
# decir con "5 y 45".
_LOCALIDADES: dict[str, LatLng] = {
    'la plata': (-34.9214, -57.9545),
    'tolosa': (-34.8970, -57.9730),
    'ringuelet': (-34.8850, -57.9900),
    'gonnet': (-34.8730, -58.0170),
    'manuel b gonnet': (-34.8730, -58.0170),
    'city bell': (-34.8660, -58.0500),
    'villa elisa': (-34.8480, -58.0800),
    'arturo segui': (-34.8880, -58.1300),
    'los hornos': (-34.9650, -57.9850),
    'villa elvira': (-34.9460, -57.9120),
    'altos de san lorenzo': (-34.9570, -57.9270),
    'san carlos': (-34.9330, -58.0000),
    'melchor romero': (-34.9500, -58.0330),
    'abasto': (-34.9850, -58.1000),
    'berisso': (-34.8730, -57.8860),
    'ensenada': (-34.8610, -57.9110),
}

_PREFIJOS = {
    'calle': 'Calle', 'c': 'Calle',
    'av': 'Avenida', 'avenida': 'Avenida', 'avda': 'Avenida',
    'diag': 'Diagonal', 'diagonal': 'Diagonal',
    'bv': 'Boulevard', 'blvd': 'Boulevard', 'boulevard': 'Boulevard',
}

_TOK = (r'(?:(calle|c|avenida|avda|av|diagonal|diag|boulevard|blvd|bv)\.?\s*)?'
        r'(\d{1,3}(?:\s*bis)?)')
_ENTRE = re.compile(rf'^\s*{_TOK}\s+(?:e\s*/|entre|e)\s*{_TOK}\s+(?:y|e)\s+{_TOK}\s*$', re.I)
_CRUCE = re.compile(rf'^\s*{_TOK}\s*(?:\by\b|\besq(?:uina)?\b\.?|&|/)\s*{_TOK}\s*$', re.I)
# "Diag 80 46 y 47": un "entre" sin la barra, como lo escriben los portales.
_ENTRE_SIN_BARRA = re.compile(rf'^\s*{_TOK}\s+{_TOK}\s+(?:y|e)\s+{_TOK}\s*$', re.I)

# Lo que los portales pegan al cruce y no es parte de él.
_COLA_UNIDAD = re.compile(r'\b(?:piso|depto|dpto|dto|uf|pb)\b.*$', re.I)
_ALTURA_MARCADA = re.compile(r'\b(?:n[°º]?|nro|numero|al)\.?\s*\d{1,5}(?:\s*1/2)?', re.I)
_ALTURA_FINAL = re.compile(r'\s+\d{3,5}(?:\s*1/2)?\s*\.?\s*$')


def _sin_altura(calle: str) -> str:
    """"48 E/ 3 y 4 400" → "48 E/ 3 y 4"; "55 N° 316 E/ 1 Y 2" → "55 E/ 1 Y 2"."""
    calle = _COLA_UNIDAD.sub('', calle)
    calle = _ALTURA_MARCADA.sub(' ', calle)
    return _ALTURA_FINAL.sub('', calle)


@dataclass(frozen=True)
class Esquina:
    calle: str
    cruces: tuple[str, ...]
    # Prefijo escrito por número ("74" → "Diagonal"); None = cualquiera.
    prefijos: tuple[tuple[str, str | None], ...] = field(default=(), compare=False)

    def prefijo(self, numero: str) -> str | None:
        return dict(self.prefijos).get(numero)


def _numero(n: str) -> str:
    return re.sub(r'\s+', ' ', n.strip().lower())


def parsear_esquina(direccion: str) -> Esquina | None:
    crudo = (direccion or '').split(',')[0]
    # Primero tal cual: en "15 e/ 476 y 477" el último número es una calle, no
    # una altura, y limpiar antes la borraría.
    m = None
    for calle in (crudo, _sin_altura(crudo)):
        m = _ENTRE.match(calle) or _CRUCE.match(calle) or _ENTRE_SIN_BARRA.match(calle)
        if m:
            break
    if not m:
        return None
    g = m.groups()
    pares = [(_numero(g[i + 1]), _PREFIJOS.get((g[i] or '').lower())) for i in range(0, len(g), 2)]
    return Esquina(calle=pares[0][0], cruces=tuple(n for n, _ in pares[1:]), prefijos=tuple(pares))


# ── índice ────────────────────────────────────────────────────────────────────

def _num_de(nombre: str) -> str:
    return _numero(nombre.split(' ', 1)[1]) if ' ' in nombre else _numero(nombre)


def indexar(cruces: list[tuple[float, float, str]]) -> Indice:
    """{frozenset({'5', '45'}): [(lat, lng, {'Calle 5', 'Calle 45'}), …]}"""
    indice: Indice = defaultdict(list)
    for lat, lng, nombres_txt in cruces:
        nombres = frozenset(nombres_txt.split('|'))
        numeros = sorted({_num_de(n) for n in nombres})
        for i, a in enumerate(numeros):
            for b in numeros[i + 1:]:
                indice[frozenset((a, b))].append((lat, lng, nombres))
    return dict(indice)


@lru_cache(maxsize=1)
def _indice() -> Indice:
    with gzip.open(DATOS, 'rt', encoding='utf-8') as f:
        return indexar(json.load(f)['cruces'])


# ── esquinas ──────────────────────────────────────────────────────────────────

def _metros(a: LatLng, b: LatLng) -> float:
    kx = 111_320 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((a[0] - b[0]) * 110_540, (a[1] - b[1]) * kx)


def _agrupar(puntos: list[LatLng]) -> list[LatLng]:
    grupos: list[list[LatLng]] = []
    for p in puntos:
        for g in grupos:
            if _metros(p, g[0]) <= _MISMA_ESQUINA_M:
                g.append(p)
                break
        else:
            grupos.append([p])
    return [(sum(p[0] for p in g) / len(g), sum(p[1] for p in g) / len(g)) for g in grupos]


def _esquinas(indice: Indice, esq: Esquina, cruce: str) -> list[LatLng]:
    pa, pb = esq.prefijo(esq.calle), esq.prefijo(cruce)

    def pasa(nombres: frozenset[str]) -> bool:
        return ((pa is None or f'{pa} {esq.calle}'.lower() in {n.lower() for n in nombres})
                and (pb is None or f'{pb} {cruce}'.lower() in {n.lower() for n in nombres}))

    candidatos = indice.get(frozenset((esq.calle, cruce)), [])
    return _agrupar([(la, ln) for la, ln, nombres in candidatos if pasa(nombres)])


def _sin_tildes(texto: str) -> str:
    plano = unicodedata.normalize('NFKD', texto)
    return ''.join(c for c in plano if not unicodedata.combining(c)).lower()


def _centro_localidad(direccion: str) -> LatLng | None:
    partes = [p.strip() for p in (direccion or '').split(',')]
    if len(partes) < 2 or not partes[1]:
        return _LOCALIDADES['la plata']
    localidad = re.sub(r'\s+', ' ', re.sub(r'[^a-z ]', '', _sin_tildes(partes[1]))).strip()
    return _LOCALIDADES.get(localidad)


def ubicar_esquina(direccion: str, *, indice: Indice | None = None) -> LatLng | None:
    esq = parsear_esquina(direccion)
    if esq is None:
        return None
    indice = _indice() if indice is None else indice
    centro = _centro_localidad(direccion)
    esquinas: list[LatLng] = []
    for cruce in esq.cruces:
        encontradas = _esquinas(indice, esq, cruce)
        if centro is not None:
            encontradas = [p for p in encontradas if _metros(centro, p) <= _RADIO_LOCALIDAD_M]
        if len(encontradas) > 1:
            return None
        esquinas.extend(encontradas)
    # "e/ 45 y 46" con una sola esquina en OSM (plaza, rotonda): media cuadra de
    # error no mueve los comparables. Una esquina simple que no está: None.
    if not esquinas:
        return None
    if len(esquinas) == 2 and _metros(esquinas[0], esquinas[1]) > _CUADRA_MAX_M:
        return None
    return (round(sum(p[0] for p in esquinas) / len(esquinas), 6),
            round(sum(p[1] for p in esquinas) / len(esquinas), 6))
