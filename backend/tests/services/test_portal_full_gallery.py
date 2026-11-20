"""Galería COMPLETA de Argenprop e InmoBúsqueda — en la búsqueda y en la ficha.

Medido en vivo el 2026-11-20 (Supabase + navegador):

- InmoBúsqueda: las 2928 propiedades guardadas tenían EXACTAMENTE 1 foto. La
  tarjeta del listado trae una sola miniatura; la ficha (`/ficha-536313`, leída
  con `inmobusqueda_get`) trae las 11 dentro de `div.popup-gallery`, como
  `<a href=original>` + `<img src=/x100/miniatura>`.
- Argenprop: promedio 7.4 fotos, máximo 13 — el carrusel de la tarjeta. El
  aviso `--18810456` tiene 44. El HTML de la ficha trae sólo 5 (hero); el resto
  llega por XHR desde `/aviso/gallerypartial?idAviso={id}&tipo=fotos`, que
  además NO está detrás del AWS WAF (200 con curl pelado, sin cookies).
"""
from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.models.property import NormalizedProperty, RawProperty
from app.services import apify, ficha

# ── Argenprop ─────────────────────────────────────────────────────────────────

_AP = 'https://www.argenprop.com/static-content/65401881'
_AP_URL = 'https://www.argenprop.com/casa-en-venta-en-guillermo-e-hudson-4-ambientes--18810456'
_UUIDS = [f'0000000{i}-1111-2222-3333-444444444444' for i in range(3)]

# Recorte fiel del partial real: cada foto aparece como `_u_large` en el slide y
# como `_u_xsmall` en la tira de miniaturas.
_AP_PARTIAL = f"""
<input data-lazy-nophoto id="PropertyNoPhoto" type="hidden"
       value="/content/images/photo_placeholder.svg" />
<div class="gallery" data-gallery data-tipo-gallery="fotos">
  <button class="gallery-close" data-gallery-close>
    <img src="/content/images/delete-white--off.svg">
  </button>
  <div class="gallery-counter"><span data-gallery-current>1</span> / 3</div>
  <ul class="gallery-content">
    <li><img src="{_AP}/{_UUIDS[0]}_u_large.jpg"></li>
    <li><img data-src="{_AP}/{_UUIDS[1]}_u_large.jpg"></li>
    <li><img data-src="{_AP}/{_UUIDS[2]}_u_large.jpg"></li>
  </ul>
  <div class="gallery-thumbnails">
    <img src="{_AP}/{_UUIDS[0]}_u_xsmall.jpg">
    <img src="{_AP}/{_UUIDS[1]}_u_xsmall.jpg">
    <img src="{_AP}/{_UUIDS[2]}_u_xsmall.jpg">
  </div>
  <img src="https://www.argenprop.com/static-content/324582_a/logo_small.jpg">
</div>
"""


def test_argenprop_aviso_id_comes_from_the_url_tail() -> None:
    assert apify.argenprop_aviso_id(_AP_URL) == '18810456'
    assert apify.argenprop_aviso_id(_AP_URL + '/') == '18810456'
    assert apify.argenprop_aviso_id('https://www.argenprop.com/departamentos/venta') is None


def test_the_gallery_partial_yields_every_photo_once_at_large_size() -> None:
    assert apify._parse_argenprop_gallery(_AP_PARTIAL) == [
        f'{_AP}/{u}_u_large.jpg' for u in _UUIDS
    ]


def test_the_agency_logo_never_leaks_into_the_gallery() -> None:
    assert not any('_a/' in u for u in apify._parse_argenprop_gallery(_AP_PARTIAL))


