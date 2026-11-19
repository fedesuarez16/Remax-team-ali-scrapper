"""`POST /webhooks/whatsapp`: WhatsApp (vía YCloud) → copiloto → WhatsApp.

El endpoint es público, así que el orden de las defensas importa:

1. Firma (`YCloud-Signature`) sobre el body crudo. Sin firma válida, 401.
2. Sólo `whatsapp.inbound_message.received` de tipo texto. El resto, 200 y
   nada más: YCloud reintenta todo lo que no sea 2xx.
3. Se contesta 200 ENSEGUIDA (YCloud pide menos de ~6 s) y el turno corre en
   segundo plano: un turno con tools puede tardar más que eso.
4. En segundo plano: allowlist (`team_members` activos) y dedupe por id de
   mensaje, y recién ahí el copiloto.

A un número fuera de la allowlist no se le contesta nada, ni siquiera "no
autorizado": eso confirmaría que el número es un bot de la empresa.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.api.v1.copilot import copilot_deps
from app.core.config import settings
from app.services import ycloud
from app.services.copilot_turn import CopilotTurnError, run_copilot_turn

router = APIRouter()
log = logging.getLogger(__name__)

_INBOUND_EVENT = 'whatsapp.inbound_message.received'
_MAX_INBOUND_CHARS = 4000
_ERROR_REPLY = 'Tuve un problema para responder. Probá de nuevo en un rato.'


@router.post('/whatsapp')
async def whatsapp_webhook(request: Request, background: BackgroundTasks) -> dict[str, str]:
    raw = await request.body()
    if not settings.YCLOUD_WEBHOOK_SECRET:
        log.error('YCLOUD_WEBHOOK_SECRET is not set — rejecting WhatsApp webhook')
    if not ycloud.verify_signature(
        raw, request.headers.get('YCloud-Signature'), settings.YCLOUD_WEBHOOK_SECRET,
    ):
        raise HTTPException(status_code=401, detail='Firma inválida.')

    try:
        event = json.loads(raw)
    except ValueError:
        return {'status': 'ignored'}

    inbound = _text_message(event)
    if inbound is None:
        return {'status': 'ignored'}

    background.add_task(_handle_inbound, request.app.state, *inbound)
    return {'status': 'accepted'}


def _text_message(event: Any) -> tuple[str, str, str] | None:
    """`(message_id, phone, text)` si el evento es un texto entrante; si no, None."""
    if not isinstance(event, dict) or event.get('type') != _INBOUND_EVENT:
        return None
    message = event.get('whatsappInboundMessage')
    if not isinstance(message, dict) or message.get('type') != 'text':
        return None
    message_id = str(message.get('id') or message.get('wamid') or '')
    sender = str(message.get('from') or '')
    text = str((message.get('text') or {}).get('body') or '').strip()
    if not message_id or not sender or not text:
        return None
    return message_id, ycloud.normalize_phone(sender), text[:_MAX_INBOUND_CHARS]


async def _handle_inbound(app_state: Any, message_id: str, phone: str, text: str) -> None:
    sb = app_state.supabase
    if not await _is_team_member(sb, phone):
        log.info('WhatsApp message from non-team number ignored')
        return
    if not await _claim_message(sb, message_id, phone):
        log.info('duplicate WhatsApp message %s ignored', message_id)
        return

    try:
        reply = await run_copilot_turn(f'wa:{phone}', text, copilot_deps(app_state))
    except CopilotTurnError:
        reply = _ERROR_REPLY

    try:
        await ycloud.send_text(phone, reply)
    except ycloud.YCloudError:
        log.exception('could not deliver WhatsApp reply for message %s', message_id)


async def _is_team_member(sb: Any, phone: str) -> bool:
    """Falla cerrado: sin base o con error, nadie está autorizado."""
    if sb is None:
        log.error('WhatsApp webhook without Supabase — cannot check team_members')
        return False
    try:
        res = await (
            sb.table('team_members').select('id')
            .eq('phone', phone).eq('activo', True).limit(1).execute()
        )
    except Exception:
        log.exception('team_members lookup failed')
        return False
    return bool(res.data)


async def _claim_message(sb: Any, message_id: str, phone: str) -> bool:
    """True si este proceso es el primero en ver el mensaje.

    El insert contra la PK es el lock: el que choca es el reintento. Ante
    cualquier OTRO error se procesa igual: es preferible contestar dos veces a
    no contestar nunca porque la tabla de dedupe no está disponible.
    """
    try:
        await sb.table('whatsapp_inbound_messages').insert(
            {'id': message_id, 'phone': phone},
        ).execute()
    except Exception as exc:
        if _is_duplicate_key(exc):
            return False
        log.warning('whatsapp dedupe insert failed (%s) — processing anyway', exc)
    return True


def _is_duplicate_key(exc: Exception) -> bool:
    return getattr(exc, 'code', None) == '23505' or '23505' in str(exc)
