"""Test-first: "zona 48 y 1" → un punto y un círculo de 600 m alrededor.

Feedback del cliente: buscar "en la zona de 48 y 1" traía todo el casco de La
Plata; Mirando trae ~20 avisos a menos de 5 cuadras.
"""
from __future__ import annotations

import math

from app.services.referencia import RADIO_REFERENCIA_M, circulo, ubicar_referencia

ESQ_1_Y_48 = (-34.908141, -57.945095)


def _metros(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def test_default_radius_is_about_five_blocks() -> None:
    assert RADIO_REFERENCIA_M == 600


def test_circle_vertices_are_at_the_radius() -> None:
    poligono = circulo(ESQ_1_Y_48, RADIO_REFERENCIA_M)
    assert len(poligono) >= 16
    for lat, lng in poligono:
        assert abs(_metros(ESQ_1_Y_48, (lat, lng)) - 600) < 6


async def test_corner_is_located_offline() -> None:
    async def _no_llamar(_texto: str) -> None:
        raise AssertionError('una esquina no pasa por el geocoder')

    for texto in ('48 y 1', 'calle 48 y 1', '1 y 48'):
        punto = await ubicar_referencia(texto, ['La Plata, La Plata'], geocodificar=_no_llamar)
        assert punto == ESQ_1_Y_48


async def test_address_with_number_falls_back_to_the_geocoder() -> None:
    pedidos: list[str] = []

    async def _geo(texto: str) -> tuple[float, float]:
        pedidos.append(texto)
        return (-34.92, -57.95)

    punto = await ubicar_referencia('Calle 7 1234', ['La Plata, La Plata'], geocodificar=_geo)
    assert punto == (-34.92, -57.95)
    assert pedidos == ['Calle 7 1234, La Plata, La Plata']


async def test_unknown_reference_gives_none() -> None:
    async def _geo(_texto: str) -> None:
        return None

    assert await ubicar_referencia('la plaza', ['La Plata'], geocodificar=_geo) is None


async def test_geocoder_failure_gives_none() -> None:
    async def _geo(_texto: str) -> None:
        raise RuntimeError('nominatim caído')

    assert await ubicar_referencia('Calle 7 1234', ['La Plata'], geocodificar=_geo) is None


async def test_blank_reference_gives_none() -> None:
    assert await ubicar_referencia('  ', ['La Plata']) is None
