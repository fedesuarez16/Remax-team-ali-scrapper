"""Importar la propiedad a tasar desde el link de una publicación.

La lectura es la del repo (`import_property_from_url`, la misma de Ficha
Propio y del ACM rápido): cualquier portal, con su escalera de fetch, el
extractor y la galería completa del portal. Acá sólo se traduce esa propiedad
a los campos del ACM y se copian las fotos al Storage del ACM.

## No pisar lo que el usuario cargó

`acms` no guarda qué campo tocó el usuario, así que la regla es por valor:
- campo vacío → se completa;
- mismo valor → nada;
- valor distinto → NO se toca: vuelve como conflicto, con el patch listo para
  aplicarlo si el usuario elige "Usar el de la publicación".
Los campos con default (tipología, operación, los tildes) no se distinguen de
"vacío"; se completan sólo si el ACM todavía no tiene nada de la propiedad.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
import uuid
from typing import Any
from urllib.parse import urlparse

import httpx

from app.services import importer, llm_costs
from app.services.acm import _ubicar_sujeto
from app.services.acm_informes import limpiar_patch

logger = logging.getLogger(__name__)

BUCKET = 'acm-fotos'
MAX_FOTOS = 12
MAX_FOTO_BYTES = 10 * 1024 * 1024
EXT = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/gif': 'gif'}

NO_PUDIMOS = 'No pudimos leer esa publicación. Probá con otro link o cargala a mano.'
NO_ES_PUBLICACION = (
    'Ese link no es de una publicación inmobiliaria. Pegá el de Zonaprop, Argenprop, '
    'MercadoLibre, RE/MAX o la web de la inmobiliaria.'
)
LINK_INCOMPLETO = 'Pegá el link completo de la publicación (empieza con https://).'

# Sitios que nunca son la ficha de una propiedad: ni se intenta leerlos (cada
# intento cuesta una llamada al extractor y varios segundos).
#
# Se comparan por DOMINIO (el host o un subdominio suyo), nunca por substring:
# `x.com` como substring está adentro de `remax.com.ar`, y el ACM rechazaba
# todo link de RE/MAX como "no es una publicación".
_NO_PORTALES = (
    'instagram.com', 'facebook.com', 'fb.com', 'wa.me', 'whatsapp.com', 'youtube.com',
    'youtu.be', 'tiktok.com', 'twitter.com', 'x.com', 'goo.gl',
)


def _es_no_portal(host: str) -> bool:
    host = host.split(':')[0].removeprefix('www.')
    if host.startswith('maps.google.'):
        return True
    return any(host == d or host.endswith('.' + d) for d in _NO_PORTALES)

# Etiquetas de la pantalla, para el aviso de conflictos.
ETIQUETAS = {
    'direccion': 'Dirección', 'operacion': 'Operación', 'tipo_propiedad': 'Tipología',
    'm2_cubiertos': 'Sup. cubierta', 'm2_semicubiertos': 'Semicubierta',
    'm2_descubiertos': 'Descubierta', 'm2_terreno': 'Terreno', 'ambientes': 'Ambientes',
    'dormitorios': 'Dormitorios', 'banos': 'Baños', 'toilettes': 'Toilettes',
    'cocheras': 'Cocheras', 'antiguedad': 'Antigüedad', 'es_ph': 'Casa tipo PH',
    'jardin': 'Jardín', 'piscina': 'Piscina', 'descripcion': 'Descripción',
}
_CON_DEFAULT = {'operacion': 'venta', 'tipo_propiedad': 'casa', 'es_ph': False,
                'jardin': False, 'piscina': False}
_PROPIEDAD = tuple(ETIQUETAS)
# Sin el desglose, el m² total de un departamento es (casi) su cubierta; el de
# una casa incluye patio y terreno, y tomarlo como cubierta inflaría la tasación.
_TOTAL_ES_CUBIERTA = {'departamento', 'ph', 'oficina', 'local'}


class ImportarError(Exception):
    def __init__(self, mensaje: str, status: int = 422) -> None:
        super().__init__(mensaje)
        self.mensaje, self.status = mensaje, status


# ── traducción pura ──────────────────────────────────────────────────────────

def _entero(v: Any) -> int | None:
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _m2(v: Any) -> float | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def limpiar_texto(texto: str) -> str:
    """Texto plano: algunos portales mandan la descripción con su HTML
    (`<span class='descripcionDatosAnunciante'>…`) y entidades (`&#xae;`)."""
    t = re.sub(r'<br\s*/?>|</p>|</div>|</li>', '\n', texto, flags=re.I)
    t = re.sub(r'<[^>]+>', ' ', t)
    t = html.unescape(t)
    t = re.sub(r'[ \t\u00a0]+', ' ', t)
    t = re.sub(r' *\n *', '\n', t)
    t = re.sub(r'\n{3,}', '\n\n', t)
    return t.strip()


def _tiene(amenities: list[str], *palabras: str) -> bool:
    texto = ' '.join(amenities).lower()
    return any(p in texto for p in palabras)


def propuesta(prop: dict[str, Any]) -> dict[str, Any]:
    """Fila de `properties` → campos del ACM. Sólo lo que la publicación dice."""
    tipo = prop.get('tipo_propiedad')
    out: dict[str, Any] = {}
    if prop.get('tipo_operacion') in ('venta', 'alquiler'):
        out['operacion'] = prop['tipo_operacion']
    if tipo in ('departamento', 'casa', 'ph', 'local', 'oficina', 'terreno'):
        out['tipo_propiedad'] = tipo
    cubierta = _m2(prop.get('m2_cubiertos'))
    if cubierta is None and tipo in _TOTAL_ES_CUBIERTA:
        cubierta = _m2(prop.get('m2_total'))
    campos = {'m2_cubiertos': cubierta,
              **{k: _m2(prop.get(k)) for k in ('m2_semicubiertos', 'm2_descubiertos', 'm2_terreno')},
              **{k: _entero(prop.get(k)) for k in
                 ('ambientes', 'dormitorios', 'banos', 'toilettes', 'cocheras', 'antiguedad')}}
    out.update({k: v for k, v in campos.items() if v is not None})
    amenities = [str(a) for a in prop.get('amenities') or []]
    if _tiene(amenities, 'jard', 'parque'):
        out['jardin'] = True
    if _tiene(amenities, 'pileta', 'piscina'):
        out['piscina'] = True
    descripcion = limpiar_texto(str(prop.get('descripcion') or ''))
    if descripcion:
        out['descripcion'] = descripcion
    if (prop.get('direccion') or '').strip():
        out['direccion'] = prop['direccion'].strip()
    return out


def _vacio(acm: dict[str, Any], campo: str) -> bool:
    v = acm.get(campo)
    return v is None or (isinstance(v, str) and not v.strip())


def _sin_datos(acm: dict[str, Any]) -> bool:
    """El ACM todavía no tiene nada de la propiedad (recién creado)."""
    return all(
        acm.get(c) == _CON_DEFAULT[c] if c in _CON_DEFAULT else _vacio(acm, c)
        for c in _PROPIEDAD
    )


def _igual(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return float(a) == float(b)
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    return bool(a == b)


def fusionar(acm: dict[str, Any], nuevo: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(lo que se aplica ya, los conflictos para preguntar)."""
    fresco = _sin_datos(acm)
    aplicar: dict[str, Any] = {}
    conflictos: list[dict[str, Any]] = []
    for campo, valor in nuevo.items():
        if campo in ('lat', 'lng'):
            continue
        actual = acm.get(campo)
        patch = {campo: valor}
        if campo == 'direccion':
            patch.update({k: nuevo[k] for k in ('lat', 'lng') if k in nuevo})
        if fresco or _vacio(acm, campo):
            aplicar.update(patch)
        elif not _igual(actual, valor):
            conflictos.append({'campo': campo, 'etiqueta': ETIQUETAS.get(campo, campo),
                               'actual': actual, 'nuevo': valor, 'patch': patch})
    return aplicar, conflictos


