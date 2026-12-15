"""Copias propias de las fotos de los comparables, para el informe.

El informe (vista previa y PDF) no puede depender de que el portal siga sirviendo
cada foto: los avisos se dan de baja, los CDN rotan URLs y algunos portales
bloquean (RE/MAX devuelve 403 desde octubre de 2026). Y una foto rota no avisa:
deja un hueco en el PDF.

La primera vez que se arma un informe, las fotos que entran en cada ficha se bajan
al bucket del ACM y desde ahí se imprimen. La tabla `fotos_copias` es una caché
global por URL: la misma foto en otro ACM ya no se vuelve a bajar. Una foto que
no se pudo bajar se anota y no se reintenta por un día (no se le pega a un portal
que nos bloquea en cada vista previa), y se saca de la ficha: si el backend no la
pudo bajar, Chromium tampoco la va a poder mostrar.

Nada de esto puede tumbar el informe: ante cualquier error se usan las URLs
originales, como antes.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.services.acm_importar import BUCKET, EXT, _bajar, _cliente_http

logger = logging.getLogger(__name__)

TABLA = 'fotos_copias'
# Las que muestra la ficha del comparable en el A4 (InformeA4.tsx: slice(0, 3)).
FOTOS_POR_FICHA = 3
REINTENTO = timedelta(days=1)
_EN_PARALELO = 6


def _usadas(comp: dict[str, Any]) -> list[str]:
    fotos = comp.get('fotos_elegidas') or (comp.get('aviso') or {}).get('imagenes') or []
    return [u for u in fotos if isinstance(u, str) and u.startswith('http')][:FOTOS_POR_FICHA]


def _path(url: str, tipo: str) -> str:
    return f'comparables/{hashlib.sha256(url.encode()).hexdigest()[:40]}.{EXT[tipo]}'


async def _copiar(sb: Any, http: httpx.AsyncClient, url: str, ahora: datetime,
                  limite: asyncio.Semaphore) -> dict[str, Any]:
    fila: dict[str, Any] = {'url': url, 'copia': None, 'storage_path': None,
                            'intento_at': ahora.isoformat()}
    async with limite:
        bajada = await _bajar(http, url)
    if bajada is None:
        return fila
    contenido, tipo = bajada
    path = _path(url, tipo)
    bucket = sb.storage.from_(BUCKET)
    await bucket.upload(path, contenido, {'content-type': tipo, 'upsert': 'true'})
    return {**fila, 'copia': await bucket.get_public_url(path), 'storage_path': path}


async def resolver(sb: Any, urls: list[str], *, http: httpx.AsyncClient | None = None,
                   ahora: datetime | None = None) -> dict[str, str | None]:
    """URL original → copia propia; None si no se pudo bajar. Ausente = sin datos."""
    ahora = ahora or datetime.now(timezone.utc)
    urls = list(dict.fromkeys(urls))
    if not urls:
        return {}
    res = await sb.table(TABLA).select('*').in_('url', urls).execute()
    previas = {f['url']: f for f in res.data or []}

    def vigente(f: dict[str, Any] | None) -> bool:
        if f is None:
            return False
        if f.get('copia'):
            return True
        intento = datetime.fromisoformat(str(f.get('intento_at')))
        return ahora - intento < REINTENTO

    faltan = [u for u in urls if not vigente(previas.get(u))]
    if faltan:
        limite = asyncio.Semaphore(_EN_PARALELO)
        propio = http is None
        cliente = http or _cliente_http()
        try:
            nuevas = await asyncio.gather(*(_copiar(sb, cliente, u, ahora, limite) for u in faltan))
        finally:
            if propio:
                await cliente.aclose()
        await sb.table(TABLA).upsert(nuevas, on_conflict='url').execute()
        previas.update({f['url']: f for f in nuevas})
    return {u: previas[u].get('copia') for u in urls if u in previas}


async def aplicar(sb: Any, comps: list[dict[str, Any]], *, http: httpx.AsyncClient | None = None,
                  ahora: datetime | None = None) -> None:
    """Deja en cada comparable sólo las fotos que se van a imprimir, ya copiadas.

    Escribe `fotos_elegidas` y `aviso.imagenes` (el A4 cae en la segunda si la
    primera está vacía): una ficha sin fotos imprimibles queda sin fotos, no con
    huecos.
    """
    usadas = {id(c): _usadas(c) for c in comps}
    try:
        copias = await resolver(sb, [u for us in usadas.values() for u in us], http=http, ahora=ahora)
    except Exception as exc:  # tabla sin migrar, Storage caído…: se imprime como antes
        logger.warning('acm: no se pudieron copiar las fotos de los comparables: %s', exc)
        return
    for c in comps:
        fotos = [copias.get(u, u) for u in usadas[id(c)]]
        imprimibles = [f for f in fotos if f]
        c['fotos_elegidas'] = imprimibles
        c.setdefault('aviso', {})['imagenes'] = imprimibles
