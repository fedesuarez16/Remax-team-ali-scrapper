"""Lo que el copiloto puede HACER: definiciones para el modelo y su ejecución.

Las tools hablan con el sistema por dos lados, y los dos llegan inyectados en
`CopilotDeps`, nunca importados:

- `launch_search`: el puerto para lanzar una búsqueda. En producción es
  `scraping.launch_search_headless`; en los tests, una función de prueba. Así
  este módulo no depende de la capa HTTP.
- `supabase`: lecturas directas (estado del job, resultados).

Un fallo nunca sale como excepción: vuelve como `ToolResult(is_error=True)`
para que el modelo se lo cuente al usuario y la conversación siga.
"""
from __future__ import annotations

import logging
from typing import Any

from app.core.config import settings
from app.graphs.copilot.acm_tools import ACM_HANDLERS, ACM_TOOL_DEFINITIONS
from app.graphs.copilot.deps import CopilotDeps, Handler, SearchLauncher, ToolResult
from app.graphs.copilot.deps import error as _error
from app.graphs.copilot.ficha_tools import FICHA_HANDLERS, FICHA_TOOL_DEFINITIONS

log = logging.getLogger(__name__)

__all__ = ['TOOL_DEFINITIONS', 'CopilotDeps', 'SearchLauncher', 'ToolResult', 'execute_tool']


_LIMITE_DEFAULT = 10
_LIMITE_MAX = 30

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        'name': 'buscar_propiedades',
        'description': (
            'Lanza una búsqueda de propiedades en portales e inmobiliarias y devuelve su '
            'job_id. NO espera los resultados: la búsqueda tarda varios minutos. La consulta '
            'tiene que tener al menos el tipo de operación o de propiedad y la zona (barrio '
            'o localidad); si el usuario no los dio, preguntáselos antes de llamar.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                'consulta': {
                    'type': 'string',
                    'description': (
                        'La búsqueda en lenguaje natural, en español. Ej: "casa 3 ambientes '
                        'en venta en City Bell hasta 150000 USD".'
                    ),
                },
            },
            'required': ['consulta'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'estado_busqueda',
        'description': (
            'Devuelve el estado de una búsqueda: pending (corriendo), done (terminó), '
            'error o cancelled, y cuántas propiedades trajo. Si está en error, error_msg '
            'explica por qué; a veces es una pregunta para el usuario (por ejemplo, falta '
            'la zona) y hay que relanzar la búsqueda con esa respuesta.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {'job_id': {'type': 'string'}},
            'required': ['job_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'listar_resultados',
        'description': (
            'Lista las propiedades que trajo una búsqueda, con filtros opcionales. Devuelve '
            'el total que pasa los filtros y hasta `limite` propiedades, primero las que tienen '
            'fotos. Los filtros de precio sólo comparan contra propiedades en la `moneda` '
            'indicada (por defecto USD).'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                'job_id': {'type': 'string'},
                'precio_min': {'type': 'number'},
                'precio_max': {'type': 'number'},
                'moneda': {'type': 'string', 'enum': ['USD', 'ARS']},
                'tipo_propiedad': {
                    'type': 'string',
                    'description': 'casa, departamento, ph, terreno, local, oficina…',
                },
                'tipo_operacion': {'type': 'string', 'enum': ['venta', 'alquiler']},
                'ambientes_min': {'type': 'integer'},
                'incluir_no_coincidentes': {
                    'type': 'boolean',
                    'description': 'true para ver también las que no cumplen los criterios.',
                },
                'limite': {'type': 'integer', 'description': f'1 a {_LIMITE_MAX}.'},
            },
            'required': ['job_id'],
            'additionalProperties': False,
        },
    },
    *ACM_TOOL_DEFINITIONS,
    *FICHA_TOOL_DEFINITIONS,
]


