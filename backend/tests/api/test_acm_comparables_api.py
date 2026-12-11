"""Test-first: comparables de un ACM (búsqueda puntuada, elegir y descartar)."""
from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from tests.services.test_acm_poligono import HEX
from tests.api.test_acm_informes_api import _client, _FakeSupabase, _nuevo, _Res

SUJETO = {
    'direccion': 'Calle 13 1234, City Bell', 'lat': -34.88, 'lng': -58.05,
    'm2_cubiertos': 100, 'dormitorios': 3, 'banos': 2, 'm2_terreno': 300,
}


def _prop(pid: str, **kw: Any) -> dict[str, Any]:
    return {
        'id': pid, 'direccion': f'Calle {pid}', 'precio': 150000, 'moneda': 'USD',
        'tipo_operacion': 'venta', 'tipo_propiedad': 'casa', 'm2_cubiertos': 100,
        'm2_terreno': 300, 'dormitorios': 3, 'banos': 2, 'lat': -34.881, 'lng': -58.051,
        'distancia_m': 120, 'publicado_at': '2026-01-01T00:00:00+00:00', 'baja_at': None,
        'precio_anterior': None, 'fuente': 'zonaprop', 'imagenes': [], **kw,
    }


class _Rpc:
    def __init__(self, sb: '_ConRpc', params: dict[str, Any]) -> None:
        self._sb = sb
        sb.rpc_calls.append(params)

    async def execute(self) -> _Res:
        return _Res(list(self._sb.resultados))


class _ConRpc(_FakeSupabase):
    def __init__(self, resultados: list[dict[str, Any]]) -> None:
        super().__init__()
        self.resultados = resultados
        self.rpc_calls: list[dict[str, Any]] = []
        self.tables['properties'] = [dict(r) for r in resultados]

    def rpc(self, _fn: str, params: dict[str, Any]) -> _Rpc:
        return _Rpc(self, params)


async def _acm_listo(c: AsyncClient) -> str:
    acm_id = await _nuevo(c)
    await c.patch(f'/acm/{acm_id}', json={**SUJETO, 'radio_m': 800})
    return acm_id


async def test_search_uses_the_report_location_radius_and_operation() -> None:
    sb = _ConRpc([_prop('a'), _prop('b', m2_cubiertos=160)])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = (await c.get(f'/acm/{acm_id}/comparables')).json()

    params = sb.rpc_calls[0]
    assert (params['p_lat'], params['p_lng'], params['p_radio_m']) == (-34.88, -58.05, 800)
    assert params['p_tipo_operacion'] == 'venta'
    assert res['total'] == 2
    # Ordenados por score: la gemela primero, numeradas desde 1.
    assert [r['id'] for r in res['comparables']] == ['a', 'b']
    assert [r['numero'] for r in res['comparables']] == [1, 2]
    assert res['comparables'][0]['score'] > res['comparables'][1]['score']
    assert 'motivo' in res['comparables'][0]


async def test_search_without_location_is_422() -> None:
    async with _client(_ConRpc([])) as c:
        acm_id = await _nuevo(c)
        res = await c.get(f'/acm/{acm_id}/comparables')
    assert res.status_code == 422


async def test_choose_saves_price_at_selection_and_counts() -> None:
    sb = _ConRpc([_prop('a', precio=185000)])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = await c.put(f'/acm/{acm_id}/comparables/a', json={'elegida': True})
        lista = (await c.get(f'/acm/{acm_id}/comparables')).json()
        detalle = (await c.get(f'/acm/{acm_id}')).json()

    assert res.status_code == 200
    assert res.json()['elegidos'] == 1
    fila = sb.tables['acm_comparables'][0]
    assert fila['elegida'] is True
    assert fila['precio_al_elegir'] == 185000
    assert fila['moneda_al_elegir'] == 'USD'
    assert fila['match_score'] is not None
    assert lista['comparables'][0]['elegida'] is True
    assert detalle['elegidos'] == 1


async def test_unchoose_keeps_the_row_but_not_the_count() -> None:
    sb = _ConRpc([_prop('a')])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        await c.put(f'/acm/{acm_id}/comparables/a', json={'elegida': True})
        res = await c.put(f'/acm/{acm_id}/comparables/a', json={'elegida': False})

    assert res.json()['elegidos'] == 0


async def test_discarded_listings_disappear_from_the_search() -> None:
    sb = _ConRpc([_prop('a'), _prop('b')])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        await c.put(f'/acm/{acm_id}/comparables/b', json={'descartada': True})
        res = (await c.get(f'/acm/{acm_id}/comparables')).json()

    assert [r['id'] for r in res['comparables']] == ['a']


async def test_chosen_listing_outside_the_new_radius_stays_in_the_list() -> None:
    sb = _ConRpc([_prop('a')])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        await c.put(f'/acm/{acm_id}/comparables/a', json={'elegida': True})
        sb.resultados = []  # se achicó el radio: la búsqueda ya no la trae
        res = (await c.get(f'/acm/{acm_id}/comparables')).json()

    assert [r['id'] for r in res['comparables']] == ['a']
    assert res['comparables'][0]['elegida'] is True
    assert res['comparables'][0]['distancia_m'] is not None


