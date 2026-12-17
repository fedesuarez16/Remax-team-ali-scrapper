"""Una búsqueda "zona 48 y 1" guarda en el job un círculo de 600 m.

El resto ya existe: GET /scraping/{job_id}/properties clasifica cada aviso
dentro/fuera del `polygon` del job y el mapa muestra sólo los de adentro.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.graphs.extraction import nodes


class _Usage:
    input_tokens = 100
    output_tokens = 10
    cache_creation_input_tokens = None
    cache_read_input_tokens = None


class _ToolUse:
    type = 'tool_use'

    def __init__(self, payload: dict[str, Any]) -> None:
        self.input = payload


class _Msg:
    def __init__(self, tool_input: dict[str, Any]) -> None:
        self.content = [_ToolUse(tool_input)]
        self.usage = _Usage()


class _Query:
    def __init__(self, log: list[tuple[str, Any]]) -> None:
        self._log = log

    def update(self, data: dict[str, Any]) -> _Query:
        self._log.append(('update', data))
        return self

    def insert(self, data: Any) -> _Query:
        return self

    def eq(self, col: str, val: Any) -> _Query:
        self._log.append(('eq', (col, val)))
        return self

    def is_(self, col: str, val: Any) -> _Query:
        self._log.append(('is_', (col, val)))
        return self

    async def execute(self) -> Any:
        return type('R', (), {'data': []})()


class _Sb:
    def __init__(self) -> None:
        self.log: list[tuple[str, Any]] = []

    def table(self, name: str) -> _Query:
        self.log.append(('table', name))
        return _Query(self.log)


@pytest.fixture(autouse=True)
def _sin_eventos(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_dispatch(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(nodes, 'adispatch_custom_event', _fake_dispatch)
    monkeypatch.setattr(nodes, 'record_llm_usage', _fake_dispatch)


def _stub_llm(monkeypatch: pytest.MonkeyPatch, tool_input: dict[str, Any]) -> None:
    async def _create(**_kwargs: Any) -> Any:
        return _Msg(tool_input)

    monkeypatch.setattr(nodes._client.messages, 'create', _create)


def _poligono_guardado(sb: _Sb) -> Any:
    updates = [d for op, d in sb.log if op == 'update' and 'polygon' in d]
    return updates[0]['polygon'] if updates else None


async def test_reference_corner_saves_a_circle_on_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_llm(monkeypatch, {'zonas': ['La Plata, La Plata'], 'referencia': '48 y 1'})
    sb = _Sb()

    result = await nodes.parse_query(
        {'query': 'deptos zona calle 48 y 1', 'job_id': 'job-1'},
        {'configurable': {'supabase': sb}})

    assert result['clarification_needed'] is False
    assert result['filters'].referencia == '48 y 1'
    poligono = _poligono_guardado(sb)
    assert poligono is not None and len(poligono) >= 16
    assert ('eq', ('id', 'job-1')) in sb.log
    # Un polígono que dibujó el usuario manda: sólo se completa si no hay.
    assert ('is_', ('polygon', 'null')) in sb.log


async def test_search_without_reference_leaves_the_job_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_llm(monkeypatch, {'zonas': ['La Plata, La Plata']})
    sb = _Sb()

    await nodes.parse_query({'query': 'deptos en el casco', 'job_id': 'job-1'},
                            {'configurable': {'supabase': sb}})

    assert _poligono_guardado(sb) is None


async def test_unlocatable_reference_does_not_block_the_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_llm(monkeypatch, {'zonas': ['La Plata, La Plata'], 'referencia': 'la plaza'})

    async def _nada(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(nodes, 'ubicar_referencia', _nada)
    sb = _Sb()

    result = await nodes.parse_query({'query': 'cerca de la plaza', 'job_id': 'job-1'},
                                     {'configurable': {'supabase': sb}})

    assert result['clarification_needed'] is False
    assert _poligono_guardado(sb) is None


async def test_reference_without_supabase_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_llm(monkeypatch, {'zonas': ['La Plata, La Plata'], 'referencia': '48 y 1'})

    result = await nodes.parse_query({'query': 'zona 48 y 1', 'job_id': 'job-1'},
                                     {'configurable': {'supabase': None}})

    assert result['clarification_needed'] is False
