"""Test-first: `PUT /api/v1/properties/{id}/indicadores` guarda los manuales.

Los manuales (vista, visitada, favorita, descartada, reservada) van a
`property_indicadores` con upsert por `property_id`; `enviada` sella o limpia
`properties.enviada_at`. Nunca se escribe otra columna de `properties`.
"""
from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


class _Res:
    def __init__(self, data: Any) -> None:
        self.data = data


class _Query:
    def __init__(self, db: '_FakeSb', table: str) -> None:
        self._db = db
        self._table = table
        self._op: tuple[str, Any] | None = None
        self._eq: dict[str, Any] = {}
        self._in: tuple[str, list[Any]] | None = None

    def select(self, _cols: str = '*') -> '_Query':
        if self._op is None:
            self._op = ('select', None)
        return self

    def upsert(self, row: Any, on_conflict: str = '') -> '_Query':
        self._op = ('upsert', (row if isinstance(row, list) else [row], on_conflict))
        return self

    def update(self, patch: dict[str, Any]) -> '_Query':
        self._op = ('update', patch)
        return self

    def eq(self, column: str, value: Any) -> '_Query':
        self._eq[column] = value
        return self

    def in_(self, column: str, values: list[Any]) -> '_Query':
        self._in = (column, list(values))
        return self

    def limit(self, _n: int) -> '_Query':
        return self

    async def execute(self) -> _Res:
        assert self._op is not None
        kind, arg = self._op
        self._db.writes.append((self._table, kind, arg, dict(self._eq)))
        rows = self._db.tables.setdefault(self._table, [])
        if kind == 'upsert':
            batch, key = arg
            out = []
            for row in batch:
                existing = next((r for r in rows if r.get(key) == row[key]), None)
                if existing is None:
                    rows.append(dict(row))
                    out.append(dict(row))
                else:
                    existing.update(row)
                    out.append(dict(existing))
            return _Res(out)
        matched = [
            r for r in rows
            if all(r.get(k) == v for k, v in self._eq.items())
            and (self._in is None or r.get(self._in[0]) in self._in[1])
        ]
        if kind == 'update':
            for r in matched:
                r.update(arg)
        return _Res([dict(r) for r in matched])


class _FakeSb:
    def __init__(self, tables: dict[str, list[dict[str, Any]]]) -> None:
        self.tables = tables
        self.writes: list[Any] = []

    def table(self, name: str) -> _Query:
        return _Query(self, name)


def _app(sb: _FakeSb) -> FastAPI:
    from app.api.v1.properties import router

    app = FastAPI()
    app.include_router(router, prefix='/api/v1/properties')
    app.state.supabase = sb
    return app


def _sb() -> _FakeSb:
    return _FakeSb({
        'properties': [{
            'id': 'p1', 'url_origen': 'https://x/1', 'precio': 1, 'moneda': 'USD',
            'timestamp_scrapeo': '2026-11-26T00:00:00+00:00', 'enviada_at': None,
        }],
        'property_indicadores': [],
    })


async def _put(sb: _FakeSb, body: dict[str, Any]) -> Any:
    async with AsyncClient(transport=ASGITransport(app=_app(sb)), base_url='http://t') as c:
        return await c.put('/api/v1/properties/p1/indicadores', json=body)


async def test_manual_flags_are_upserted_into_their_own_table() -> None:
    sb = _sb()
    res = await _put(sb, {'favorita': True, 'vista': True})
    assert res.status_code == 200
    assert sb.tables['property_indicadores'][0]['favorita'] is True
    assert sb.tables['property_indicadores'][0]['vista'] is True
    assert res.json()['indicadores']['favorita'] is True
    assert not any(t == 'properties' and k == 'update' for t, k, *_ in sb.writes)


async def test_enviada_stamps_and_clears_enviada_at() -> None:
    sb = _sb()
    res = await _put(sb, {'enviada': True})
    assert res.status_code == 200
    assert sb.tables['properties'][0]['enviada_at'] is not None
    assert res.json()['indicadores']['enviada'] is True

    res = await _put(sb, {'enviada': False})
    assert sb.tables['properties'][0]['enviada_at'] is None
    assert res.json()['indicadores']['enviada'] is False


async def test_automatic_indicators_cannot_be_written() -> None:
    res = await _put(_sb(), {'nueva': True})
    assert res.status_code == 400


async def test_non_boolean_values_are_rejected() -> None:
    res = await _put(_sb(), {'favorita': 'si'})
    assert res.status_code == 400


async def test_unknown_property_is_404() -> None:
    sb = _sb()
    sb.tables['properties'] = []
    res = await _put(sb, {'favorita': True})
    assert res.status_code == 404


def _sb_with_siblings() -> _FakeSb:
    base = {'url_origen': 'https://x/1', 'tipo_operacion': 'venta', 'moneda': 'USD',
            'fuente': 'zonaprop', 'enviada_at': None}
    return _FakeSb({
        'properties': [
            {**base, 'id': 'p1', 'precio': 90, 'timestamp_scrapeo': '2026-11-26T00:00:00+00:00'},
            {**base, 'id': 'p0', 'precio': 100, 'timestamp_scrapeo': '2026-09-01T00:00:00+00:00',
             'reemplazada_at': '2026-11-26T00:00:00+00:00'},
            {**base, 'id': 'alq', 'tipo_operacion': 'alquiler', 'precio': 1,
             'timestamp_scrapeo': '2026-09-01T00:00:00+00:00'},
        ],
        'property_indicadores': [],
    })


async def test_manual_flags_apply_to_every_row_of_the_same_listing() -> None:
    # Las filas viejas del mismo aviso (historial de precio) comparten estado:
    # si no, al abrir la ficha vieja o al re-scrapear se "pierde" la favorita.
    sb = _sb_with_siblings()
    await _put(sb, {'favorita': True})
    marcadas = {r['property_id'] for r in sb.tables['property_indicadores'] if r.get('favorita')}
    assert marcadas == {'p1', 'p0'}


async def test_enviada_applies_to_every_row_of_the_same_listing() -> None:
    sb = _sb_with_siblings()
    await _put(sb, {'enviada': True})
    enviadas = {r['id'] for r in sb.tables['properties'] if r.get('enviada_at')}
    assert enviadas == {'p1', 'p0'}


async def test_new_manual_labels_are_editable() -> None:
    sb = _sb()
    res = await _put(sb, {'vendida': True, 'exclusiva_remax': True})
    assert res.status_code == 200
    row = sb.tables['property_indicadores'][0]
    assert row['vendida'] is True and row['exclusiva_remax'] is True
    assert res.json()['indicadores']['vendida'] is True


async def test_text_derived_labels_cannot_be_written() -> None:
    res = await _put(_sb(), {'apto_credito': True})
    assert res.status_code == 400
