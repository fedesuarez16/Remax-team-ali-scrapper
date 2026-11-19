"""`POST /api/v1/webhooks/whatsapp`: WhatsApp (vía YCloud) → copiloto → WhatsApp.

Lo que fija este archivo:

- Sin firma válida no entra nada (401). El endpoint es público; la firma es lo
  único que dice que el payload lo mandó YCloud.
- Sólo los mensajes de texto entrantes llegan al copiloto; el resto es 200 y
  nada más (YCloud reintenta cualquier cosa que no sea 2xx).
- Un número fuera de `team_members` activos no recibe respuesta: ni siquiera un
  "no autorizado", que confirmaría que el número es un bot de la empresa.
- Un reintento de YCloud con el mismo mensaje no corre un segundo turno (que
  podría lanzar y cobrar una segunda búsqueda).
- Si el copiloto falla, el usuario recibe un aviso corto en vez de silencio.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import pytest
from anthropic.types import Message, TextBlock, Usage
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from app.api.v1 import copilot as copilot_api
from app.api.v1 import whatsapp as whatsapp_api
from app.core.config import settings
from app.services import ycloud

SECRET = 'whsec_test'
TEAM_PHONE = '+5492211111111'


# ── Supabase en memoria, con la unicidad de la PK ────────────────────────────

class DuplicateKey(Exception):
    """Lo que tira postgrest ante un 23505."""

    def __init__(self) -> None:
        super().__init__({'code': '23505', 'message': 'duplicate key value'})
        self.code = '23505'


class _Res:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Query:
    def __init__(self, store: dict[str, list[dict[str, Any]]], name: str) -> None:
        self._store = store
        self._name = name
        self._eq: list[tuple[str, Any]] = []
        self._insert: dict[str, Any] | None = None

    def select(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def insert(self, payload: dict[str, Any]) -> '_Query':
        self._insert = payload
        return self

    def eq(self, column: str, value: Any) -> '_Query':
        self._eq.append((column, value))
        return self

    def limit(self, *_a: Any) -> '_Query':
        return self

    async def execute(self) -> _Res:
        rows = self._store.setdefault(self._name, [])
        if self._insert is not None:
            if any(r.get('id') == self._insert.get('id') for r in rows):
                raise DuplicateKey()
            rows.append(dict(self._insert))
            return _Res([self._insert])
        return _Res([r for r in rows if all(r.get(c) == v for c, v in self._eq)])


class _MemorySupabase:
    def __init__(self) -> None:
        self.store: dict[str, list[dict[str, Any]]] = {
            'team_members': [
                {'id': 't1', 'phone': TEAM_PHONE, 'nombre': 'Ali', 'activo': True},
                {'id': 't2', 'phone': '+5492213333333', 'nombre': 'Ex', 'activo': False},
            ],
        }

    def table(self, name: str) -> _Query:
        return _Query(self.store, name)


# ── LLM falso ─────────────────────────────────────────────────────────────────

class _FakeLLM:
    def __init__(self) -> None:
        self.messages = self
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Message:
        self.calls.append({**kwargs, 'messages': list(kwargs['messages'])})
        return Message(
            id='m', type='message', role='assistant', model='claude-opus-5-5',
            content=[TextBlock(type='text', text='¡Hola! ¿Qué buscamos?')],
            stop_reason='end_turn', stop_sequence=None,
            usage=Usage(input_tokens=1, output_tokens=1),
        )


# ── Armado ────────────────────────────────────────────────────────────────────

@pytest.fixture()
def env(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(settings, 'YCLOUD_WEBHOOK_SECRET', SECRET)
    sent: list[tuple[str, str]] = []

    async def _send_text(to: str, body: str, **_kw: Any) -> list[dict[str, Any]]:
        sent.append((to, body))
        return [{'id': 'out', 'status': 'accepted'}]

    monkeypatch.setattr(ycloud, 'send_text', _send_text)
    llm = _FakeLLM()
    monkeypatch.setattr(copilot_api, 'get_llm_client', lambda: llm)

    sb = _MemorySupabase()
    app = FastAPI()
    app.include_router(whatsapp_api.router, prefix='/api/v1/webhooks')
    app.state.supabase = sb
    app.state.checkpointer = MemorySaver()
    return {'app': app, 'sent': sent, 'llm': llm, 'sb': sb}


def _event(
    *, msg_id: str = 'ycm_1', phone: str = TEAM_PHONE.lstrip('+'), text: str = 'hola',
    msg_type: str = 'text', event_type: str = 'whatsapp.inbound_message.received',
) -> dict[str, Any]:
    message: dict[str, Any] = {
        'id': msg_id, 'wamid': f'wamid.{msg_id}', 'from': phone, 'to': '+5491100000000',
        'type': msg_type, 'customerProfile': {'name': 'Ali'},
    }
    if msg_type == 'text':
        message['text'] = {'body': text}
    return {
        'id': f'evt_{msg_id}', 'type': event_type, 'apiVersion': 'v2',
        'createTime': '2026-11-15T12:00:00.000Z', 'whatsappInboundMessage': message,
    }


async def _post(app: FastAPI, payload: dict[str, Any], *, secret: str = SECRET) -> Any:
    body = json.dumps(payload).encode()
    t = int(time.time())
    sig = hmac.new(secret.encode(), f'{t}.'.encode() + body, hashlib.sha256).hexdigest()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as client:
        return await client.post(
            '/api/v1/webhooks/whatsapp', content=body,
            headers={'content-type': 'application/json', 'YCloud-Signature': f't={t},s={sig}'},
        )


# ── Tests ─────────────────────────────────────────────────────────────────────

async def test_full_turn_replies_through_ycloud(env: dict[str, Any]) -> None:
    res = await _post(env['app'], _event(text='hola copiloto'))

    assert res.status_code == 200
    assert env['sent'] == [(TEAM_PHONE, '¡Hola! ¿Qué buscamos?')]
    [call] = env['llm'].calls
    assert call['messages'] == [{'role': 'user', 'content': 'hola copiloto'}]


async def test_invalid_signature_is_401(env: dict[str, Any]) -> None:
    res = await _post(env['app'], _event(), secret='otro')

    assert res.status_code == 401
    assert env['sent'] == [] and env['llm'].calls == []


async def test_missing_signature_is_401(env: dict[str, Any]) -> None:
    async with AsyncClient(transport=ASGITransport(app=env['app']), base_url='http://t') as c:
        res = await c.post('/api/v1/webhooks/whatsapp', json=_event())

    assert res.status_code == 401


async def test_unconfigured_secret_rejects_everything(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, 'YCLOUD_WEBHOOK_SECRET', '')

    res = await _post(env['app'], _event(), secret='')

    assert res.status_code == 401


async def test_non_text_message_is_ignored(env: dict[str, Any]) -> None:
    res = await _post(env['app'], _event(msg_type='image'))

    assert res.status_code == 200
    assert env['sent'] == [] and env['llm'].calls == []


async def test_other_event_types_are_ignored(env: dict[str, Any]) -> None:
    res = await _post(env['app'], _event(event_type='whatsapp.message.updated'))

    assert res.status_code == 200
    assert env['sent'] == [] and env['llm'].calls == []


async def test_unknown_number_gets_no_answer(env: dict[str, Any]) -> None:
    res = await _post(env['app'], _event(phone='5491199999999'))

    assert res.status_code == 200
    assert env['sent'] == [] and env['llm'].calls == []


async def test_inactive_member_gets_no_answer(env: dict[str, Any]) -> None:
    res = await _post(env['app'], _event(phone='5492213333333'))

    assert res.status_code == 200
    assert env['sent'] == [] and env['llm'].calls == []


async def test_duplicate_message_runs_one_turn(env: dict[str, Any]) -> None:
    await _post(env['app'], _event(msg_id='same'))
    res = await _post(env['app'], _event(msg_id='same'))

    assert res.status_code == 200
    assert len(env['llm'].calls) == 1
    assert len(env['sent']) == 1


async def test_copilot_failure_sends_short_error(env: dict[str, Any]) -> None:
    async def _boom(**_kw: Any) -> Message:
        raise RuntimeError('anthropic caído')

    env['llm'].create = _boom

    res = await _post(env['app'], _event())

    assert res.status_code == 200
    [(to, body)] = env['sent']
    assert to == TEAM_PHONE
    assert 'anthropic' not in body  # el detalle interno no viaja al teléfono
    assert body


async def test_conversation_is_per_phone(env: dict[str, Any]) -> None:
    await _post(env['app'], _event(msg_id='a', text='uno'))
    await _post(env['app'], _event(msg_id='b', text='dos'))

    second = env['llm'].calls[1]['messages']
    assert [m['content'] for m in second if m['role'] == 'user'] == ['uno', 'dos']
