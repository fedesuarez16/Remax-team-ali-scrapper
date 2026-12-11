"""Test-first: `POST /api/v1/acm/link` genera el ACM del link recibido."""
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


def _app(sb: Any) -> FastAPI:
    from app.api.v1.acm import router

    app = FastAPI()
    app.include_router(router, prefix='/api/v1/acm')
    app.state.supabase = sb
    return app


async def _post(sb: Any, body: dict[str, Any]) -> Any:
    async with AsyncClient(transport=ASGITransport(app=_app(sb)), base_url='http://t') as c:
        return await c.post('/api/v1/acm/link', json=body)


async def test_returns_report_for_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.v1 import acm as api

    recibido: list[str] = []

    async def fake(_sb: Any, url: str) -> dict[str, Any]:
        recibido.append(url)
        return {'sujeto': {'id': 's'}, 'comparables': []}

    monkeypatch.setattr(api, '_generar_acm', fake)
    res = await _post(object(), {'url': '  https://portal/aviso  '})
    assert res.status_code == 200
    assert res.json()['sujeto']['id'] == 's'
    assert recibido == ['https://portal/aviso']


async def test_rejects_missing_or_invalid_url() -> None:
    assert (await _post(object(), {})).status_code == 400
    assert (await _post(object(), {'url': 'zonaprop.com/x'})).status_code == 400


async def test_import_failure_is_a_422_with_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.v1 import acm as api

    async def boom(_sb: Any, _url: str) -> dict[str, Any]:
        raise RuntimeError('No se encontró una propiedad en esa página')

    monkeypatch.setattr(api, '_generar_acm', boom)
    res = await _post(object(), {'url': 'https://portal/aviso'})
    assert res.status_code == 422
    assert 'No se encontró' in res.json()['detail']


async def test_without_supabase_is_503() -> None:
    res = await _post(None, {'url': 'https://portal/aviso'})
    assert res.status_code == 503