async def execute_tool(name: str, tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    handler = _HANDLERS.get(name)
    if handler is None:
        return _error(f'Tool desconocida: {name}')
    try:
        return await handler(tool_input, deps)
    except Exception as exc:
        log.exception('copilot tool %s failed', name)
        return _error(f'{name} falló: {exc}')


async def _buscar_propiedades(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    consulta = str(tool_input.get('consulta') or '').strip()
    if not consulta:
        return _error('La consulta está vacía.')
    job_id = await deps.launch_search(consulta)
    content: dict[str, Any] = {
        'job_id': job_id,
        'estado': 'pending',
        'mensaje': 'Búsqueda lanzada. Tarda varios minutos; consultá su estado más tarde.',
    }
    # El link lleva el job_id: si el agente lo manda en su respuesta, queda en el
    # historial del chat y en el próximo mensaje puede consultar el estado.
    link = _results_link(job_id)
    if link:
        content['link'] = link
    return ToolResult(content)


async def _estado_busqueda(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    if deps.supabase is None:
        return _error('La base de datos no está disponible.')
    job_id = str(tool_input.get('job_id') or '')
    res = await deps.supabase.table('scraping_jobs').select(
        'id,estado,prop_count,error_msg,query_raw'
    ).eq('id', job_id).execute()
    if not res.data:
        return _error(f'No existe la búsqueda {job_id}.')
    row = res.data[0]
    content = {
        'job_id': job_id,
        'estado': row.get('estado'),
        'prop_count': row.get('prop_count') or 0,
        'error_msg': row.get('error_msg'),
        'consulta': row.get('query_raw'),
    }
    link = _results_link(job_id)
    if link:
        content['link'] = link
    return ToolResult(content)


async def _listar_resultados(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    if deps.supabase is None:
        return _error('La base de datos no está disponible.')
    from app.services.job_results import load_job_properties

    job_id = str(tool_input.get('job_id') or '')
    properties = await load_job_properties(deps.supabase, job_id)
    matching = [p for p in properties if _passes(p, tool_input)]
    # Fotos primero: sin foto una propiedad es casi invendible y el operador la
    # saltea. `sort` es estable, así que el resto conserva el orden de llegada.
    matching.sort(key=lambda p: not (p.get('imagenes') or []))

    limite = tool_input.get('limite') or _LIMITE_DEFAULT
    limite = max(1, min(int(limite), _LIMITE_MAX))
    content: dict[str, Any] = {
        'job_id': job_id,
        'total': len(matching),
        'propiedades': [_compact(p) for p in matching[:limite]],
    }
    link = _results_link(job_id)
    if link:
        content['link'] = link
    return ToolResult(content)


def _passes(prop: dict[str, Any], f: dict[str, Any]) -> bool:
    if not f.get('incluir_no_coincidentes') and prop.get('matches_criteria') is False:
        return False
    if f.get('tipo_propiedad') and prop.get('tipo_propiedad') != f['tipo_propiedad']:
        return False
    if f.get('tipo_operacion') and prop.get('tipo_operacion') != f['tipo_operacion']:
        return False
    if f.get('ambientes_min') is not None:
        ambientes = prop.get('ambientes')
        if ambientes is None or ambientes < f['ambientes_min']:
            return False
    if f.get('precio_min') is not None or f.get('precio_max') is not None:
        # Comparar un tope en USD contra un precio en pesos es inventar.
        moneda = f.get('moneda') or 'USD'
        precio = prop.get('precio')
        if precio is None or prop.get('moneda') != moneda:
            return False
        if f.get('precio_min') is not None and precio < f['precio_min']:
            return False
        if f.get('precio_max') is not None and precio > f['precio_max']:
            return False
    return True


def _compact(prop: dict[str, Any]) -> dict[str, Any]:
    """Lo que el modelo necesita para resumir; cada campo de más cuesta tokens."""
    return {
        'id': prop.get('id'),
        'titulo': prop.get('titulo'),
        'direccion': prop.get('direccion'),
        'precio': prop.get('precio'),
        'moneda': prop.get('moneda'),
        'tipo_operacion': prop.get('tipo_operacion'),
        'tipo_propiedad': prop.get('tipo_propiedad'),
        'ambientes': prop.get('ambientes'),
        'm2_total': prop.get('m2_total'),
        'fuente': prop.get('fuente'),
        'url': prop.get('url_origen'),
        'tiene_fotos': bool(prop.get('imagenes')),
    }


def _results_link(job_id: str) -> str | None:
    base = settings.FRONTEND_URL.rstrip('/')
    return f'{base}/properties?job_id={job_id}' if base else None


_HANDLERS: dict[str, Handler] = {
    'buscar_propiedades': _buscar_propiedades,
    'estado_busqueda': _estado_busqueda,
    'listar_resultados': _listar_resultados,
    **ACM_HANDLERS,
    **FICHA_HANDLERS,
}
