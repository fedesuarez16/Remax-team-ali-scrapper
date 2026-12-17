"""Las tools del copiloto: lo único que el agente puede HACER en el sistema.

Lo que fija este archivo:

- `buscar_propiedades` lanza la búsqueda y devuelve el job_id SIN esperarla.
  Una búsqueda tarda minutos; si la tool bloqueara, el turno del chat (y más
  adelante el webhook de WhatsApp) quedaría colgado todo ese tiempo.
- `estado_busqueda` lee la fila del job, incluido `error_msg`: es por donde le
  llega al agente una aclaración pendiente ("¿en qué zona?").
- `listar_resultados` filtra en el backend y devuelve una versión compacta: el
  modelo no necesita 40 columnas por propiedad, y cada una cuesta tokens.
- Un fallo de tool vuelve como resultado con error, nunca como excepción: el
  agente tiene que poder contárselo al usuario y seguir la conversación.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.graphs.copilot.tools import TOOL_DEFINITIONS, CopilotDeps, execute_tool


class _Res:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Query:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self._eq: list[tuple[str, Any]] = []

    def select(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def eq(self, column: str, value: Any) -> '_Query':
        self._eq.append((column, value))
        return self

    def order(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def range(self, *_a: Any) -> '_Query':  # la paginación de job_results
        return self

    async def execute(self) -> _Res:
        return _Res([r for r in self._rows if all(r.get(c) == v for c, v in self._eq)])


class _FakeSupabase:
    def __init__(self, tables: dict[str, list[dict[str, Any]]]) -> None:
        self.tables = tables

    def table(self, name: str) -> _Query:
        return _Query(self.tables.get(name, []))


def _prop(pid: str, **kw: Any) -> dict[str, Any]:
    base = {
        'id': pid, 'titulo': f'Prop {pid}', 'direccion': 'Calle 1', 'precio': 100000.0,
        'moneda': 'USD', 'tipo_operacion': 'venta', 'tipo_propiedad': 'casa',
        'ambientes': 3, 'fuente': 'zonaprop', 'url_origen': f'https://x/{pid}',
        'imagenes': ['a.jpg'], 'descripcion': 'larguísima ' * 200,
    }
    return {**base, **kw}


def _job_results(job_id: str, props: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {'job_id': job_id, 'property_id': p['id'], 'matches_criteria': True, 'properties': p}
        for p in props
    ]


async def _never_launch(_query: str) -> str:
    raise AssertionError('no debería lanzar una búsqueda')


def _deps(sb: Any = None, launch: Any = _never_launch) -> CopilotDeps:
    return CopilotDeps(supabase=sb, launch_search=launch)


# ── Definiciones ──────────────────────────────────────────────────────────────

def test_tool_definitions_are_strict_and_named() -> None:
    names = {t['name'] for t in TOOL_DEFINITIONS}
    assert {'buscar_propiedades', 'estado_busqueda', 'listar_resultados'} <= names
    for tool in TOOL_DEFINITIONS:
        if tool['name'] in ('buscar_propiedades', 'estado_busqueda', 'listar_resultados'):
            assert tool['strict'] is True
        assert tool['input_schema']['additionalProperties'] is False


# ── buscar_propiedades ────────────────────────────────────────────────────────

async def test_buscar_launches_search_and_returns_job_id() -> None:
    launched: list[str] = []

    async def launch(query: str) -> str:
        launched.append(query)
        return 'job-123'

    result = await execute_tool(
        'buscar_propiedades', {'consulta': 'casa 3 ambientes en City Bell'}, _deps(launch=launch),
    )

    assert launched == ['casa 3 ambientes en City Bell']
    assert result.is_error is False
    assert result.content['job_id'] == 'job-123'


async def test_buscar_rejects_blank_query_without_launching() -> None:
    result = await execute_tool('buscar_propiedades', {'consulta': '   '}, _deps())

    assert result.is_error is True


async def test_buscar_failure_becomes_error_result() -> None:
    async def launch(_query: str) -> str:
        raise RuntimeError('supabase caído')

    result = await execute_tool('buscar_propiedades', {'consulta': 'depto'}, _deps(launch=launch))

    assert result.is_error is True
    assert 'supabase caído' in result.content['error']


# ── estado_busqueda ───────────────────────────────────────────────────────────

async def test_estado_reports_job_row() -> None:
    sb = _FakeSupabase({'scraping_jobs': [{
        'id': 'job-1', 'estado': 'done', 'prop_count': 12, 'error_msg': None,
        'query_raw': 'casa en Gonnet',
    }]})

    result = await execute_tool('estado_busqueda', {'job_id': 'job-1'}, _deps(sb))

    assert result.is_error is False
    assert result.content['estado'] == 'done'
    assert result.content['prop_count'] == 12


async def test_estado_surfaces_pending_clarification() -> None:
    sb = _FakeSupabase({'scraping_jobs': [{
        'id': 'job-1', 'estado': 'error', 'prop_count': 0,
        'error_msg': 'No pude identificar la zona. ¿En qué barrio o ciudad buscás?',
        'query_raw': 'casa',
    }]})

    result = await execute_tool('estado_busqueda', {'job_id': 'job-1'}, _deps(sb))

    assert 'zona' in result.content['error_msg']


async def test_estado_unknown_job_is_error() -> None:
    result = await execute_tool(
        'estado_busqueda', {'job_id': 'nope'}, _deps(_FakeSupabase({'scraping_jobs': []})),
    )

    assert result.is_error is True


# ── listar_resultados ─────────────────────────────────────────────────────────

async def test_listar_filters_and_compacts() -> None:
    props = [
        _prop('a', precio=90000.0),
        _prop('b', precio=200000.0),
        _prop('c', precio=80000.0, tipo_propiedad='departamento'),
    ]
    sb = _FakeSupabase({'search_property_results': _job_results('job-1', props)})

    result = await execute_tool(
        'listar_resultados',
        {'job_id': 'job-1', 'precio_max': 150000, 'tipo_propiedad': 'casa'},
        _deps(sb),
    )

    assert result.is_error is False
    assert result.content['total'] == 1
    [item] = result.content['propiedades']
    assert item['id'] == 'a'
    assert item['url'] == 'https://x/a'
    # Compacto: la descripción entera no viaja al modelo.
    assert 'descripcion' not in item


async def test_listar_respects_limit_but_reports_total() -> None:
    props = [_prop(str(i)) for i in range(15)]
    sb = _FakeSupabase({'search_property_results': _job_results('job-1', props)})

    result = await execute_tool('listar_resultados', {'job_id': 'job-1', 'limite': 5}, _deps(sb))

    assert result.content['total'] == 15
    assert len(result.content['propiedades']) == 5


async def test_listar_price_filter_skips_other_currency() -> None:
    """Un tope en USD no puede comparar contra un precio en pesos."""
    props = [_prop('usd', precio=90000.0), _prop('ars', precio=50000.0, moneda='ARS')]
    sb = _FakeSupabase({'search_property_results': _job_results('job-1', props)})

    result = await execute_tool(
        'listar_resultados', {'job_id': 'job-1', 'precio_max': 100000, 'moneda': 'USD'}, _deps(sb),
    )

    assert [p['id'] for p in result.content['propiedades']] == ['usd']


async def test_listar_excludes_non_matching_by_default() -> None:
    rows = _job_results('job-1', [_prop('ok'), _prop('ruido')])
    rows[1]['matches_criteria'] = False
    sb = _FakeSupabase({'search_property_results': rows})

    result = await execute_tool('listar_resultados', {'job_id': 'job-1'}, _deps(sb))

    assert [p['id'] for p in result.content['propiedades']] == ['ok']


async def test_unknown_tool_is_error() -> None:
    result = await execute_tool('borrar_todo', {}, _deps())

    assert result.is_error is True


@pytest.mark.parametrize('tool', ['estado_busqueda', 'listar_resultados'])
async def test_reads_without_supabase_are_errors(tool: str) -> None:
    result = await execute_tool(tool, {'job_id': 'job-1'}, _deps(sb=None))

    assert result.is_error is True
