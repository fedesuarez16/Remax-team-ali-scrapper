"""El copiloto: un agente de tool-calling que no sabe por qué canal le hablan.

    START → agent ⇄ tools → END

El canal (chat web hoy, WhatsApp mañana) sólo arma el mensaje de usuario y lee
`last_reply`. La memoria es el checkpointer: un `thread_id` por conversación.
"""
from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.graphs.copilot.nodes import agent, route_after_agent, tools
from app.graphs.copilot.state import CopilotState


def build_graph(checkpointer: BaseCheckpointSaver[Any] | None = None) -> Any:  # type: ignore[type-arg]
    g = StateGraph(CopilotState)
    g.add_node('agent', agent)
    g.add_node('tools', tools)
    g.add_edge(START, 'agent')
    g.add_conditional_edges('agent', route_after_agent, {'tools': 'tools', '__end__': END})
    g.add_edge('tools', 'agent')
    return g.compile(checkpointer=checkpointer)


def thread_id(conversation_id: str) -> str:
    """Prefijo propio: los hilos de búsqueda usan el job_id pelado como thread_id."""
    return f'copilot:{conversation_id}'


def last_reply(state: dict[str, Any]) -> str:
    """El texto del último turno del asistente."""
    for message in reversed(state.get('messages') or []):
        if message.get('role') != 'assistant':
            continue
        content = message.get('content')
        if isinstance(content, str):
            return content
        return '\n'.join(
            b['text'] for b in content or [] if b.get('type') == 'text' and b.get('text')
        ).strip()
    return ''
