"""Test-first: indicadores visuales de cada propiedad (estilo Mirando).

Dos familias:
- AUTOMÁTICOS: `nueva` y `mucho_tiempo` salen de `timestamp_scrapeo` (la
  primera vez que el scraper vio la fila); `cambio_precio` sale de otra fila
  con el MISMO `url_origen` y otro precio — la clave de dedup incluye `precio`,
  así que un cambio de precio en el portal inserta una fila nueva.
- MANUALES: viven en `property_indicadores`, no en `properties`, para que la
  UI nunca escriba sobre la tabla que reescribe el scraper. `enviada` reusa
  `properties.enviada_at`.
"""
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services import indicadores as ind

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def _prop(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        'id': 'p1',
        'url_origen': 'https://portal/1',
        'precio': 100000,
        'moneda': 'USD',
        'timestamp_scrapeo': (NOW - timedelta(days=30)).isoformat(),
        'enviada_at': None,
    }
    base.update(kw)
    return base


def _ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


# ── automáticos ──────────────────────────────────────────────────────────────

def test_scraped_less_than_seven_days_ago_is_nueva() -> None:
    out = ind.resumir(_prop(timestamp_scrapeo=_ago(3)), None, [], NOW)
    assert out['nueva'] is True
    assert out['mucho_tiempo'] is False


def test_scraped_more_than_ninety_days_ago_is_mucho_tiempo() -> None:
    out = ind.resumir(_prop(timestamp_scrapeo=_ago(120)), None, [], NOW)
    assert out['nueva'] is False
    assert out['mucho_tiempo'] is True


def test_scraped_between_thresholds_is_neither() -> None:
    out = ind.resumir(_prop(timestamp_scrapeo=_ago(30)), None, [], NOW)
    assert out['nueva'] is False
    assert out['mucho_tiempo'] is False


def test_missing_scrape_date_is_neither() -> None:
    out = ind.resumir(_prop(timestamp_scrapeo=None), None, [], NOW)
    assert out['nueva'] is False
    assert out['mucho_tiempo'] is False


def test_older_row_with_same_url_and_other_price_flags_price_drop() -> None:
    prop = _prop(precio=90000, timestamp_scrapeo=_ago(2))
    older = {'id': 'p0', 'url_origen': prop['url_origen'], 'precio': 100000,
             'moneda': 'USD', 'timestamp_scrapeo': _ago(40)}
    out = ind.resumir(prop, None, [prop, older], NOW)
    assert out['cambio_precio'] == {
        'precio_anterior': 100000, 'moneda': 'USD', 'direccion': 'baja',
    }


def test_price_change_compares_against_the_latest_previous_price() -> None:
    prop = _prop(precio=120000, timestamp_scrapeo=_ago(1))
    rows = [
        prop,
        {'id': 'a', 'url_origen': prop['url_origen'], 'precio': 90000,
         'moneda': 'USD', 'timestamp_scrapeo': _ago(60)},
        {'id': 'b', 'url_origen': prop['url_origen'], 'precio': 110000,
         'moneda': 'USD', 'timestamp_scrapeo': _ago(10)},
    ]
    out = ind.resumir(prop, None, rows, NOW)
    assert out['cambio_precio']['precio_anterior'] == 110000
    assert out['cambio_precio']['direccion'] == 'sube'


def test_newer_rows_do_not_count_as_previous_price() -> None:
    prop = _prop(precio=100000, timestamp_scrapeo=_ago(40))
    newer = {'id': 'n', 'url_origen': prop['url_origen'], 'precio': 90000,
             'moneda': 'USD', 'timestamp_scrapeo': _ago(2)}
    assert ind.resumir(prop, None, [prop, newer], NOW)['cambio_precio'] is None


def test_currency_change_has_no_direction() -> None:
    prop = _prop(precio=100000, moneda='USD', timestamp_scrapeo=_ago(2))
    older = {'id': 'o', 'url_origen': prop['url_origen'], 'precio': 90000000,
             'moneda': 'ARS', 'timestamp_scrapeo': _ago(40)}
    out = ind.resumir(prop, None, [prop, older], NOW)
    assert out['cambio_precio'] == {
        'precio_anterior': 90000000, 'moneda': 'ARS', 'direccion': None,
    }


