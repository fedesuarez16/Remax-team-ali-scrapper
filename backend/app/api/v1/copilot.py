"""`POST /copilot/messages`: el copiloto desde el chat web.

Acá vive la composición: el turno recibe el cliente del LLM, Supabase, el
checkpointer y el puerto para lanzar búsquedas
(`scraping.launch_search_headless`). El webhook de WhatsApp arma las mismas
dependencias con `copilot_deps`.
"""
from __future__ import annotations

from functools import lru_cache, partial
from typing import Any

from anthropic import AsyncAnthropic
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.api.v1.scraping import launch_search_headless
from app.core.config import settings
from app.services.copilot_turn import CopilotTurnDeps, CopilotTurnError, run_copilot_turn

router = APIRouter()


@lru_cache(maxsize=1)
def get_llm_client() -> Any:
    return AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY or None)


def copilot_deps(app_state: Any) -> CopilotTurnDeps:
    sb = app_state.supabase
    checkpointer = app_state.checkpointer
    return CopilotTurnDeps(
        llm=get_llm_client(),
        supabase=sb,
        checkpointer=checkpointer,
        launch_search=partial(launch_search_headless, sb, checkpointer),
    )


class CopilotMessageRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=128)
    text: str = Field(max_length=4000)

    @field_validator('text')
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('El mensaje está vacío.')
        return value


class CopilotMessageResponse(BaseModel):
    conversation_id: str
    reply: str


@router.post('/messages', response_model=CopilotMessageResponse)
async def post_message(body: CopilotMessageRequest, request: Request) -> CopilotMessageResponse:
    try:
        reply = await run_copilot_turn(
            body.conversation_id, body.text, copilot_deps(request.app.state),
        )
    except CopilotTurnError as exc:
        raise HTTPException(
            status_code=502, detail=f'El copiloto no pudo responder: {exc}',
        ) from exc
    return CopilotMessageResponse(conversation_id=body.conversation_id, reply=reply)
