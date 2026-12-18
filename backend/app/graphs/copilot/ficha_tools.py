"""Tool de Ficha Propio del copiloto: link del portal → link de nuestra ficha.

Hace lo mismo que el botón "Generar Ficha Propio" de la web (importar el aviso
y enriquecerlo), con los MISMOS servicios, así la ficha que sale del chat es la
misma que se ve y se edita en `/ficha-propio`. Lo que devuelve es el link
público `/p/{id}`, que reemplaza al del portal cuando se le pasa al cliente.

Los servicios se llaman a través del módulo para que los tests los reemplacen.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from app.core.config import settings
from app.api.v1.ficha_colecciones import COLECCIONES, ITEMS, sumar_items, titulo_para
from app.graphs.copilot.deps import CopilotDeps, Handler, ToolResult, error
from app.services import ficha, importer

log = logging.getLogger(__name__)

# Espejo de `AGENTES` en frontend/lib/ficha.ts: el email es lo que identifica
# al agente en `properties.agente_email`, el nombre es lo que se le muestra.
_AGENTES: dict[str, tuple[str, str]] = {
    'andres': ('Andrés Alí', 'aliandres@remax.com.ar'),
    'nahir': ('Nahir Alí', 'nali@remax.com.ar'),
    'ahmed': ('Ahmed Alí', 'menchuali2003@gmail.com'),
}

FICHA_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        'name': 'generar_ficha_propia',
        'description': (
            'Genera la Ficha Propio (nuestra ficha con nuestra marca) de una publicación de '
            'un portal o inmobiliaria a partir de su link, y devuelve el link de NUESTRA '
            'ficha para compartir en lugar del original. Una llamada por link. Tarda unos '
            'segundos. Si el usuario dice a nombre de qué agente sale, mandalo en `agente`; '
            'si no, sale a nombre del titular (Andrés).'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                'url': {
                    'type': 'string',
                    'description': 'El link original de la publicación (ZonaProp, Argenprop, …).',
                },
                'agente': {
                    'type': 'string',
                    'enum': list(_AGENTES),
                    'description': 'Agente a cuyo nombre sale la ficha: Andrés, Nahir o Ahmed Alí.',
                },
            },
            'required': ['url'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'armar_seleccion',
        'description': (
            'Arma una ficha de selección: varias Fichas Propio en UNA página para un cliente '
            '("Propiedades para Romina"), donde el cliente califica cada una. Recibe los links '
            'de las publicaciones, genera la Ficha Propio de cada uno y devuelve el link de la '
            'selección para mandarle al cliente. Usala cuando te pasan varios links juntos o te '
            'piden una selección; no llames antes a generar_ficha_propia por cada link. Si algún '
            'link no se pudo leer, la selección sale con el resto y te dice cuáles fallaron. '
            'Tarda unos segundos por link.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                'urls': {
                    'type': 'array',
                    'items': {'type': 'string'},
                    'description': 'Los links de las publicaciones, en el orden en que las ve el cliente.',
                },
                'cliente': {
                    'type': 'string',
                    'description': 'Nombre del cliente, para el título "Propiedades para …".',
                },
                'agente': {
                    'type': 'string',
                    'enum': list(_AGENTES),
                    'description': 'Agente a cuyo nombre salen la selección y sus fichas.',
                },
            },
            'required': ['urls'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'agregar_a_seleccion',
        'description': (
            'Suma una o más publicaciones a una ficha de selección que YA existe: genera la '
            'Ficha Propio de cada link y la agrega al final de la selección, a nombre del '
            'agente de la selección. Usala cuando te pasan el link de una selección (/s/…) '
            'y links nuevos para sumarle, o cuando piden agregar propiedades a una selección '
            'que armaste antes en la charla. Las que ya estaban no se duplican. Devuelve el '
            'mismo link de la selección y qué links no se pudieron leer.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {
                'seleccion': {
                    'type': 'string',
                    'description': 'El link de la selección (https://…/s/<id>) o su id.',
                },
                'urls': {
                    'type': 'array',
                    'items': {'type': 'string'},
                    'description': 'Los links de las publicaciones a sumar, en orden.',
                },
            },
            'required': ['seleccion', 'urls'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'leer_publicacion',
        'description': (
            'Lee una publicación de un portal o inmobiliaria a partir de su link y devuelve sus '
            'datos (tipo, operación, dirección, precio, dormitorios, baños, m², cocheras, '
            'amenities, descripción). No genera la ficha: usala cuando necesitás los datos del '
            'aviso, por ejemplo para buscarle compradores en la Rueda de Negocios. Tarda unos segundos.'
        ),
        'strict': True,
        'input_schema': {
            'type': 'object',
            'properties': {'url': {'type': 'string', 'description': 'El link de la publicación.'}},
            'required': ['url'],
            'additionalProperties': False,
        },
    },
]

_CAMPOS_PUBLICACION = (
    'titulo', 'direccion', 'precio', 'moneda', 'tipo_operacion', 'tipo_propiedad', 'ambientes',
    'dormitorios', 'banos', 'cocheras', 'm2_total', 'm2_cubiertos', 'm2_terreno', 'amenities',
    'descripcion',
)
_DESCRIPCION_MAX = 1500


_LINK = re.compile(r'^https?://\S+$')
# Una selección es para mandarle a UN cliente: más que esto es un catálogo, y
# cada link es un import + una llamada al LLM.
_SELECCION_MAX = 20
# Fichas generadas a la vez al armar una selección: el import pega a portales
# con anti-bot y el enriquecimiento al LLM, mejor no dispararlos todos juntos.
_SELECCION_CONCURRENCIA = 3


class _FichaError(Exception):
    """Un link que no se pudo convertir en ficha; el mensaje va al modelo."""


async def _crear_ficha(
    url: str, agente: tuple[str, str] | None, deps: CopilotDeps,
) -> dict[str, Any]:
    """Lo mismo que el botón "Generar Ficha Propio": importar + enriquecer.

    Devuelve la propiedad ya enriquecida y si el import la creó ahora."""
    try:
        imported = await importer.import_property_from_url(deps.supabase, url)
    except Exception as exc:
        raise _FichaError(f'No pude leer la publicación: {exc}') from exc
    prop: dict[str, Any] = imported['property']
    prop_id = prop.get('id')
    if not prop_id:
        raise _FichaError('La publicación se leyó pero no quedó guardada; probá de nuevo.')

    # Regenerar una ficha es reasignarla: igual que el endpoint de import.
    if agente and prop.get('agente_email') != agente[1]:
        upd = await (
            deps.supabase.table('properties')
            .update({'agente_email': agente[1]})
            .eq('id', prop_id)
            .execute()
        )
        if upd.data:
            prop = upd.data[0]

    # Destacados y amenities: si falla, la ficha igual existe y se ve con la
    # descripción cruda, así que no es motivo para no pasar el link.
    try:
        prop = await ficha.enrich_ficha(
            prop, deps.supabase,
            refresh_gallery=not imported.get('gallery_complete', False),
        )
    except Exception:
        log.exception('enrich_ficha failed for %s', prop_id)
    return {'property': prop, 'nueva': bool(imported.get('created'))}


def _resumen_ficha(prop: dict[str, Any]) -> dict[str, Any]:
    return {
        'property_id': prop['id'],
        'link': _ficha_link(str(prop['id'])),
        'titulo': prop.get('titulo'),
        'direccion': prop.get('direccion'),
        'precio': prop.get('precio'),
        'moneda': prop.get('moneda'),
    }


async def _generar_ficha_propia(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    if deps.supabase is None:
        return error('La base de datos no está disponible.')
    url = str(tool_input.get('url') or '').strip()
    if not _LINK.match(url):
        return error('Eso no es un link: pasame la URL completa de la publicación (https://…).')

    agente = _AGENTES.get(str(tool_input.get('agente') or ''))
    try:
        creada = await _crear_ficha(url, agente, deps)
    except _FichaError as exc:
        return error(str(exc))
    prop = creada['property']

    content: dict[str, Any] = {
        **_resumen_ficha(prop),
        'url_original': url,
        'nueva': creada['nueva'],
        'fotos': len(prop.get('imagenes') or []),
    }
    if agente:
        content['agente'] = agente[0]
    return ToolResult(content)


async def _crear_fichas(
    urls: list[str], agente: tuple[str, str] | None, deps: CopilotDeps,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Una Ficha Propio por link, de a pocas a la vez. Devuelve las fichas en
    el orden de los links (sin repetir avisos) y los links que fallaron."""
    sem = asyncio.Semaphore(_SELECCION_CONCURRENCIA)

    async def una(url: str) -> dict[str, Any] | _FichaError:
        async with sem:
            try:
                return await _crear_ficha(url, agente, deps)
            except _FichaError as exc:
                return exc

    resultados = await asyncio.gather(*(una(u) for u in urls))

    fichas: list[dict[str, Any]] = []
    fallidas: list[dict[str, str]] = []
    for url, res in zip(urls, resultados, strict=True):
        if isinstance(res, _FichaError):
            fallidas.append({'url': url, 'error': str(res)})
        elif all(f['property_id'] != res['property']['id'] for f in fichas):
            # Dos links distintos pueden ser el mismo aviso (mismo portal_id).
            fichas.append({**_resumen_ficha(res['property']), 'url_original': url})
    return fichas, fallidas


