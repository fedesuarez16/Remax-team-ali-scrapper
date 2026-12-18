"""Test-first: sumar una propiedad a una selección YA creada pegando su link.

El agente abre la selección, pega el link de un portal y la propiedad entra al
final, como Ficha Propio (importada + enriquecida) a nombre del agente de la
selección. Import y enriquecimiento se reemplazan: acá no se sale a la red.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.services import ficha, importer
from tests.api.test_ficha_colecciones import _client, _crear, _MemSupabase, _props

URL = 'https://www.zonaprop.com.ar/propiedades/casa-nueva-123.html'


@pytest.fixture
def fake_import(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Import que agrega la propiedad 'nueva' a la tabla, y enrich que la marca."""
    estado: dict[str, Any] = {'urls': [], 'enriquecidas': [], 'falla': None, 'prop_id': 'nueva'}

    async def importar(sb: Any, url: str) -> dict[str, Any]:
        estado['urls'].append(url)
        if estado['falla']:
            raise RuntimeError(estado['falla'])
        rows = sb.tables.setdefault('properties', [])
        prop = next((r for r in rows if r['id'] == estado['prop_id']), None)
        created = prop is None
        if prop is None:
            prop = {'id': estado['prop_id'], 'titulo': 'Casa nueva', 'url': url}
            rows.append(prop)
        return {'property': dict(prop), 'created': created, 'gallery_complete': True}

    async def enriquecer(prop: dict[str, Any], sb: Any, **_kw: Any) -> dict[str, Any]:
        estado['enriquecidas'].append(prop['id'])
        return {**prop, 'destacados': ['Luminosa']}

    monkeypatch.setattr(importer, 'import_property_from_url', importar)
    monkeypatch.setattr(ficha, 'enrich_ficha', enriquecer)
    return estado


async def test_adding_a_link_appends_the_property_at_the_end(fake_import: dict[str, Any]) -> None:
    sb = _MemSupabase({'properties': _props('a', 'b')})
    async with _client(sb) as c:
        col = await _crear(c, ['a', 'b'])
        resp = await c.post(f'/ficha-colecciones/{col["id"]}/items', json={'url': URL})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body['item']['property_id'] == 'nueva'
        assert body['item']['orden'] == 2
        assert body['item']['property']['destacados'] == ['Luminosa']
        assert body['ya_estaba'] is False

        detalle = (await c.get(f'/ficha-colecciones/{col["id"]}')).json()
    assert [i['property_id'] for i in detalle['items']] == ['a', 'b', 'nueva']
    assert fake_import['urls'] == [URL]
    assert fake_import['enriquecidas'] == ['nueva']


async def test_added_ficha_goes_out_under_the_selection_agent(fake_import: dict[str, Any]) -> None:
    sb = _MemSupabase({'properties': _props('a')})
    async with _client(sb) as c:
        col = await _crear(c, ['a'], agente_email='nali@remax.com.ar')
        resp = await c.post(f'/ficha-colecciones/{col["id"]}/items', json={'url': URL})
    assert resp.status_code == 200, resp.text
    nueva = next(p for p in sb.tables['properties'] if p['id'] == 'nueva')
    assert nueva['agente_email'] == 'nali@remax.com.ar'


async def test_adding_a_property_already_in_the_selection_does_not_duplicate_it(
    fake_import: dict[str, Any],
) -> None:
    fake_import['prop_id'] = 'b'
    sb = _MemSupabase({'properties': _props('a', 'b')})
    async with _client(sb) as c:
        col = await _crear(c, ['a', 'b'])
        resp = await c.post(f'/ficha-colecciones/{col["id"]}/items', json={'url': URL})
        assert resp.status_code == 200, resp.text
        assert resp.json()['ya_estaba'] is True
        assert resp.json()['item']['orden'] == 1
    items = [i for i in sb.tables['ficha_coleccion_items'] if i['coleccion_id'] == col['id']]
    assert [i['property_id'] for i in items] == ['a', 'b']


async def test_adding_to_an_empty_selection_starts_at_zero(fake_import: dict[str, Any]) -> None:
    sb = _MemSupabase({'properties': _props('a')})
    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        await c.delete(f'/ficha-colecciones/{col["id"]}/items/a')
        resp = await c.post(f'/ficha-colecciones/{col["id"]}/items', json={'url': URL})
    assert resp.status_code == 200, resp.text
    assert resp.json()['item']['orden'] == 0


async def test_adding_rejects_something_that_is_not_a_link(fake_import: dict[str, Any]) -> None:
    sb = _MemSupabase({'properties': _props('a')})
    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        resp = await c.post(f'/ficha-colecciones/{col["id"]}/items', json={'url': 'casa en 48'})
    assert resp.status_code == 400
    assert fake_import['urls'] == []


async def test_adding_to_an_unknown_selection_is_404(fake_import: dict[str, Any]) -> None:
    async with _client(_MemSupabase()) as c:
        resp = await c.post('/ficha-colecciones/no-existe/items', json={'url': URL})
    assert resp.status_code == 404
    assert fake_import['urls'] == []


async def test_a_link_that_cannot_be_read_is_422_and_adds_nothing(
    fake_import: dict[str, Any],
) -> None:
    fake_import['falla'] = 'el portal bloqueó la página'
    sb = _MemSupabase({'properties': _props('a')})
    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        resp = await c.post(f'/ficha-colecciones/{col["id"]}/items', json={'url': URL})
    assert resp.status_code == 422
    assert 'el portal bloqueó la página' in resp.json()['detail']
    items = [i for i in sb.tables['ficha_coleccion_items'] if i['coleccion_id'] == col['id']]
    assert [i['property_id'] for i in items] == ['a']


async def test_enrich_failure_still_adds_the_property(
    fake_import: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def rompe(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise RuntimeError('LLM caído')

    monkeypatch.setattr(ficha, 'enrich_ficha', rompe)
    sb = _MemSupabase({'properties': _props('a')})
    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        resp = await c.post(f'/ficha-colecciones/{col["id"]}/items', json={'url': URL})
    assert resp.status_code == 200, resp.text
    assert resp.json()['item']['property_id'] == 'nueva'
