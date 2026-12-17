"""Criterio de aceptación de la fase 1: una conversación completa.

1. "buscame una casa en Gonnet" → el copiloto lanza la búsqueda (headless, real).
2. La búsqueda corre sola y deja propiedades guardadas.
3. "¿cómo va?" → el copiloto consulta el estado y lista los resultados.

Todo pasa por `POST /copilot/messages` y por `launch_search_headless` de verdad.
Lo único falso es lo externo: el LLM (guionado), Supabase (en memoria) y el
grafo de extracción (que "scrapea" escribiendo filas y emitiendo `done`).
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from anthropic.types import Message, TextBlock, ToolUseBlock, Usage
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from app.api.v1 import copilot as copilot_api
from app.api.v1 import scraping as scraping_api


# ── Supabase en memoria ───────────────────────────────────────────────────────

class _Res:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Query:
    def __init__(self, store: dict[str, list[dict[str, Any]]], name: str) -> None:
        self._store = store
        self._name = name
        self._eq: list[tuple[str, Any]] = []
        self._op: tuple[str, Any] = ('select', None)

    def select(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def insert(self, payload: dict[str, Any]) -> '_Query':
        self._op = ('insert', payload)
        return self

    def update(self, payload: dict[str, Any]) -> '_Query':
        self._op = ('update', payload)
        return self

    def eq(self, column: str, value: Any) -> '_Query':
        self._eq.append((column, value))
        return self

    def in_(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def _matches(self, row: dict[str, Any]) -> bool:
        return all(row.get(c) == v for c, v in self._eq)

    def order(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def range(self, *_a: Any) -> '_Query':  # la paginación de job_results
        return self

    async def execute(self) -> _Res:
        rows = self._store.setdefault(self._name, [])
        kind, payload = self._op
        if kind == 'insert':
            rows.append(dict(payload))
            return _Res([payload])
        if kind == 'update':
            for row in rows:
                if self._matches(row):
                    row.update(payload)
            return _Res([])
        return _Res([r for r in rows if self._matches(r)])


class _MemorySupabase:
    def __init__(self) -> None:
        self.store: dict[str, list[dict[str, Any]]] = {}

    def table(self, name: str) -> _Query:
        return _Query(self.store, name)


# ── Grafo de extracción falso ─────────────────────────────────────────────────

class _FakeExtraction:
    def __init__(self, sb: _MemorySupabase) -> None:
        self._sb = sb

    async def astream_events(self, inputs: dict[str, Any], _config: Any, version: str = 'v2') -> Any:
        job_id = inputs['job_id']
        props = [
            {'id': 'p1', 'titulo': 'Casa con jardín', 'direccion': 'Gonnet', 'precio': 140000.0,
             'moneda': 'USD', 'tipo_operacion': 'venta', 'tipo_propiedad': 'casa',
             'ambientes': 4, 'fuente': 'zonaprop', 'url_origen': 'https://zp/p1',
             'imagenes': ['1.jpg']},
            {'id': 'p2', 'titulo': 'Casa a reciclar', 'direccion': 'Gonnet', 'precio': 95000.0,
             'moneda': 'USD', 'tipo_operacion': 'venta', 'tipo_propiedad': 'casa',
             'ambientes': 3, 'fuente': 'argenprop', 'url_origen': 'https://ap/p2',
             'imagenes': []},
        ]
        links = self._sb.store.setdefault('search_property_results', [])
        for p in props:
            links.append({'job_id': job_id, 'property_id': p['id'],
                          'matches_criteria': True, 'properties': p})
        yield {'event': 'on_custom_event', 'name': 'done', 'data': {'total_count': len(props)}}


# ── LLM guionado ──────────────────────────────────────────────────────────────

def _msg(content: list[Any], stop_reason: str) -> Message:
    return Message(
        id='m', type='message', role='assistant', model='claude-opus-5-5',
        content=content, stop_reason=stop_reason, stop_sequence=None,  # type: ignore[arg-type]
        usage=Usage(input_tokens=1, output_tokens=1),
    )


class _ScriptedLLM:
    """Decide la próxima respuesta mirando lo que ya pasó en la conversación,
    así el job_id real (generado por `create_search_job`) fluye de una tool a otra."""

    def __init__(self) -> None:
        self.messages = self
        self.calls: list[list[dict[str, Any]]] = []

    async def create(self, **kwargs: Any) -> Message:
        history: list[dict[str, Any]] = list(kwargs['messages'])
        self.calls.append(history)
        last = history[-1]
        user_text = last['content'] if isinstance(last['content'], str) else None

        if user_text and 'Gonnet' in user_text:
            return _msg([ToolUseBlock(type='tool_use', id='t1', name='buscar_propiedades',
                                      input={'consulta': 'casa en venta en Gonnet'})], 'tool_use')
        if user_text and 'cómo va' in user_text:
            job_id = _first_job_id(history)
            return _msg([
                ToolUseBlock(type='tool_use', id='t2', name='estado_busqueda',
                             input={'job_id': job_id}),
                ToolUseBlock(type='tool_use', id='t3', name='listar_resultados',
                             input={'job_id': job_id, 'limite': 5}),
            ], 'tool_use')

        results = {b['tool_use_id']: json.loads(b['content']) for b in last['content']}
        if 't1' in results:
            return _msg([TextBlock(type='text',
                                   text=f"Arranqué la búsqueda {results['t1']['job_id']}.")],
                        'end_turn')
        estado, listado = results['t2'], results['t3']
        primera = listado['propiedades'][0]
        return _msg([TextBlock(type='text', text=(
            f"Estado: {estado['estado']}, {listado['total']} propiedades. "
            f"La mejor: {primera['titulo']} a USD {int(primera['precio'])}."
        ))], 'end_turn')


def _first_job_id(history: list[dict[str, Any]]) -> str:
    for message in history:
        if isinstance(message['content'], list):
            for block in message['content']:
                if block.get('type') == 'tool_result' and block['tool_use_id'] == 't1':
                    return str(json.loads(block['content'])['job_id'])
    raise AssertionError('no hubo búsqueda lanzada')


async def test_conversation_launches_search_then_reads_status_and_results(monkeypatch) -> None:
    sb = _MemorySupabase()
    llm = _ScriptedLLM()
    monkeypatch.setattr(copilot_api, 'get_llm_client', lambda: llm)
    monkeypatch.setattr(scraping_api, 'build_graph', lambda checkpointer=None: _FakeExtraction(sb))

    app = FastAPI()
    app.include_router(copilot_api.router, prefix='/api/v1/copilot')
    app.state.supabase = sb
    app.state.checkpointer = MemorySaver()

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as client:
        first = await client.post('/api/v1/copilot/messages', json={
            'conversation_id': 'wa-5491100000000', 'text': 'buscame una casa en Gonnet',
        })
        assert first.status_code == 200
        [job] = sb.store['scraping_jobs']
        assert first.json()['reply'] == f"Arranqué la búsqueda {job['id']}."

        # La búsqueda corre en segundo plano; se espera a que termine.
        while scraping_api._headless_runs:
            await asyncio.gather(*list(scraping_api._headless_runs))
        assert job['estado'] == 'done'

        second = await client.post('/api/v1/copilot/messages', json={
            'conversation_id': 'wa-5491100000000', 'text': '¿cómo va?',
        })

    assert second.status_code == 200
    assert second.json()['reply'] == (
        'Estado: done, 2 propiedades. La mejor: Casa con jardín a USD 140000.'
    )
