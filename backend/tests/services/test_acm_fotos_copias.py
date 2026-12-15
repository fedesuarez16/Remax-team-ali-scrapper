"""Las fotos de los comparables se copian a nuestro Storage antes de imprimir.

Caso real (2026-12-15): el PDF salía con huecos donde iban las fotos de los
comparables de RE/MAX, porque su CDN empezó a devolver 403. Un informe no puede
depender de que el portal siga sirviendo la foto: se copia una vez (caché global
por URL, sirve para todos los ACMs) y se imprime la copia.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.services import acm_fotos_copias as copias
from tests.api.test_acm_informes_api import _FakeSupabase

AHORA = datetime(2026, 12, 15, 20, 0, tzinfo=timezone.utc)
BLOQUEADA = 'https://cdn.portal.test/bloqueada.jpg'


def _http(pedidas: list[str]) -> httpx.AsyncClient:
    def responder(req: httpx.Request) -> httpx.Response:
        pedidas.append(str(req.url))
        if str(req.url) == BLOQUEADA:
            return httpx.Response(403, text='Forbidden', headers={'content-type': 'text/html'})
        return httpx.Response(200, content=b'\xff\xd8jpeg', headers={'content-type': 'image/jpeg'})
    return httpx.AsyncClient(transport=httpx.MockTransport(responder))


def _comp(fotos: list[str], imagenes: list[str]) -> dict[str, Any]:
    return {'property_id': 'p', 'fotos_elegidas': fotos, 'aviso': {'imagenes': imagenes}}


async def test_prints_our_copy_of_the_photos_it_uses() -> None:
    sb, pedidas = _FakeSupabase(), []
    comps = [_comp([], [f'https://cdn.portal.test/{i}.jpg' for i in range(5)])]

    await copias.aplicar(sb, comps, http=_http(pedidas), ahora=AHORA)

    # Sólo las 3 que entran en la ficha, ya servidas desde nuestro bucket.
    assert len(pedidas) == 3
    assert len(comps[0]['fotos_elegidas']) == 3
    assert all(u.startswith('https://cdn.test/acm-fotos/comparables/') for u in comps[0]['fotos_elegidas'])
    assert len(sb.files) == 3


async def test_respects_the_photos_the_agent_chose() -> None:
    sb, pedidas = _FakeSupabase(), []
    elegidas = ['https://cdn.portal.test/7.jpg', 'https://cdn.portal.test/2.jpg']
    comps = [_comp(elegidas, [f'https://cdn.portal.test/{i}.jpg' for i in range(9)])]

    await copias.aplicar(sb, comps, http=_http(pedidas), ahora=AHORA)

    assert pedidas == elegidas or sorted(pedidas) == sorted(elegidas)
    assert len(comps[0]['fotos_elegidas']) == 2


async def test_copies_each_photo_once_across_reports() -> None:
    sb, pedidas = _FakeSupabase(), []
    url = 'https://cdn.portal.test/1.jpg'

    await copias.aplicar(sb, [_comp([url], [url])], http=_http(pedidas), ahora=AHORA)
    segundo = [_comp([url], [url])]
    await copias.aplicar(sb, segundo, http=_http(pedidas), ahora=AHORA)

    assert pedidas == [url]
    assert segundo[0]['fotos_elegidas'][0].startswith('https://cdn.test/acm-fotos/')


async def test_blocked_photo_is_left_out_and_not_retried_right_away() -> None:
    sb, pedidas = _FakeSupabase(), []
    ok = 'https://cdn.portal.test/1.jpg'

    comps = [_comp([], [BLOQUEADA, ok])]
    await copias.aplicar(sb, comps, http=_http(pedidas), ahora=AHORA)
    # Una foto que no se pudo bajar tampoco la va a poder cargar Chromium: se
    # saca, así la ficha no queda con un hueco.
    assert len(comps[0]['fotos_elegidas']) == 1

    todas_bloqueadas = [_comp([], [BLOQUEADA])]
    await copias.aplicar(sb, todas_bloqueadas, http=_http(pedidas), ahora=AHORA)
    # Sin fotos imprimibles: vacío en los dos lados (el A4 cae en `imagenes`).
    assert todas_bloqueadas[0] == _comp([], [])

    await copias.aplicar(sb, [_comp([], [BLOQUEADA])], http=_http(pedidas), ahora=AHORA + timedelta(hours=1))
    assert pedidas.count(BLOQUEADA) == 1

    await copias.aplicar(sb, [_comp([], [BLOQUEADA])], http=_http(pedidas), ahora=AHORA + timedelta(days=2))
    assert pedidas.count(BLOQUEADA) == 2


async def test_a_storage_failure_never_breaks_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    sb = _FakeSupabase()

    def roto(_name: str) -> Any:
        raise RuntimeError('relation "fotos_copias" does not exist')

    monkeypatch.setattr(sb, 'table', roto)
    url = 'https://cdn.portal.test/1.jpg'
    comps = [_comp([], [url])]

    await copias.aplicar(sb, comps, http=_http([]), ahora=AHORA)

    assert comps[0] == _comp([], [url])  # intacto: se imprime como antes
