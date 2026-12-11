"""Test-first: pestaña Informe — comparables elegidos, valuación versionada y fichas."""
from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.api.test_acm_comparables_api import _ConRpc, _prop
from tests.api.test_acm_informes_api import _client, _nuevo

PROPIEDAD = {
    'direccion': 'Calle 13 1234, City Bell', 'lat': -34.88, 'lng': -58.05,
    'm2_cubiertos': 80, 'dormitorios': 2, 'banos': 1,
}
PARAMS = {
    'k_semi': 0, 'k_desc': 0, 'descuento_general': 0,
    'comparables': {
        'c1': {'descuento': 0.10, 'c_sup': 1.05, 'c_terreno': 1.02, 'c_dorm': 0.95,
               'c_antig': 1.10, 'peso': 0.5},
        'c2': {'descuento': 0.05, 'c_sup': 1.10, 'c_terreno': 1.05, 'c_dorm': 0.95,
               'c_antig': 1.00, 'peso': 1},
    },
}


def _sb() -> _ConRpc:
    return _ConRpc([
        _prop('c1', precio=185000, m2_cubiertos=100, imagenes=['u1', 'u2', 'u3']),
        _prop('c2', precio=155000, m2_cubiertos=130),
        _prop('c3', precio=99000, m2_cubiertos=50),
    ])


async def _con_elegidos(c: AsyncClient) -> str:
    acm_id = await _nuevo(c)
    await c.patch(f'/acm/{acm_id}', json=PROPIEDAD)
    for pid in ('c1', 'c2'):
        await c.put(f'/acm/{acm_id}/comparables/{pid}', json={'elegida': True})
    return acm_id


async def test_report_lists_only_chosen_comparables_with_merged_data() -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        res = (await c.get(f'/acm/{acm_id}/informe')).json()

    assert [x['property_id'] for x in res['comparables']] == ['c1', 'c2']
    assert [x['numero'] for x in res['comparables']] == [1, 2]
    assert res['comparables'][0]['datos']['precio'] == 185000
    assert res['comparables'][0]['datos']['m2_cubiertos'] == 100
    assert res['comparables'][0]['publicado']['precio'] == 185000
    assert res['valuacion']['version'] == 0  # todavía no se guardó ninguna
    assert res['parametros']['negociacion'] == 0.07


async def test_saving_the_valuation_computes_the_mandatory_case_and_keeps_one_manual_version() -> None:
    sb = _sb()
    async with _client(sb) as c:
        acm_id = await _con_elegidos(c)
        r1 = (await c.put(f'/acm/{acm_id}/valuacion', json={'params': PARAMS, 'en_pdf': False})).json()
        r2 = (await c.put(f'/acm/{acm_id}/valuacion', json={'params': PARAMS, 'en_pdf': True})).json()
        informe = (await c.get(f'/acm/{acm_id}/informe')).json()

    # Ediciones manuales seguidas actualizan la misma versión (no una por tecla).
    assert r1['version'] == 1 and r2['version'] == 1
    assert r1['resultado']['valor'] == 116000
    assert round(r1['resultado']['usd_m2_final']) == 1450
    assert r1['resultado']['confianza'] == 'baja'
    filas = sb.tables['acm_valuations']
    assert [f['version'] for f in filas] == [1]
    assert filas[0]['en_pdf'] is True and filas[0]['confianza'] == 'baja'
    # Refrescar trae la última versión tal cual.
    assert informe['valuacion']['version'] == 1
    assert informe['valuacion']['params']['comparables']['c1']['peso'] == 0.5
    assert informe['valuacion']['en_pdf'] is True
    assert informe['resultado']['valor'] == 116000


@pytest.mark.parametrize('params', [
    {'k_semi': 2},
    {'descuento_general': -0.1},
    {'comparables': {'c1': {'c_sup': 9}}},
    {'comparables': {'c1': {'peso': -1}}},
    {'comparables': {'c1': {'incluido': 'si'}}},
    {'comparables': 'x'},
])
async def test_invalid_params_are_422(params: dict[str, Any]) -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        res = await c.put(f'/acm/{acm_id}/valuacion', json={'params': params})
    assert res.status_code == 422


async def test_overrides_change_the_calculation_but_keep_the_published_price() -> None:
    sb = _sb()
    async with _client(sb) as c:
        acm_id = await _con_elegidos(c)
        res = await c.patch(f'/acm/{acm_id}/comparables/c1/ficha', json={
            'overrides': {'precio': 170000, 'barrio': 'City Bell', 'expensas': 25000,
                          'extras': [{'clave': 'Orientación', 'valor': 'Norte'}],
                          'm2_cubiertos': ''},
        })
        informe = (await c.get(f'/acm/{acm_id}/informe')).json()

    assert res.status_code == 200
    c1 = informe['comparables'][0]
    assert c1['datos']['precio'] == 170000
    assert c1['publicado']['precio'] == 185000
    assert c1['datos']['barrio'] == 'City Bell'
    assert c1['overrides']['expensas_moneda'] == 'ARS'
    # Vacío = usar lo publicado: no queda guardado.
    assert 'm2_cubiertos' not in c1['overrides']


async def test_bad_override_is_422() -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        res = await c.patch(f'/acm/{acm_id}/comparables/c1/ficha',
                            json={'overrides': {'precio': 'mucho'}})
    assert res.status_code == 422


async def test_ficha_photos_up_to_six_in_order() -> None:
    sb = _sb()
    async with _client(sb) as c:
        acm_id = await _con_elegidos(c)
        ok = await c.patch(f'/acm/{acm_id}/comparables/c1/ficha',
                           json={'fotos_elegidas': ['u3', 'u1'], 'notas': 'Llamar al dueño'})
        demas = await c.patch(f'/acm/{acm_id}/comparables/c1/ficha',
                              json={'fotos_elegidas': ['u1'] * 7})
        informe = (await c.get(f'/acm/{acm_id}/informe')).json()

    assert ok.status_code == 200
    assert demas.status_code == 422
    assert informe['comparables'][0]['fotos_elegidas'] == ['u3', 'u1']
    assert informe['comparables'][0]['notas'] == 'Llamar al dueño'


async def test_ficha_of_a_listing_not_in_the_report_is_404() -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        res = await c.patch(f'/acm/{acm_id}/comparables/c3/ficha', json={'notas': 'x'})
    assert res.status_code == 404


async def test_non_usd_listing_has_no_price_for_the_calculation() -> None:
    sb = _ConRpc([_prop('c1', precio=90_000_000, moneda='ARS', m2_cubiertos=100)])
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        await c.patch(f'/acm/{acm_id}', json=PROPIEDAD)
        await c.put(f'/acm/{acm_id}/comparables/c1', json={'elegida': True})
        c1 = (await c.get(f'/acm/{acm_id}/informe')).json()['comparables'][0]
    assert c1['datos']['precio'] is None
    assert c1['sin_precio_usd'] is True
