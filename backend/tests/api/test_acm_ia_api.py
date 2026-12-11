"""Test-first: "Calcular con IA" — versiones v1, v2… con el LLM mockeado."""
from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.services import acm_ia_valuacion as ia
from tests.api.test_acm_informe_api import PARAMS, _con_elegidos, _sb
from tests.api.test_acm_informes_api import _client
from tests.services.test_acm_ia_valuacion import RESPUESTA


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Reemplaza la llamada a Claude; devuelve las llamadas que recibió."""
    llamadas: list[dict[str, Any]] = []
    respuestas = [RESPUESTA, {**RESPUESTA, 'resumen': 'Le bajé el peso al 2.',
                              'comparables': [{**RESPUESTA['comparables'][1], 'peso': 0.2}]}]

    async def falso(_sb: Any, propiedad: Any, comps: Any, *, historia: Any, pedido: str,
                    params_actuales: Any, **_kw: Any) -> ia.Ajustes:
        llamadas.append({'pedido': pedido, 'historia': historia, 'params': params_actuales,
                         'ids': [c['property_id'] for c in comps]})
        return ia.validar(respuestas[min(len(llamadas) - 1, 1)], ids_validos={'c1', 'c2'})

    monkeypatch.setattr(ia, 'pedir_ajustes', falso)
    return llamadas


async def _ia(c: AsyncClient, acm_id: str, mensaje: str) -> Any:
    return await c.post(f'/acm/{acm_id}/ia', json={'mensaje': mensaje})


async def test_first_run_is_v1_and_the_value_comes_from_the_formulas(llm: list) -> None:
    sb = _sb()
    async with _client(sb) as c:
        acm_id = await _con_elegidos(c)
        res = await _ia(c, acm_id, 'Haceme el ACM')
    body = res.json()
    assert res.status_code == 200
    assert body['version'] == 1
    assert body['resultado']['valor'] == 116000           # fórmulas de la parte 5
    assert body['ia']['metodo'] == 'Homogeneización por coeficientes'
    assert body['ia']['pedido'] == 'Haceme el ACM'
    assert body['ia']['preguntas'] == ['¿Cuántos m² tiene el terreno?']
    assert body['created_at']
    fila = sb.tables['acm_valuations'][0]
    assert fila['resumen'] == RESPUESTA['resumen']
    assert fila['params']['comparables']['c1']['c_sup'] == 1.05


async def test_asking_for_a_change_creates_v2_with_the_conversation(llm: list) -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        await _ia(c, acm_id, 'Haceme el ACM')
        v2 = (await _ia(c, acm_id, 'Bajale el peso al 2')).json()
        versiones = (await c.get(f'/acm/{acm_id}/valuaciones')).json()

    assert v2['version'] == 2
    assert llm[1]['historia'][0]['pedido'] == 'Haceme el ACM'
    assert llm[1]['params']['comparables']['c1']['c_sup'] == 1.05   # parte de lo actual
    assert v2['params']['comparables']['c2']['peso'] == 0.2
    assert [v['version'] for v in versiones] == [1, 2]
    assert all(v['ia'] for v in versiones)


async def test_only_included_comparables_go_to_the_llm(llm: list) -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        await c.put(f'/acm/{acm_id}/valuacion',
                    json={'params': {**PARAMS, 'comparables': {'c2': {'incluido': False}}}})
        await _ia(c, acm_id, 'Haceme el ACM')
    assert llm[0]['ids'] == ['c1']


async def test_manual_edit_after_ai_is_a_new_version_and_later_edits_update_it(llm: list) -> None:
    sb = _sb()
    async with _client(sb) as c:
        acm_id = await _con_elegidos(c)
        await _ia(c, acm_id, 'Haceme el ACM')
        m1 = (await c.put(f'/acm/{acm_id}/valuacion', json={'params': PARAMS, 'en_pdf': False})).json()
        m2 = (await c.put(f'/acm/{acm_id}/valuacion', json={'params': PARAMS, 'en_pdf': True})).json()
        informe = (await c.get(f'/acm/{acm_id}/informe')).json()

    assert (m1['version'], m2['version']) == (2, 2)
    assert [f['version'] for f in sb.tables['acm_valuations']] == [1, 2]
    assert informe['valuacion']['version'] == 2
    assert informe['valuacion']['en_pdf'] is True
    assert informe['valuacion']['ia'] is None


async def test_add_to_pdf_keeps_the_ai_version(llm: list) -> None:
    sb = _sb()
    async with _client(sb) as c:
        acm_id = await _con_elegidos(c)
        await _ia(c, acm_id, 'Haceme el ACM')
        res = await c.post(f'/acm/{acm_id}/valuaciones/1/pdf', json={'en_pdf': True})
    assert res.status_code == 200
    assert sb.tables['acm_valuations'][0]['en_pdf'] is True
    assert len(sb.tables['acm_valuations']) == 1


async def test_invalid_llm_answer_is_502_and_saves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def roto(*_a: Any, **_kw: Any) -> ia.Ajustes:
        raise ia.RespuestaInvalida('no')

    monkeypatch.setattr(ia, 'pedir_ajustes', roto)
    sb = _sb()
    async with _client(sb) as c:
        acm_id = await _con_elegidos(c)
        res = await _ia(c, acm_id, 'Haceme el ACM')
    assert res.status_code == 502
    assert 'acm_valuations' not in sb.tables or sb.tables['acm_valuations'] == []


async def test_without_comparables_is_422(llm: list) -> None:
    from tests.api.test_acm_informes_api import _nuevo
    async with _client(_sb()) as c:
        acm_id = await _nuevo(c)
        res = await _ia(c, acm_id, 'Haceme el ACM')
    assert res.status_code == 422


async def test_empty_message_is_422(llm: list) -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        res = await _ia(c, acm_id, '   ')
    assert res.status_code == 422