async def test_argenprop_gallery_asks_the_partial_endpoint_for_that_aviso(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[dict[str, str], str | None]] = []

    async def fake_fetch(params: dict[str, str], proxy: str | None) -> httpx.Response:
        seen.append((params, proxy))
        return httpx.Response(200, text=_AP_PARTIAL)

    monkeypatch.setattr(apify, '_argenprop_gallery_fetch', fake_fetch)

    gallery = await apify.argenprop_gallery_from_url(_AP_URL)

    assert len(gallery) == 3
    assert seen[0][0] == {'idAviso': '18810456', 'tipo': 'fotos'}
    assert seen[0][1] is None, 'el endpoint no tiene WAF: primero sale directo, gratis'


async def test_argenprop_gallery_retries_through_the_proxy_when_direct_is_walled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, 'SCRAPER_PROXY_URL', 'http://user:pw@proxy:8000')
    proxies: list[str | None] = []

    async def fake_fetch(params: dict[str, str], proxy: str | None) -> httpx.Response:
        proxies.append(proxy)
        if proxy is None:
            return httpx.Response(202, text='')  # el desafío del WAF
        return httpx.Response(200, text=_AP_PARTIAL)

    monkeypatch.setattr(apify, '_argenprop_gallery_fetch', fake_fetch)

    assert len(await apify.argenprop_gallery_from_url(_AP_URL)) == 3
    assert proxies == [None, 'http://user:pw@proxy:8000']


async def test_argenprop_gallery_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(params: dict[str, str], proxy: str | None) -> httpx.Response:
        raise httpx.ConnectError('caído')

    monkeypatch.setattr(apify, '_argenprop_gallery_fetch', boom)
    assert await apify.argenprop_gallery_from_url(_AP_URL) == []


# ── InmoBúsqueda ──────────────────────────────────────────────────────────────

_IB = 'https://fotos55.inmobusqueda.com/5703/536313'
_IB_URL = 'https://www.inmobusqueda.com.ar/ficha-536313'
_IB_FICHA = f"""
<meta property="og:image" content="{_IB}/536313_5703_74f142.jpg">
<div class="listadofotos content" id="listadoFo3tos"><div class="popup-gallery">
  <a href="{_IB}/536313_5703_74f142.jpg" class="elem"
     data-lcl-thumb="{_IB}/x100/536313_5703_74f142.jpg">
    <img src="{_IB}/x100/536313_5703_74f142.jpg" loading="lazy"></a>
  <a href="{_IB}/536313_5703_abf4cc.jpg" class="elem"
     data-lcl-thumb="{_IB}/x100/536313_5703_abf4cc.jpg">
    <img src="{_IB}/x100/536313_5703_abf4cc.jpg" loading="lazy"></a>
  <a href="{_IB}/536313_5703_641d03.jpg" class="elem"
     data-lcl-thumb="{_IB}/x100/536313_5703_641d03.jpg">
    <img src="{_IB}/x100/536313_5703_641d03.jpg" loading="lazy"></a>
</div></div>
<div class="similares">
  <img src="https://fotos55.inmobusqueda.com/1283/536079/x200/536079_1283_599c8f.jpg">
</div>
<img src="https://control.inmobusqueda.com.ar/fotos/logo/5703.jpg">
"""


def test_inmobusqueda_listing_id_from_both_url_shapes() -> None:
    assert apify.inmobusqueda_listing_id(_IB_URL) == '536313'
    assert apify.inmobusqueda_listing_id(
        'https://www.inmobusqueda.com.ar/fib-lote-venta-la-plata-512291.html'
    ) == '512291'
    assert apify.inmobusqueda_listing_id('https://www.inmobusqueda.com.ar/') is None


def test_the_ficha_yields_every_original_of_this_listing_only() -> None:
    assert apify._parse_inmobusqueda_ficha_gallery(_IB_FICHA, '536313') == [
        f'{_IB}/536313_5703_74f142.jpg',
        f'{_IB}/536313_5703_abf4cc.jpg',
        f'{_IB}/536313_5703_641d03.jpg',
    ]


