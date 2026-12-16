"""Indicadores visuales de cada propiedad (nueva, favorita, cambio de precio…).

Dos familias, con dos fuentes distintas:

AUTOMÁTICOS — se calculan al leer, nunca se guardan:
- ``nueva`` / ``mucho_tiempo``: edad del ``timestamp_scrapeo`` MÁS VIEJO entre
  las filas de la misma publicación — la primera vez que el scraper vio el
  aviso. Ojo: no es la fecha de publicación en el portal.
- ``cambio_precio``: la clave de dedup de ``properties`` incluye ``precio``,
  así que cuando un aviso cambia de precio el scraper inserta OTRA fila con el
  mismo ``url_origen``. La fila anterior más reciente con otro precio es el
  precio anterior.
- ``scrapeada``: la fuente no es ``manual`` (no la cargó el agente).
- ``apto_credito`` / ``en_pozo`` / ``exclusiva``: frases del título o la
  descripción; ``apto_credito`` también del destacado "Apto crédito" de la ficha.

MANUALES — los marca el usuario:
- vista, visitada, favorita, descartada, reservada, destacada, negociacion,
  vendida, exclusiva_remax → tabla
  ``property_indicadores`` (una fila por propiedad). Aparte de ``properties``
  a propósito: el scraper es dueño de esa tabla y la UI no debe pisarla.
- enviada → reusa ``properties.enviada_at`` (la sella "Preparar y enviar"),
  para no tener dos fuentes de verdad.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.database import chunk_for_in_filter

log = logging.getLogger(__name__)

TABLE = 'property_indicadores'

# Fuentes cuya `url_origen` NO identifica un aviso: googlemaps guarda la página
# de la inmobiliaria (medido: una URL con casa, depto y PH a la vez) e
# instagram el post (un carrusel puede traer varias unidades).
URL_NO_IDENTIFICA: frozenset[str] = frozenset({'googlemaps', 'instagram'})

NUEVA_DIAS = 7
MUCHO_TIEMPO_DIAS = 90

MANUALES: tuple[str, ...] = (
    'vista', 'visitada', 'favorita', 'descartada', 'reservada',
    'destacada', 'negociacion', 'vendida', 'exclusiva_remax',
)

# Etiquetas que salen del texto del aviso. Frases, no palabras sueltas:
# "exclusivo/a" solo describe barrios ("zona exclusiva") la mayoría de las veces.
_APTO_CREDITO = re.compile(r'\bapto\s*(?:a\s*)?cr[eé]dito', re.I)
_NO_APTO_CREDITO = re.compile(r'\bno\s+(?:es\s+)?apto\s*(?:a\s*)?cr[eé]dito', re.I)
_EN_POZO = re.compile(r'\b(?:en pozo|desde el pozo|pre-?venta)\b', re.I)
_EXCLUSIVA = re.compile(
    r'\b(?:(?:con|en) exclusividad|exclusividad (?:de|con|a|para)|en exclusiva|venta exclusiva'
    r'|exclusivo de (?:la |nuestra )?inmobiliaria)\b',
    re.I,
)
# Editables desde la UI: los manuales de la tabla + `enviada` (enviada_at).
EDITABLES: frozenset[str] = frozenset((*MANUALES, 'enviada'))


def _parse_ts(raw: Any) -> datetime | None:
    if not raw:
        return None
    if isinstance(raw, datetime):
        dt = raw
    else:
        try:
            dt = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def misma_publicacion(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """¿Son dos filas del mismo aviso? Misma URL y misma operación, salvo en
    las fuentes donde la URL agrupa varios avisos. Es la misma regla que usa el
    trigger `properties_marcar_reemplazadas` en la base."""
    url = a.get('url_origen')
    return bool(
        url
        and url == b.get('url_origen')
        and a.get('tipo_operacion') == b.get('tipo_operacion')
        and a.get('fuente') not in URL_NO_IDENTIFICA
        and b.get('fuente') not in URL_NO_IDENTIFICA
        and _mismo_portal_id(a, b)
    )


def _mismo_portal_id(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """RE/MAX reutiliza URLs: con el id del aviso en las DOS filas, manda el
    id. Si a alguna le falta (filas de antes de `portal_id`), rige la URL,
    para no partir el historial de precio que ya existía."""
    ida, idb = a.get('portal_id'), b.get('portal_id')
    return not ida or not idb or ida == idb


def _cambio_precio(prop: dict[str, Any], historial: list[dict[str, Any]]) -> dict[str, Any] | None:
    precio = prop.get('precio')
    ts = _parse_ts(prop.get('timestamp_scrapeo'))
    if precio is None or ts is None:
        return None

    previa: dict[str, Any] | None = None
    previa_ts: datetime | None = None
    for row in historial:
        if row.get('id') == prop.get('id') or not misma_publicacion(prop, row):
            continue
        row_ts = _parse_ts(row.get('timestamp_scrapeo'))
        otro = row.get('precio')
        if row_ts is None or row_ts >= ts or otro is None:
            continue
        if float(otro) == float(precio) and row.get('moneda') == prop.get('moneda'):
            continue
        if previa_ts is None or row_ts > previa_ts:
            previa, previa_ts = row, row_ts
    if previa is None:
        return None

    anterior = previa['precio']
    direccion: str | None = None
    if previa.get('moneda') == prop.get('moneda'):
        direccion = 'baja' if float(precio) < float(anterior) else 'sube'
    return {'precio_anterior': anterior, 'moneda': previa.get('moneda'), 'direccion': direccion}


def _texto(prop: dict[str, Any]) -> str:
    return f"{prop.get('titulo') or ''} {prop.get('descripcion') or ''}"


def _destacado(prop: dict[str, Any], label: str) -> str | None:
    """Valor de un destacado de la ficha (``[{label, value}]``), sin importar mayúsculas."""
    for d in prop.get('destacados') or []:
        if isinstance(d, dict) and str(d.get('label') or '').strip().lower() == label:
            return str(d.get('value') or '').strip().lower()
    return None


def _apto_credito(prop: dict[str, Any]) -> bool:
    ficha = _destacado(prop, 'apto crédito')
    if ficha is not None:
        return ficha.startswith('s')
    texto = _texto(prop)
    return bool(_APTO_CREDITO.search(texto)) and not _NO_APTO_CREDITO.search(texto)


def resumir(
    prop: dict[str, Any],
    manual: dict[str, Any] | None,
    historial: list[dict[str, Any]],
    now: datetime,
) -> dict[str, Any]:
    """Todos los indicadores de UNA propiedad. Puro: sin I/O."""
    vistas = [
        t for t in (
            _parse_ts(r.get('timestamp_scrapeo'))
            for r in [prop, *(r for r in historial if misma_publicacion(prop, r))]
        )
        if t is not None
    ]
    edad = (now - min(vistas)) if vistas else None
    out: dict[str, Any] = {
        'nueva': edad is not None and edad < timedelta(days=NUEVA_DIAS),
        'mucho_tiempo': edad is not None and edad > timedelta(days=MUCHO_TIEMPO_DIAS),
        'cambio_precio': _cambio_precio(prop, historial),
        'enviada': bool(prop.get('enviada_at')),
        'scrapeada': bool(prop.get('fuente')) and prop.get('fuente') != 'manual',
        'apto_credito': _apto_credito(prop),
        'en_pozo': bool(_EN_POZO.search(_texto(prop))),
        'exclusiva': bool(_EXCLUSIVA.search(_texto(prop))),
    }
    for key in MANUALES:
        out[key] = bool((manual or {}).get(key))
    return out


async def _select_in(sb: Any, table: str, cols: str, column: str, values: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for chunk in chunk_for_in_filter(values):
        res = await sb.table(table).select(cols).in_(column, chunk).execute()
        rows.extend(res.data or [])
    return rows


async def adjuntar(sb: Any, props: list[dict[str, Any]], now: datetime | None = None) -> None:
    """Agrega ``indicadores`` a cada propiedad, in place.

    Dos lecturas por página (manuales + historial de precio por URL). Si alguna
    falla — p. ej. la migración todavía no está aplicada — se loguea y se
    siguen mostrando los automáticos que se puedan: un indicador faltante nunca
    debe tirar el listado.
    """
    if sb is None or not props:
        return
    now = now or datetime.now(timezone.utc)

    ids = list(dict.fromkeys(str(p['id']) for p in props if p.get('id')))
    urls = list(dict.fromkeys(p['url_origen'] for p in props if p.get('url_origen')))

    manuales: dict[str, dict[str, Any]] = {}
    if ids:
        try:
            for row in await _select_in(sb, TABLE, '*', 'property_id', ids):
                manuales[str(row.get('property_id'))] = row
        except Exception as exc:
            log.warning('property_indicadores no disponible (%s)', exc)

    historial: list[dict[str, Any]] = []
    if urls:
        try:
            historial = await _select_in(
                sb, 'properties',
                'id,fuente,url_origen,portal_id,tipo_operacion,precio,moneda,timestamp_scrapeo',
                'url_origen', urls,
            )
        except Exception as exc:
            log.warning('historial de precios no disponible (%s)', exc)

    por_url: dict[str, list[dict[str, Any]]] = {}
    for row in historial:
        por_url.setdefault(row.get('url_origen') or '', []).append(row)

    for p in props:
        p['indicadores'] = resumir(
            p,
            manuales.get(str(p.get('id'))),
            por_url.get(p.get('url_origen') or '', []),
            now,
        )


async def ids_misma_publicacion(sb: Any, prop: dict[str, Any]) -> list[str]:
    """Ids de todas las filas del mismo aviso que `prop`, incluida ella.

    Los indicadores manuales y `enviada` son del AVISO, no de una fila: se
    escriben en todas para que la ficha vieja y la vigente digan lo mismo.
    """
    own = str(prop['id'])
    url = prop.get('url_origen')
    if not url or prop.get('fuente') in URL_NO_IDENTIFICA:
        return [own]
    res = await (
        sb.table('properties')
        .select('id,fuente,url_origen,portal_id,tipo_operacion')
        .eq('url_origen', url)
        .eq('tipo_operacion', prop.get('tipo_operacion'))
        .execute()
    )
    ids = [str(r['id']) for r in (res.data or []) if misma_publicacion(prop, r)]
    return list(dict.fromkeys([own, *ids]))