async def _armar_seleccion(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    if deps.supabase is None:
        return error('La base de datos no está disponible.')
    urls = _limpiar_urls(tool_input.get('urls'))
    if not urls:
        return error('Pasame al menos un link de publicación para armar la selección.')
    no_links = [u for u in urls if not _LINK.match(u)]
    if no_links:
        return error(f'Esto no es un link (necesito la URL completa, https://…): {no_links[0]}')
    if len(urls) > _SELECCION_MAX:
        return error(f'Son {len(urls)} links; una selección lleva hasta {_SELECCION_MAX}.')

    agente = _AGENTES.get(str(tool_input.get('agente') or ''))
    cliente = str(tool_input.get('cliente') or '').strip()
    fichas, fallidas = await _crear_fichas(urls, agente, deps)
    if not fichas:
        return error('No pude leer ninguna de las publicaciones, así que no armé la selección.')

    # Mismo alta que el POST /ficha-colecciones de la web.
    res = await deps.supabase.table(COLECCIONES).insert({
        'cliente': cliente or None,
        'titulo': titulo_para(cliente),
        'agente_email': agente[1] if agente else None,
    }).execute()
    if not res.data:
        return error('Generé las fichas pero no pude crear la selección; probá de nuevo.')
    coleccion_id = str(res.data[0]['id'])
    await deps.supabase.table(ITEMS).insert([
        {'coleccion_id': coleccion_id, 'property_id': f['property_id'], 'orden': i}
        for i, f in enumerate(fichas)
    ]).execute()

    content: dict[str, Any] = {
        'coleccion_id': coleccion_id,
        'link': _seleccion_link(coleccion_id),
        'titulo': titulo_para(cliente),
        'fichas': fichas,
        'fallidas': fallidas,
    }
    if agente:
        content['agente'] = agente[0]
    return ToolResult(content)


_SELECCION_ID = re.compile(r'/s/([^/?#\s]+)')


def _seleccion_id(raw: str) -> str:
    """Id de la selección desde su link público (`…/s/<id>`) o el id pelado."""
    raw = raw.strip()
    m = _SELECCION_ID.search(raw)
    if m:
        return m.group(1)
    return '' if '/' in raw or ' ' in raw else raw


def _limpiar_urls(raw: Any) -> list[str]:
    return list(dict.fromkeys(
        u.strip() for u in (raw if isinstance(raw, list) else [])
        if isinstance(u, str) and u.strip()
    ))


async def _agregar_a_seleccion(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    if deps.supabase is None:
        return error('La base de datos no está disponible.')
    coleccion_id = _seleccion_id(str(tool_input.get('seleccion') or ''))
    if not coleccion_id:
        return error('Pasame el link de la selección (…/s/<id>) a la que hay que sumar.')
    urls = _limpiar_urls(tool_input.get('urls'))
    if not urls:
        return error('Pasame al menos un link de publicación para sumar a la selección.')
    no_links = [u for u in urls if not _LINK.match(u)]
    if no_links:
        return error(f'Esto no es un link (necesito la URL completa, https://…): {no_links[0]}')
    if len(urls) > _SELECCION_MAX:
        return error(f'Son {len(urls)} links; se suman hasta {_SELECCION_MAX} por vez.')

    res = await deps.supabase.table(COLECCIONES).select('*').eq('id', coleccion_id).execute()
    if not res.data:
        return error('No encontré esa selección; revisá el link.')
    email = res.data[0].get('agente_email')
    agente = next((a for a in _AGENTES.values() if a[1] == email), (email, email) if email else None)

    fichas, fallidas = await _crear_fichas(urls, agente, deps)
    if not fichas:
        return error('No pude leer ninguna de las publicaciones, así que no sumé nada.')

    nuevos, existentes = await sumar_items(
        deps.supabase, coleccion_id, [f['property_id'] for f in fichas],
    )
    ya = {str(i['property_id']) for i in existentes}
    agregados = {str(i['property_id']) for i in nuevos}
    return ToolResult({
        'coleccion_id': coleccion_id,
        'link': _seleccion_link(coleccion_id),
        'agregadas': [f for f in fichas if f['property_id'] in agregados],
        'ya_estaban': [f for f in fichas if f['property_id'] in ya],
        'fallidas': fallidas,
    })


async def _leer_publicacion(tool_input: dict[str, Any], deps: CopilotDeps) -> ToolResult:
    if deps.supabase is None:
        return error('La base de datos no está disponible.')
    url = str(tool_input.get('url') or '').strip()
    if not _LINK.match(url):
        return error('Eso no es un link: pasame la URL completa de la publicación (https://…).')
    # Mismo import que la ficha (idempotente, queda en el catálogo), sin el
    # enriquecimiento con IA: para cruzar con la Rueda alcanza con los datos.
    try:
        imported = await importer.import_property_from_url(deps.supabase, url)
    except Exception as exc:
        return error(f'No pude leer la publicación: {exc}')
    prop: dict[str, Any] = imported['property']
    content: dict[str, Any] = {'url': url, **{k: prop.get(k) for k in _CAMPOS_PUBLICACION}}
    if isinstance(content['descripcion'], str):
        content['descripcion'] = content['descripcion'][:_DESCRIPCION_MAX]
    return ToolResult(content)


def _ficha_link(property_id: str) -> str:
    return f'{settings.FRONTEND_URL.rstrip("/")}/p/{property_id}'


def _seleccion_link(coleccion_id: str) -> str:
    return f'{settings.FRONTEND_URL.rstrip("/")}/s/{coleccion_id}'


FICHA_HANDLERS: dict[str, Handler] = {
    'generar_ficha_propia': _generar_ficha_propia,
    'armar_seleccion': _armar_seleccion,
    'agregar_a_seleccion': _agregar_a_seleccion,
    'leer_publicacion': _leer_publicacion,
}
