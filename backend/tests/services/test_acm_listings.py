"""Test-first: búsqueda de comparables del ACM por radio y por polígono.

La geometría la resuelve Postgres (RPC `acm_buscar_comparables`, PostGIS). Acá
se prueba el contrato del lado Python: qué parámetros recibe la RPC, cómo se
arma el GeoJSON (¡lng antes que lat!) y cómo se detecta que hay más
resultados que el límite.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.services.acm_listings import (
    BusquedaComparables,
    SupabaseListingsProvider,
)

CITY_BELL = (-34.88, -58.05)


class _Res:
    def __init__(self, data: Any) -> None:
        self.data = data


class _Rpc:
    def __init__(self, sb: '_FakeSupabase', fn: str, params: dict[str, Any]) -> None:
        self._sb = sb
        sb.calls.append((fn, params))

    async def execute(self) -> _Res:
        return _Res(self._sb.rows)


class _FakeSupabase:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def rpc(self, fn: str, params: dict[str, Any]) -> _Rpc:
        return _Rpc(self, fn, params)


def _rows(n: int) -> list[dict[str, Any]]:
    return [{'id': f'p{i}', 'distancia_m': i * 10} for i in range(n)]


async def test_radius_search_sends_center_and_radius_without_polygon() -> None:
    sb = _FakeSupabase(_rows(3))

    res = await SupabaseListingsProvider(sb).buscar(
        BusquedaComparables(lat=CITY_BELL[0], lng=CITY_BELL[1], radio_m=800),
    )

    fn, params = sb.calls[0]
    assert fn == 'acm_buscar_comparables'
    assert params['p_lat'] == -34.88 and params['p_lng'] == -58.05
    assert params['p_radio_m'] == 800
    assert params['p_poligono'] is None
    assert params['p_tipo_operacion'] == 'venta'
    assert [r['id'] for r in res.comparables] == ['p0', 'p1', 'p2']
    assert res.hay_mas is False


@pytest.mark.parametrize(('pedido', 'enviado'), [(10, 100), (500, 500), (9000, 3000)])
async def test_radius_is_clamped_to_the_slider_range(pedido: int, enviado: int) -> None:
    sb = _FakeSupabase()

    await SupabaseListingsProvider(sb).buscar(
        BusquedaComparables(lat=CITY_BELL[0], lng=CITY_BELL[1], radio_m=pedido),
    )

    assert sb.calls[0][1]['p_radio_m'] == enviado


async def test_polygon_search_sends_a_closed_geojson_ring_in_lng_lat_order() -> None:
    sb = _FakeSupabase()
    puntos = [(-34.87, -58.06), (-34.87, -58.04), (-34.89, -58.04), (-34.89, -58.06)]

    await SupabaseListingsProvider(sb).buscar(
        BusquedaComparables(lat=CITY_BELL[0], lng=CITY_BELL[1], poligono=puntos),
    )

    poligono = sb.calls[0][1]['p_poligono']
    assert poligono['type'] == 'Polygon'
    anillo = poligono['coordinates'][0]
    assert anillo[0] == [-58.06, -34.87]  # GeoJSON: [lng, lat]
    assert anillo[0] == anillo[-1]  # anillo cerrado
    assert len(anillo) == 5


async def test_polygon_with_fewer_than_three_points_is_rejected() -> None:
    sb = _FakeSupabase()

    with pytest.raises(ValueError, match='3 puntos'):
        await SupabaseListingsProvider(sb).buscar(
            BusquedaComparables(
                lat=CITY_BELL[0], lng=CITY_BELL[1],
                poligono=[(-34.87, -58.06), (-34.87, -58.04)],
            ),
        )
    assert sb.calls == []


async def test_asks_one_extra_row_to_know_there_are_more_results() -> None:
    sb = _FakeSupabase(_rows(4))

    res = await SupabaseListingsProvider(sb).buscar(
        BusquedaComparables(lat=CITY_BELL[0], lng=CITY_BELL[1], limite=3),
    )

    assert sb.calls[0][1]['p_limite'] == 4
    assert len(res.comparables) == 3
    assert res.hay_mas is True


async def test_operation_and_bajas_are_forwarded() -> None:
    sb = _FakeSupabase()

    await SupabaseListingsProvider(sb).buscar(
        BusquedaComparables(
            lat=CITY_BELL[0], lng=CITY_BELL[1], tipo_operacion='alquiler', incluir_bajas=False,
        ),
    )

    params = sb.calls[0][1]
    assert params['p_tipo_operacion'] == 'alquiler'
    assert params['p_incluir_bajas'] is False
