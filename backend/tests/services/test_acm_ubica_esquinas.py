"""El ACM ubica propiedades de La Plata escritas como cruce de calles.

Caso real (WhatsApp, 2026-12-15): un aviso de Zonaprop sin punto en el mapa y con
dirección "5 e/ 45 y 46, La Plata". El geocoder la rechazaba (no tiene altura) y
el copiloto no podía buscar comparables por más que el usuario la reescribiera.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.services import acm


@pytest.fixture
def sin_red(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    vistos: list[str] = []

    async def fake_resolve(row: dict[str, Any], *, address: str | None, **_kw: Any) -> None:
        vistos.append(address or '')
        return None

    monkeypatch.setattr(acm, 'resolve_property_coordinates', fake_resolve)
    return vistos


async def test_corner_without_house_number_is_located(sin_red: list[str]) -> None:
    p = await acm._ubicar_sujeto({'direccion': '5 e/ 45 y 46, La Plata'})
    assert p == pytest.approx((-34.9101, -57.9515), abs=1e-3)


async def test_published_point_still_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_resolve(*_a: Any, **_kw: Any) -> tuple[float, float]:
        return (-34.90, -57.95)

    monkeypatch.setattr(acm, 'resolve_property_coordinates', fake_resolve)
    assert await acm._ubicar_sujeto({'direccion': '5 y 45, La Plata'}) == (-34.90, -57.95)


async def test_unknown_address_stays_unlocated(sin_red: list[str]) -> None:
    assert await acm._ubicar_sujeto({'direccion': 'Calle Falsa 123, Springfield'}) is None
