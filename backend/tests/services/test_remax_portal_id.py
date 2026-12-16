"""RE/MAX reutiliza URLs: la misma `/listings/<slug>` pasa a otro aviso cuando
el anterior se da de baja (medido 2026-12-16: 143 de 3572 URLs con filas de
otra dirección y otros m²; `casa-en-venta-city-bell-11` fue 478 e/ 11 y 12 a
USD 240.000 y después 28 e/ 470 y 471 a USD 190.000).

La URL no identifica el aviso; el `id` de la API sí. Se guarda en
`properties.portal_id`, y dos filas con `portal_id` distinto nunca son el mismo
aviso aunque compartan URL. Las filas viejas no lo tienen (`null`): con ellas
rige la regla de antes, para no perder su historial de precio.
"""
from typing import Any

import pytest

from app.graphs.extraction import nodes
from app.models.property import NormalizedProperty
from app.services import apify, importer
from app.services.indicadores import misma_publicacion

_URL = 'https://www.remax.com.ar/listings/casa-en-venta-city-bell-11'


def _fila(**kw: Any) -> dict[str, Any]:
    return {'url_origen': _URL, 'tipo_operacion': 'venta', 'fuente': 'remax', **kw}


# ── regla de "mismo aviso" ────────────────────────────────────────────────────

def test_same_url_with_different_remax_ids_is_another_listing() -> None:
    assert not misma_publicacion(_fila(portal_id='a'), _fila(portal_id='b'))


def test_same_url_and_same_remax_id_is_the_same_listing() -> None:
    assert misma_publicacion(_fila(portal_id='a'), _fila(portal_id='a'))


def test_rows_without_id_keep_the_url_rule() -> None:
    assert misma_publicacion(_fila(portal_id='a'), _fila(portal_id=None))
    assert misma_publicacion(_fila(), _fila())


# ── el id llega a la fila ─────────────────────────────────────────────────────

def test_remax_normalizer_carries_the_listing_id() -> None:
    raw = apify._norm_remax({
        'id': 'abc-123', 'slug': 'casa-en-venta-city-bell-11',
        'operation': {'value': 'sale'}, 'currency': {'value': 'USD'},
        'type': {'value': 'casa'}, 'price': 190000, 'displayAddress': '28 e/ 470 y 471',
    }, 'City Bell')
    assert raw is not None and raw.portal_id == 'abc-123'


def test_scraped_row_is_written_with_its_portal_id() -> None:
    prop = NormalizedProperty(
        direccion='28 e/ 470 y 471', tipo_operacion='venta', fuente='remax',
        url_origen=_URL, portal_id='abc-123',
    )
    assert nodes._prop_to_dict(prop, None)['portal_id'] == 'abc-123'


async def test_rows_kept_by_the_insert_ignore_get_their_portal_id() -> None:
    calls: list[tuple[str, dict]] = []

    class _RPC:
        async def execute(self) -> None:
            return None

    class _SB:
        def rpc(self, name: str, params: dict) -> _RPC:
            calls.append((name, params))
            return _RPC()

    props = [
        NormalizedProperty(direccion='28 e/ 470 y 471', precio=190000, tipo_operacion='venta',
                           fuente='remax', url_origen=_URL, portal_id='abc-123'),
        NormalizedProperty(direccion='Calle 1', tipo_operacion='venta', fuente='zonaprop',
                           url_origen='https://www.zonaprop.com.ar/x.html'),
    ]
    await nodes._fill_missing_portal_ids(_SB(), props)

    assert calls == [('properties_completar_portal_id', {'filas': [{
        'url_origen': _URL, 'direccion': '28 e/ 470 y 471', 'precio': 190000.0,
        'tipo_operacion': 'venta', 'portal_id': 'abc-123',
    }]})]


# ── import por link ───────────────────────────────────────────────────────────

class _Query:
    def __init__(self, sb: '_FakeSB') -> None:
        self.sb = sb
        self.filtros: dict[str, Any] = {}
        self.fila: dict[str, Any] | None = None

    def select(self, *_a: Any) -> '_Query':
        return self

    def eq(self, col: str, val: Any) -> '_Query':
        self.filtros[col] = val
        return self

    def limit(self, *_a: Any) -> '_Query':
        return self

    def insert(self, fila: dict[str, Any]) -> '_Query':
        self.fila = fila
        return self

    async def execute(self) -> Any:
        class _R:
            data: list[dict[str, Any]]
        r = _R()
        if self.fila is not None:
            self.sb.insertadas.append(self.fila)
            r.data = [{**self.fila, 'id': 'nueva'}]
            return r
        self.sb.consultas.append(self.filtros)
        r.data = [f for f in self.sb.filas
                  if all(f.get(k) == v for k, v in self.filtros.items())][:1]
        return r


class _FakeSB:
    def __init__(self, filas: list[dict[str, Any]]) -> None:
        self.filas = filas
        self.consultas: list[dict[str, Any]] = []
        self.insertadas: list[dict[str, Any]] = []

    def table(self, _name: str) -> _Query:
        return _Query(self)


@pytest.fixture
def aviso_actual(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _item(url: str, **_kw: Any) -> dict[str, Any]:
        return {'id': 'nuevo-id', 'slug': 'casa-en-venta-city-bell-11'}
    monkeypatch.setattr(importer, 'remax_listing_from_url', _item)

    async def _page(url: str) -> tuple[str, list[str]]:
        return 'x' * 200, []
    monkeypatch.setattr(importer, '_fetch_page', _page)

    async def _llm(url: str, text: str) -> tuple[dict[str, Any], None]:
        return {'encontrada': True, 'direccion': '28 e/ 470 y 471', 'precio': 190000}, None
    monkeypatch.setattr(importer, '_extract_llm', _llm)

    async def _nada(*_a: Any, **_k: Any) -> list[str]:
        return []
    monkeypatch.setattr(importer, 'record_llm_usage', _nada)
    monkeypatch.setattr(importer, 'portal_gallery_from_url', _nada)


async def test_import_ignores_a_stored_row_of_the_previous_listing(aviso_actual: None) -> None:
    sb = _FakeSB([{'id': 'vieja', 'url_origen': _URL, 'portal_id': None,
                   'direccion': '478 e/ 11 y 12'}])

    r = await importer.import_property_from_url(sb, _URL)

    assert r['created'] is True
    assert sb.insertadas[0]['portal_id'] == 'nuevo-id'
    assert sb.consultas[0] == {'url_origen': _URL, 'portal_id': 'nuevo-id'}


async def test_import_reuses_the_stored_row_of_the_same_listing(aviso_actual: None) -> None:
    sb = _FakeSB([{'id': 'misma', 'url_origen': _URL, 'portal_id': 'nuevo-id'}])

    r = await importer.import_property_from_url(sb, _URL)

    assert r == {'property': sb.filas[0], 'created': False}
    assert sb.insertadas == []