def test_rows_without_url_never_flag_price_change() -> None:
    prop = _prop(url_origen=None, timestamp_scrapeo=_ago(2))
    other = {'id': 'o', 'url_origen': None, 'precio': 1,
             'moneda': 'USD', 'timestamp_scrapeo': _ago(40)}
    assert ind.resumir(prop, None, [prop, other], NOW)['cambio_precio'] is None


def test_portal_url_is_not_listing_identity_for_googlemaps_or_instagram() -> None:
    # Una URL de googlemaps/instagram es una página con VARIOS avisos: otra fila
    # con la misma URL no es el mismo aviso con otro precio.
    for fuente in ('googlemaps', 'instagram'):
        prop = _prop(fuente=fuente, precio=90000, timestamp_scrapeo=_ago(2))
        older = {'id': 'o', 'fuente': fuente, 'url_origen': prop['url_origen'],
                 'precio': 100000, 'moneda': 'USD', 'timestamp_scrapeo': _ago(40)}
        assert ind.resumir(prop, None, [prop, older], NOW)['cambio_precio'] is None


def test_other_operation_with_same_url_is_not_a_price_change() -> None:
    prop = _prop(tipo_operacion='venta', precio=90000, timestamp_scrapeo=_ago(2))
    alquiler = {'id': 'o', 'url_origen': prop['url_origen'], 'tipo_operacion': 'alquiler',
                'precio': 500, 'moneda': 'USD', 'timestamp_scrapeo': _ago(40)}
    assert ind.resumir(prop, None, [prop, alquiler], NOW)['cambio_precio'] is None


def test_age_counts_from_the_first_time_the_listing_was_seen() -> None:
    # Re-scrapeo que insertó otra fila (precio o dirección cambiada): el aviso
    # NO es nuevo, lleva 200 días en el mercado.
    prop = _prop(timestamp_scrapeo=_ago(2))
    first = {'id': 'o', 'url_origen': prop['url_origen'], 'precio': prop['precio'],
             'moneda': 'USD', 'timestamp_scrapeo': _ago(200)}
    out = ind.resumir(prop, None, [prop, first], NOW)
    assert out['nueva'] is False
    assert out['mucho_tiempo'] is True


def test_misma_publicacion_groups_by_url_and_operation_except_multi_listing_sources() -> None:
    a = {'fuente': 'remax', 'url_origen': 'u', 'tipo_operacion': 'venta'}
    assert ind.misma_publicacion(a, {**a, 'fuente': 'remaxroble'})
    assert not ind.misma_publicacion(a, {**a, 'tipo_operacion': 'alquiler'})
    assert not ind.misma_publicacion(a, {**a, 'url_origen': 'v'})
    g = {**a, 'fuente': 'googlemaps'}
    assert not ind.misma_publicacion(g, g)
    assert not ind.misma_publicacion({**a, 'url_origen': None}, {**a, 'url_origen': None})


# ── manuales ─────────────────────────────────────────────────────────────────

def test_manual_flags_default_to_false() -> None:
    out = ind.resumir(_prop(), None, [], NOW)
    for key in ind.MANUALES:
        assert out[key] is False
    assert out['enviada'] is False


def test_manual_row_and_enviada_at_are_reflected() -> None:
    manual = {'property_id': 'p1', 'favorita': True, 'descartada': True}
    out = ind.resumir(_prop(enviada_at=_ago(1)), manual, [], NOW)
    assert out['favorita'] is True
    assert out['descartada'] is True
    assert out['vista'] is False
    assert out['enviada'] is True


# ── adjuntar (I/O) ───────────────────────────────────────────────────────────

class _Res:
    def __init__(self, data: Any) -> None:
        self.data = data


class _Query:
    def __init__(self, db: '_FakeSb', table: str) -> None:
        self._db = db
        self._table = table
        self._in: tuple[str, list[Any]] | None = None

    def select(self, _cols: str) -> '_Query':
        return self

    def in_(self, column: str, values: list[Any]) -> '_Query':
        self._in = (column, list(values))
        return self

    async def execute(self) -> _Res:
        self._db.calls.append((self._table, self._in))
        if self._table in self._db.fail:
            raise RuntimeError('boom')
        rows = self._db.tables.get(self._table, [])
        if self._in:
            col, vals = self._in
            rows = [r for r in rows if r.get(col) in vals]
        return _Res(rows)


