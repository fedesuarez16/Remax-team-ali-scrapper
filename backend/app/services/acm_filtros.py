"""Filtros y orden de los comparables de un ACM.

Se aplican sobre lo que devolvió la búsqueda (como mucho 200 avisos), en
memoria: son reglas de negocio chicas y así quedan testeadas sin base. Los
nombres de los parámetros son los de la URL de la pestaña Comparables.
"""
from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from app.services.acm_score import PARECIDAS

Estado = Literal['todas', 'activas', 'bajas']
Antiguedad = Literal['estrenar', 'hasta10', '10a30', 'mas30']
# similares: el mismo tipo o uno equivalente (casa/PH, local/oficina); un lote, sólo lotes.
TipoFiltro = Literal['similares', 'mismo', 'todos']

COMODIDADES: dict[str, tuple[str, ...]] = {
    'jardin': ('jardin', 'parque'),
    'piscina': ('pileta', 'piscina'),
    'cochera': ('cochera', 'garage', 'garaje'),
    'parrilla': ('parrilla',),
    'quincho': ('quincho',),
    'balcon': ('balcon',),
    'terraza': ('terraza',),
}
ORDENES = ('coincidencia', 'parecidas', 'cercanas', 'recientes',
           'precio_asc', 'precio_desc', 'm2_asc', 'm2_desc')
_PARECIDO = (10, 20, 30)
_PUBLICADA = (30, 90, 365)


@dataclass(frozen=True)
class Filtros:
    bajaron: bool = False
    estado: Estado = 'todas'
    precio_min: float | None = None
    precio_max: float | None = None
    moneda: Literal['USD', 'ARS'] | None = None
    banos: int | None = None
    cub: int | None = None
    tot: int | None = None
    antiguedad: Antiguedad | None = None
    comodidades: tuple[str, ...] = ()
    publicada: int | None = None
    tipo: TipoFiltro = 'similares'


def _plano(texto: Any) -> str:
    s = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in s if not unicodedata.combining(c)).lower()


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, '') else float(v)
    except (TypeError, ValueError):
        return None


def _opcion(q: Mapping[str, str], k: str, validas: tuple[int, ...]) -> int | None:
    if not q.get(k):
        return None
    try:
        n = int(q[k])
    except ValueError as exc:
        raise ValueError(f'{k}: valor inválido') from exc
    if n not in validas:
        raise ValueError(f'{k}: valor inválido')
    return n


def desde_query(q: Mapping[str, str]) -> Filtros:
    """Query string → Filtros. Un valor que no existe en la UI es un error."""
    estado = q.get('estado') or 'todas'
    if estado not in ('todas', 'activas', 'bajas'):
        raise ValueError('estado: todas, activas o bajas')
    moneda = q.get('moneda') or None
    if moneda not in (None, 'USD', 'ARS'):
        raise ValueError('moneda: USD o ARS')
    precios: list[float | None] = []
    for k in ('pmin', 'pmax'):
        if q.get(k):
            n = _num(q[k])
            if n is None or n < 0:
                raise ValueError(f'{k}: tiene que ser un número')
            precios.append(n)
        else:
            precios.append(None)
    ant = q.get('ant') or None
    if ant not in (None, 'estrenar', 'hasta10', '10a30', 'mas30'):
        raise ValueError('ant: valor inválido')
    tipo = q.get('tipo') or 'similares'
    if tipo not in ('similares', 'mismo', 'todos'):
        raise ValueError('tipo: similares, mismo o todos')
    com = tuple(c for c in (q.get('com') or '').split(',') if c)
    if any(c not in COMODIDADES for c in com):
        raise ValueError('com: comodidad desconocida')
    return Filtros(
        bajaron=q.get('bajo') == '1', estado=estado,  # type: ignore[arg-type]
        precio_min=precios[0], precio_max=precios[1], moneda=moneda,  # type: ignore[arg-type]
        banos=_opcion(q, 'banos', (1, 2, 3)),
        cub=_opcion(q, 'cub', _PARECIDO), tot=_opcion(q, 'tot', _PARECIDO),
        antiguedad=ant, comodidades=com,  # type: ignore[arg-type]
        publicada=_opcion(q, 'pub', _PUBLICADA), tipo=tipo,  # type: ignore[arg-type]
    )


def comodidades_de(c: dict[str, Any]) -> set[str]:
    """Comodidades de un aviso, leídas de amenities, cocheras y la descripción."""
    texto = _plano(' '.join([*(str(a) for a in c.get('amenities') or []),
                             str(c.get('descripcion') or '')]))
    out = {k for k, palabras in COMODIDADES.items() if any(p in texto for p in palabras)}
    if (_num(c.get('cocheras')) or 0) > 0:
        out.add('cochera')
    return out


def _total_sujeto(s: dict[str, Any]) -> float | None:
    if _num(s.get('m2_terreno')) is not None:
        return _num(s.get('m2_terreno'))
    cub = _num(s.get('m2_cubiertos'))
    if cub is None:
        return None
    return cub + (_num(s.get('m2_semicubiertos')) or 0) + (_num(s.get('m2_descubiertos')) or 0)


