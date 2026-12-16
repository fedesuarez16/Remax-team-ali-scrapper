"""Búsqueda sin navegador: la que lanza el copiloto.

Hoy el grafo de extracción arranca recién cuando alguien abre el stream SSE
(`GET /{job_id}/stream`). El copiloto no tiene navegador que lo abra, así que
necesita lanzar la búsqueda y dejarla correr sola.

Lo que fija este archivo:

- `launch_search_headless` crea el job y devuelve el id ANTES de que termine la
  búsqueda: quien llama no espera minutos.
- Una búsqueda que termina con `done` cierra la fila como cualquier otra.
- Una aclaración ("¿en qué zona?") no deja el job colgado en `pending`: queda en
  `error` con el mensaje en `error_msg`, que es por donde lo lee el copiloto.
- La pausa de revisión de inmobiliarias (flujo histórico) no espera a un humano
  que no existe: se reanuda sin elegir ninguna, con lo que ya trajeron los
  portales.
- La búsqueda queda en el historial del sidebar con su `job_id`, igual que las
  que se lanzan desde la web; si guardarla falla, la búsqueda sigue igual.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.api.v1 import scraping as api


class _Res:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Table:
    def __init__(self, sb: '_RecordingSupabase', name: str) -> None:
        self._sb = sb
        self._name = name

    def insert(self, payload: dict[str, Any]) -> '_Table':
        self._sb.inserts.append((self._name, payload))
        return self

    def update(self, payload: dict[str, Any]) -> '_Table':
        self._sb.updates.append((self._name, payload))
        return self

    def select(self, *_a: Any, **_kw: Any) -> '_Table':
        return self

    def eq(self, *_a: Any, **_kw: Any) -> '_Table':
        return self

    def in_(self, *_a: Any, **_kw: Any) -> '_Table':
        return self

    def ilike(self, *_a: Any, **_kw: Any) -> '_Table':
        return self

    def order(self, *_a: Any, **_kw: Any) -> '_Table':
        return self

    async def execute(self) -> _Res:
        if self._name in self._sb.broken:
            raise RuntimeError(f'{self._name} caída')
        return _Res([])


class _RecordingSupabase:
    def __init__(self) -> None:
        self.inserts: list[tuple[str, dict[str, Any]]] = []
        self.updates: list[tuple[str, dict[str, Any]]] = []
        self.broken: set[str] = set()

    def table(self, name: str) -> _Table:
        return _Table(self, name)


def _custom(name: str, data: dict[str, Any]) -> dict[str, Any]:
    return {'event': 'on_custom_event', 'name': name, 'data': data}


class _ScriptedGraph:
    """Devuelve un guion de eventos por corrida; registra con qué arrancó cada una."""

    def __init__(self, runs: list[list[dict[str, Any]]], gate: asyncio.Event | None = None) -> None:
        self._runs = list(runs)
        self.inputs: list[Any] = []
        self._gate = gate

    async def astream_events(self, inputs: Any, _config: Any, version: str = 'v2') -> Any:
        self.inputs.append(inputs)
        if self._gate is not None:
            await self._gate.wait()
        for ev in self._runs.pop(0):
            yield ev


@pytest.fixture(autouse=True)
def _clean_registry():
    api._graph_tasks.clear()
    api._headless_runs.clear()
    yield
    for task in [*api._graph_tasks.values(), *api._headless_runs]:
        task.cancel()
    api._graph_tasks.clear()
    api._headless_runs.clear()


def _use_graph(monkeypatch: pytest.MonkeyPatch, graph: _ScriptedGraph) -> None:
    monkeypatch.setattr(api, 'build_graph', lambda checkpointer=None: graph)


async def _settle() -> None:
    while api._headless_runs:
        await asyncio.gather(*list(api._headless_runs), return_exceptions=True)


async def test_returns_job_id_before_search_finishes(monkeypatch) -> None:
    gate = asyncio.Event()
    graph = _ScriptedGraph([[_custom('done', {'total_count': 3})]], gate=gate)
    _use_graph(monkeypatch, graph)
    sb = _RecordingSupabase()

    job_id = await asyncio.wait_for(
        api.launch_search_headless(sb, None, 'casa en Gonnet'), timeout=1,
    )

    assert job_id
    [row] = [r for t, r in sb.inserts if t == 'scraping_jobs']
    assert row['id'] == job_id and row['query_raw'] == 'casa en Gonnet'
    # Fuentes por defecto, con la clave `inmobiliarias` → registro preciso,
    # sin descubrimiento por Google Maps.
    assert 'inmobiliarias' in row['source_selection']
    assert not any(p.get('estado') == 'done' for _, p in sb.updates)

    gate.set()
    await _settle()
    assert any(p.get('estado') == 'done' and p.get('prop_count') == 3 for _, p in sb.updates)


async def test_clarification_closes_job_with_message(monkeypatch) -> None:
    graph = _ScriptedGraph([[
        _custom('clarification', {'message': '¿En qué barrio o ciudad buscás?'}),
    ]])
    _use_graph(monkeypatch, graph)
    sb = _RecordingSupabase()

    await api.launch_search_headless(sb, None, 'casa')
    await _settle()

    closing = [p for _, p in sb.updates if p.get('estado') == 'error']
    assert closing and closing[-1]['error_msg'] == '¿En qué barrio o ciudad buscás?'


async def test_agency_review_resumes_without_agencies(monkeypatch) -> None:
    from langgraph.types import Command

    graph = _ScriptedGraph([
        [_custom('agencies_review', {'agencies': []})],
        [_custom('done', {'total_count': 7})],
    ])
    _use_graph(monkeypatch, graph)
    sb = _RecordingSupabase()

    await api.launch_search_headless(sb, None, 'casa en Gonnet')
    await _settle()

    resume = graph.inputs[1]
    assert isinstance(resume, Command)
    assert resume.resume == {'agency_ids': [], 'manual_source_ids': []}
    assert any(p.get('estado') == 'done' and p.get('prop_count') == 7 for _, p in sb.updates)


async def test_graph_crash_closes_job_as_error(monkeypatch) -> None:
    class _Boom:
        async def astream_events(self, *_a: Any, **_kw: Any) -> Any:
            raise RuntimeError('explotó')
            yield  # pragma: no cover

    monkeypatch.setattr(api, 'build_graph', lambda checkpointer=None: _Boom())
    sb = _RecordingSupabase()

    await api.launch_search_headless(sb, None, 'casa en Gonnet')
    await _settle()

    assert any(p.get('estado') == 'error' for _, p in sb.updates)


async def test_start_endpoint_still_creates_job(monkeypatch) -> None:
    """`/start` pasa a usar el mismo `create_search_job`: mismo contrato que antes."""
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    app = FastAPI()
    app.include_router(api.router, prefix='/api/v1/scraping')
    sb = _RecordingSupabase()
    app.state.supabase = sb

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as client:
        res = await client.post('/api/v1/scraping/start', json={'query': 'depto en La Plata'})

    assert res.status_code == 200
    [row] = [r for t, r in sb.inserts if t == 'scraping_jobs']
    assert row['id'] == res.json()['job_id']
    assert row['estado'] == 'pending'


async def test_headless_search_is_saved_in_history(monkeypatch) -> None:
    _use_graph(monkeypatch, _ScriptedGraph([[_custom('done', {'total_count': 1})]]))
    sb = _RecordingSupabase()

    job_id = await api.launch_search_headless(sb, None, 'casa en Gonnet')
    await _settle()

    history = [r for t, r in sb.inserts if t == 'search_history']
    assert history == [{'query': 'casa en Gonnet', 'zona': None, 'job_id': job_id}]


async def test_history_failure_does_not_break_the_search(monkeypatch) -> None:
    _use_graph(monkeypatch, _ScriptedGraph([[_custom('done', {'total_count': 1})]]))
    sb = _RecordingSupabase()
    sb.broken.add('search_history')

    job_id = await api.launch_search_headless(sb, None, 'casa en Gonnet')
    await _settle()

    assert job_id
    assert any(p.get('estado') == 'done' for _, p in sb.updates)
