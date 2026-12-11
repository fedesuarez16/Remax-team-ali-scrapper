"""A barrio cerrado picked in the chat IS the zona.

The picker sends catalogue ids, so the query text only has to say WHAT is
wanted ("casas", "lotes en venta"). `parse_query` used to stop any query whose
text named no zona and ask "¿En qué barrio o ciudad buscás?" — before routing
ever looked at the picked barrio — so choosing one and typing "casas" searched
nothing at all.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.graphs.extraction import nodes
from app.models.property import ScrapingFilters

_BARRIO = {
    'id': 'b-1', 'nombre': 'Grand Bell', 'localidad': 'City Bell, La Plata',
    'aliases': [], 'portal_refs': [],
}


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
    def __init__(self, tool_input: dict[str, Any] | None) -> None:
        self.content = [_ToolUse(tool_input)] if tool_input is not None else []
        self.usage = _Usage()


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    async def _fake_dispatch(name: Any, _data: Any, config: Any = None) -> None:
        seen.append(name)

    monkeypatch.setattr(nodes, 'adispatch_custom_event', _fake_dispatch)
    return seen


def _stub_llm(monkeypatch: pytest.MonkeyPatch, msg: _Msg) -> None:
    async def _create(**_kwargs: Any) -> Any:
        return msg

    monkeypatch.setattr(nodes._client.messages, 'create', _create)


_CONFIG: dict = {'configurable': {'supabase': None}}


async def test_picked_barrio_skips_the_zona_question(
    monkeypatch: pytest.MonkeyPatch, events: list[str],
) -> None:
    _stub_llm(monkeypatch, _Msg({'tipo_propiedad': 'casa'}))

    result = await nodes.parse_query(
        {'query': 'casas', 'job_id': 'j', 'barrios_cerrados': [_BARRIO]}, _CONFIG)

    assert result['clarification_needed'] is False
    assert result['filters'] is not None
    assert 'clarification' not in events


async def test_picked_barrio_searches_everything_when_the_text_says_nothing(
    monkeypatch: pytest.MonkeyPatch, events: list[str],
) -> None:
    _stub_llm(monkeypatch, _Msg(None))

    result = await nodes.parse_query(
        {'query': 'hola', 'job_id': 'j', 'barrios_cerrados': [_BARRIO]}, _CONFIG)

    assert result['clarification_needed'] is False
    assert isinstance(result['filters'], ScrapingFilters)
    assert 'clarification' not in events


async def test_picked_barrio_drops_the_text_zona_from_ranking(
    monkeypatch: pytest.MonkeyPatch, events: list[str],
) -> None:
    """The barrio branches already keep only listings that name the barrio; a
    text zona on top would demote the ones whose `direccion` omits it."""
    _stub_llm(monkeypatch, _Msg({'zonas': ['Grand Bell'], 'tipo_propiedad': 'casa'}))

    result = await nodes.parse_query(
        {'query': 'Propiedades en Grand Bell', 'job_id': 'j',
         'barrios_cerrados': [_BARRIO]}, _CONFIG)

    filters = result['filters']
    assert filters.zonas == [] and filters.zona is None
    assert nodes._zonas_pedidas(filters) == []


async def test_without_a_barrio_a_missing_zona_still_asks(
    monkeypatch: pytest.MonkeyPatch, events: list[str],
) -> None:
    _stub_llm(monkeypatch, _Msg({'tipo_propiedad': 'casa'}))

    result = await nodes.parse_query({'query': 'casas', 'job_id': 'j'}, _CONFIG)

    assert result['clarification_needed'] is True
    assert events == ['clarification']


def test_route_fans_out_the_barrio_when_the_text_named_no_zona() -> None:
    sends = nodes.route_after_parse({
        'clarification_needed': False,
        'filters': ScrapingFilters(),
        'job_id': 'j',
        'barrios_cerrados': [_BARRIO],
        'source_selection': {
            'buscar_portales': True, 'portales': ['zonaprop'],
            'buscar_inmobiliarias': False, 'inmobiliarias': [],
        },
    })

    assert isinstance(sends, list) and sends
    zonas = {send.arg['filters'].zona for send in sends}
    assert all('Grand Bell' in z for z in zonas)
