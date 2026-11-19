"""Cliente de YCloud: firma de webhooks, partición de mensajes y envío de texto.

Contrato tomado de la doc de YCloud (api-fundamentals/implement-a-webhook-receiver
y whatsapp-platform/send-whatsapp-message):

- Header `YCloud-Signature: t=<unix>,s=<hex>`; `s` es HMAC-SHA256 en hex, con el
  secreto del endpoint, sobre `"<t>.<body crudo>"`. Se compara en tiempo
  constante y con tolerancia de timestamp (5 minutos) contra replays.
- Envío: `POST {base}/whatsapp/messages` con header `X-API-Key` y cuerpo
  `{from, to, type: 'text', text: {body}}`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx
import pytest

from app.core.config import settings
from app.services import ycloud

SECRET = 'whsec_test'
NOW = 1_762_224_357


def _sign(body: bytes, t: int = NOW, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode(), f'{t}.'.encode() + body, hashlib.sha256).hexdigest()
    return f't={t},s={digest}'


# ── Firma ─────────────────────────────────────────────────────────────────────

def test_valid_signature_passes() -> None:
    body = b'{"id":"evt_1"}'
    assert ycloud.verify_signature(body, _sign(body), SECRET, now=NOW) is True


def test_tampered_body_fails() -> None:
    body = b'{"id":"evt_1"}'
    assert ycloud.verify_signature(b'{"id":"evt_2"}', _sign(body), SECRET, now=NOW) is False


def test_wrong_secret_fails() -> None:
    body = b'{}'
    assert ycloud.verify_signature(body, _sign(body, secret='otro'), SECRET, now=NOW) is False


def test_stale_timestamp_fails() -> None:
    body = b'{}'
    header = _sign(body, t=NOW - 301)
    assert ycloud.verify_signature(body, header, SECRET, now=NOW) is False


@pytest.mark.parametrize('header', [None, '', 'garbage', 't=abc,s=00', 's=00', 't=1'])
def test_malformed_header_fails(header: str | None) -> None:
    assert ycloud.verify_signature(b'{}', header, SECRET, now=NOW) is False


def test_empty_secret_never_validates() -> None:
    body = b'{}'
    assert ycloud.verify_signature(body, _sign(body, secret=''), '', now=NOW) is False


# ── Partición ─────────────────────────────────────────────────────────────────

def test_short_message_is_one_chunk() -> None:
    assert ycloud.split_message('hola') == ['hola']


def test_long_message_respects_limit_and_keeps_text() -> None:
    text = '\n'.join(f'Línea {i}: ' + 'x' * 90 for i in range(200))

    chunks = ycloud.split_message(text, limit=4096)

    assert len(chunks) > 1
    assert all(len(c) <= 4096 for c in chunks)
    # Corta en saltos de línea: ninguna línea queda partida al medio.
    assert all(c.startswith('Línea') for c in chunks)
    assert '\n'.join(chunks) == text


def test_word_without_breaks_is_hard_split() -> None:
    chunks = ycloud.split_message('a' * 10_000, limit=4096)

    assert [len(c) for c in chunks] == [4096, 4096, 1808]


# ── Envío ─────────────────────────────────────────────────────────────────────

@pytest.fixture()
def _configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, 'YCLOUD_API_KEY', 'key-123')
    monkeypatch.setattr(settings, 'WHATSAPP_FROM_NUMBER', '+5491100000000')


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.usefixtures('_configured')
async def test_send_text_posts_expected_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={'id': 'm1', 'status': 'accepted'})

    async with _client(handler) as client:
        result = await ycloud.send_text('+5492211111111', 'hola', client=client)

    [req] = seen
    assert req.method == 'POST'
    assert str(req.url) == 'https://api.ycloud.com/v2/whatsapp/messages'
    assert req.headers['X-API-Key'] == 'key-123'
    assert json.loads(req.content) == {
        'from': '+5491100000000', 'to': '+5492211111111',
        'type': 'text', 'text': {'body': 'hola'},
    }
    assert result == [{'id': 'm1', 'status': 'accepted'}]


@pytest.mark.usefixtures('_configured')
async def test_send_text_splits_long_body() -> None:
    bodies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content)['text']['body'])
        return httpx.Response(200, json={'id': 'm', 'status': 'accepted'})

    async with _client(handler) as client:
        await ycloud.send_text('+5492211111111', 'a' * 5000, client=client)

    assert [len(b) for b in bodies] == [4096, 904]


@pytest.mark.usefixtures('_configured')
async def test_http_error_is_typed() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={'error': {'message': 'bad key'}})

    async with _client(handler) as client:
        with pytest.raises(ycloud.YCloudError) as info:
            await ycloud.send_text('+5492211111111', 'hola', client=client)

    assert info.value.status_code == 401


@pytest.mark.usefixtures('_configured')
async def test_network_error_is_typed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('down', request=request)

    async with _client(handler) as client:
        with pytest.raises(ycloud.YCloudError):
            await ycloud.send_text('+5492211111111', 'hola', client=client)


async def test_missing_config_is_typed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, 'YCLOUD_API_KEY', '')

    with pytest.raises(ycloud.YCloudConfigError):
        await ycloud.send_text('+5492211111111', 'hola')


@pytest.mark.parametrize('raw,expected', [
    ('5492211111111', '+5492211111111'),
    ('+54 9 221 111-1111', '+5492211111111'),
    ('+5492211111111', '+5492211111111'),
])
def test_normalize_phone(raw: str, expected: str) -> None:
    assert ycloud.normalize_phone(raw) == expected