async def test_choose_unknown_listing_is_404() -> None:
    sb = _ConRpc([])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = await c.put(f'/acm/{acm_id}/comparables/zzz', json={'elegida': True})
    assert res.status_code == 404


async def test_radius_query_param_overrides_the_saved_one() -> None:
    sb = _ConRpc([])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = await c.get(f'/acm/{acm_id}/comparables', params={'radio_m': 1500})
    assert res.json()['radio_m'] == 1500
    assert sb.rpc_calls[0]['p_radio_m'] == 1500


async def test_each_comparable_carries_the_factor_breakdown_for_the_tooltip() -> None:
    sb = _ConRpc([_prop('a', m2_terreno=107)])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        comp = (await c.get(f'/acm/{acm_id}/comparables')).json()['comparables'][0]

    terreno = next(f for f in comp['factores'] if f['nombre'] == 'el terreno')
    assert terreno == {'clave': 'terreno', 'nombre': 'el terreno', 'peso': 15, 'similitud': 0,
                       'comp': '107 m²', 'sujeto': '300 m²'}
    assert sum(f['peso'] for f in comp['factores']) == 100


# ── parte 4: filtros, orden, zona, detalle, IA ───────────────────────────────


async def test_filters_and_order_from_the_query_string() -> None:
    sb = _ConRpc([_prop('a', precio=150000, banos=1), _prop('b', precio=90000, banos=2),
                  _prop('c', precio=120000, banos=3)])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = (await c.get(f'/acm/{acm_id}/comparables',
                           params={'banos': '2', 'orden': 'precio_desc'})).json()
    assert [r['id'] for r in res['comparables']] == ['c', 'b']
    assert [r['numero'] for r in res['comparables']] == [1, 2]
    assert res['total'] == 2


async def test_bad_filter_is_422() -> None:
    sb = _ConRpc([])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = await c.get(f'/acm/{acm_id}/comparables', params={'cub': '15'})
    assert res.status_code == 422


async def test_saved_zone_replaces_the_radius() -> None:
    sb = _ConRpc([])
    zona = [[-34.92, -57.95], [-34.92, -57.94], [-34.91, -57.94]]
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        await c.patch(f'/acm/{acm_id}', json={'zona_poligono': zona})
        # El fake guarda el WKT tal cual; en la base real vuelve como EWKB.
        sb.tables['acms'][0]['zona_poligono'] = HEX
        detalle = (await c.get(f'/acm/{acm_id}')).json()
        res = (await c.get(f'/acm/{acm_id}/comparables')).json()
    assert isinstance(detalle['zona_poligono'], list)
    assert sb.rpc_calls[0]['p_poligono']['type'] == 'Polygon'
    assert res['zona'] is True


async def test_comparable_detail_has_history_listings_and_derived_fields() -> None:
    sb = _ConRpc([_prop('a', direccion_norm='calle 13 1234',
                        descripcion='Frente, orientación norte. Apto crédito.'),
                  _prop('z', direccion_norm='calle 13 1234', fuente='argenprop',
                        url_origen='https://example.test/z')])
    sb.tables['property_precio_historial'] = [
        {'property_id': 'a', 'precio': 160000, 'moneda': 'USD', 'visto_at': '2026-01-01', 'vigente': False},
        {'property_id': 'a', 'precio': 150000, 'moneda': 'USD', 'visto_at': '2026-06-01', 'vigente': True},
    ]
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = await c.get(f'/acm/{acm_id}/comparables/a')
    d = res.json()
    assert res.status_code == 200
    assert d['id'] == 'a' and 'score' in d and 'motivo' in d
    assert [h['precio'] for h in d['historial']] == [160000, 150000]
    assert {p['fuente'] for p in d['publicaciones']} == {'zonaprop', 'argenprop'}
    assert d['orientacion'] == 'Norte'
    assert d['apto_credito'] is True


async def test_mark_not_available_sets_baja_at() -> None:
    sb = _ConRpc([_prop('a')])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = await c.post(f'/acm/{acm_id}/comparables/a/no-disponible')
    assert res.status_code == 200
    assert sb.tables['properties'][0]['baja_at'] is not None


async def test_ai_order_reorders_the_top_and_flags_it(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.services import acm_ia

    async def falso(_sb: Any, _sujeto: Any, comps: list[dict[str, Any]]) -> list[str]:
        return [c['id'] for c in reversed(comps)]

    monkeypatch.setattr(acm_ia, 'reordenar', falso)
    sb = _ConRpc([_prop('a'), _prop('b', m2_cubiertos=160)])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = (await c.get(f'/acm/{acm_id}/comparables', params={'ia': '1'})).json()
    assert [r['id'] for r in res['comparables']] == ['b', 'a']
    assert res['ordenada_ia'] is True


async def test_ai_failure_falls_back_to_score_order(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.services import acm_ia

    async def falla(*_a: Any) -> None:
        return None

    monkeypatch.setattr(acm_ia, 'reordenar', falla)
    sb = _ConRpc([_prop('a'), _prop('b', m2_cubiertos=160)])
    async with _client(sb) as c:
        acm_id = await _acm_listo(c)
        res = (await c.get(f'/acm/{acm_id}/comparables', params={'ia': '1'})).json()
    assert [r['id'] for r in res['comparables']] == ['a', 'b']
    assert res['ordenada_ia'] is False
