"""La tool de Ficha Propio del copiloto: link del portal → link de la ficha nuestra.

Lo que fija este archivo:

- `generar_ficha_propia` usa los MISMOS servicios que el botón "Generar Ficha
  Propio" (importar + enriquecer), así la ficha del chat es la misma de la web.
- Devuelve el link público `/p/{id}`, que reemplaza al del portal.
- Si se pide un agente, la ficha sale a su nombre (como el selector de la web).
- Si el portal no se pudo leer, vuelve un error con el motivo, nunca un link
  a una ficha que no existe.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.core.config import settings
from app.graphs.copilot import ficha_tools
from app.graphs.copilot.tools import TOOL_DEFINITIONS, CopilotDeps, execute_tool


class _Res:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


class _Query:
    def __init__(self, db: '_FakeSupabase', table: str) -> None:
        self._db = db
        self._table = table
        self._eq: list[tuple[str, Any]] = []
        self._update: dict[str, Any] | None = None

    def update(self, patch: dict[str, Any]) -> '_Query':
        self._update = patch
        return self

    def eq(self, column: str, value: Any) -> '_Query':
        self._eq.append((column, value))
        return self

    async def execute(self) -> _Res:
        rows = [
            r for r in self._db.tables.setdefault(self._table, [])
            if all(r.get(c) == v for c, v in self._eq)
        ]
        if self._update is not None:
            for r in rows:
                r.update(self._update)
        return _Res([dict(r) for r in rows])


class _FakeSupabase:
    def __init__(self, tables: dict[str, list[dict[str, Any]]]) -> None:
        self.tables = tables

    def table(self, name: str) -> _Query:
        return _Query(self, name)


async def _never_launch(_consulta: str) -> str:
    raise AssertionError('no debería lanzar búsquedas')


_URL = 'https://www.zonaprop.com.ar/propiedades/clasificado/depto-58532575.html'


@pytest.fixture
def portal(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Reemplaza importar y enriquecer; registra cómo se llamaron."""
    calls: dict[str, Any] = {'import': [], 'enrich': []}
    prop = {
        'id': 'p-1', 'titulo': 'Depto 2 amb', 'direccion': '7 y 50, La Plata',
        'precio': 95000, 'moneda': 'USD', 'url_origen': _URL, 'agente_email': None,
    }

    async def fake_import(sb: Any, url: str) -> dict[str, Any]:
        calls['import'].append(url)
        sb.tables.setdefault('properties', []).append(dict(prop))
        return {'property': dict(prop), 'created': True, 'gallery_complete': True}

    async def fake_enrich(p: dict[str, Any], _sb: Any, *, refresh_gallery: bool = True) -> dict[str, Any]:
        calls['enrich'].append(refresh_gallery)
        return {**p, 'ficha_enriched': True}

    monkeypatch.setattr(ficha_tools.importer, 'import_property_from_url', fake_import)
    monkeypatch.setattr(ficha_tools.ficha, 'enrich_ficha', fake_enrich)
    monkeypatch.setattr(settings, 'FRONTEND_URL', 'https://app.test')
    return calls


def test_tool_is_offered_to_the_model() -> None:
    names = {t['name'] for t in TOOL_DEFINITIONS}
    assert 'generar_ficha_propia' in names


async def test_returns_our_public_link_instead_of_the_portal(portal: dict[str, Any]) -> None:
    sb = _FakeSupabase({})
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool('generar_ficha_propia', {'url': _URL}, deps)

    assert not result.is_error
    assert result.content['link'] == 'https://app.test/p/p-1'
    assert result.content['url_original'] == _URL
    assert portal['import'] == [_URL]
    # La galería ya se verificó en el import: no se vuelve a pedir.
    assert portal['enrich'] == [False]


async def test_stamps_the_requested_agent(portal: dict[str, Any]) -> None:
    sb = _FakeSupabase({})
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool(
        'generar_ficha_propia', {'url': _URL, 'agente': 'nahir'}, deps,
    )

    assert not result.is_error
    assert result.content['agente'] == 'Nahir Alí'
    assert sb.tables['properties'][0]['agente_email'] == 'nali@remax.com.ar'


