"""Las tools del copiloto (búsquedas y ACM), expuestas para OTRO sistema (el copiloto del CRM).

El CRM tiene su propio agente (WhatsApp del equipo) y suma funciones de otros
sistemas como herramientas que hacen fetch. Este contrato es lo que consume:

- `GET /copilot/tools` → las definiciones (nombre, descripción, input_schema), para
  que el CRM no las duplique y no se desincronicen.
- `POST /copilot/tools/{nombre}` → ejecuta la tool con el body como input.

Es una puerta servicio a servicio: exige `Authorization: Bearer COPILOT_SERVICE_TOKEN`
y, si el token no está configurado, queda cerrada (nunca abierta por defecto).
"""
from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.v1 import copilot as api
from app.core.config import settings
from app.graphs.copilot.deps import ToolResult

TOKEN = 'secreto-de-prueba'


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(api.router, prefix='/api/v1/copilot')
    app.state.supabase = object()
    app.state.checkpointer = None
    return app


async def _call(method: str, path: str, *, token: str | None = TOKEN,
                json: Any = None) -> Any:
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url='http://t') as c:
        return await c.request(method, f'/api/v1/copilot{path}', headers=headers, json=json)


@pytest.fixture(autouse=True)
def _token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, 'COPILOT_SERVICE_TOKEN', TOKEN)


async def test_lists_search_and_acm_tool_definitions() -> None:
    res = await _call('GET', '/tools')

    assert res.status_code == 200
    nombres = {t['name'] for t in res.json()['tools']}
    assert {'crear_acm', 'valuar_acm'} <= nombres
    assert {'buscar_propiedades', 'estado_busqueda', 'listar_resultados'} <= nombres
    tool = res.json()['tools'][0]
    assert set(tool) == {'name', 'description', 'input_schema'}


async def test_executes_tool_with_body_as_input(monkeypatch: pytest.MonkeyPatch) -> None:
    vistos: list[tuple[str, dict[str, Any]]] = []

    async def fake_execute(name: str, tool_input: dict[str, Any], deps: Any) -> ToolResult:
        assert deps.supabase is not None
        vistos.append((name, tool_input))
        return ToolResult({'acm_id': 'a1'})

    monkeypatch.setattr(api, 'execute_tool', fake_execute)
    res = await _call('POST', '/tools/ver_acm', json={'acm_id': 'a1'})

    assert res.status_code == 200
    assert res.json() == {'resultado': {'acm_id': 'a1'}, 'error': False}
    assert vistos == [('ver_acm', {'acm_id': 'a1'})]


async def test_tool_error_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_execute(*_a: Any) -> ToolResult:
        return ToolResult({'error': 'No existe el ACM x.'}, is_error=True)

    monkeypatch.setattr(api, 'execute_tool', fake_execute)
    res = await _call('POST', '/tools/ver_acm', json={'acm_id': 'x'})

    assert res.status_code == 200
    assert res.json() == {'resultado': {'error': 'No existe el ACM x.'}, 'error': True}


async def test_search_tool_launches_a_real_search(monkeypatch: pytest.MonkeyPatch) -> None:
    lanzadas: list[str] = []

    async def fake_launch(sb: Any, checkpointer: Any, consulta: str) -> str:
        assert sb is not None
        lanzadas.append(consulta)
        return 'job-1'

    monkeypatch.setattr(api, 'launch_search_headless', fake_launch)
    monkeypatch.setattr(settings, 'FRONTEND_URL', 'https://crm.test')
    res = await _call('POST', '/tools/buscar_propiedades', json={'consulta': 'casa en City Bell'})

    assert res.status_code == 200
    assert lanzadas == ['casa en City Bell']
    resultado = res.json()['resultado']
    assert resultado['job_id'] == 'job-1'
    assert resultado['link'] == 'https://crm.test/properties?job_id=job-1'


async def test_unknown_tool_is_404() -> None:
    res = await _call('POST', '/tools/borrar_todo', json={})
    assert res.status_code == 404


async def test_wrong_token_is_rejected() -> None:
    assert (await _call('GET', '/tools', token='otro')).status_code == 401
    assert (await _call('POST', '/tools/ver_acm', token=None, json={})).status_code == 401


async def test_closed_when_token_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, 'COPILOT_SERVICE_TOKEN', '')
    assert (await _call('GET', '/tools', token='')).status_code == 503
    assert (await _call('GET', '/tools', token='cualquiera')).status_code == 503


async def test_verificar_alternativas_exige_token_y_devuelve_resultados(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake(_sb: Any, urls: list[str]) -> list[dict[str, Any]]:
        if not urls:
            raise ValueError('Pegá al menos un link')
        return [{'url': u, 'estado': 'publicada', 'motivo': 'ok', 'datos': None} for u in urls]

    monkeypatch.setattr(api, 'verificar_alternativas', fake)
    body = {'urls': ['https://x.com/1']}

    assert (await _call('POST', '/verificar-alternativas', token=None, json=body)).status_code == 401
    res = await _call('POST', '/verificar-alternativas', json=body)
    assert res.status_code == 200
    assert res.json()['resultados'][0]['url'] == 'https://x.com/1'
    assert (await _call('POST', '/verificar-alternativas', json={'urls': []})).status_code == 422
