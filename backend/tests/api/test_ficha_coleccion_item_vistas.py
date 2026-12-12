"""Test-first: saber cuántas propiedades de la selección miró el cliente.

La página pública abre cada propiedad en un detalle; al abrirla avisa y el
backend sella `vista_at` en el item la primera vez (nunca se pisa). El listado
devuelve `miradas`: cuántos items tienen `vista_at`.
"""
from __future__ import annotations

from tests.api.test_ficha_colecciones import _client, _crear, _MemSupabase, _props


def _item(sb: _MemSupabase, pid: str) -> dict:
    return next(i for i in sb.tables['ficha_coleccion_items'] if i['property_id'] == pid)


async def test_opening_a_property_stamps_its_first_view() -> None:
    sb = _MemSupabase({'properties': _props('a', 'b')})

    async with _client(sb) as c:
        col = await _crear(c, ['a', 'b'])
        resp = await c.post(f"/ficha-colecciones/{col['id']}/items/a/vista")

    assert resp.status_code == 200
    assert _item(sb, 'a')['vista_at']
    assert not _item(sb, 'b').get('vista_at')


async def test_opening_it_again_keeps_the_first_date() -> None:
    sb = _MemSupabase({'properties': _props('a')})

    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        await c.post(f"/ficha-colecciones/{col['id']}/items/a/vista")
        _item(sb, 'a')['vista_at'] = '2026-11-01T10:00:00+00:00'
        resp = await c.post(f"/ficha-colecciones/{col['id']}/items/a/vista")

    assert resp.status_code == 200
    assert _item(sb, 'a')['vista_at'] == '2026-11-01T10:00:00+00:00'


async def test_view_of_a_property_not_in_the_selection_is_404() -> None:
    sb = _MemSupabase({'properties': _props('a')})

    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        resp = await c.post(f"/ficha-colecciones/{col['id']}/items/zzz/vista")

    assert resp.status_code == 404


async def test_list_counts_how_many_properties_the_client_looked_at() -> None:
    sb = _MemSupabase({'properties': _props('a', 'b', 'c')})

    async with _client(sb) as c:
        col = await _crear(c, ['a', 'b', 'c'])
        await c.post(f"/ficha-colecciones/{col['id']}/items/a/vista")
        await c.post(f"/ficha-colecciones/{col['id']}/items/c/vista")
        listado = (await c.get('/ficha-colecciones')).json()['colecciones']

    assert listado[0]['total'] == 3
    assert listado[0]['miradas'] == 2


async def test_detail_exposes_each_item_view() -> None:
    sb = _MemSupabase({'properties': _props('a', 'b')})

    async with _client(sb) as c:
        col = await _crear(c, ['a', 'b'])
        await c.post(f"/ficha-colecciones/{col['id']}/items/b/vista")
        items = (await c.get(f"/ficha-colecciones/{col['id']}")).json()['items']

    vistas = {i['property_id']: i['vista_at'] for i in items}
    assert vistas['a'] is None
    assert vistas['b']
