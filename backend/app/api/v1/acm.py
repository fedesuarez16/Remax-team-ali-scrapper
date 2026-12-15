"""ACM — informes de análisis comparativo de mercado.

Cada ACM es un informe que se guarda solo (autosave): la propiedad a tasar,
sus fotos y, en las próximas partes, los comparables y el cálculo.
La lógica pura (estado, validación del autosave, listado) vive en
`app.services.acm_informes`; acá sólo se lee y se escribe.

`POST /acm/link` es el ACM rápido a partir del link de una ficha (lo que
existía antes); la importación desde un link dentro del informe lo va a usar.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.services import acm_comparables as _comparables
from app.services import acm_fotos_copias as _fotos_copias
from app.services import acm_ia_valuacion as _ia_valuacion
from app.services import acm_importar as _importar
from app.services import acm_informe as _informe
from app.services import acm_pdf as _pdf
from app.services import acm_seguimiento as _seguimiento
from app.services.acm import generar_acm as _generar_acm
from app.services.acm_filtros import desde_query
from app.services.acm_informes import estado_informe, limpiar_patch, listar
from app.services.acm_listings import SupabaseListingsProvider, poligono_desde_ewkb

router = APIRouter()
logger = logging.getLogger(__name__)

BUCKET = 'acm-fotos'
MAX_FOTOS = 12
MAX_FOTO_BYTES = 10 * 1024 * 1024
_EXT = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/gif': 'gif'}
_HEX = re.compile(r'^#[0-9a-fA-F]{6}$')
# Lo que se copia al duplicar: todo menos identidad y fechas.
_NO_COPIAR = {'id', 'created_at', 'updated_at'}


def _sb(request: Request) -> Any:
    sb = request.app.state.supabase
    if sb is None:
        raise HTTPException(status_code=503, detail='Supabase no configurado')
    return sb


async def _acm_o_404(sb: Any, acm_id: str) -> dict[str, Any]:
    res = await sb.table('acms').select('*').eq('id', acm_id).limit(1).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail='No encontramos ese ACM')
    return dict(res.data[0])


async def _fotos(sb: Any, acm_id: str) -> list[dict[str, Any]]:
    res = await sb.table('acm_fotos').select('*').eq('acm_id', acm_id).order('posicion').execute()
    return list(res.data or [])


async def _elegidos(sb: Any, acm_ids: list[str] | None = None) -> dict[str, int]:
    q = sb.table('acm_comparables').select('acm_id').eq('elegida', True)
    if acm_ids is not None:
        q = q.in_('acm_id', acm_ids)
    res = await q.execute()
    conteo: dict[str, int] = {}
    for r in res.data or []:
        conteo[r['acm_id']] = conteo.get(r['acm_id'], 0) + 1
    return conteo


async def _detalle(sb: Any, acm: dict[str, Any]) -> dict[str, Any]:
    elegidos = (await _elegidos(sb, [acm['id']])).get(acm['id'], 0)
    return {**_con_zona(acm), 'fotos': await _fotos(sb, acm['id']), 'elegidos': elegidos,
            'estado_informe': estado_informe(acm, elegidos=elegidos)}


def _con_zona(acm: dict[str, Any]) -> dict[str, Any]:
    """La zona viaja como vértices [lat, lng]; en la base es geography (EWKB hex)."""
    return {**acm, 'zona_poligono': poligono_desde_ewkb(acm.get('zona_poligono'))}


async def _borrar_archivos(sb: Any, fotos: list[dict[str, Any]]) -> None:
    """Borra del Storage los archivos que ninguna otra foto usa (las copias comparten)."""
    paths = {f['storage_path'] for f in fotos if f.get('storage_path')}
    if not paths:
        return
    ids = {f['id'] for f in fotos}
    res = await sb.table('acm_fotos').select('id,storage_path').in_(
        'storage_path', sorted(paths)).execute()
    en_uso = {r['storage_path'] for r in res.data or [] if r.get('id') not in ids}
    libres = sorted(paths - en_uso)
    if libres:
        try:
            await sb.storage.from_(BUCKET).remove(libres)
        except Exception as exc:  # el archivo huérfano no justifica fallar el borrado
            logger.warning('acm: no se pudieron borrar fotos %s: %s', libres, exc)


# ── listado y alta ────────────────────────────────────────────────────────────


@router.get('')
async def listar_acms(
    request: Request,
    q: str = '',
    orden: Literal['actualizado', 'comparables'] = 'actualizado',
    desc: bool = True,
    pagina: int = Query(1, ge=1),
) -> dict[str, Any]:
    sb = _sb(request)
    acms = (await sb.table('acms').select('*').order('updated_at', desc=True)
            .limit(1000).execute()).data or []
    resultado = listar(acms, await _elegidos(sb), q=q, orden=orden, desc=desc, pagina=pagina)
    ids = [a['id'] for a in resultado['items']]
    if ids:
        portadas = await sb.table('acm_fotos').select('acm_id,url').in_(
            'acm_id', ids).eq('es_portada', True).execute()
        por_acm = {p['acm_id']: p['url'] for p in portadas.data or []}
        for item in resultado['items']:
            item['portada_url'] = por_acm.get(item['id'])
    return resultado


@router.post('')
async def crear_acm(request: Request, body: dict | None = None) -> dict[str, Any]:
    sb = _sb(request)
    try:
        datos = limpiar_patch(body or {})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    res = await sb.table('acms').insert(datos).execute()
    return await _detalle(sb, res.data[0])


@router.post('/link')
async def acm_desde_link(request: Request, body: dict) -> dict[str, Any]:
    """ACM rápido desde el link de una ficha (no guarda nada)."""
    url = body.get('url')
    if not isinstance(url, str) or not re.match(r'^https?://\S+$', url.strip()):
        raise HTTPException(status_code=400, detail='Pegá el link completo de la ficha (https://...)')
    sb = _sb(request)
    try:
        return await _generar_acm(sb, url.strip())
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception('acm failed for %s', url)
        raise HTTPException(
            status_code=502, detail=f'No se pudo generar el ACM: {exc}',
        ) from exc


# ── ajustes de todos los informes (antes de /{acm_id}) ────────────────────────


@router.get('/alertas')
async def alertas_seguimiento(request: Request) -> list[dict[str, Any]]:
    """Notificación en la app: comparables que bajaron de precio después de elegirlos."""
    return await _seguimiento.alertas(_sb(request))


@router.get('/print-token')
async def verificar_token_impresion(t: str = Query('')) -> dict[str, str]:
    """Lo llama el middleware del front para dejar pasar /acm/[id]/print sin la
    contraseña de la app: sólo con un token firmado acá, vigente y de ese ACM."""
    acm_id = _pdf.verificar(t)
    if acm_id is None:
        raise HTTPException(status_code=401, detail='Token inválido o vencido')
    return {'acm_id': acm_id}


# Campos de la ficha "Personalizada". Se guardan dentro de `portada` (jsonb) para
# no sumar una columna; la API los expone aparte como `campos_ficha`.
CAMPOS_FICHA = ('sup_cubierta', 'terreno', 'ambientes', 'banos', 'cocheras', 'piso',
                'antiguedad', 'distancia', 'caracteristicas', 'expensas', 'tiempo',
                'observaciones', 'qr')
_CLAVE_CAMPOS = '_campos_ficha'


async def _fila_ajustes(sb: Any) -> dict[str, Any] | None:
    res = await sb.table('acm_report_settings').select('*').eq('id', 'default').limit(1).execute()
    return dict(res.data[0]) if res.data else None


def _exponer_ajustes(fila: dict[str, Any] | None) -> dict[str, Any]:
    fila = dict(fila or {'id': 'default'})
    portada = dict(fila.get('portada') or {})
    campos = portada.pop(_CLAVE_CAMPOS, None)
    return {
        'color': None, 'tipografia': 'clasica', 'info_ficha': 'completa', **fila,
        'portada': portada, 'campos_ficha': campos if isinstance(campos, list) else list(CAMPOS_FICHA),
    }


@router.get('/settings')
async def leer_ajustes(request: Request) -> dict[str, Any]:
    return _exponer_ajustes(await _fila_ajustes(_sb(request)))


@router.patch('/settings')
async def guardar_ajustes(request: Request, body: dict) -> dict[str, Any]:
    sb = _sb(request)
    patch: dict[str, Any] = {}
    if 'color' in body:
        color = body['color']
        if color is not None and not (isinstance(color, str) and _HEX.match(color)):
            raise HTTPException(status_code=422, detail='color: usá un #hex de 6 dígitos')
        patch['color'] = color
    if 'tipografia' in body:
        if body['tipografia'] not in ('clasica', 'mirando', 'elegante', 'minimal'):
            raise HTTPException(status_code=422, detail='tipografía inválida')
        patch['tipografia'] = body['tipografia']
    if 'info_ficha' in body:
        if body['info_ficha'] not in ('completa', 'simple', 'personalizada'):
            raise HTTPException(status_code=422, detail='información por ficha inválida')
        patch['info_ficha'] = body['info_ficha']
    fila = await _fila_ajustes(sb)
    portada_actual = dict((fila or {}).get('portada') or {})
    if 'portada' in body:
        if not isinstance(body['portada'], dict):
            raise HTTPException(status_code=422, detail='portada inválida')
        nueva = {k: v for k, v in body['portada'].items() if k != _CLAVE_CAMPOS}
        if _CLAVE_CAMPOS in portada_actual:
            nueva[_CLAVE_CAMPOS] = portada_actual[_CLAVE_CAMPOS]
        patch['portada'] = portada_actual = nueva
    if 'campos_ficha' in body:
        campos = body['campos_ficha']
        if not (isinstance(campos, list) and all(c in CAMPOS_FICHA for c in campos)):
            raise HTTPException(status_code=422, detail='campos de la ficha inválidos')
        patch['portada'] = {**portada_actual, _CLAVE_CAMPOS: list(dict.fromkeys(campos))}
    if patch:
        if fila is None:
            await sb.table('acm_report_settings').insert({'id': 'default', **patch}).execute()
        else:
            await sb.table('acm_report_settings').update(patch).eq('id', 'default').execute()
    return await leer_ajustes(request)


# ── un informe ────────────────────────────────────────────────────────────────


@router.get('/{acm_id}')
async def leer_acm(request: Request, acm_id: str) -> dict[str, Any]:
    sb = _sb(request)
    return await _detalle(sb, await _acm_o_404(sb, acm_id))


@router.patch('/{acm_id}')
async def guardar_acm(request: Request, acm_id: str, body: dict) -> dict[str, Any]:
    sb = _sb(request)
    await _acm_o_404(sb, acm_id)
    try:
        patch = limpiar_patch(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if patch:
        await sb.table('acms').update(patch).eq('id', acm_id).execute()
    return await _detalle(sb, await _acm_o_404(sb, acm_id))


@router.delete('/{acm_id}')
async def borrar_acm(request: Request, acm_id: str) -> dict[str, Any]:
    sb = _sb(request)
    await _acm_o_404(sb, acm_id)
    fotos = await _fotos(sb, acm_id)
    await sb.table('acm_fotos').delete().eq('acm_id', acm_id).execute()
    await _borrar_archivos(sb, fotos)
    await sb.table('acms').delete().eq('id', acm_id).execute()
    return {'ok': True}


@router.post('/{acm_id}/duplicar')
async def duplicar_acm(request: Request, acm_id: str) -> dict[str, Any]:
    sb = _sb(request)
    original = await _acm_o_404(sb, acm_id)
    copia = {k: v for k, v in original.items() if k not in _NO_COPIAR}
    copia['titulo'] = f"{original.get('titulo') or 'ACM'} (copia)"
    nuevo = (await sb.table('acms').insert(copia).execute()).data[0]
    fotos = [
        {k: v for k, v in f.items() if k not in ('id', 'created_at')} | {'acm_id': nuevo['id']}
        for f in await _fotos(sb, acm_id)
    ]
    if fotos:
        await sb.table('acm_fotos').insert(fotos).execute()
    return await _detalle(sb, nuevo)


# ── fotos de la propiedad ─────────────────────────────────────────────────────


@router.post('/{acm_id}/fotos')
async def subir_foto(request: Request, acm_id: str, nombre: str = 'foto') -> dict[str, Any]:
    """El cuerpo es el archivo crudo (Content-Type: image/*), sin multipart."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    tipo = (request.headers.get('content-type') or '').split(';')[0].strip().lower()
    if tipo not in _EXT:
        raise HTTPException(status_code=415, detail='Subí una imagen (JPG, PNG, WEBP o GIF).')
    contenido = await request.body()
    if not contenido:
        raise HTTPException(status_code=400, detail='La imagen está vacía.')
    if len(contenido) > MAX_FOTO_BYTES:
        raise HTTPException(status_code=413, detail='La imagen supera los 10 MB.')
    fotos = await _fotos(sb, acm_id)
    if len(fotos) >= MAX_FOTOS:
        raise HTTPException(status_code=422, detail=f'Llegaste al máximo de {MAX_FOTOS} fotos.')

    foto = await _importar.guardar_foto(sb, acm_id, contenido, tipo, fotos)
    # Cualquier update dispara el trigger de updated_at: el listado sube el ACM.
    await sb.table('acms').update({'titulo': acm.get('titulo')}).eq('id', acm_id).execute()
    logger.debug('acm %s: foto %s (%d bytes)', acm_id, nombre, len(contenido))
    return foto


@router.post('/{acm_id}/importar')
async def importar_publicacion(request: Request, acm_id: str, body: dict) -> dict[str, Any]:
    """Completa la propiedad con el link de una publicación, sin pisar lo cargado."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    try:
        r = await _importar.importar(sb, acm, str(body.get('url') or ''))
    except _importar.ImportarError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.mensaje) from exc
    return {**r, 'acm': await _detalle(sb, await _acm_o_404(sb, acm_id))}


@router.patch('/{acm_id}/fotos/{foto_id}')
async def marcar_portada(request: Request, acm_id: str, foto_id: str, body: dict) -> dict[str, Any]:
    sb = _sb(request)
    if body.get('es_portada') is not True:
        raise HTTPException(status_code=422, detail='Sólo se puede elegir la portada.')
    fotos = await _fotos(sb, acm_id)
    if foto_id not in {f['id'] for f in fotos}:
        raise HTTPException(status_code=404, detail='No encontramos esa foto')
    # Primero se apaga la vieja: el índice único admite una sola portada por ACM.
    await sb.table('acm_fotos').update({'es_portada': False}).eq('acm_id', acm_id).execute()
    await sb.table('acm_fotos').update({'es_portada': True}).eq('id', foto_id).execute()
    return {'fotos': await _fotos(sb, acm_id)}


@router.put('/{acm_id}/fotos/orden')
async def ordenar_fotos(request: Request, acm_id: str, body: dict) -> dict[str, Any]:
    sb = _sb(request)
    ids = body.get('ids')
    fotos = await _fotos(sb, acm_id)
    if not isinstance(ids, list) or sorted(ids) != sorted(f['id'] for f in fotos):
        raise HTTPException(status_code=422, detail='El orden tiene que incluir todas las fotos.')
    for posicion, foto_id in enumerate(ids):
        await sb.table('acm_fotos').update({'posicion': posicion}).eq('id', foto_id).execute()
    return {'fotos': await _fotos(sb, acm_id)}


@router.delete('/{acm_id}/fotos/{foto_id}')
async def borrar_foto(request: Request, acm_id: str, foto_id: str) -> dict[str, Any]:
    sb = _sb(request)
    fotos = await _fotos(sb, acm_id)
    foto = next((f for f in fotos if f['id'] == foto_id), None)
    if foto is None:
        raise HTTPException(status_code=404, detail='No encontramos esa foto')
    await sb.table('acm_fotos').delete().eq('id', foto_id).execute()
    await _borrar_archivos(sb, [foto])
    restantes = await _fotos(sb, acm_id)
    if foto.get('es_portada') and restantes:
        await sb.table('acm_fotos').update({'es_portada': True}).eq(
            'id', restantes[0]['id']).execute()
    return {'fotos': await _fotos(sb, acm_id)}


# ── comparables ───────────────────────────────────────────────────────────────


@router.get('/{acm_id}/comparables')
async def listar_comparables(
    request: Request, acm_id: str,
    radio_m: int | None = Query(None, ge=100, le=3000),
    orden: str = Query('coincidencia'),
    ia: bool = Query(False),
) -> dict[str, Any]:
    """Comparables puntuados. Filtros y orden van en la query, igual que en la URL
    de la pestaña. `radio_m` pisa el guardado: el slider busca sin esperar al autosave.
    """
    sb = _sb(request)
    acm = _con_zona(await _acm_o_404(sb, acm_id))
    if radio_m is not None:
        acm = {**acm, 'radio_m': radio_m}
    try:
        filtros = desde_query(request.query_params)
        return await _comparables.buscar(
            sb, SupabaseListingsProvider(sb), acm, filtros=filtros, orden=orden, ia=ia)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get('/{acm_id}/comparables/{property_id}')
async def detalle_comparable(request: Request, acm_id: str, property_id: str) -> dict[str, Any]:
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    try:
        return await _comparables.detalle(sb, acm, property_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post('/{acm_id}/comparables/{property_id}/no-disponible')
async def comparable_no_disponible(
    request: Request, acm_id: str, property_id: str,
) -> dict[str, Any]:
    sb = _sb(request)
    await _acm_o_404(sb, acm_id)
    try:
        return {'baja_at': await _comparables.marcar_no_disponible(sb, property_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put('/{acm_id}/comparables/{property_id}')
async def marcar_comparable(
    request: Request, acm_id: str, property_id: str, body: dict,
) -> dict[str, Any]:
    """Body: ``{"elegida": true}`` o ``{"descartada": true}``."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    elegida, descartada = body.get('elegida'), body.get('descartada')
    if not isinstance(elegida, bool) and not isinstance(descartada, bool):
        raise HTTPException(status_code=422, detail='Mandá elegida o descartada.')
    try:
        elegidos = await _comparables.marcar(
            sb, acm, property_id,
            elegida=elegida if isinstance(elegida, bool) else None,
            descartada=descartada if isinstance(descartada, bool) else None,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    # Toca updated_at del ACM: el listado lo sube y muestra el nuevo conteo.
    await sb.table('acms').update({'titulo': acm.get('titulo')}).eq('id', acm_id).execute()
    return {'elegidos': elegidos}


# ── informe ───────────────────────────────────────────────────────────────────


@router.get('/{acm_id}/informe')
async def leer_informe(request: Request, acm_id: str) -> dict[str, Any]:
    """Comparables elegidos (datos editados + lo publicado) y la última valuación."""
    sb = _sb(request)
    return await _informe.cargar(sb, await _acm_o_404(sb, acm_id))


@router.put('/{acm_id}/valuacion')
async def guardar_valuacion(request: Request, acm_id: str, body: dict) -> dict[str, Any]:
    """Body: ``{"params": {...}, "en_pdf": bool}``. Cada guardado es una versión nueva."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    en_pdf = body.get('en_pdf', False)
    if not isinstance(en_pdf, bool):
        raise HTTPException(status_code=422, detail='en_pdf: sí o no')
    try:
        params = _informe.limpiar_params(body.get('params') or {})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _informe.guardar_valuacion(sb, acm, params, en_pdf=en_pdf)


@router.patch('/{acm_id}/comparables/{property_id}/ficha')
async def guardar_ficha(
    request: Request, acm_id: str, property_id: str, body: dict,
) -> dict[str, Any]:
    """Body: cualquiera de ``overrides``, ``fotos_elegidas`` (hasta 6) y ``notas``."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    try:
        await _informe.guardar_ficha(sb, acm_id, property_id, body)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _informe.cargar(sb, acm)


@router.post('/{acm_id}/ia')
async def calcular_con_ia(request: Request, acm_id: str, body: dict) -> dict[str, Any]:
    """Body: ``{"mensaje": "Haceme el ACM"}``. Cada corrida es una versión nueva."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    mensaje = str(body.get('mensaje') or '').strip()
    if not mensaje:
        raise HTTPException(status_code=422, detail='Escribí qué querés que haga la IA.')
    try:
        return await _informe.correr_ia(sb, acm, mensaje[:1000])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except _ia_valuacion.RespuestaInvalida as exc:
        logger.warning('ACM %s: la IA devolvió una respuesta inválida: %s', acm_id, exc)
        raise HTTPException(
            status_code=502, detail='La IA no devolvió un cálculo válido. Probá de nuevo.',
        ) from exc


@router.get('/{acm_id}/valuaciones')
async def listar_valuaciones(request: Request, acm_id: str) -> list[dict[str, Any]]:
    sb = _sb(request)
    await _acm_o_404(sb, acm_id)
    return await _informe.listar_valuaciones(sb, acm_id)


@router.post('/{acm_id}/valuaciones/{version}/pdf')
async def valuacion_en_pdf(request: Request, acm_id: str, version: int, body: dict) -> dict[str, Any]:
    """Body: ``{"en_pdf": true}`` — "Agregar al PDF" desde la tarjeta del chat."""
    sb = _sb(request)
    await _acm_o_404(sb, acm_id)
    en_pdf = body.get('en_pdf')
    if not isinstance(en_pdf, bool):
        raise HTTPException(status_code=422, detail='en_pdf: sí o no')
    try:
        await _informe.marcar_pdf(sb, acm_id, version, en_pdf)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {'version': version, 'en_pdf': en_pdf}


@router.get('/{acm_id}/impresion')
async def datos_impresion(request: Request, acm_id: str) -> dict[str, Any]:
    """Todo lo que necesita la ruta A4 /acm/[id]/print (vista previa y PDF)."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    informe = await _informe.cargar(sb, acm)
    # Fotos de los comparables desde nuestro bucket: un portal que bloquea o da
    # de baja el aviso no puede dejar huecos en el PDF.
    await _fotos_copias.aplicar(sb, informe['comparables'])
    return {
        'acm': _con_zona(acm),
        'fotos': await _fotos(sb, acm_id),
        'informe': informe,
        'ajustes': await leer_ajustes(request),
    }


@router.post('/{acm_id}/pdf')
async def descargar_pdf(request: Request, acm_id: str) -> Response:
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    if not await _informe._elegidas(sb, acm_id):
        raise HTTPException(status_code=422, detail='Elegí al menos un comparable para el informe.')
    url = _pdf.url_impresion(acm_id, _pdf.firmar(acm_id))
    try:
        pdf = await _pdf.renderizar(url)
    except _pdf.PdfError as exc:
        logger.warning('ACM %s: no se pudo generar el PDF: %s', acm_id, exc)
        raise HTTPException(status_code=502, detail='No pudimos generar el PDF. Probá de nuevo.') from exc
    nombre = _pdf.nombre_archivo(acm)
    return Response(
        content=pdf, media_type='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{nombre}"'},
    )


@router.get('/{acm_id}/seguimiento')
async def leer_seguimiento(request: Request, acm_id: str) -> dict[str, Any]:
    sb = _sb(request)
    return await _seguimiento.seguimiento(sb, await _acm_o_404(sb, acm_id))


@router.post('/{acm_id}/seguimiento/actualizar')
async def actualizar_seguimiento(request: Request, acm_id: str) -> dict[str, Any]:
    """"Actualizar precios": lo mismo que el job diario, para un solo ACM."""
    sb = _sb(request)
    acm = await _acm_o_404(sb, acm_id)
    await _seguimiento.refrescar_acm(sb, acm_id)
    return await _seguimiento.seguimiento(sb, acm)
