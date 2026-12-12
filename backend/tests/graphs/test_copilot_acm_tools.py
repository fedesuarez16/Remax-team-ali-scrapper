"""Las tools de ACM del copiloto: el mismo informe que la pestaña ACM, desde el chat.

Lo que fija este archivo:

- `crear_acm` crea el informe y, si hay link, lo completa con la publicación.
  Devuelve qué datos faltan para buscar comparables: el agente se los pide al
  usuario en vez de adivinar.
- `actualizar_acm` valida con las MISMAS reglas que el autosave, y al cambiar la
  dirección ubica el punto en el mapa (sin punto no hay comparables).
- `buscar_comparables` devuelve una versión compacta y numerada; `elegir_comparables`
  los marca igual que el botón "Elegir".
- `valuar_acm` corre "Calcular con IA" y devuelve el valor de las fórmulas, no
  uno inventado por el modelo.
- Todo error de los servicios vuelve como resultado con error, con el mensaje
  pensado para el usuario.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.graphs.copilot import acm_tools
from app.graphs.copilot.tools import TOOL_DEFINITIONS, CopilotDeps, execute_tool


class _Res:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Query:
    def __init__(self, db: '_FakeSupabase', table: str) -> None:
        self._db = db
        self._table = table
        self._eq: list[tuple[str, Any]] = []
        self._in: list[tuple[str, list[Any]]] = []
        self._insert: dict[str, Any] | None = None
        self._update: dict[str, Any] | None = None

    def select(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def order(self, *_a: Any, **_kw: Any) -> '_Query':
        return self

    def limit(self, *_a: Any) -> '_Query':
        return self

    def eq(self, column: str, value: Any) -> '_Query':
        self._eq.append((column, value))
        return self

    def in_(self, column: str, values: list[Any]) -> '_Query':
        self._in.append((column, list(values)))
        return self

    def insert(self, row: dict[str, Any]) -> '_Query':
        self._insert = row
        return self

    def update(self, row: dict[str, Any]) -> '_Query':
        self._update = row
        return self

    def _rows(self) -> list[dict[str, Any]]:
        return [
            r for r in self._db.tables.setdefault(self._table, [])
            if all(r.get(c) == v for c, v in self._eq)
            and all(r.get(c) in vs for c, vs in self._in)
        ]

    async def execute(self) -> _Res:
        if self._insert is not None:
            row = {'id': f'{self._table}-{len(self._db.tables.get(self._table, [])) + 1}',
                   **self._insert}
            self._db.tables.setdefault(self._table, []).append(row)
            return _Res([row])
        if self._update is not None:
            rows = self._rows()
            for r in rows:
                r.update(self._update)
            return _Res(rows)
        return _Res(self._rows())


class _FakeSupabase:
    def __init__(self, tables: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.tables = tables or {}

    def table(self, name: str) -> _Query:
        return _Query(self, name)


async def _never_launch(_query: str) -> str:
    raise AssertionError('no debería lanzar una búsqueda')


def _deps(sb: Any) -> CopilotDeps:
    return CopilotDeps(supabase=sb, launch_search=_never_launch)


def _acm(**kw: Any) -> dict[str, Any]:
    base = {
        'id': 'a1', 'titulo': 'City Bell', 'direccion': 'Calle 476 1500, City Bell',
        'lat': -34.87, 'lng': -58.04, 'm2_cubiertos': 120, 'dormitorios': 3,
        'tipo_propiedad': 'casa', 'operacion': 'venta', 'radio_m': 500,
    }
    return {**base, **kw}


# ── Definiciones ──────────────────────────────────────────────────────────────

def test_acm_tools_are_registered_and_strict() -> None:
    nombres = {t['name'] for t in TOOL_DEFINITIONS}
    assert {'crear_acm', 'ver_acm', 'actualizar_acm', 'buscar_comparables',
            'elegir_comparables', 'valuar_acm', 'listar_acms'} <= nombres
    for tool in TOOL_DEFINITIONS:
        assert tool['input_schema']['additionalProperties'] is False


def test_strict_tools_fit_the_api_optional_parameter_limit() -> None:
    # La API rechaza (400) más de 24 opcionales sumando todas las tools strict.
    strict = [t for t in TOOL_DEFINITIONS if t.get('strict')]
    opcionales = sum(
        len(set(t['input_schema']['properties']) - set(t['input_schema'].get('required', [])))
        for t in strict
    )
    assert len(strict) <= 20
    assert opcionales <= 24


# ── crear_acm ─────────────────────────────────────────────────────────────────

async def test_crear_acm_with_link_imports_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    sb = _FakeSupabase()
    vistos: list[str] = []

    async def fake_importar(sb_: Any, acm: dict[str, Any], url: str) -> dict[str, Any]:
        vistos.append(url)
        sb_.tables['acms'][0].update(_acm(id=acm['id']))
        return {'aplicados': ['direccion', 'm2_cubiertos'], 'conflictos': [],
                'fotos': {'copiadas': 4, 'omitidas': 0}, 'direccion_sugerida': None}

    monkeypatch.setattr(acm_tools.acm_importar, 'importar', fake_importar)
    r = await execute_tool('crear_acm', {'url': 'https://zonaprop.com.ar/x.html'}, _deps(sb))

    assert not r.is_error
    assert vistos == ['https://zonaprop.com.ar/x.html']
    assert r.content['acm_id'] == 'acms-1'
    assert r.content['faltan'] == []
    assert r.content['estado'] == 'faltan_comparables'
    assert r.content['fotos_copiadas'] == 4
    assert r.content['link'].endswith('/acm/acms-1')


async def test_crear_acm_without_link_reports_missing_fields() -> None:
    sb = _FakeSupabase()
    r = await execute_tool('crear_acm', {'titulo': 'Casa de Juan'}, _deps(sb))

    assert not r.is_error
    assert sb.tables['acms'][0]['titulo'] == 'Casa de Juan'
    assert r.content['estado'] == 'falta_propiedad'
    assert set(r.content['faltan']) == {'direccion', 'ubicacion', 'm2_cubiertos', 'dormitorios'}


async def test_crear_acm_import_error_keeps_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_importar(*_a: Any) -> dict[str, Any]:
        raise acm_tools.acm_importar.ImportarError('No pudimos leer esa publicación.')

    monkeypatch.setattr(acm_tools.acm_importar, 'importar', fake_importar)
    sb = _FakeSupabase()
    r = await execute_tool('crear_acm', {'url': 'https://x.com/1'}, _deps(sb))

    assert not r.is_error
    assert r.content['acm_id'] == 'acms-1'
    assert r.content['error_importacion'] == 'No pudimos leer esa publicación.'


# ── actualizar_acm ────────────────────────────────────────────────────────────

async def test_actualizar_acm_geocodes_new_address(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_ubicar(sujeto: dict[str, Any]) -> tuple[float, float]:
        assert sujeto['direccion'] == 'Calle 13 1234, La Plata'
        return (-34.92, -57.95)

    monkeypatch.setattr(acm_tools, '_ubicar_sujeto', fake_ubicar)
    sb = _FakeSupabase({'acms': [_acm(direccion=None, lat=None, lng=None)]})
    r = await execute_tool('actualizar_acm', {
        'acm_id': 'a1', 'direccion': 'Calle 13 1234, La Plata', 'dormitorios': 2,
    }, _deps(sb))

    assert not r.is_error
    fila = sb.tables['acms'][0]
    assert (fila['lat'], fila['lng'], fila['dormitorios']) == (-34.92, -57.95, 2)
    assert r.content['faltan'] == []


async def test_actualizar_acm_rejects_invalid_values() -> None:
    sb = _FakeSupabase({'acms': [_acm()]})
    r = await execute_tool('actualizar_acm', {'acm_id': 'a1', 'dormitorios': -1}, _deps(sb))
    assert r.is_error
    assert 'dormitorios' in r.content['error']


async def test_unknown_acm_is_error() -> None:
    r = await execute_tool('ver_acm', {'acm_id': 'nope'}, _deps(_FakeSupabase()))
    assert r.is_error
    assert 'nope' in r.content['error']


# ── comparables ───────────────────────────────────────────────────────────────

async def test_buscar_comparables_compacts_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_buscar(_sb: Any, _prov: Any, acm: dict[str, Any], **kw: Any) -> dict[str, Any]:
        assert acm['id'] == 'a1'
        comps = [{
            'id': f'p{i}', 'numero': i, 'score': 90 - i, 'etiqueta': 'Muy parecida',
            'motivo': 'misma zona', 'precio': 100000 + i, 'moneda': 'USD',
            'm2_cubiertos': 110, 'dormitorios': 3, 'direccion': 'Calle', 'distancia_m': 200,
            'url_origen': f'https://x/{i}', 'elegida': False, 'descripcion': 'x' * 5000,
            'factores': [{'clave': 'm2'}],
        } for i in range(1, 21)]
        return {'comparables': comps, 'total': 20, 'hay_mas': False, 'radio_m': 500,
                'zona': False, 'ordenada_ia': False}

    monkeypatch.setattr(acm_tools.acm_comparables, 'buscar', fake_buscar)
    sb = _FakeSupabase({'acms': [_acm()]})
    r = await execute_tool('buscar_comparables', {'acm_id': 'a1', 'limite': 5}, _deps(sb))

    assert not r.is_error
    assert r.content['total'] == 20
    assert len(r.content['comparables']) == 5
    primero = r.content['comparables'][0]
    assert primero['id'] == 'p1' and primero['score'] == 89
    assert 'descripcion' not in primero and 'factores' not in primero


async def test_buscar_comparables_without_location_is_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_buscar(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise ValueError('Cargá la ubicación de la propiedad para buscar comparables.')

    monkeypatch.setattr(acm_tools.acm_comparables, 'buscar', fake_buscar)
    sb = _FakeSupabase({'acms': [_acm(lat=None)]})
    r = await execute_tool('buscar_comparables', {'acm_id': 'a1'}, _deps(sb))
    assert r.is_error
    assert 'ubicación' in r.content['error']


async def test_elegir_comparables_marks_each(monkeypatch: pytest.MonkeyPatch) -> None:
    marcados: list[tuple[str, bool | None]] = []

    async def fake_marcar(_sb: Any, _acm: dict[str, Any], pid: str, *,
                          elegida: bool | None = None, **_kw: Any) -> int:
        if pid == 'malo':
            raise LookupError('No encontramos ese aviso.')
        marcados.append((pid, elegida))
        return len(marcados)

    monkeypatch.setattr(acm_tools.acm_comparables, 'marcar', fake_marcar)
    sb = _FakeSupabase({'acms': [_acm()]})
    r = await execute_tool('elegir_comparables', {
        'acm_id': 'a1', 'property_ids': ['p1', 'malo', 'p2'],
    }, _deps(sb))

    assert not r.is_error
    assert marcados == [('p1', True), ('p2', True)]
    assert r.content['elegidos'] == 2
    assert r.content['no_encontrados'] == ['malo']


# ── valuación ─────────────────────────────────────────────────────────────────

async def test_valuar_acm_returns_formula_value(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_correr(_sb: Any, acm: dict[str, Any], pedido: str) -> dict[str, Any]:
        assert pedido == 'Haceme el ACM'
        return {
            'version': 2, 'confianza': 'media',
            'resultado': {'valor': 150000, 'usd_m2_final': 1250, 'incluidos': 4,
                          'rango': {'min': 140000, 'max': 160000}, 'comparables': []},
            'ia': {'resumen': 'Ajusté por antigüedad.', 'preguntas': ['¿Tiene cochera?'],
                   'sugerencias': [], 'metodo': 'x', 'respuesta': {}},
        }

    monkeypatch.setattr(acm_tools.acm_informe, 'correr_ia', fake_correr)
    sb = _FakeSupabase({'acms': [_acm()]})
    r = await execute_tool('valuar_acm', {'acm_id': 'a1'}, _deps(sb))

    assert not r.is_error
    assert r.content['valor'] == 150000
    assert r.content['confianza'] == 'media'
    assert r.content['version'] == 2
    assert r.content['preguntas'] == ['¿Tiene cochera?']
    assert r.content['link'].endswith('/acm/a1')


async def test_valuar_acm_without_comparables_is_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_correr(*_a: Any) -> dict[str, Any]:
        raise ValueError('Elegí al menos un comparable para que la IA arme el ACM.')

    monkeypatch.setattr(acm_tools.acm_informe, 'correr_ia', fake_correr)
    sb = _FakeSupabase({'acms': [_acm()]})
    r = await execute_tool('valuar_acm', {'acm_id': 'a1', 'pedido': 'dale'}, _deps(sb))
    assert r.is_error
    assert 'comparable' in r.content['error']


# ── lectura ───────────────────────────────────────────────────────────────────

async def test_listar_acms_filters_by_text() -> None:
    sb = _FakeSupabase({'acms': [
        _acm(id='a1', titulo='City Bell', updated_at='2026-12-01'),
        _acm(id='a2', titulo='Gonnet', direccion='Calle 15, Gonnet', updated_at='2026-12-02'),
    ]})
    r = await execute_tool('listar_acms', {'q': 'gonnet'}, _deps(sb))

    assert not r.is_error
    assert [a['acm_id'] for a in r.content['acms']] == ['a2']


async def test_ver_acm_includes_last_valuation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_ultima(_sb: Any, acm_id: str) -> dict[str, Any]:
        return {'version': 3, 'confianza': 'alta', 'resultado': {'valor': 99000}}

    monkeypatch.setattr(acm_tools.acm_informe, 'ultima_valuacion', fake_ultima)
    sb = _FakeSupabase({'acms': [_acm()], 'acm_comparables': [
        {'acm_id': 'a1', 'property_id': 'p1', 'elegida': True},
    ]})
    r = await execute_tool('ver_acm', {'acm_id': 'a1'}, _deps(sb))

    assert not r.is_error
    assert r.content['elegidos'] == 1
    assert r.content['estado'] == 'listo'
    assert r.content['valuacion'] == {'version': 3, 'valor': 99000, 'confianza': 'alta'}
