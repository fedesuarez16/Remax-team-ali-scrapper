"""`POST /copilot/messages`: el copiloto desde el chat web.

Acá vive la composición: el turno recibe el cliente del LLM, Supabase, el
checkpointer y el puerto para lanzar búsquedas
(`scraping.launch_search_headless`). El webhook de WhatsApp arma las mismas
dependencias con `copilot_deps`.
"""
from __future__ import annotations

import hmac
from functools import lru_cache, partial
from typing import Any

from anthropic import AsyncAnthropic
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

from app.api.v1.scraping import launch_search_headless
from app.core.config import settings
from app.graphs.copilot.tools import TOOL_DEFINITIONS, CopilotDeps, execute_tool
from app.services.copilot_turn import CopilotTurnDeps, CopilotTurnError, run_copilot_turn
from app.services.verificar_alternativas import verificar_alternativas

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


# ── Tools del copiloto para otro sistema ──────────────────────────────────────
# El copiloto del CRM (WhatsApp del equipo) tiene su propio agente y suma
# funciones de otros sistemas como herramientas que hacen fetch. Le exponemos
# las búsquedas y el ACM: las definiciones (para que no las duplique) y su ejecución.

_bearer = HTTPBearer(auto_error=False)
_TOOLS = {t['name'] for t in TOOL_DEFINITIONS}


def _servicio(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    esperado = settings.COPILOT_SERVICE_TOKEN
    if not esperado:
        raise HTTPException(status_code=503, detail='COPILOT_SERVICE_TOKEN no configurado')
    dado = creds.credentials if creds else ''
    if not hmac.compare_digest(dado.encode(), esperado.encode()):
        raise HTTPException(status_code=401, detail='Token inválido')


@router.get('/tools', dependencies=[Depends(_servicio)])
async def listar_tools() -> dict[str, Any]:
    return {'tools': [
        {'name': t['name'], 'description': t['description'], 'input_schema': t['input_schema']}
        for t in TOOL_DEFINITIONS
    ]}


@router.post('/tools/{nombre}', dependencies=[Depends(_servicio)])
async def ejecutar_tool(
    nombre: str, request: Request, body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """Un error de la tool vuelve con 200 y `error: true`: el agente del CRM se lo
    cuenta al usuario igual que si fuera una herramienta propia."""
    if nombre not in _TOOLS:
        raise HTTPException(status_code=404, detail=f'No existe la herramienta {nombre}')
    state = request.app.state
    deps = CopilotDeps(
        supabase=state.supabase,
        launch_search=partial(launch_search_headless, state.supabase, state.checkpointer),
    )
    r = await execute_tool(nombre, body, deps)
    return {'resultado': r.content, 'error': r.is_error}


class VerificarAlternativasRequest(BaseModel):
    urls: list[str]


@router.post('/verificar-alternativas', dependencies=[Depends(_servicio)])
async def post_verificar_alternativas(
    body: VerificarAlternativasRequest, request: Request,
) -> dict[str, Any]:
    """Solapa "Alternativas" del CRM: qué links siguen publicados. Sólo consulta."""
    try:
        return {'resultados': await verificar_alternativas(request.app.state.supabase, body.urls)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
