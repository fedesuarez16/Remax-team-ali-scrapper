"""Tools de ACM del copiloto: el mismo informe que la pestaña ACM, desde el chat.

No hay lógica de ACM acá: cada tool llama a los MISMOS servicios que usa
`app/api/v1/acm.py` (importar, comparables, informe), así un ACM armado desde
el chat se ve y se edita igual en la web. Lo único propio es achicar las
respuestas: el modelo no necesita 40 columnas por comparable.

Los servicios se llaman a través del módulo (`acm_comparables.buscar`, no
`from … import buscar`) para que los tests los reemplacen.
"""
from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.graphs.copilot.deps import CopilotDeps, Handler, ToolResult, error
from app.services import acm_comparables, acm_importar, acm_informe
from app.services.acm import _ubicar_sujeto
from app.services.acm_informes import estado_informe, limpiar_patch, listar
from app.services.acm_listings import SupabaseListingsProvider

_COMPARABLES_DEFAULT = 10
_COMPARABLES_MAX = 30
_PEDIDO_DEFAULT = 'Haceme el ACM'

# Lo mínimo para buscar comparables (ver `acm_informes.propiedad_completa`),
# con nombres que el agente pueda pedirle al usuario.
_REQUERIDOS = (
    ('direccion', ('direccion',)),
    ('ubicacion', ('lat', 'lng')),
    ('m2_cubiertos', ('m2_cubiertos',)),
    ('dormitorios', ('dormitorios',)),
)

_CAMPOS_EDITABLES: dict[str, Any] = {
    'titulo': {'type': 'string'},
    'direccion': {
        'type': 'string',
        'description': (
            'Calle y altura, o el cruce de calles, con la localidad. En La Plata lo normal '
            'es el cruce: "5 e/ 45 y 46, La Plata", "7 y 50, La Plata". Cargala tal cual la '
            'dice el usuario; nunca le inventes una altura.'
        ),
    },
    'operacion': {'type': 'string', 'enum': ['venta', 'alquiler']},
    'tipo_propiedad': {
        'type': 'string',
        'enum': ['departamento', 'casa', 'ph', 'local', 'oficina', 'terreno', 'otro'],
    },
    'm2_cubiertos': {'type': 'number'},
    'm2_semicubiertos': {'type': 'number'},
    'm2_descubiertos': {'type': 'number'},
    'm2_terreno': {'type': 'number'},
    'ambientes': {'type': 'integer'},
    'dormitorios': {'type': 'integer'},
    'banos': {'type': 'integer'},
    'cocheras': {'type': 'integer'},
    'antiguedad': {'type': 'integer', 'description': 'Años.'},
    'estado_conservacion': {
        'type': 'string',
        'enum': ['a_estrenar', 'excelente', 'muy_bueno', 'bueno', 'a_reciclar'],
    },
    'radio_m': {'type': 'integer', 'description': 'Radio de búsqueda de comparables, 100 a 3000.'},
}

_ACM_ID = {'acm_id': {'type': 'string'}}

