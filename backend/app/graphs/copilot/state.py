from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class CopilotState(TypedDict, total=False):
    # La conversación en el formato de la Messages API de Anthropic, tal cual se
    # manda: `{'role': 'user'|'assistant', 'content': str | list[bloque]}`.
    #
    # Los turnos del asistente se guardan con TODOS sus bloques (thinking
    # incluido) y sin tocar: el modelo exige recibirlos idénticos en el turno
    # siguiente. Reducer `add` porque cada nodo sólo agrega; el checkpointer
    # persiste la lista entera por `thread_id`, y eso ES la memoria de la
    # conversación.
    messages: Annotated[list[dict[str, Any]], operator.add]
