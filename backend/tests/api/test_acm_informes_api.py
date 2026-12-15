"""Test-first: API de informes ACM (listado, alta, autosave, fotos, ajustes)."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 64


# ── Supabase en memoria ───────────────────────────────────────────────────────


class _Res:
    def __init__(self, data: Any) -> None:
        self.data = data


class _Query:
    def __init__(self, db: '_FakeSupabase', table: str) -> None:
        self._db, self._table = db, table
        self._mode = 'select'
        self._payload: Any = None
        self._filters: list[tuple[str, str, Any]] = []
        self._order: tuple[str, bool] | None = None
        self._limit: int | None = None

    def select(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def insert(self, payload: Any) -> '_Query':
        self._mode, self._payload = 'insert', payload
        return self

    def upsert(self, payload: Any, on_conflict: str = 'id', **_kw: Any) -> '_Query':
        self._mode, self._payload, self._clave = 'upsert', payload, on_conflict
        return self

    def update(self, payload: dict) -> '_Query':
        self._mode, self._payload = 'update', payload
        return self

    def delete(self) -> '_Query':
        self._mode = 'delete'
        return self

    def eq(self, f: str, v: Any) -> '_Query':
        self._filters.append(('eq', f, v))
        return self

    def neq(self, f: str, v: Any) -> '_Query':
        self._filters.append(('neq', f, v))
        return self

    def in_(self, f: str, v: list) -> '_Query':
        self._filters.append(('in', f, list(v)))
        return self

    def order(self, f: str, desc: bool = False, **_kw: Any) -> '_Query':
        self._order = (f, desc)
        return self

    def limit(self, n: int) -> '_Query':
        self._limit = n
        return self

    def _ok(self, r: dict) -> bool:
        for op, f, v in self._filters:
            if op == 'eq' and r.get(f) != v:
                return False
            if op == 'neq' and r.get(f) == v:
                return False
            if op == 'in' and r.get(f) not in v:
                return False
        return True

    async def execute(self) -> _Res:
        store = self._db.tables.setdefault(self._table, [])
        if self._mode == 'insert':
            rows = self._payload if isinstance(self._payload, list) else [self._payload]
            out = []
            for p in rows:
                row = {**self._db.defaults.get(self._table, {}), **p}
                row.setdefault('id', uuid.uuid4().hex)
                row.setdefault('updated_at', f'2026-12-10T00:00:{len(store):02d}+00:00')
                store.append(row)
                out.append(dict(row))
            return _Res(out)
        if self._mode == 'upsert':
            rows = self._payload if isinstance(self._payload, list) else [self._payload]
            for p in rows:
                previa = next((r for r in store if r.get(self._clave) == p.get(self._clave)), None)
                if previa is None:
                    store.append(dict(p))
                else:
                    previa.update(p)
            return _Res([dict(p) for p in rows])
        hit = [r for r in store if self._ok(r)]
        if self._mode == 'update':
            for r in hit:
                r.update(self._payload)
            return _Res([dict(r) for r in hit])
        if self._mode == 'delete':
            for r in hit:
                store.remove(r)
            return _Res(hit)
        if self._order:
            f, desc = self._order
            hit = sorted(hit, key=lambda r: (r.get(f) is None, r.get(f) or 0), reverse=desc)
        if self._limit is not None:
            hit = hit[: self._limit]
        return _Res([dict(r) for r in hit])


class _Bucket:
    def __init__(self, db: '_FakeSupabase', name: str) -> None:
        self._db, self._name = db, name

    async def upload(self, path: str, file: bytes, file_options: Any = None) -> Any:
        self._db.files[path] = file
        return {'path': path}

    async def get_public_url(self, path: str, *_a: Any) -> str:
        return f'https://cdn.test/{self._name}/{path}'

    async def remove(self, paths: list[str]) -> list:
        for p in paths:
            self._db.files.pop(p, None)
        return []


class _Storage:
    def __init__(self, db: '_FakeSupabase') -> None:
        self._db = db

    def from_(self, name: str) -> _Bucket:
        return _Bucket(self._db, name)


class _FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {
            'acm_report_settings': [{'id': 'default', 'color': None, 'tipografia': 'clasica',
                                     'info_ficha': 'completa', 'portada': {}}],
        }
        self.defaults = {'acms': {'operacion': 'venta', 'tipo_propiedad': 'casa',
                                  'radio_m': 500, 'titulo': None, 'direccion': None,
                                  'vendedor': None}}
        self.files: dict[str, bytes] = {}
        self.storage = _Storage(self)

    def table(self, name: str) -> _Query:
        return _Query(self, name)


def _client(sb: Any) -> AsyncClient:
    from app.api.v1.acm import router

    app = FastAPI()
    app.include_router(router, prefix='/acm')
    app.state.supabase = sb
    return AsyncClient(transport=ASGITransport(app=app), base_url='http://t')


async def _nuevo(c: AsyncClient) -> str:
    res = await c.post('/acm', json={})
    assert res.status_code == 200, res.text
    return res.json()['id']


async def _foto(c: AsyncClient, acm_id: str, nombre: str = 'a.png') -> Any:
    return await c.post(
        f'/acm/{acm_id}/fotos', params={'nombre': nombre}, content=PNG,
        headers={'content-type': 'image/png'},
    )


# ── alta, lectura, autosave ───────────────────────────────────────────────────


async def test_create_then_get_returns_empty_report_with_defaults() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        res = await c.get(f'/acm/{acm_id}')

    body = res.json()
    assert res.status_code == 200
    assert body['operacion'] == 'venta'
    assert body['radio_m'] == 500
    assert body['fotos'] == []
    assert body['elegidos'] == 0
    assert body['estado_informe'] == 'falta_propiedad'


async def test_autosave_patch_persists_and_validates() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        ok = await c.patch(f'/acm/{acm_id}', json={'m2_cubiertos': '120', 'dormitorios': 3})
        bad = await c.patch(f'/acm/{acm_id}', json={'operacion': 'permuta'})
        got = (await c.get(f'/acm/{acm_id}')).json()

    assert ok.status_code == 200
    assert bad.status_code == 422
    assert got['m2_cubiertos'] == 120 and got['dormitorios'] == 3


async def test_unknown_acm_is_404() -> None:
    async with _client(_FakeSupabase()) as c:
        assert (await c.get('/acm/nope')).status_code == 404
        assert (await c.patch('/acm/nope', json={'titulo': 'x'})).status_code == 404


async def test_list_shows_estado_and_chosen_comparables() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        await c.patch(f'/acm/{acm_id}', json={
            'direccion': 'Calle 13 1234, City Bell', 'lat': -34.88, 'lng': -58.05,
            'm2_cubiertos': 120, 'dormitorios': 3,
        })
        sb.tables['acm_comparables'] = [
            {'id': 'c1', 'acm_id': acm_id, 'property_id': 'p1', 'elegida': True},
            {'id': 'c2', 'acm_id': acm_id, 'property_id': 'p2', 'elegida': True},
            {'id': 'c3', 'acm_id': acm_id, 'property_id': 'p3', 'elegida': False},
        ]
        res = (await c.get('/acm', params={'q': 'city bell'})).json()

    assert res['total'] == 1
    item = res['items'][0]
    assert item['elegidos'] == 2
    assert item['estado_informe'] == 'listo'


async def test_delete_removes_report_and_its_photos() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        await _foto(c, acm_id)
        res = await c.delete(f'/acm/{acm_id}')

    assert res.status_code == 200
    assert sb.tables['acms'] == []
    assert sb.files == {}


async def test_duplicate_copies_property_and_photos() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        await c.patch(f'/acm/{acm_id}', json={'titulo': 'City Bell', 'm2_cubiertos': 90})
        await _foto(c, acm_id)
        dup = (await c.post(f'/acm/{acm_id}/duplicar')).json()
        copia = (await c.get(f'/acm/{dup["id"]}')).json()
        # Borrar el original no le borra las fotos a la copia.
        await c.delete(f'/acm/{acm_id}')

    assert copia['titulo'] == 'City Bell (copia)'
    assert copia['m2_cubiertos'] == 90
    assert len(copia['fotos']) == 1
    assert len(sb.files) == 1


# ── fotos ─────────────────────────────────────────────────────────────────────


async def test_first_photo_is_the_cover_and_upload_goes_to_storage() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        res = await _foto(c, acm_id)
        await _foto(c, acm_id, 'b.png')
        fotos = (await c.get(f'/acm/{acm_id}')).json()['fotos']

    assert res.status_code == 200
    assert [f['es_portada'] for f in fotos] == [True, False]
    assert [f['posicion'] for f in fotos] == [0, 1]
    assert fotos[0]['url'].startswith('https://cdn.test/acm-fotos/')
    assert len(sb.files) == 2


async def test_photo_upload_rejects_non_images_and_the_thirteenth() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        txt = await c.post(f'/acm/{acm_id}/fotos', content=b'hola',
                           headers={'content-type': 'text/plain'})
        for _ in range(12):
            assert (await _foto(c, acm_id)).status_code == 200
        extra = await _foto(c, acm_id)

    assert txt.status_code == 415
    assert extra.status_code == 422
    assert '12' in extra.json()['detail']


async def test_set_cover_reorder_and_delete_promotes_next_cover() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        acm_id = await _nuevo(c)
        ids = [(await _foto(c, acm_id, f'{i}.png')).json()['id'] for i in range(3)]

        await c.patch(f'/acm/{acm_id}/fotos/{ids[2]}', json={'es_portada': True})
        fotos = (await c.get(f'/acm/{acm_id}')).json()['fotos']
        assert [f['id'] for f in fotos if f['es_portada']] == [ids[2]]

        await c.put(f'/acm/{acm_id}/fotos/orden', json={'ids': [ids[1], ids[2], ids[0]]})
        fotos = (await c.get(f'/acm/{acm_id}')).json()['fotos']
        assert [f['id'] for f in fotos] == [ids[1], ids[2], ids[0]]

        await c.delete(f'/acm/{acm_id}/fotos/{ids[2]}')
        fotos = (await c.get(f'/acm/{acm_id}')).json()['fotos']

    assert [f['id'] for f in fotos] == [ids[1], ids[0]]
    assert [f['es_portada'] for f in fotos] == [True, False]
    assert len(sb.files) == 2


# ── ajustes ───────────────────────────────────────────────────────────────────


async def test_settings_read_and_update() -> None:
    sb = _FakeSupabase()
    async with _client(sb) as c:
        ok = await c.patch('/acm/settings', json={'color': '#1f6feb', 'tipografia': 'elegante',
                                                  'portada': {'nombre': 'Ali'}})
        bad = await c.patch('/acm/settings', json={'color': 'rojo'})
        got = (await c.get('/acm/settings')).json()

    assert ok.status_code == 200
    assert bad.status_code == 422
    assert got['color'] == '#1f6feb'
    assert got['tipografia'] == 'elegante'
    assert got['portada'] == {'nombre': 'Ali'}
