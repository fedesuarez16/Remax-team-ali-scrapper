"""Test-first: endpoints de la pestaña Seguimiento (scraping mockeado)."""
from __future__ import annotations

from typing import Any

import pytest

from app.services import acm_seguimiento as seg
from tests.api.test_acm_informes_api import _client
from tests.services.test_acm_seguimiento import LECTURAS, _sb


@pytest.fixture
def sin_red(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    urls: list[str] = []

    async def falso(url: str, *, client: Any) -> seg.Lectura:
        urls.append(url)
        return LECTURAS[url]

    monkeypatch.setattr(seg, 'leer_aviso', falso)
    return urls


async def test_tracking_tab_shows_kpis_and_rows(sin_red: list[str]) -> None:
    sb = _sb()
    async with _client(sb) as c:
        antes = (await c.get('/acm/A/seguimiento')).json()
        despues = (await c.post('/acm/A/seguimiento/actualizar')).json()
    assert antes['kpis'] == {'bajaron': 0, 'subieron': 0, 'fuera': 0, 'sin_cambios': 5}
    assert antes['consultado_at'] is None
    assert despues['kpis'] == {'bajaron': 1, 'subieron': 1, 'fuera': 1, 'sin_cambios': 2}
    assert despues['consultado_at'] is not None
    assert len(despues['filas']) == 5
    assert len(sin_red) == 5


async def test_alerts_endpoint_lists_drops(sin_red: list[str]) -> None:
    sb = _sb()
    async with _client(sb) as c:
        await c.post('/acm/A/seguimiento/actualizar')
        alertas = (await c.get('/acm/alertas')).json()
    assert [a['acm_id'] for a in alertas] == ['A']
    assert alertas[0]['bajaron'][0]['pct'] == -10.0


async def test_unknown_acm_is_404(sin_red: list[str]) -> None:
    async with _client(_sb()) as c:
        assert (await c.get('/acm/zzz/seguimiento')).status_code == 404
        assert (await c.post('/acm/zzz/seguimiento/actualizar')).status_code == 404