ACM_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        'name': 'crear_acm',
        'description': (
            'Crea un ACM (análisis comparativo de mercado / tasación) nuevo. Si el usuario '
            'pasó el link de una publicación, mandalo en `url`: se completan los datos y las '
            'fotos solos. Devuelve el acm_id y en `faltan` los datos que hacen falta para '
            'buscar comparables; pedíselos al usuario y cargalos con actualizar_acm.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                'url': {'type': 'string', 'description': 'Link de la publicación (https://…).'},
                'titulo': {'type': 'string'},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'ver_acm',
        'description': (
            'Muestra un ACM: datos de la propiedad, cuántos comparables elegidos tiene, qué '
            'falta y la última valuación.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object', 'properties': _ACM_ID, 'required': ['acm_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'actualizar_acm',
        'description': (
            'Carga o corrige datos de la propiedad de un ACM. Mandá sólo los campos que '
            'cambian. Al cambiar la dirección se ubica sola en el mapa.'
        ),
        # Sin strict: sus 15 campos opcionales pasarían el tope de 24 opcionales
        # que la API admite sumando TODAS las tools strict. El backend valida igual
        # con `limpiar_patch` y un valor inválido vuelve como error de tool.
        'strict': False,
        'input_schema': {
            'type': 'object',
            'properties': {**_ACM_ID, **_CAMPOS_EDITABLES},
            'required': ['acm_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'buscar_comparables',
        'description': (
            'Busca avisos comparables alrededor de la propiedad del ACM, ordenados por '
            'parecido (score 0-100, con el motivo). Necesita la propiedad completa.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                **_ACM_ID,
                'limite': {'type': 'integer', 'description': f'1 a {_COMPARABLES_MAX}.'},
            },
            'required': ['acm_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'elegir_comparables',
        'description': (
            'Elige comparables para el informe (los `id` que devolvió buscar_comparables). '
            'Si el usuario no dijo cuáles, proponé los de mejor score y confirmá antes.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                **_ACM_ID,
                'property_ids': {'type': 'array', 'items': {'type': 'string'}},
            },
            'required': ['acm_id', 'property_ids'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'valuar_acm',
        'description': (
            'Calcula el valor de la propiedad con IA a partir de los comparables elegidos y '
            'guarda una versión nueva de la valuación. `pedido` sirve para pedir cambios '
            '("bajá el descuento", "sacá el comparable 2"). El valor sale de las fórmulas '
            'del sistema: informalo tal cual, no lo recalcules.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {**_ACM_ID, 'pedido': {'type': 'string'}},
            'required': ['acm_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'listar_acms',
        'description': (
            'Lista los ACM guardados, los más recientes primero. `q` busca por título, '
            'dirección o vendedor.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {'q': {'type': 'string'}},
            'additionalProperties': False,
        },
    },
]


class _NoExiste(Exception):
    pass


def _link(acm_id: str) -> str:
    return f'{settings.FRONTEND_URL.rstrip("/")}/acm/{acm_id}'


async def _leer(sb: Any, acm_id: str) -> dict[str, Any]:
    res = await sb.table('acms').select('*').eq('id', acm_id).limit(1).execute()
    if not res.data:
        raise _NoExiste(f'No existe el ACM {acm_id}.')
    return dict(res.data[0])


async def _elegidos(sb: Any, acm_id: str) -> int:
    res = await sb.table('acm_comparables').select('id').eq('acm_id', acm_id).eq(
        'elegida', True).execute()
    return len(res.data or [])


def _faltan(acm: dict[str, Any]) -> list[str]:
    return [nombre for nombre, cols in _REQUERIDOS
            if any(acm.get(c) in (None, '') for c in cols)]


def _resumen(acm: dict[str, Any], elegidos: int) -> dict[str, Any]:
    return {
        'acm_id': acm['id'],
        'titulo': acm.get('titulo'),
        'propiedad': {k: acm.get(k) for k in (
            'direccion', 'operacion', 'tipo_propiedad', 'm2_cubiertos', 'm2_semicubiertos',
            'm2_descubiertos', 'ambientes', 'dormitorios', 'banos', 'cocheras', 'antiguedad',
            'url_origen')},
        'elegidos': elegidos,
        'estado': estado_informe(acm, elegidos=elegidos),
        'faltan': _faltan(acm),
        'link': _link(acm['id']),
    }


def _sin_supabase(handler: Handler) -> Handler:
    """Toda tool de ACM lee la base; sin ella, error en vez de excepción."""
    async def wrapped(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
        if deps.supabase is None:
            return error('La base de datos no está disponible.')
        try:
            return await handler(tool_input, deps)
        except _NoExiste as exc:
            return error(str(exc))
        except (ValueError, LookupError) as exc:
            return error(str(exc))
        except acm_importar.ImportarError as exc:
            return error(exc.mensaje)
    return wrapped


@_sin_supabase
async def _crear_acm(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    sb = deps.supabase
    titulo = str(tool_input.get('titulo') or '').strip()
    res = await sb.table('acms').insert(limpiar_patch({'titulo': titulo} if titulo else {})).execute()
    acm = dict(res.data[0])

    extra: dict[str, Any] = {}
    url = str(tool_input.get('url') or '').strip()
    if url:
        try:
            r = await acm_importar.importar(sb, acm, url)
        except acm_importar.ImportarError as exc:
            # El informe ya existe: se cuenta el problema y se sigue a mano.
            extra['error_importacion'] = exc.mensaje
        else:
            extra['fotos_copiadas'] = r['fotos']['copiadas']
            if r.get('direccion_sugerida'):
                extra['direccion_sugerida'] = r['direccion_sugerida']
        acm = await _leer(sb, acm['id'])
    return ToolResult({**_resumen(acm, 0), **extra})


@_sin_supabase
async def _ver_acm(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    sb = deps.supabase
    acm = await _leer(sb, str(tool_input.get('acm_id') or ''))
    content = _resumen(acm, await _elegidos(sb, acm['id']))
    v = await acm_informe.ultima_valuacion(sb, acm['id'])
    content['valuacion'] = (
        {'version': v['version'], 'valor': (v.get('resultado') or {}).get('valor'),
         'confianza': v.get('confianza')}
        if v.get('version') else None
    )
    return ToolResult(content)


@_sin_supabase
async def _actualizar_acm(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    sb = deps.supabase
    acm = await _leer(sb, str(tool_input.get('acm_id') or ''))
    patch = limpiar_patch({k: v for k, v in tool_input.items() if k in _CAMPOS_EDITABLES})
    if patch.get('direccion') and patch['direccion'] != acm.get('direccion'):
        punto = await _ubicar_sujeto(
            {'direccion': patch['direccion'], 'url_origen': acm.get('url_origen')})
        if punto:
            patch['lat'], patch['lng'] = punto
        else:
            patch['lat'] = patch['lng'] = None
    if patch:
        await sb.table('acms').update(patch).eq('id', acm['id']).execute()
    acm = await _leer(sb, acm['id'])
    content = _resumen(acm, await _elegidos(sb, acm['id']))
    if 'direccion' in patch and patch.get('lat') is None:
        content['aviso'] = (
            'No pude ubicar esa dirección en el mapa. Pedí calle y altura, o el cruce de '
            'calles con la localidad (ej. "5 e/ 45 y 46, La Plata").')
    return ToolResult(content)


def _comparable(c: dict[str, Any]) -> dict[str, Any]:
    return {
        'id': c.get('id'), 'numero': c.get('numero'), 'score': c.get('score'),
        'etiqueta': c.get('etiqueta'), 'motivo': c.get('motivo'),
        'precio': c.get('precio'), 'moneda': c.get('moneda'),
        'm2_cubiertos': c.get('m2_cubiertos'), 'm2_total': c.get('m2_total'),
        'dormitorios': c.get('dormitorios'), 'direccion': c.get('direccion'),
        'distancia_m': c.get('distancia_m'), 'url': c.get('url_origen'),
        'elegida': bool(c.get('elegida')),
    }


@_sin_supabase
async def _buscar_comparables(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    sb = deps.supabase
    acm = await _leer(sb, str(tool_input.get('acm_id') or ''))
    r = await acm_comparables.buscar(sb, SupabaseListingsProvider(sb), acm)
    limite = tool_input.get('limite') or _COMPARABLES_DEFAULT
    limite = max(1, min(int(limite), _COMPARABLES_MAX))
    return ToolResult({
        'acm_id': acm['id'], 'total': r['total'], 'radio_m': r.get('radio_m'),
        'comparables': [_comparable(c) for c in r['comparables'][:limite]],
        'link': _link(acm['id']),
    })


@_sin_supabase
async def _elegir_comparables(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    sb = deps.supabase
    acm = await _leer(sb, str(tool_input.get('acm_id') or ''))
    ids = [str(i) for i in tool_input.get('property_ids') or [] if str(i).strip()]
    if not ids:
        return error('Decime qué comparables elegir.')
    elegidos = None
    no_encontrados: list[str] = []
    for pid in ids:
        try:
            elegidos = await acm_comparables.marcar(sb, acm, pid, elegida=True)
        except LookupError:
            no_encontrados.append(pid)
    if elegidos is None:
        elegidos = await _elegidos(sb, acm['id'])
    else:
        # Toca updated_at: el listado de la web lo sube con el nuevo conteo.
        await sb.table('acms').update({'titulo': acm.get('titulo')}).eq('id', acm['id']).execute()
    return ToolResult({'acm_id': acm['id'], 'elegidos': elegidos,
                       'no_encontrados': no_encontrados, 'link': _link(acm['id'])})


@_sin_supabase
async def _valuar_acm(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    sb = deps.supabase
    acm = await _leer(sb, str(tool_input.get('acm_id') or ''))
    pedido = str(tool_input.get('pedido') or '').strip()[:1000] or _PEDIDO_DEFAULT
    v = await acm_informe.correr_ia(sb, acm, pedido)
    resultado = v.get('resultado') or {}
    ia = v.get('ia') or {}
    return ToolResult({
        'acm_id': acm['id'], 'version': v.get('version'),
        'valor': resultado.get('valor'), 'moneda': 'USD',
        'usd_m2': resultado.get('usd_m2_final'), 'rango': resultado.get('rango'),
        'comparables_usados': resultado.get('incluidos'), 'confianza': v.get('confianza'),
        'resumen': ia.get('resumen'), 'preguntas': ia.get('preguntas') or [],
        'sugerencias': ia.get('sugerencias') or [], 'link': _link(acm['id']),
    })


@_sin_supabase
async def _listar_acms(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    sb = deps.supabase
    acms = (await sb.table('acms').select('*').order('updated_at', desc=True)
            .limit(1000).execute()).data or []
    res = await sb.table('acm_comparables').select('acm_id').eq('elegida', True).execute()
    conteo: dict[str, int] = {}
    for r in res.data or []:
        conteo[r['acm_id']] = conteo.get(r['acm_id'], 0) + 1
    resultado = listar(acms, conteo, q=str(tool_input.get('q') or ''))
    return ToolResult({
        'total': resultado['total'],
        'acms': [{'acm_id': a['id'], 'titulo': a.get('titulo'), 'direccion': a.get('direccion'),
                  'elegidos': a['elegidos'], 'estado': a['estado_informe'],
                  'actualizado': a.get('updated_at'), 'link': _link(a['id'])}
                 for a in resultado['items']],
    })


ACM_HANDLERS: dict[str, Handler] = {
    'crear_acm': _crear_acm,
    'ver_acm': _ver_acm,
    'actualizar_acm': _actualizar_acm,
    'buscar_comparables': _buscar_comparables,
    'elegir_comparables': _elegir_comparables,
    'valuar_acm': _valuar_acm,
    'listar_acms': _listar_acms,
}
