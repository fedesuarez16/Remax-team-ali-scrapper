"""Test-first: datos de impresión, token para la ruta /print y descarga del PDF."""
from __future__ import annotations

from typing import Any

import pytest

from app.services import acm_fotos_copias, acm_pdf
from tests.api.test_acm_informe_api import PARAMS, _con_elegidos, _sb
from tests.api.test_acm_informes_api import _client


async def test_print_data_has_everything_the_a4_route_needs() -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        await c.patch(f'/acm/{acm_id}/comparables/c1/ficha',
                      json={'overrides': {'barrio': 'Centro', 'precio': 190000}})
        res = await c.get(f'/acm/{acm_id}/impresion')
    body = res.json()
    assert res.status_code == 200
    assert body['acm']['id'] == acm_id
    assert {'color', 'tipografia', 'info_ficha', 'portada'} <= set(body['ajustes'])
    assert body['fotos'] == []
    comps = body['informe']['comparables']
    assert [x['numero'] for x in comps] == [1, 2]
    assert comps[0]['datos']['barrio'] == 'Centro'           # overrides de la Ficha
    assert comps[0]['datos']['precio'] == 190000
    assert comps[0]['aviso']['distancia_m'] is not None       # distancia a la propiedad
    assert 'amenities' in comps[0]['aviso']
    assert body['informe']['valuacion']['en_pdf'] is False


async def test_print_data_uses_our_copies_of_the_comparable_photos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # El PDF salía con huecos: el CDN de RE/MAX devuelve 403 y Chromium no podía
    # cargar las fotos. La ruta A4 recibe las copias del bucket.
    async def copiar(_sb: Any, comps: list[dict[str, Any]], **_kw: Any) -> None:
        for c in comps:
            c['fotos_elegidas'] = [f'https://cdn.test/copia-{c["property_id"]}.jpg']

    monkeypatch.setattr(acm_fotos_copias, 'aplicar', copiar)
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        body = (await c.get(f'/acm/{acm_id}/impresion')).json()
    assert body['informe']['comparables'][0]['fotos_elegidas'] == ['https://cdn.test/copia-c1.jpg']


async def test_print_data_says_if_suggested_price_goes_in_the_pdf() -> None:
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        await c.put(f'/acm/{acm_id}/valuacion', json={'params': PARAMS, 'en_pdf': True})
        body = (await c.get(f'/acm/{acm_id}/impresion')).json()
    assert body['informe']['valuacion']['en_pdf'] is True
    assert body['informe']['resultado']['valor'] == 116000


async def test_print_token_endpoint_validates_the_signed_token() -> None:
    t = acm_pdf.firmar('abc')
    async with _client(_sb()) as c:
        ok = await c.get('/acm/print-token', params={'t': t})
        malo = await c.get('/acm/print-token', params={'t': t + 'x'})
    assert ok.status_code == 200 and ok.json() == {'acm_id': 'abc'}
    assert malo.status_code == 401


async def test_pdf_download_renders_the_print_route_with_a_valid_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    urls: list[str] = []

    async def falso(url: str) -> bytes:
        urls.append(url)
        return b'%PDF-1.7 falso'

    monkeypatch.setattr(acm_pdf, 'renderizar', falso)
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        res = await c.post(f'/acm/{acm_id}/pdf')

    assert res.status_code == 200
    assert res.headers['content-type'] == 'application/pdf'
    assert 'attachment' in res.headers['content-disposition']
    assert res.content == b'%PDF-1.7 falso'
    assert f'/acm/{acm_id}/print?t=' in urls[0]
    assert acm_pdf.verificar(urls[0].split('t=')[1]) == acm_id


async def test_pdf_without_comparables_is_422(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.api.test_acm_informes_api import _nuevo

    async def falso(_url: str) -> bytes:
        raise AssertionError('no debería renderizar')

    monkeypatch.setattr(acm_pdf, 'renderizar', falso)
    async with _client(_sb()) as c:
        acm_id = await _nuevo(c)
        res = await c.post(f'/acm/{acm_id}/pdf')
    assert res.status_code == 422


async def test_pdf_render_failure_is_502(monkeypatch: pytest.MonkeyPatch) -> None:
    async def roto(_url: str) -> bytes:
        raise acm_pdf.PdfError('timeout')

    monkeypatch.setattr(acm_pdf, 'renderizar', roto)
    async with _client(_sb()) as c:
        acm_id = await _con_elegidos(c)
        res = await c.post(f'/acm/{acm_id}/pdf')
    assert res.status_code == 502


def _ajustes(c: Any) -> Any:
    return c.get('/acm/settings')


async def test_custom_card_fields_are_saved_in_settings() -> None:
    async with _client(_sb()) as c:
        res = await c.patch('/acm/settings', json={'info_ficha': 'personalizada',
                                                   'campos_ficha': ['sup_cubierta', 'banos']})
        malo = await c.patch('/acm/settings', json={'campos_ficha': ['inventado']})
    assert res.status_code == 200
    assert res.json()['campos_ficha'] == ['sup_cubierta', 'banos']
    assert malo.status_code == 422


def test_cors_exposes_content_disposition_so_the_pdf_keeps_its_name() -> None:
    from fastapi.middleware.cors import CORSMiddleware

    from app.main import app

    cors = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
    assert 'Content-Disposition' in cors.kwargs['expose_headers']
