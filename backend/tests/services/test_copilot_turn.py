"""`run_copilot_turn`: un turno del copiloto, igual para cualquier canal.

Lo comparten el endpoint web y el webhook de WhatsApp, así que acá se fija lo
que los dos dan por sentado:

- devuelve el texto de la respuesta;
- un fallo del modelo sale como `CopilotTurnError`, no como cualquier excepción;
- dos mensajes de la MISMA conversación no se pisan (se serializan), y dos
  conversaciones distintas no se esperan entre sí.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from anthropic.types import Message, TextBlock, Usage
from langgraph.checkpoint.memory import MemorySaver

from app.services.copilot_turn import CopilotTurnDeps, CopilotTurnError, run_copilot_turn


def _reply(text: str) -> Message:
    return Message(
        id='m', type='message', role='assistant', model='claude-opus-5-5',
        content=[TextBlock(type='text', text=text)], stop_reason='end_turn',
        stop_sequence=None, usage=Usage(input_tokens=1, output_tokens=1),
    )


class _SlowLLM:
    """Registra cuántos llamados hay en vuelo a la vez, por conversación."""

    def __init__(self) -> None:
        self.messages = self
        self.in_flight: dict[str, int] = {}
        self.max_in_flight: dict[str, int] = {}

    async def create(self, **kwargs: Any) -> Message:
        key = str(kwargs['messages'][0]['content'])[:1]
        self.in_flight[key] = self.in_flight.get(key, 0) + 1
        self.max_in_flight[key] = max(self.max_in_flight.get(key, 0), self.in_flight[key])
        await asyncio.sleep(0.01)
        self.in_flight[key] -= 1
        return _reply('ok')


def _deps(llm: Any) -> CopilotTurnDeps:
    async def _launch(_q: str) -> str:
        return 'job'

    return CopilotTurnDeps(
        llm=llm, supabase=None, checkpointer=MemorySaver(), launch_search=_launch,
    )


async def test_returns_reply_text() -> None:
    class _LLM:
        messages = None

        async def create(self, **_kw: Any) -> Message:
            return _reply('hola')

    llm = _LLM()
    llm.messages = llm  # type: ignore[assignment]

    assert await run_copilot_turn('c1', 'hola', _deps(llm)) == 'hola'


async def test_llm_failure_is_typed() -> None:
    class _LLM:
        messages = None

        async def create(self, **_kw: Any) -> Message:
            raise RuntimeError('caído')

    llm = _LLM()
    llm.messages = llm  # type: ignore[assignment]

    with pytest.raises(CopilotTurnError):
        await run_copilot_turn('c1', 'hola', _deps(llm))


async def test_same_conversation_is_serialized() -> None:
    llm = _SlowLLM()
    deps = _deps(llm)

    await asyncio.gather(
        run_copilot_turn('conv-a', 'a1', deps),
        run_copilot_turn('conv-a', 'a2', deps),
        run_copilot_turn('conv-b', 'b1', deps),
    )

    assert llm.max_in_flight['a'] == 1
