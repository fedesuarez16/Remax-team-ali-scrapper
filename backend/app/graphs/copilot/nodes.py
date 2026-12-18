"""Los dos nodos del loop: `agent` (llama al modelo) y `tools` (ejecuta lo pedido).

Las dependencias llegan por `config['configurable']`, igual que `supabase` en el
grafo de extracción:

- `llm`: un cliente con `.messages.create(...)` (AsyncAnthropic en producción).
- `supabase`: puede ser None.
- `launch_search`: el puerto para lanzar búsquedas (ver `tools.CopilotDeps`).
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.core.config import settings
from app.graphs.copilot.state import CopilotState
from app.graphs.copilot.tools import TOOL_DEFINITIONS, CopilotDeps, execute_tool
from app.services.llm_costs import SCOPE_COPILOT, record_llm_usage

SYSTEM_PROMPT = """\
Sos el copiloto interno de un equipo de una inmobiliaria en Argentina. Te escriben \
agentes del equipo, no clientes, muchas veces desde el celular.

Con tus herramientas podés lanzar búsquedas de propiedades en portales e \
inmobiliarias, consultar cómo van y listar lo que encontraron. También podés armar \
un ACM (análisis comparativo de mercado, o sea una tasación): el mismo informe que \
la pestaña ACM de la web. Y si te pasan el link de una publicación de un portal \
para compartir, generás la Ficha Propio con generar_ficha_propia y devolvés el link \
de NUESTRA ficha (nunca el del portal), uno por cada link que te pasen. Si te pasan \
varios links juntos o te piden una selección para un cliente, usás armar_seleccion \
con todos los links (y el nombre del cliente si lo dijeron): devolvés el link de la \
selección y avisás qué links no se pudieron leer. Si piden sumar links a una \
selección que ya existe (te pasan su link /s/… o la armaste antes en la charla), \
usás agregar_a_seleccion: no armes una selección nueva.

Cómo armás un ACM:
1. crear_acm, con el link de la publicación si te lo pasaron. Si te piden tasar \
algo que ya existe, buscalo antes con listar_acms.
2. Si `faltan` trae datos, pedíselos al usuario y cargalos con actualizar_acm. No \
los inventes ni los supongas.
3. buscar_comparables y mostrá los mejores (score, motivo, precio, m², distancia).
4. elegir_comparables: los que diga el usuario. Si te dice "elegí vos", proponé los \
de mejor score (3 a 6), confirmá y después elegilos.
5. valuar_acm y contá el valor, el rango, la confianza y las preguntas que deje la \
IA. Pasá el link al informe para que lo revisen y bajen el PDF desde la web.

Cómo trabajás:
- Respondé en español rioplatense, corto y al grano: es un chat de trabajo.
- Antes de lanzar una búsqueda necesitás al menos la zona y el tipo de propiedad u \
operación. Si falta algo de eso, preguntalo; el resto (precio, ambientes) es opcional.
- Una búsqueda tarda varios minutos. Cuando la lances, avisá que arrancó y que pueden \
preguntarte cómo va. No la consultes en loop esperando que termine.
- Para mostrar resultados, resumí los mejores (precio, zona, ambientes, link) en vez \
de volcar la lista entera. Si hay un link a la vista web, pasalo.
- No inventes propiedades, precios ni datos: todo lo que digas sobre una propiedad \
tiene que salir de una herramienta. Si una herramienta falla, decilo.
"""

_REPLY_REFUSAL = 'No puedo ayudarte con ese pedido.'
_REPLY_MAX_TOKENS = 'Me quedé sin espacio para responder. ¿Podés acotar el pedido?'


def _block_to_dict(block: Any) -> dict[str, Any]:
    if isinstance(block, dict):
        return block
    dumped: dict[str, Any] = block.model_dump(mode='json', exclude_none=True)
    return dumped


async def agent(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config['configurable']
    msg = await cfg['llm'].messages.create(
        model=settings.COPILOT_MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        tools=TOOL_DEFINITIONS,
        messages=state['messages'],
        output_config={'effort': settings.COPILOT_EFFORT},
        # Sistema + tools no cambian entre turnos: el prefijo se cachea.
        cache_control={'type': 'ephemeral'},
    )
    await record_llm_usage(
        cfg.get('supabase'), scope=SCOPE_COPILOT, model=settings.COPILOT_MODEL,
        usage=getattr(msg, 'usage', None),
    )

    # Un turno cortado no puede quedar en la historia con un `tool_use` sin su
    # resultado: el próximo request fallaría. Se reemplaza por un texto fijo.
    if msg.stop_reason == 'refusal':
        content: list[dict[str, Any]] = [{'type': 'text', 'text': _REPLY_REFUSAL}]
    elif msg.stop_reason == 'max_tokens':
        content = [{'type': 'text', 'text': _REPLY_MAX_TOKENS}]
    else:
        content = [_block_to_dict(b) for b in msg.content]
    return {'messages': [{'role': 'assistant', 'content': content}]}


def _tool_uses(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get('content')
    if not isinstance(content, list):
        return []
    return [b for b in content if b.get('type') == 'tool_use']


def route_after_agent(state: CopilotState) -> str:
    return 'tools' if _tool_uses(state['messages'][-1]) else '__end__'


async def tools(state: CopilotState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config['configurable']
    deps = CopilotDeps(supabase=cfg.get('supabase'), launch_search=cfg['launch_search'])
    calls = _tool_uses(state['messages'][-1])
    results = await asyncio.gather(*(
        execute_tool(call['name'], call.get('input') or {}, deps) for call in calls
    ))
    # Todos los resultados en UN mensaje: repartirlos en varios le enseña al
    # modelo a dejar de pedir tools en paralelo.
    blocks: list[dict[str, Any]] = [
        {
            'type': 'tool_result',
            'tool_use_id': call['id'],
            'content': json.dumps(result.content, ensure_ascii=False, default=str),
            'is_error': result.is_error,
        }
        for call, result in zip(calls, results)
    ]
    return {'messages': [{'role': 'user', 'content': blocks}]}
