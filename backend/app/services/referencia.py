"""Punto de referencia de una búsqueda: "zona 48 y 1" → un círculo de 600 m.

El buscador sólo entendía zonas de barrio o ciudad, así que "zona calle 48 y 1"
buscaba todo el casco de La Plata. Ubicamos la esquina (tabla local, sin red) o
la dirección (geocoder) y la convertimos en un polígono: el job lo guarda como
si el usuario lo hubiera dibujado y el resto del flujo ya sabe clasificar
dentro / fuera.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Awaitable, Callable

import httpx

from app.services.esquinas import ubicar_esquina
from app.services.geocode import geocode

logger = logging.getLogger(__name__)

RADIO_REFERENCIA_M = 600  # unas 5 cuadras
_VERTICES = 32
_RADIO_TIERRA_M = 6_371_000.0

LatLng = tuple[float, float]
Geocodificar = Callable[[str], Awaitable[LatLng | None]]


def circulo(centro: LatLng, radio_m: float, vertices: int = _VERTICES) -> list[list[float]]:
    """Polígono `[lat, lng]` (el formato de `scraping_jobs.polygon`) alrededor del centro."""
    lat0, lng0 = math.radians(centro[0]), math.radians(centro[1])
    d = radio_m / _RADIO_TIERRA_M
    puntos = []
    for i in range(vertices):
        rumbo = 2 * math.pi * i / vertices
        lat = math.asin(math.sin(lat0) * math.cos(d)
                        + math.cos(lat0) * math.sin(d) * math.cos(rumbo))
        lng = lng0 + math.atan2(math.sin(rumbo) * math.sin(d) * math.cos(lat0),
                                math.cos(d) - math.sin(lat0) * math.sin(lat))
        puntos.append([round(math.degrees(lat), 6), round(math.degrees(lng), 6)])
    return puntos


async def _geocodificar(texto: str) -> LatLng | None:
    async with httpx.AsyncClient() as client:
        return await geocode(texto, client=client)


async def ubicar_referencia(
    texto: str, zonas: list[str], *, geocodificar: Geocodificar | None = None,
) -> LatLng | None:
    """Esquina o dirección → (lat, lng). None si no se puede ubicar con certeza.

    La zona pedida completa la referencia ("48 y 1" → "48 y 1, La Plata, La
    Plata"): sin ella una esquina numerada existe en medio Gran La Plata.
    """
    texto = texto.strip()
    if not texto:
        return None
    completo = f'{texto}, {zonas[0]}' if zonas and ',' not in texto else texto
    punto = ubicar_esquina(completo)
    if punto is not None:
        return punto
    try:
        return await (geocodificar or _geocodificar)(completo)
    except Exception as exc:  # geocoder caído o con rate limit: se busca sin radio
        logger.warning('referencia: no se pudo ubicar %r: %s', completo, exc)
        return None
