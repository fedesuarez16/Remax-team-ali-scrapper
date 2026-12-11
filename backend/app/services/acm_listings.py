"""Fuente de comparables del ACM.

`ListingsProvider` es la costura: el ACM pide comparables a "algo" que sabe
buscarlos, sin saber de dónde salen. Hoy la única implementación lee la tabla
`properties`, que ya alimentan el scraping de portales, las inmobiliarias
registradas y la carga manual (Ficha Propio). Un feed externo sería otra
implementación del mismo protocolo.

La geometría la resuelve Postgres con PostGIS (RPC `acm_buscar_comparables`):
`ST_DWithin` para el radio y `ST_Covers` para el polígono, ambos sobre el
índice GIST por expresión de `properties`.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

RADIO_MIN_M = 100
RADIO_MAX_M = 3000
LIMITE_DEFAULT = 200

TipoOperacion = Literal['venta', 'alquiler', 'alquiler_temp']


@dataclass(frozen=True)
class BusquedaComparables:
    lat: float
    lng: float
    radio_m: int = 500
    # Vértices (lat, lng) dibujados en el mapa. Si hay polígono, manda sobre el radio.
    poligono: list[tuple[float, float]] | None = None
    tipo_operacion: TipoOperacion = 'venta'
    limite: int = LIMITE_DEFAULT
    incluir_bajas: bool = True


@dataclass(frozen=True)
class ResultadoBusqueda:
    comparables: list[dict[str, Any]] = field(default_factory=list)
    # Hay más avisos en la zona que el límite: "Achicá el radio o afiná los filtros".
    hay_mas: bool = False


class ListingsProvider(Protocol):
    async def buscar(self, consulta: BusquedaComparables) -> ResultadoBusqueda: ...


def _clamp_radio(radio_m: int) -> int:
    return max(RADIO_MIN_M, min(RADIO_MAX_M, int(radio_m)))


def poligono_geojson(puntos: list[tuple[float, float]]) -> dict[str, Any]:
    """Vértices (lat, lng) → GeoJSON Polygon. GeoJSON va en orden [lng, lat]."""
    if len(puntos) < 3:
        raise ValueError('La zona necesita al menos 3 puntos.')
    anillo = [[lng, lat] for lat, lng in puntos]
    if anillo[0] != anillo[-1]:
        anillo.append(anillo[0])
    return {'type': 'Polygon', 'coordinates': [anillo]}


class SupabaseListingsProvider:
    """Comparables desde `properties` vía la RPC `acm_buscar_comparables`."""

    def __init__(self, sb: Any) -> None:
        self._sb = sb

    async def buscar(self, consulta: BusquedaComparables) -> ResultadoBusqueda:
        poligono = poligono_geojson(consulta.poligono) if consulta.poligono else None
        limite = max(1, consulta.limite)
        res = await self._sb.rpc(
            'acm_buscar_comparables',
            {
                'p_lat': consulta.lat,
                'p_lng': consulta.lng,
                'p_radio_m': _clamp_radio(consulta.radio_m),
                'p_poligono': poligono,
                'p_tipo_operacion': consulta.tipo_operacion,
                'p_incluir_bajas': consulta.incluir_bajas,
                # Una fila de más para saber si quedaron resultados afuera.
                'p_limite': limite + 1,
            },
        ).execute()
        rows = list(res.data or [])
        return ResultadoBusqueda(comparables=rows[:limite], hay_mas=len(rows) > limite)


def poligono_wkt(puntos: list[list[float]] | list[tuple[float, float]]) -> str:
    """Vértices (lat, lng) → EWKT cerrado, como lo acepta una columna geography."""
    if len(puntos) < 3:
        raise ValueError('La zona necesita al menos 3 puntos.')
    anillo = [(float(lng), float(lat)) for lat, lng in puntos]
    if anillo[0] != anillo[-1]:
        anillo.append(anillo[0])
    coords = ','.join(f'{lng:g} {lat:g}' for lng, lat in anillo)
    return f'SRID=4326;POLYGON(({coords}))'


def poligono_desde_ewkb(hexa: str | None) -> list[list[float]] | None:
    """EWKB hex de PostgREST → vértices [lat, lng] sin repetir el de cierre.

    Sólo el anillo exterior de un Polygon 2D, que es lo único que se guarda.
    """
    if not hexa:
        return None
    try:
        raw = bytes.fromhex(hexa)
        fin = '<' if raw[0] == 1 else '>'
        tipo = struct.unpack_from(f'{fin}I', raw, 1)[0]
        pos = 5 + (4 if tipo & 0x20000000 else 0)  # salta el SRID si viene
        if tipo & 0xFF != 3:
            return None
        anillos = struct.unpack_from(f'{fin}I', raw, pos)[0]
        if anillos < 1:
            return None
        n = struct.unpack_from(f'{fin}I', raw, pos + 4)[0]
        pts = [list(struct.unpack_from(f'{fin}dd', raw, pos + 8 + 16 * i)) for i in range(n)]
    except (ValueError, struct.error, IndexError):
        return None
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return [[lat, lng] for lng, lat in pts]