class _FakeSb:
    def __init__(self, tables: dict[str, list[dict[str, Any]]], fail: set[str] | None = None) -> None:
        self.tables = tables
        self.fail = fail or set()
        self.calls: list[Any] = []

    def table(self, name: str) -> _Query:
        return _Query(self, name)


async def test_adjuntar_sets_indicadores_on_every_property() -> None:
    p1 = _prop(id='p1', precio=90000, timestamp_scrapeo=_ago(2))
    p2 = _prop(id='p2', url_origen='https://portal/2', timestamp_scrapeo=_ago(200))
    older = {'id': 'p0', 'url_origen': 'https://portal/1', 'precio': 100000,
             'moneda': 'USD', 'timestamp_scrapeo': _ago(40)}
    sb = _FakeSb({
        'properties': [p1, p2, older],
        'property_indicadores': [{'property_id': 'p2', 'favorita': True}],
    })
    props = [dict(p1), dict(p2)]
    await ind.adjuntar(sb, props, now=NOW)

    # Visto por primera vez hace 40 días (fila p0): no es nueva aunque la fila
    # vigente sea de hace 2.
    assert props[0]['indicadores']['nueva'] is False
    assert props[0]['indicadores']['cambio_precio']['direccion'] == 'baja'
    assert props[1]['indicadores']['mucho_tiempo'] is True
    assert props[1]['indicadores']['favorita'] is True


async def test_adjuntar_survives_a_missing_indicadores_table() -> None:
    # Migración sin aplicar: los automáticos se siguen mostrando.
    p1 = _prop(timestamp_scrapeo=_ago(1))
    sb = _FakeSb({'properties': [p1]}, fail={'property_indicadores'})
    props = [dict(p1)]
    await ind.adjuntar(sb, props, now=NOW)
    assert props[0]['indicadores']['nueva'] is True
    assert props[0]['indicadores']['favorita'] is False


async def test_adjuntar_with_no_properties_queries_nothing() -> None:
    sb = _FakeSb({})
    await ind.adjuntar(sb, [], now=NOW)
    assert sb.calls == []


# ── etiquetas automáticas por fuente y texto del aviso ──────────────────────

def test_scraped_listing_is_scrapeada_and_manual_one_is_not() -> None:
    assert ind.resumir(_prop(fuente='zonaprop'), None, [], NOW)['scrapeada'] is True
    assert ind.resumir(_prop(fuente='manual'), None, [], NOW)['scrapeada'] is False


def test_apto_credito_from_text_or_ficha_destacados() -> None:
    assert ind.resumir(_prop(descripcion='Depto APTO CRÉDITO hipotecario'), None, [], NOW)['apto_credito']
    assert ind.resumir(
        _prop(destacados=[{'label': 'Apto Crédito', 'value': 'Sí'}]), None, [], NOW,
    )['apto_credito']
    assert not ind.resumir(_prop(descripcion='No apto crédito.'), None, [], NOW)['apto_credito']
    assert not ind.resumir(
        _prop(destacados=[{'label': 'Apto crédito', 'value': 'No'}]), None, [], NOW,
    )['apto_credito']


def test_en_pozo_from_text() -> None:
    assert ind.resumir(_prop(titulo='Departamento en pozo'), None, [], NOW)['en_pozo']
    assert ind.resumir(_prop(descripcion='Preventa, entrega 2028'), None, [], NOW)['en_pozo']
    assert not ind.resumir(_prop(descripcion='Pozo de luz en el baño'), None, [], NOW)['en_pozo']


def test_exclusiva_needs_an_exclusivity_phrase_not_just_the_word() -> None:
    assert ind.resumir(_prop(descripcion='Venta con exclusividad'), None, [], NOW)['exclusiva']
    assert ind.resumir(_prop(descripcion='Propiedad en exclusiva'), None, [], NOW)['exclusiva']
    assert not ind.resumir(_prop(descripcion='Barrio exclusivo, zona exclusiva'), None, [], NOW)['exclusiva']


def test_new_manual_labels_come_from_the_manual_row() -> None:
    manual = {'destacada': True, 'negociacion': True, 'vendida': False, 'exclusiva_remax': True}
    out = ind.resumir(_prop(), manual, [], NOW)
    assert (out['destacada'], out['negociacion'], out['vendida'], out['exclusiva_remax']) == (
        True, True, False, True,
    )
