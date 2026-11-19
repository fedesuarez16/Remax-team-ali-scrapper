"""Cliente mínimo de YCloud (WhatsApp Business API) para el copiloto.

Contrato según la doc de YCloud:

- Webhooks: header `YCloud-Signature: t=<unix>,s=<hex>`. `s` es HMAC-SHA256 en
  hex, con el secreto del endpoint, sobre `"<t>.<body crudo>"` — los bytes tal
  cual llegaron, nunca el JSON re-serializado.
- Envío: `POST {YCLOUD_API_BASE}/whatsapp/messages` (encolado) con header
  `X-API-Key` y cuerpo `{from, to, type: 'text', text: {body}}`.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import time
from typing import Any

import httpx

from app.core.config import settings

# Límite de WhatsApp para el cuerpo de un mensaje de texto.
MAX_TEXT_LENGTH = 4096

# Ventana contra replays: una firma vieja reenviada no vuelve a entrar. Es una
# política nuestra, no el plazo de reintentos de YCloud (cada reintento llega
# firmado de nuevo, con su propio timestamp).
SIGNATURE_TOLERANCE_SECONDS = 300

_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_HEX_64 = re.compile(r'^[0-9a-f]{64}$')


class YCloudError(Exception):
    """YCloud rechazó el pedido o no se pudo llegar."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class YCloudConfigError(YCloudError):
    """Falta configuración (API key o número de origen)."""


def verify_signature(
    raw_body: bytes,
    header: str | None,
    secret: str,
    *,
    now: float | None = None,
    tolerance: int = SIGNATURE_TOLERANCE_SECONDS,
) -> bool:
    if not secret or not header:
        return False
    parts: dict[str, str] = {}
    for item in header.split(','):
        key, sep, value = item.strip().partition('=')
        if sep:
            parts[key] = value
    timestamp, signature = parts.get('t', ''), parts.get('s', '').lower()
    if not timestamp.isdigit() or not _HEX_64.match(signature):
        return False
    current = time.time() if now is None else now
    if abs(current - int(timestamp)) > tolerance:
        return False
    expected = hmac.new(
        secret.encode(), timestamp.encode() + b'.' + raw_body, hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def normalize_phone(raw: str) -> str:
    """E.164 con `+`: YCloud no garantiza el formato del `from` entrante."""
    digits = re.sub(r'\D', '', raw)
    return f'+{digits}'


def split_message(text: str, limit: int = MAX_TEXT_LENGTH) -> list[str]:
    """Parte un texto en mensajes de hasta `limit` caracteres.

    Corta en el último salto de línea que entre, si no en el último espacio, y
    sólo si no hay ninguno corta en seco. Los separadores en el punto de corte
    se consumen, así que `'\\n'.join(chunks)` reconstruye el original cuando se
    cortó por líneas.
    """
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        window = rest[:limit + 1]
        cut = window.rfind('\n')
        if cut <= 0:
            cut = window.rfind(' ')
        if cut <= 0:
            chunks.append(rest[:limit])
            rest = rest[limit:]
            continue
        chunks.append(rest[:cut])
        rest = rest[cut + 1:]
    if rest:
        chunks.append(rest)
    return chunks


async def send_text(
    to: str, body: str, *, client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Manda `body` a `to`, partido si hace falta. Devuelve un objeto por mensaje.

    `status: accepted` sólo significa que YCloud lo encoló, no que Meta lo
    entregó.
    """
    if not settings.YCLOUD_API_KEY or not settings.WHATSAPP_FROM_NUMBER:
        raise YCloudConfigError('Falta YCLOUD_API_KEY o WHATSAPP_FROM_NUMBER.')

    url = f"{settings.YCLOUD_API_BASE.rstrip('/')}/whatsapp/messages"
    headers = {'X-API-Key': settings.YCLOUD_API_KEY}

    async def _send_all(http: httpx.AsyncClient) -> list[dict[str, Any]]:
        sent: list[dict[str, Any]] = []
        for chunk in split_message(body):
            payload = {
                'from': settings.WHATSAPP_FROM_NUMBER, 'to': to,
                'type': 'text', 'text': {'body': chunk},
            }
            try:
                res = await http.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                raise YCloudError(f'No se pudo contactar a YCloud: {exc}') from exc
            if res.status_code >= 400:
                raise YCloudError(
                    f'YCloud respondió {res.status_code}: {res.text[:300]}',
                    status_code=res.status_code,
                )
            sent.append(res.json())
        return sent

    if client is not None:
        return await _send_all(client)
    async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
        return await _send_all(http)