def _zona(direccion: str) -> str:
    """"Calle 476 1500, City Bell, La Plata" → "City Bell, La Plata" (título por defecto)."""
    partes = [p.strip() for p in direccion.split(',') if p.strip()]
    return ', '.join(partes[1:]) if len(partes) > 1 else direccion


# ── lectura ──────────────────────────────────────────────────────────────────

def _validar_url(url: str) -> str:
    url = (url or '').strip()
    partes = urlparse(url)
    if partes.scheme not in ('http', 'https') or '.' not in partes.netloc or ' ' in url:
        raise ImportarError(LINK_INCOMPLETO, 400)
    if _es_no_portal(partes.netloc.lower()):
        raise ImportarError(NO_ES_PUBLICACION)
    return url


async def _ubicar(prop: dict[str, Any]) -> tuple[float, float] | None:
    return await _ubicar_sujeto(prop)


async def _leer(sb: Any, url: str) -> dict[str, Any]:
    try:
        r = await importer.import_property_from_url(sb, url)
    except ValueError as exc:
        raise ImportarError(LINK_INCOMPLETO, 400) from exc
    except Exception as exc:
        # Caída (404/410), bloqueada, sin contenido o sin propiedad: para el
        # usuario es lo mismo, no pudimos leerla. El detalle queda en el log.
        logger.info('acm importar %s: %s', url, exc)
        raise ImportarError(NO_PUDIMOS) from exc
    prop = dict(r['property'])
    if not r.get('created') and _incompleta(prop):
        prop = await _completar(sb, url, prop)
    return prop