async def test_inmobusqueda_gallery_goes_through_the_antibot_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fetched: list[str] = []

    async def fake_get(url: str, *, params: Any = None) -> httpx.Response:
        fetched.append(url)
        return httpx.Response(200, text=_IB_FICHA, request=httpx.Request('GET', url))

    monkeypatch.setattr(apify, 'inmobusqueda_get', fake_get)

    assert len(await apify.inmobusqueda_gallery_from_url(_IB_URL)) == 3
    assert fetched == [_IB_URL]


async def test_inmobusqueda_gallery_returns_empty_when_walled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def walled(url: str, *, params: Any = None) -> httpx.Response:
        raise apify.InmoBusquedaBlocked('muro')

    monkeypatch.setattr(apify, 'inmobusqueda_get', walled)
    assert await apify.inmobusqueda_gallery_from_url(_IB_URL) == []


# ── Ficha: despacho por host y detección de galería incompleta ────────────────


@pytest.mark.parametrize(('url', 'fn'), [
    (_AP_URL, 'argenprop_gallery_from_url'),
    (_IB_URL, 'inmobusqueda_gallery_from_url'),
])
async def test_portal_gallery_routes_both_hosts_to_their_parser(
    monkeypatch: pytest.MonkeyPatch, url: str, fn: str,
) -> None:
    async def fake(u: str) -> list[str]:
        return ['full-1.jpg', 'full-2.jpg']

    monkeypatch.setattr(apify, fn, fake)
    assert await ficha.portal_gallery_from_url(url) == ['full-1.jpg', 'full-2.jpg']


def test_argenprop_with_card_sized_photos_is_incomplete() -> None:
    """El carrusel de la tarjeta se guarda a `_u_medium`: eso ES la tarjeta, no
    la galería, aunque sean 13 fotos."""
    prop = {
        'url_origen': _AP_URL,
        'imagenes': [f'{_AP}/{i:08d}-1111-2222-3333-444444444444_u_medium.jpg' for i in range(13)],
    }
    assert ficha._gallery_looks_incomplete(prop) is True


def test_argenprop_with_the_full_gallery_is_left_alone() -> None:
    """Una galería de 3 fotos `_u_large` vino del partial: está completa."""
    prop = {'url_origen': _AP_URL, 'imagenes': [f'{_AP}/{u}_u_large.jpg' for u in _UUIDS]}
    assert ficha._gallery_looks_incomplete(prop) is False


# ── Búsqueda: cada resultado sale con la galería completa ─────────────────────


def _raw(url: str, imagenes: list[str]) -> RawProperty:
    return RawProperty(
        fuente='argenprop', direccion='Calle 1', tipo_operacion='venta',
        tipo_propiedad='casa', url_origen=url, imagenes=imagenes,
    )


async def test_search_results_get_their_full_gallery() -> None:
    props = [_raw('https://x/1', ['card.jpg']), _raw('https://x/2', ['a.jpg', 'b.jpg'])]

    async def fetch(url: str) -> list[str]:
        return [f'{url}/full-{i}.jpg' for i in range(30)]

    await apify.attach_full_galleries(props, fetch, concurrency=2)

    assert [len(p.imagenes) for p in props] == [30, 30], 'sin tope de 20: TODAS las fotos'


async def test_a_failed_gallery_fetch_keeps_the_card_photos() -> None:
    props = [_raw('https://x/1', ['card.jpg']), _raw('https://x/2', ['card2.jpg'])]

    async def fetch(url: str) -> list[str]:
        if url.endswith('1'):
            raise RuntimeError('portal caído')
        return []

    await apify.attach_full_galleries(props, fetch, concurrency=2)

    assert [p.imagenes for p in props] == [['card.jpg'], ['card2.jpg']]


async def test_same_count_still_upgrades_to_the_gallery_size() -> None:
    """8 fotos `_u_medium` de la tarjeta contra 8 `_u_large` de la galería: gana
    la galería — misma cantidad, mejor resolución, y queda marcada completa."""
    props = [_raw('https://x/1', [f'm{i}_u_medium.jpg' for i in range(8)])]

    async def fetch(url: str) -> list[str]:
        return [f'l{i}_u_large.jpg' for i in range(8)]

    await apify.attach_full_galleries(props, fetch, concurrency=1)
    assert props[0].imagenes[0] == 'l0_u_large.jpg'


