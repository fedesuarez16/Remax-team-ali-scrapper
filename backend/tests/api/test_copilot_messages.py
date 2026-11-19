"""`POST /api/v1/copilot/messages`: la puerta del copiloto, independiente del canal.

El chat web la usa hoy; el webhook de WhatsApp la va a reusar mañana. Por eso
el contrato es mínimo: `{conversation_id, text}` → `{conversation_id, reply}`.
"""
from __future__ import annotations

from typing import Any

from anthropic.types import Message, TextBlock, Usage
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from app.api.v1 import copilot as api


class _FakeMessages:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Message:
        self.calls.append({**kwargs, 'messages': list(kwargs['messages'])})
        return Message(
            id='m', type='message', role='assistant', model='claude-opus-5-5',
            content=[TextBlock(type='text', text=f'respuesta {len(self.calls)}')],
            stop_reason='end_turn', stop_sequence=None,
            usage=Usage(input_tokens=1, output_tokens=1),
        )


class _FakeLLM:
    def __init__(self) -> None:
        self.messages = _FakeMessages()


def _app(monkeypatch: Any) -> tuple[FastAPI, _FakeLLM]:
    llm = _FakeLLM()
    monkeypatch.setattr(api, 'get_llm_client', lambda: llm)
    app = FastAPI()
    app.include_router(api.router, prefix='/api/v1/copilot')
    app.state.supabase = None
    app.state.checkpointer = MemorySaver()
    return app, llm


async def test_message_returns_agent_reply(monkeypatch) -> None:
    app, _ = _app(monkeypatch)

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as client:
        res = await client.post(
            '/api/v1/copilot/messages', json={'conversation_id': 'c1', 'text': 'hola'},
        )

    assert res.status_code == 200
    assert res.json() == {'conversation_id': 'c1', 'reply': 'respuesta 1'}


async def test_same_conversation_keeps_history(monkeypatch) -> None:
    app, llm = _app(monkeypatch)

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as client:
        for text in ('hola', 'seguimos'):
            await client.post(
                '/api/v1/copilot/messages', json={'conversation_id': 'c1', 'text': text},
            )

    assert len(llm.messages.calls[1]['messages']) == 3


async def test_blank_text_is_rejected(monkeypatch) -> None:
    app, llm = _app(monkeypatch)

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as client:
        res = await client.post(
            '/api/v1/copilot/messages', json={'conversation_id': 'c1', 'text': '   '},
        )

    assert res.status_code == 422
    assert llm.messages.calls == []


async def test_llm_failure_is_502_not_500(monkeypatch) -> None:
    app, llm = _app(monkeypatch)

    async def _boom(**_kw: Any) -> Message:
        raise RuntimeError('anthropic caído')

    llm.messages.create = _boom  # type: ignore[method-assign]

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as client:
        res = await client.post(
            '/api/v1/copilot/messages', json={'conversation_id': 'c1', 'text': 'hola'},
        )

    assert res.status_code == 502