def _incompleta(prop: dict[str, Any]) -> bool:
    """Una fila ya guardada (de un scrapeo de listado) suele venir sin el
    detalle de la ficha: sin dormitorios o sin superficie no sirve para tasar."""
    sin_m2 = prop.get('m2_cubiertos') is None and prop.get('m2_total') is None
    return prop.get('dormitorios') is None or sin_m2 or prop.get('tipo_propiedad') in (None, 'otro')


# Clave del extractor → columna de `properties`.
_DEL_EXTRACTOR = {'m2': 'm2_total', 'tipo_operacion': 'tipo_operacion'}


async def _completar(sb: Any, url: str, prop: dict[str, Any]) -> dict[str, Any]:
    """Vuelve a leer la ficha con el MISMO fetch y extractor del import y llena
    sólo los huecos de la fila guardada. Si falla, queda lo que había."""
    try:
        texto, imagenes = await importer._fetch_page(url)
        datos, usage = await importer._extract_llm(url, texto)
        await llm_costs.record_llm_usage(sb, scope=llm_costs.SCOPE_FICHA_PROPIO,
                                         model=importer.MODEL, usage=usage, url=url)
    except Exception as exc:
        logger.info('acm importar %s: no se pudo releer la ficha: %s', url, exc)
        return prop
    out = dict(prop)
    for clave, valor in (datos or {}).items():
        col = _DEL_EXTRACTOR.get(clave, clave)
        if valor in (None, '', []) or clave == 'encontrada':
            continue
        if out.get(col) in (None, '', [], 'otro'):
            out[col] = valor
    if len(imagenes) > len(out.get('imagenes') or []):
        out['imagenes'] = imagenes
    return out


# ── fotos ────────────────────────────────────────────────────────────────────

async def guardar_foto(sb: Any, acm_id: str, contenido: bytes, tipo: str,
                       fotos: list[dict[str, Any]]) -> dict[str, Any]:
    """Sube una imagen al Storage del ACM y la registra al final de la grilla."""
    path = f'{acm_id}/{uuid.uuid4().hex}.{EXT[tipo]}'
    bucket = sb.storage.from_(BUCKET)
    await bucket.upload(path, contenido, {'content-type': tipo, 'upsert': 'false'})
    url = await bucket.get_public_url(path)
    fila = {
        'acm_id': acm_id, 'url': url, 'storage_path': path,
        'posicion': max((f['posicion'] for f in fotos), default=-1) + 1,
        'es_portada': not any(f.get('es_portada') for f in fotos),
    }
    res = await sb.table('acm_fotos').insert(fila).execute()
    return dict(res.data[0])