# ── Filas viejas: una re-búsqueda tiene que poder completarlas ────────────────


class _Res:
    def __init__(self, data: Any) -> None:
        self.data = data


class _Table:
    def __init__(self, rows: list[dict], sink: dict[str, list[str]]) -> None:
        self._rows, self._sink = rows, sink
        self._patch: dict[str, Any] | None = None
        self._id: str | None = None

    def select(self, *_: Any) -> '_Table':
        return self

    def in_(self, *_: Any) -> '_Table':
        return self

    def update(self, patch: dict[str, Any]) -> '_Table':
        self._patch = patch
        return self

    def eq(self, _col: str, value: str) -> '_Table':
        self._id = value
        return self

    async def execute(self) -> _Res:
        if self._patch is not None:
            assert self._id is not None
            self._sink[self._id] = self._patch['imagenes']
            self._patch = None
            return _Res([])
        return _Res(self._rows)


class _Sb:
    def __init__(self, rows: list[dict]) -> None:
        self.writes: dict[str, list[str]] = {}
        self._rows = rows

    def table(self, _: str) -> _Table:
        return _Table(self._rows, self.writes)


def _norm(url: str, imagenes: list[str], fuente: str) -> NormalizedProperty:
    return NormalizedProperty(
        direccion='Calle 1', precio=100.0, tipo_operacion='venta',
        fuente=fuente, url_origen=url, imagenes=imagenes,
    )


async def test_a_stored_one_photo_inmobusqueda_row_is_upgraded() -> None:
    from app.graphs.extraction.nodes import _fill_missing_images

    full = [f'{_IB}/536313_5703_{i}.jpg' for i in range(11)]
    sb = _Sb([{
        'id': 'r1', 'direccion': 'Calle 1', 'precio': 100.0, 'tipo_operacion': 'venta',
        'url_origen': _IB_URL, 'fuente': 'inmobusqueda', 'imagenes': [full[0]],
    }])

    await _fill_missing_images(sb, [_norm(_IB_URL, full, 'inmobusqueda')])

    assert sb.writes == {'r1': full}


async def test_a_stored_argenprop_card_gallery_is_upgraded() -> None:
    from app.graphs.extraction.nodes import _fill_missing_images

    card = [f'{_AP}/{u}_u_medium.jpg' for u in _UUIDS]
    full = [f'{_AP}/{u}_u_large.jpg' for u in _UUIDS] + [f'{_AP}/extra_u_large.jpg']
    sb = _Sb([{
        'id': 'r1', 'direccion': 'Calle 1', 'precio': 100.0, 'tipo_operacion': 'venta',
        'url_origen': _AP_URL, 'fuente': 'argenprop', 'imagenes': card,
    }])

    await _fill_missing_images(sb, [_norm(_AP_URL, full, 'argenprop')])

    assert sb.writes == {'r1': full}


async def test_a_complete_stored_gallery_is_never_touched() -> None:
    """Una galería completa puede estar curada a mano: hands off."""
    from app.graphs.extraction.nodes import _fill_missing_images

    curated = [f'{_AP}/{u}_u_large.jpg' for u in _UUIDS[:2]]
    sb = _Sb([{
        'id': 'r1', 'direccion': 'Calle 1', 'precio': 100.0, 'tipo_operacion': 'venta',
        'url_origen': _AP_URL, 'fuente': 'argenprop', 'imagenes': curated,
    }])

    await _fill_missing_images(
        sb, [_norm(_AP_URL, [f'{_AP}/{u}_u_large.jpg' for u in _UUIDS], 'argenprop')],
    )

    assert sb.writes == {}
