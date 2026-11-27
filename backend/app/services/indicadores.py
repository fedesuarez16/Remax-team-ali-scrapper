"""Indicadores visuales de cada propiedad (nueva, favorita, cambio de precio…).

Dos familias, con dos fuentes distintas:

AUTOMÁTICOS — se calculan al leer, nunca se guardan:
- ``nueva`` / ``mucho_tiempo``: edad de ``timestamp_scrapeo``, que es la
  PRIMERA vez que el scraper vio la fila (el upsert es insert-ignore, nunca la
  refresca). Ojo: no es la fecha de publicación en el portal.
- ``cambio_precio``: la clave de dedup de ``properties`` incluye ``precio``,
  así que cuando un aviso cambia de precio el scraper inserta OTRA fila con el
  mismo ``url_origen``. La fila anterior más reciente con otro precio es el
  precio anterior.

MANUALES — los marca el usuario:
- vista, visitada, favorita, descartada, reservada → tabla
  ``property_indicadores`` (una fila por propiedad). Aparte de ``properties``
  a propósito: el scraper es dueño de esa tabla y la UI no debe pisarla.
- enviada → reusa ``properties.enviada_at`` (la sella "Preparar y enviar"),
  para no tener dos fuentes de verdad.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.database import chunk_for_in_filter

log = logging.getLogger(__name__)

TABLE = 'property_indicadores'

NUEVA_DIAS = 7
MUCHO_TIEMPO_DIAS = 90

MANUALES: tuple[str, ...] = ('vista', 'visitada', 'favorita', 'descartada', 'reservada')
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


def _cambio_precio(prop: dict[str, Any], historial: list[dict[str, Any]]) -> dict[str, Any] | None:
    url = prop.get('url_origen')
    precio = prop.get('precio')
    ts = _parse_ts(prop.get('timestamp_scrapeo'))
    if not url or precio is None or ts is None:
        return None

    previa: dict[str, Any] | None = None
    previa_ts: datetime | None = None
    for row in historial:
        if row.get('url_origen') != url or row.get('id') == prop.get('id'):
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


def resumir(
    prop: dict[str, Any],
    manual: dict[str, Any] | None,
    historial: list[dict[str, Any]],
    now: datetime,
) -> dict[str, Any]:
    """Todos los indicadores de UNA propiedad. Puro: sin I/O."""
    ts = _parse_ts(prop.get('timestamp_scrapeo'))
    edad = (now - ts) if ts else None
    out: dict[str, Any] = {
        'nueva': edad is not None and edad < timedelta(days=NUEVA_DIAS),
        'mucho_tiempo': edad is not None and edad > timedelta(days=MUCHO_TIEMPO_DIAS),
        'cambio_precio': _cambio_precio(prop, historial),
        'enviada': bool(prop.get('enviada_at')),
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
                sb, 'properties', 'id,url_origen,precio,moneda,timestamp_scrapeo',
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