def _parecido(valor: float | None, ref: float | None, pct: int) -> bool:
    if valor is None or ref is None or ref <= 0:
        return False
    return abs(valor - ref) / ref <= pct / 100


def _fecha(c: dict[str, Any]) -> datetime | None:
    v = c.get('publicado_at') or c.get('created_at')
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace('Z', '+00:00'))
    except ValueError:
        return None


def _timestamp(c: dict[str, Any]) -> float | None:
    fecha = _fecha(c)
    return fecha.timestamp() if fecha else None


def _tipo_ok(c: dict[str, Any], sujeto: dict[str, Any], f: Filtros) -> bool:
    """Un elegido siempre pasa: el agente lo eligió a mano, no lo pierde por el filtro."""
    s_tipo, c_tipo = sujeto.get('tipo_propiedad'), c.get('tipo_propiedad')
    if f.tipo == 'todos' or not s_tipo or c.get('elegida') or s_tipo == c_tipo:
        return True
    return f.tipo == 'similares' and frozenset({s_tipo, c_tipo}) in PARECIDAS


def _pasa(c: dict[str, Any], sujeto: dict[str, Any], f: Filtros, ahora: datetime) -> bool:
    if not _tipo_ok(c, sujeto, f):
        return False
    precio = _num(c.get('precio'))
    if f.bajaron:
        anterior = _num(c.get('precio_anterior'))
        if precio is None or anterior is None or anterior <= precio:
            return False
    if f.estado == 'activas' and c.get('baja_at'):
        return False
    if f.estado == 'bajas' and not c.get('baja_at'):
        return False
    if f.precio_min is not None or f.precio_max is not None:
        if precio is None or (f.moneda and c.get('moneda') != f.moneda):
            return False
        if f.precio_min is not None and precio < f.precio_min:
            return False
        if f.precio_max is not None and precio > f.precio_max:
            return False
    if f.banos is not None and (_num(c.get('banos')) or 0) < f.banos:
        return False
    if f.cub is not None and not _parecido(
            _num(c.get('m2_cubiertos')), _num(sujeto.get('m2_cubiertos')), f.cub):
        return False
    if f.tot is not None and not _parecido(
            _num(c.get('m2_terreno')) or _num(c.get('m2_total')), _total_sujeto(sujeto), f.tot):
        return False
    if f.antiguedad is not None:
        ant = _num(c.get('antiguedad'))
        if ant is None:
            return False
        rango = {'estrenar': (0, 0), 'hasta10': (0, 10), '10a30': (10, 30),
                 'mas30': (30.0001, float('inf'))}[f.antiguedad]
        if not rango[0] <= ant <= rango[1]:
            return False
    if f.comodidades and not set(f.comodidades) <= comodidades_de(c):
        return False
    if f.publicada is not None:
        fecha = _fecha(c)
        if fecha is None or (ahora - fecha).days > f.publicada:
            return False
    return True


def aplicar(
    comparables: list[dict[str, Any]], sujeto: dict[str, Any], f: Filtros, *, ahora: datetime,
) -> list[dict[str, Any]]:
    return [c for c in comparables if _pasa(c, sujeto, f, ahora)]


def _parecido_sin_distancia(c: dict[str, Any]) -> float:
    """Score sin el factor distancia: qué tan parecida es la propiedad en sí."""
    fs = [x for x in c.get('factores') or [] if x.get('clave') != 'distancia']
    peso = sum(x['peso'] for x in fs)
    return sum(x['peso'] * x['similitud'] for x in fs) / peso if peso else 0.0


def _por_m2(c: dict[str, Any]) -> float | None:
    precio, m2 = _num(c.get('precio')), _num(c.get('m2_cubiertos'))
    return precio / m2 if precio is not None and m2 else None


def ordenar(comparables: list[dict[str, Any]], orden: str) -> list[dict[str, Any]]:
    """Orden estable; los que no tienen el dato van siempre al final."""
    if orden not in ORDENES:
        raise ValueError('orden inválido')
    inf = float('inf')

    def nulos_al_final(valor: float | None, desc: bool = False) -> tuple[int, float]:
        if valor is None:
            return (1, 0.0)
        return (0, -valor if desc else valor)

    claves = {
        'coincidencia': lambda c: (-c['score'], _num(c.get('distancia_m')) or inf),
        'parecidas': lambda c: -_parecido_sin_distancia(c),
        'cercanas': lambda c: nulos_al_final(_num(c.get('distancia_m'))),
        'recientes': lambda c: nulos_al_final(_timestamp(c), desc=True),
        'precio_asc': lambda c: nulos_al_final(_num(c.get('precio'))),
        'precio_desc': lambda c: nulos_al_final(_num(c.get('precio')), desc=True),
        'm2_asc': lambda c: nulos_al_final(_por_m2(c)),
        'm2_desc': lambda c: nulos_al_final(_por_m2(c), desc=True),
    }
    return sorted(comparables, key=claves[orden])  # type: ignore[arg-type]