async def _bajar(http: httpx.AsyncClient, url: str) -> tuple[bytes, str] | None:
    try:
        resp = await http.get(url)
    except httpx.HTTPError:
        return None
    tipo = (resp.headers.get('content-type') or '').split(';')[0].strip().lower()
    if resp.status_code != 200 or tipo not in EXT or not resp.content:
        return None
    if len(resp.content) > MAX_FOTO_BYTES:
        return None
    return resp.content, tipo


async def _copiar_fotos(sb: Any, acm_id: str, urls: list[str], http: httpx.AsyncClient) -> dict[str, int]:
    res = await sb.table('acm_fotos').select('*').eq('acm_id', acm_id).order('posicion').execute()
    fotos = list(res.data or [])
    libres = MAX_FOTOS - len(fotos)
    copiadas = omitidas = 0
    pendientes = [u for u in dict.fromkeys(urls) if isinstance(u, str) and u.startswith('http')]
    # Se baja de a tandas del tamaño de lo que falta: si una falla, entra la siguiente.
    while libres > 0 and pendientes:
        tanda, pendientes = pendientes[:libres], pendientes[libres:]
        bajadas = await asyncio.gather(*(_bajar(http, u) for u in tanda))
        for b in bajadas:
            if b is None:
                omitidas += 1
                continue
            fotos.append(await guardar_foto(sb, acm_id, b[0], b[1], fotos))
            copiadas += 1
            libres -= 1
    return {'copiadas': copiadas, 'omitidas': omitidas}


def _cliente_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=15, follow_redirects=True,
        headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
                               '(KHTML, like Gecko) Chrome/120 Safari/537.36'},
    )


# ── caso de uso ──────────────────────────────────────────────────────────────

async def importar(sb: Any, acm: dict[str, Any], url: str, *,
                   http: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Completa el ACM con la publicación. Devuelve {aplicados, conflictos, fotos}.

    Lanza `ImportarError` con un mensaje para mostrar tal cual."""
    url = _validar_url(url)
    prop = await _leer(sb, url)
    nuevo = propuesta(prop)
    # La ubicación es dirección + punto en el mapa. Un texto que no se puede
    # ubicar ("Depto en venta en 59 casi 8") no se guarda como dirección: vuelve
    # como sugerencia para buscarla en el buscador de Ubicación.
    sugerida = nuevo.pop('direccion', None)
    if sugerida:
        punto = await _ubicar(prop)
        if punto:
            nuevo['direccion'], nuevo['lat'], nuevo['lng'] = sugerida, punto[0], punto[1]
            sugerida = None

    aplicar, conflictos = fusionar(acm, nuevo)
    if aplicar.get('direccion') and _vacio(acm, 'titulo'):
        aplicar['titulo'] = _zona(aplicar['direccion'])
    patch = limpiar_patch({**aplicar, 'url_origen': url})
    await sb.table('acms').update(patch).eq('id', acm['id']).execute()

    # Re-importar el mismo link no duplica la galería.
    fotos = {'copiadas': 0, 'omitidas': 0}
    if acm.get('url_origen') != url:
        if http is None:
            async with _cliente_http() as cliente:
                fotos = await _copiar_fotos(sb, acm['id'], prop.get('imagenes') or [], cliente)
        else:
            fotos = await _copiar_fotos(sb, acm['id'], prop.get('imagenes') or [], http)
    return {'aplicados': sorted(k for k in aplicar if k in ETIQUETAS), 'conflictos': conflictos,
            'fotos': fotos, 'direccion_sugerida': sugerida}
