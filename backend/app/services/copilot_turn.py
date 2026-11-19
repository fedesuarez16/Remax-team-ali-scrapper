"""Un turno del copiloto: mensaje de usuario → respuesta en texto.

Lo usan todos los canales (chat web, WhatsApp). El canal resuelve quién habla y
cómo se entrega la respuesta; esto sólo corre el grafo.

Las dependencias llegan armadas desde afuera (`CopilotTurnDeps`): este módulo
no importa la capa HTTP, que es donde vive el lanzador de búsquedas.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from app.graphs.copilot.graph import build_graph, last_reply, thread_id
from app.graphs.copilot.tools import SearchLauncher

log = logging.getLogger(__name__)

# Tope de vueltas modelo → tools por mensaje. Cada vuelta son dos pasos del
# grafo; con 25 entran ~12 rondas de tools, de sobra para una pregunta.
_RECURSION_LIMIT = 25

_FALLBACK_REPLY = 'Listo.'

# Dos mensajes de la MISMA conversación en paralelo intercalarían turnos en el
# hilo (user, user, assistant…) y la API rechaza esa historia. Se serializan por
# conversación. Es por proceso: con varios workers, cada conversación tiene que
# caer siempre en el mismo, o esto pasa a un lock en Redis.
_conversation_locks: dict[str, asyncio.Lock] = {}


class CopilotTurnError(Exception):
    """El copiloto no pudo producir una respuesta (modelo caído, grafo roto…)."""


@dataclass(frozen=True)
class CopilotTurnDeps:
    llm: Any
    supabase: Any
    checkpointer: Any
    launch_search: SearchLauncher


async def run_copilot_turn(conversation_id: str, text: str, deps: CopilotTurnDeps) -> str:
    graph = build_graph(checkpointer=deps.checkpointer)
    config: dict[str, Any] = {
        'configurable': {
            'thread_id': thread_id(conversation_id),
            'llm': deps.llm,
            'supabase': deps.supabase,
            'launch_search': deps.launch_search,
        },
        'recursion_limit': _RECURSION_LIMIT,
    }

    lock = _conversation_locks.setdefault(conversation_id, asyncio.Lock())
    async with lock:
        try:
            state = await graph.ainvoke({'messages': [{'role': 'user', 'content': text}]}, config)
        except Exception as exc:
            log.exception('copilot turn failed for conversation %s', conversation_id)
            raise CopilotTurnError(str(exc)) from exc

    return last_reply(state) or _FALLBACK_REPLY
