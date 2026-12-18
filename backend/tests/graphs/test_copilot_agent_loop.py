"""El loop del copiloto: modelo → tools → modelo, con memoria por conversación.

El LLM es falso pero devuelve tipos REALES del SDK (`anthropic.types.Message`),
así el nodo se ejercita contra la misma forma que va a ver en producción.

Lo que fija este archivo:

- Un `tool_use` se ejecuta y su resultado vuelve al modelo con el MISMO
  `tool_use_id`, en un único mensaje de usuario.
- La respuesta del asistente se guarda ENTERA (bloques, no sólo el texto): los
  bloques de thinking tienen que volver sin tocar en el turno siguiente.
- La memoria es por `conversation_id`: el segundo mensaje ve el primero.
- Un `refusal` o un `max_tokens` no ejecutan tools a medias.
"""
from __future__ import annotations

from typing import Any

from anthropic.types import Message, TextBlock, ToolUseBlock, Usage
from langgraph.checkpoint.memory import MemorySaver

from app.graphs.copilot.graph import build_graph, last_reply


def _msg(content: list[Any], stop_reason: str) -> Message:
    return Message(
        id='msg_1', type='message', role='assistant', model='claude-opus-5-5',
        content=content, stop_reason=stop_reason, stop_sequence=None,  # type: ignore[arg-type]
        usage=Usage(input_tokens=10, output_tokens=5),
    )


class _FakeMessages:
    def __init__(self, responses: list[Message]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Message:
        # Copia: el grafo sigue agregando a la misma lista después.
        self.calls.append({**kwargs, 'messages': list(kwargs['messages'])})
        return self._responses.pop(0)


class _FakeLLM:
    def __init__(self, responses: list[Message]) -> None:
        self.messages = _FakeMessages(responses)


def _config(llm: _FakeLLM, launch: Any = None, thread: str = 'conv-1') -> dict[str, Any]:
    async def _launch(_q: str) -> str:
        return 'job-xyz'

    return {
        'configurable': {
            'thread_id': f'copilot:{thread}',
            'llm': llm,
            'supabase': None,
            'launch_search': launch or _launch,
        },
        'recursion_limit': 20,
    }


def _user(text: str) -> dict[str, Any]:
    return {'messages': [{'role': 'user', 'content': text}]}


async def test_tool_use_round_trip_returns_final_text() -> None:
    launched: list[str] = []

    async def launch(query: str) -> str:
        launched.append(query)
        return 'job-xyz'

    llm = _FakeLLM([
        _msg([ToolUseBlock(type='tool_use', id='tu_1', name='buscar_propiedades',
                           input={'consulta': 'casa en Gonnet'})], 'tool_use'),
        _msg([TextBlock(type='text', text='Arranqué la búsqueda job-xyz.')], 'end_turn'),
    ])
    graph = build_graph(checkpointer=MemorySaver())

    state = await graph.ainvoke(_user('buscame una casa en Gonnet'), _config(llm, launch))

    assert launched == ['casa en Gonnet']
    assert last_reply(state) == 'Arranqué la búsqueda job-xyz.'

    second_call_msgs = llm.messages.calls[1]['messages']
    tool_results = second_call_msgs[-1]
    assert tool_results['role'] == 'user'
    [block] = tool_results['content']
    assert block['type'] == 'tool_result'
    assert block['tool_use_id'] == 'tu_1'
    assert 'job-xyz' in block['content']
    # El turno del asistente vuelve completo, con su bloque tool_use.
    assert second_call_msgs[-2]['content'][0]['type'] == 'tool_use'


async def test_parallel_tool_calls_answer_in_one_message() -> None:
    llm = _FakeLLM([
        _msg([
            ToolUseBlock(type='tool_use', id='tu_a', name='buscar_propiedades',
                         input={'consulta': 'casa'}),
            ToolUseBlock(type='tool_use', id='tu_b', name='estado_busqueda',
                         input={'job_id': 'job-1'}),
        ], 'tool_use'),
        _msg([TextBlock(type='text', text='listo')], 'end_turn'),
    ])
    graph = build_graph(checkpointer=MemorySaver())

    await graph.ainvoke(_user('hola'), _config(llm))

    results = llm.messages.calls[1]['messages'][-1]['content']
    assert [r['tool_use_id'] for r in results] == ['tu_a', 'tu_b']
    # Sin Supabase el estado falla, y vuelve marcado como error — no revienta.
    assert results[1]['is_error'] is True


async def test_conversation_memory_is_per_thread() -> None:
    llm = _FakeLLM([
        _msg([TextBlock(type='text', text='hola')], 'end_turn'),
        _msg([TextBlock(type='text', text='de nuevo')], 'end_turn'),
        _msg([TextBlock(type='text', text='otra conversación')], 'end_turn'),
    ])
    graph = build_graph(checkpointer=MemorySaver())

    await graph.ainvoke(_user('primero'), _config(llm, thread='a'))
    await graph.ainvoke(_user('segundo'), _config(llm, thread='a'))
    await graph.ainvoke(_user('aparte'), _config(llm, thread='b'))

    assert len(llm.messages.calls[1]['messages']) == 3   # user, assistant, user
    assert len(llm.messages.calls[2]['messages']) == 1   # hilo nuevo


async def test_refusal_does_not_run_tools() -> None:
    async def launch(_q: str) -> str:
        raise AssertionError('no debería lanzar nada')

    llm = _FakeLLM([
        _msg([ToolUseBlock(type='tool_use', id='tu_1', name='buscar_propiedades',
                           input={'consulta': 'x'})], 'refusal'),
    ])
    graph = build_graph(checkpointer=MemorySaver())

    state = await graph.ainvoke(_user('algo'), _config(llm, launch))

    assert len(llm.messages.calls) == 1
    assert last_reply(state)


async def test_max_tokens_does_not_run_half_tool_calls() -> None:
    async def launch(_q: str) -> str:
        raise AssertionError('no debería lanzar nada')

    llm = _FakeLLM([
        _msg([ToolUseBlock(type='tool_use', id='tu_1', name='buscar_propiedades',
                           input={'consulta': 'x'})], 'max_tokens'),
    ])
    graph = build_graph(checkpointer=MemorySaver())

    state = await graph.ainvoke(_user('algo'), _config(llm, launch))

    assert len(llm.messages.calls) == 1
    assert last_reply(state)


async def test_model_receives_tools_and_system_prompt() -> None:
    llm = _FakeLLM([_msg([TextBlock(type='text', text='ok')], 'end_turn')])
    graph = build_graph(checkpointer=MemorySaver())

    await graph.ainvoke(_user('hola'), _config(llm))

    call = llm.messages.calls[0]
    assert {t['name'] for t in call['tools']} == {
        'buscar_propiedades', 'estado_busqueda', 'listar_resultados',
        'crear_acm', 'ver_acm', 'actualizar_acm', 'buscar_comparables',
        'elegir_comparables', 'valuar_acm', 'listar_acms', 'generar_ficha_propia', 'leer_publicacion',
        'armar_seleccion', 'agregar_a_seleccion',
    }
    assert call['system']
