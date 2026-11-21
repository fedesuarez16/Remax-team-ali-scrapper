"""Test-first: saber si el cliente abrió la ficha de selección que le mandamos.

La página pública `/s/{id}` avisa una vez por sesión de navegador; el backend
sella la primera y la última vista y cuenta cuántas veces entró. Leer la
selección (GET) NO cuenta: el editor del agente usa el mismo GET.
"""
from __future__ import annotations

from tests.api.test_ficha_colecciones import _client, _crear, _MemSupabase, _props


async def test_new_selection_has_never_been_seen() -> None:
    sb = _MemSupabase({'properties': _props('a')})

    async with _client(sb) as c:
        col = await _crear(c, ['a'])

    row = sb.tables['ficha_colecciones'][0]
    assert col['id'] == row['id']
    assert not row.get('vista_primera_at')
    assert not row.get('vistas')


async def test_first_view_stamps_first_and_last_and_counts_one() -> None:
    sb = _MemSupabase({'properties': _props('a')})

    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        resp = await c.post(f"/ficha-colecciones/{col['id']}/vista")

    assert resp.status_code == 200
    body = resp.json()['coleccion']
    assert body['vistas'] == 1
    assert body['vista_primera_at']
    assert body['vista_ultima_at'] == body['vista_primera_at']


async def test_later_views_keep_the_first_date_and_increment_the_count() -> None:
    sb = _MemSupabase({'properties': _props('a')})

    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        await c.post(f"/ficha-colecciones/{col['id']}/vista")
        sb.tables['ficha_colecciones'][0]['vista_primera_at'] = '2026-11-01T10:00:00+00:00'
        body = (await c.post(f"/ficha-colecciones/{col['id']}/vista")).json()['coleccion']

    assert body['vistas'] == 2
    assert body['vista_primera_at'] == '2026-11-01T10:00:00+00:00'
    assert body['vista_ultima_at'] != '2026-11-01T10:00:00+00:00'


async def test_reading_the_selection_does_not_count_as_a_view() -> None:
    """El editor del agente lee con el mismo GET: no puede marcarla como vista."""
    sb = _MemSupabase({'properties': _props('a')})

    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        await c.get(f"/ficha-colecciones/{col['id']}")

    assert not sb.tables['ficha_colecciones'][0].get('vistas')


async def test_view_of_unknown_selection_is_404() -> None:
    sb = _MemSupabase()

    async with _client(sb) as c:
        resp = await c.post('/ficha-colecciones/nope/vista')

    assert resp.status_code == 404


async def test_archived_selection_still_registers_views() -> None:
    """El link del cliente sigue vivo tras archivarla: sus vistas también."""
    sb = _MemSupabase({'properties': _props('a')})

    async with _client(sb) as c:
        col = await _crear(c, ['a'])
        await c.delete(f"/ficha-colecciones/{col['id']}")
        resp = await c.post(f"/ficha-colecciones/{col['id']}/vista")

    assert resp.status_code == 200
    assert resp.json()['coleccion']['vistas'] == 1
