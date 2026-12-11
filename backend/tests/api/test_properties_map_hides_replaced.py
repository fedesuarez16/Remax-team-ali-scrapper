"""Test-first: `/properties/map` no pinta las filas reemplazadas.

Cuando un aviso se re-scrapea con otro precio queda la fila vieja como
historial; en el mapa tiene que haber UN marcador por aviso.
"""
from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


class _Res:
    def __init__(self, data: Any, count: int | None = None) -> None:
        self.data = data
        self.count = count


class _Query:
    def __init__(self, log: list[Any], table: str) -> None:
        self._log = log
        self._table = table
        self._is: list[tuple[str, str]] = []
        self._neg = False

    def select(self, *args: Any, **kwargs: Any) -> '_Query':
        return self

    @property
    def not_(self) -> '_Query':
        self._neg = True
        return self

    def is_(self, column: str, value: str) -> '_Query':
        self._is.append((('not ' if self._neg else '') + column, value))
        self._neg = False
        return self

    def range(self, *args: Any, **kwargs: Any) -> '_Query':
        return self

    def limit(self, *args: Any, **kwargs: Any) -> '_Query':
        return self

    async def execute(self) -> _Res:
        self._log.append((self._table, list(self._is)))
        return _Res([], 0)


class _FakeSupabase:
    def __init__(self) -> None:
        self.log: list[Any] = []

    def table(self, name: str) -> _Query:
        return _Query(self.log, name)


async def test_map_queries_skip_replaced_rows() -> None:
    from app.api.v1 import properties

    app = FastAPI()
    app.include_router(properties.router, prefix='/properties')
    sb = _FakeSupabase()
    app.state.supabase = sb
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        resp = await c.get('/properties/map')

    assert 'error' not in resp.json(), resp.json().get('error')
    queries = [filters for table, filters in sb.log if table == 'properties']
    assert queries, 'no properties query issued'
    for filters in queries:
        assert ('reemplazada_at', 'null') in filters


async def test_map_queries_skip_dada_de_baja_rows() -> None:
    from app.api.v1 import properties

    app = FastAPI()
    app.include_router(properties.router, prefix='/properties')
    sb = _FakeSupabase()
    app.state.supabase = sb
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        resp = await c.get('/properties/map')

    assert 'error' not in resp.json(), resp.json().get('error')
    queries = [filters for table, filters in sb.log if table == 'properties']
    assert queries, 'no properties query issued'
    for filters in queries:
        assert ('baja_at', 'null') in filters
