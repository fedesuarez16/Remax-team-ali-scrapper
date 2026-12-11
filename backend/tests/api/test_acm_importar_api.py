"""Test-first: POST /acm/{id}/importar (red mockeada)."""
from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.services import acm_importar as imp
from tests.api.test_acm_informes_api import _client
from tests.services.test_acm_importar import URL, _http_fotos, _sb, portal  # noqa: F401


@pytest.fixture(autouse=True)
def sin_red_de_fotos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(imp, '_cliente_http', _http_fotos)


async def test_import_returns_the_updated_report(portal: dict[str, Any]) -> None:  # noqa: F811
    async with _client(_sb()) as c:
        res = await c.post('/acm/A/importar', json={'url': URL})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body['acm']['dormitorios'] == 3 and len(body['acm']['fotos']) == 12
    assert body['conflictos'] == [] and 'dormitorios' in body['aplicados']


async def test_dead_listing_is_a_422_with_a_clear_message(portal: dict[str, Any]) -> None:  # noqa: F811
    portal['pagina'] = httpx.HTTPStatusError('410', request=httpx.Request('GET', URL),
                                             response=httpx.Response(410))
    async with _client(_sb()) as c:
        res = await c.post('/acm/A/importar', json={'url': URL})
    assert res.status_code == 422
    assert res.json()['detail'] == 'No pudimos leer esa publicación. Probá con otro link o cargala a mano.'


async def test_unsupported_site_and_bad_link(portal: dict[str, Any]) -> None:  # noqa: F811
    async with _client(_sb()) as c:
        social = await c.post('/acm/A/importar', json={'url': 'https://www.facebook.com/marketplace/item/1'})
        roto = await c.post('/acm/A/importar', json={'url': 'casa en city bell'})
        nada = await c.post('/acm/zzz/importar', json={'url': URL})
    assert social.status_code == 422 and 'no es de una publicación' in social.json()['detail']
    assert roto.status_code == 400
    assert nada.status_code == 404