async def test_portal_failure_is_an_error_without_link(
    portal: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(_sb: Any, _url: str) -> dict[str, Any]:
        raise RuntimeError('ZonaProp bloqueó la lectura')

    monkeypatch.setattr(ficha_tools.importer, 'import_property_from_url', boom)
    deps = CopilotDeps(supabase=_FakeSupabase({}), launch_search=_never_launch)

    result = await execute_tool('generar_ficha_propia', {'url': _URL}, deps)

    assert result.is_error
    assert 'ZonaProp bloqueó la lectura' in result.content['error']
    assert 'link' not in result.content


async def test_rejects_something_that_is_not_a_link(portal: dict[str, Any]) -> None:
    deps = CopilotDeps(supabase=_FakeSupabase({}), launch_search=_never_launch)

    result = await execute_tool('generar_ficha_propia', {'url': 'depto en 7 y 50'}, deps)

    assert result.is_error
    assert portal['import'] == []


# ── leer_publicacion: los datos del aviso, para cruzarlo con la Rueda del CRM ──


async def test_leer_publicacion_returns_structured_listing_data(
    portal: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_import(sb: Any, url: str) -> dict[str, Any]:
        portal['import'].append(url)
        return {'property': {
            'id': 'p-9', 'titulo': 'Casa en City Bell', 'direccion': '473 e/ 14 y 15, City Bell',
            'precio': 120000, 'moneda': 'USD', 'tipo_operacion': 'venta', 'tipo_propiedad': 'casa',
            'ambientes': 4, 'dormitorios': 3, 'banos': 2, 'cocheras': 1, 'm2_total': 300,
            'm2_cubiertos': 140, 'm2_terreno': 300, 'amenities': ['pileta', 'parrilla'],
            'descripcion': 'Hermosa casa apta crédito', 'url_origen': url,
        }, 'created': True}

    monkeypatch.setattr(ficha_tools.importer, 'import_property_from_url', fake_import)
    deps = CopilotDeps(supabase=_FakeSupabase({}), launch_search=_never_launch)

    result = await execute_tool('leer_publicacion', {'url': _URL}, deps)

    assert not result.is_error
    assert result.content == {
        'url': _URL, 'titulo': 'Casa en City Bell', 'direccion': '473 e/ 14 y 15, City Bell',
        'precio': 120000, 'moneda': 'USD', 'tipo_operacion': 'venta', 'tipo_propiedad': 'casa',
        'ambientes': 4, 'dormitorios': 3, 'banos': 2, 'cocheras': 1, 'm2_total': 300,
        'm2_cubiertos': 140, 'm2_terreno': 300, 'amenities': ['pileta', 'parrilla'],
        'descripcion': 'Hermosa casa apta crédito',
    }
    # Leer no es generar la ficha: no se gasta el enriquecimiento.
    assert portal['enrich'] == []


async def test_leer_publicacion_failure_is_an_error(
    portal: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(_sb: Any, _url: str) -> dict[str, Any]:
        raise RuntimeError('MercadoLibre no respondió')

    monkeypatch.setattr(ficha_tools.importer, 'import_property_from_url', boom)
    deps = CopilotDeps(supabase=_FakeSupabase({}), launch_search=_never_launch)

    result = await execute_tool('leer_publicacion', {'url': _URL}, deps)

    assert result.is_error
    assert 'MercadoLibre no respondió' in result.content['error']


# ── armar_seleccion: varios links → una ficha de selección para el cliente ──

_URLS = [
    'https://www.zonaprop.com.ar/propiedades/clasificado/a-1.html',
    'https://www.argenprop.com/b-2',
    'https://www.zonaprop.com.ar/propiedades/clasificado/c-3.html',
]


class _SeleccionQuery(_Query):
    def select(self, *_a: Any, **_kw: Any) -> '_SeleccionQuery':
        return self

    def insert(self, rows: dict[str, Any] | list[dict[str, Any]]) -> '_SeleccionQuery':
        self._insert = rows if isinstance(rows, list) else [rows]
        return self

    async def execute(self) -> _Res:
        nuevas = getattr(self, '_insert', None)
        if nuevas is None:
            return await super().execute()
        tabla = self._db.tables.setdefault(self._table, [])
        out = []
        for row in nuevas:
            row = {'id': f'{self._table}-{len(tabla) + 1}', **row}
            tabla.append(row)
            out.append(dict(row))
        return _Res(out)


class _SeleccionSupabase(_FakeSupabase):
    def table(self, name: str) -> _Query:
        return _SeleccionQuery(self, name)


@pytest.fixture
def portales(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Un aviso distinto por link; los links de `fallan` no se pueden leer."""
    calls: dict[str, Any] = {'import': [], 'enrich': 0, 'fallan': set()}

    async def fake_import(sb: Any, url: str) -> dict[str, Any]:
        calls['import'].append(url)
        if url in calls['fallan']:
            raise RuntimeError(f'no pude leer {url}')
        prop = {'id': f'p-{url[-6:]}', 'titulo': f'Aviso {url[-6:]}', 'agente_email': None}
        props = sb.tables.setdefault('properties', [])
        if not any(p['id'] == prop['id'] for p in props):
            props.append(dict(prop))
        return {'property': dict(prop), 'created': True, 'gallery_complete': True}

    async def fake_enrich(p: dict[str, Any], _sb: Any, *, refresh_gallery: bool = True) -> dict[str, Any]:
        calls['enrich'] += 1
        return p

    monkeypatch.setattr(ficha_tools.importer, 'import_property_from_url', fake_import)
    monkeypatch.setattr(ficha_tools.ficha, 'enrich_ficha', fake_enrich)
    monkeypatch.setattr(settings, 'FRONTEND_URL', 'https://app.test')
    return calls


def test_armar_seleccion_is_offered_to_the_model() -> None:
    assert 'armar_seleccion' in {t['name'] for t in TOOL_DEFINITIONS}


async def test_armar_seleccion_creates_one_selection_in_the_given_order(
    portales: dict[str, Any],
) -> None:
    sb = _SeleccionSupabase({})
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool(
        'armar_seleccion', {'urls': _URLS, 'cliente': 'Romina', 'agente': 'nahir'}, deps,
    )

    assert not result.is_error
    [coleccion] = sb.tables['ficha_colecciones']
    assert coleccion['titulo'] == 'Propiedades para Romina'
    assert coleccion['cliente'] == 'Romina'
    assert coleccion['agente_email'] == 'nali@remax.com.ar'
    assert result.content['link'] == f'https://app.test/s/{coleccion["id"]}'
    items = sb.tables['ficha_coleccion_items']
    assert [i['property_id'] for i in sorted(items, key=lambda i: i['orden'])] == [
        'p-1.html', 'p-om/b-2', 'p-3.html',
    ]
    assert all(i['coleccion_id'] == coleccion['id'] for i in items)
    # Cada ficha de la selección es una Ficha Propio completa, a nombre del agente.
    assert portales['enrich'] == 3
    assert {p['agente_email'] for p in sb.tables['properties']} == {'nali@remax.com.ar'}
    assert [f['link'] for f in result.content['fichas']] == [
        'https://app.test/p/p-1.html', 'https://app.test/p/p-om/b-2', 'https://app.test/p/p-3.html',
    ]
    assert result.content['fallidas'] == []


async def test_armar_seleccion_skips_unreadable_links_and_reports_them(
    portales: dict[str, Any],
) -> None:
    portales['fallan'].add(_URLS[1])
    sb = _SeleccionSupabase({})
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool('armar_seleccion', {'urls': _URLS}, deps)

    assert not result.is_error
    assert [i['property_id'] for i in sb.tables['ficha_coleccion_items']] == [
        'p-1.html', 'p-3.html',
    ]
    assert sb.tables['ficha_colecciones'][0]['titulo'] == 'Propiedades seleccionadas'
    [fallida] = result.content['fallidas']
    assert fallida['url'] == _URLS[1]
    assert 'no pude leer' in fallida['error']


async def test_armar_seleccion_without_any_readable_link_is_an_error(
    portales: dict[str, Any],
) -> None:
    portales['fallan'].update(_URLS)
    sb = _SeleccionSupabase({})
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool('armar_seleccion', {'urls': _URLS}, deps)

    assert result.is_error
    assert 'ficha_colecciones' not in sb.tables
    assert 'link' not in result.content


async def test_armar_seleccion_repeated_link_goes_in_once(portales: dict[str, Any]) -> None:
    sb = _SeleccionSupabase({})
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool(
        'armar_seleccion', {'urls': [_URLS[0], _URLS[0] + ' ', _URLS[2]]}, deps,
    )

    assert not result.is_error
    assert len(sb.tables['ficha_coleccion_items']) == 2
    assert portales['import'] == [_URLS[0], _URLS[2]]


async def test_armar_seleccion_rejects_texts_that_are_not_links(portales: dict[str, Any]) -> None:
    deps = CopilotDeps(supabase=_SeleccionSupabase({}), launch_search=_never_launch)

    result = await execute_tool('armar_seleccion', {'urls': [_URLS[0], 'depto en 7 y 50']}, deps)

    assert result.is_error
    assert 'depto en 7 y 50' in result.content['error']
    assert portales['import'] == []


# ── agregar_a_seleccion: sumar links a una selección que ya existe ─────────

_SEL = 'sel-1'


def _con_seleccion(**coleccion: Any) -> _SeleccionSupabase:
    return _SeleccionSupabase({
        'ficha_colecciones': [{'id': _SEL, 'titulo': 'Propiedades para Romina', **coleccion}],
        'ficha_coleccion_items': [
            {'id': 'i-1', 'coleccion_id': _SEL, 'property_id': 'p-1.html', 'orden': 0},
        ],
        'properties': [{'id': 'p-1.html', 'titulo': 'Aviso 1.html'}],
    })


def test_agregar_a_seleccion_is_offered_to_the_model() -> None:
    assert 'agregar_a_seleccion' in {t['name'] for t in TOOL_DEFINITIONS}


async def test_agregar_a_seleccion_appends_new_links_at_the_end(portales: dict[str, Any]) -> None:
    sb = _con_seleccion()
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool(
        'agregar_a_seleccion',
        {'seleccion': f'https://app.test/s/{_SEL}', 'urls': [_URLS[1], _URLS[2]]},
        deps,
    )

    assert not result.is_error, result.content
    items = sorted(sb.tables['ficha_coleccion_items'], key=lambda i: i['orden'])
    assert [i['property_id'] for i in items] == ['p-1.html', 'p-om/b-2', 'p-3.html']
    assert result.content['link'] == f'https://app.test/s/{_SEL}'
    assert [f['link'] for f in result.content['agregadas']] == [
        'https://app.test/p/p-om/b-2', 'https://app.test/p/p-3.html',
    ]
    assert result.content['ya_estaban'] == []
    assert result.content['fallidas'] == []
    assert portales['enrich'] == 2


async def test_agregar_a_seleccion_accepts_the_bare_id(portales: dict[str, Any]) -> None:
    sb = _con_seleccion()
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool('agregar_a_seleccion', {'seleccion': _SEL, 'urls': [_URLS[2]]}, deps)

    assert not result.is_error, result.content
    assert len(sb.tables['ficha_coleccion_items']) == 2


async def test_agregar_a_seleccion_stamps_the_selection_agent(portales: dict[str, Any]) -> None:
    sb = _con_seleccion(agente_email='nali@remax.com.ar')
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool('agregar_a_seleccion', {'seleccion': _SEL, 'urls': [_URLS[2]]}, deps)

    assert not result.is_error, result.content
    nueva = next(p for p in sb.tables['properties'] if p['id'] == 'p-3.html')
    assert nueva['agente_email'] == 'nali@remax.com.ar'


async def test_agregar_a_seleccion_does_not_duplicate_what_is_already_there(
    portales: dict[str, Any],
) -> None:
    sb = _con_seleccion()
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool(
        'agregar_a_seleccion', {'seleccion': _SEL, 'urls': [_URLS[0], _URLS[2]]}, deps,
    )

    assert not result.is_error, result.content
    assert [i['property_id'] for i in sb.tables['ficha_coleccion_items']] == ['p-1.html', 'p-3.html']
    assert [f['url_original'] for f in result.content['ya_estaban']] == [_URLS[0]]


async def test_agregar_a_seleccion_reports_unreadable_links(portales: dict[str, Any]) -> None:
    portales['fallan'].add(_URLS[1])
    sb = _con_seleccion()
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool(
        'agregar_a_seleccion', {'seleccion': _SEL, 'urls': [_URLS[1], _URLS[2]]}, deps,
    )

    assert not result.is_error, result.content
    assert [f['url'] for f in result.content['fallidas']] == [_URLS[1]]
    assert len(sb.tables['ficha_coleccion_items']) == 2


async def test_agregar_a_seleccion_unknown_selection_is_an_error(portales: dict[str, Any]) -> None:
    deps = CopilotDeps(supabase=_con_seleccion(), launch_search=_never_launch)

    result = await execute_tool(
        'agregar_a_seleccion', {'seleccion': 'https://app.test/s/otra', 'urls': [_URLS[2]]}, deps,
    )

    assert result.is_error
    assert portales['import'] == []


async def test_agregar_a_seleccion_with_no_readable_link_is_an_error(
    portales: dict[str, Any],
) -> None:
    portales['fallan'].add(_URLS[2])
    sb = _con_seleccion()
    deps = CopilotDeps(supabase=sb, launch_search=_never_launch)

    result = await execute_tool('agregar_a_seleccion', {'seleccion': _SEL, 'urls': [_URLS[2]]}, deps)

    assert result.is_error
    assert len(sb.tables['ficha_coleccion_items']) == 1
