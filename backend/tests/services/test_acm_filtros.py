"""Test-first: filtros y orden de los comparables (lo que va en la URL)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.services.acm_filtros import Filtros, aplicar, desde_query, ordenar

AHORA = datetime(2026, 12, 10, tzinfo=timezone.utc)
SUJETO = {'m2_cubiertos': 100, 'm2_terreno': 300}


def _c(cid: str, **kw: Any) -> dict[str, Any]:
    base = {
        'id': cid, 'precio': 100_000, 'moneda': 'USD', 'precio_anterior': None,
        'baja_at': None, 'banos': 2, 'm2_cubiertos': 100, 'm2_terreno': 300, 'm2_total': None,
        'antiguedad': 10, 'amenities': [], 'cocheras': 0, 'descripcion': '',
        'publicado_at': '2026-11-20T00:00:00+00:00', 'created_at': None,
        'distancia_m': 100, 'score': 70,
        'factores': [{'clave': 'distancia', 'peso': 10, 'similitud': 1.0},
                     {'clave': 'superficie', 'peso': 90, 'similitud': 0.7}],
    }
    return {**base, **kw}


def _ids(lista: list[dict[str, Any]]) -> list[str]:
    return [c['id'] for c in lista]


def _filtrar(lista: list[dict[str, Any]], **kw: Any) -> list[str]:
    return _ids(aplicar(lista, SUJETO, Filtros(**kw), ahora=AHORA))


def test_query_without_filters_is_the_default() -> None:
    assert desde_query({}) == Filtros()


def test_query_is_parsed_and_validated() -> None:
    f = desde_query({'bajo': '1', 'estado': 'bajas', 'pmin': '50000', 'pmax': '90000',
                     'moneda': 'USD', 'banos': '2', 'cub': '20', 'tot': '10',
                     'ant': 'hasta10', 'com': 'jardin,piscina', 'pub': '90'})
    assert f == Filtros(bajaron=True, estado='bajas', precio_min=50000, precio_max=90000,
                        moneda='USD', banos=2, cub=20, tot=10, antiguedad='hasta10',
                        comodidades=('jardin', 'piscina'), publicada=90)


@pytest.mark.parametrize('q', [{'estado': 'x'}, {'cub': '15'}, {'banos': '9'}, {'pmin': 'a'},
                               {'com': 'helipuerto'}, {'pub': '7'}, {'moneda': 'EUR'}])
def test_invalid_query_raises(q: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        desde_query(q)


def test_dropped_price_filter() -> None:
    lista = [_c('a', precio_anterior=110_000), _c('b'), _c('c', precio_anterior=90_000)]
    assert _filtrar(lista, bajaron=True) == ['a']


def test_status_filter() -> None:
    lista = [_c('a'), _c('b', baja_at='2026-10-01T00:00:00+00:00')]
    assert _filtrar(lista, estado='activas') == ['a']
    assert _filtrar(lista, estado='bajas') == ['b']


def test_price_range_only_keeps_that_currency() -> None:
    lista = [_c('a', precio=80_000), _c('b', precio=120_000), _c('c', precio=90_000, moneda='ARS'),
             _c('d', precio=None)]
    assert _filtrar(lista, precio_min=70_000, precio_max=100_000, moneda='USD') == ['a']


def test_bathrooms_minimum() -> None:
    lista = [_c('a', banos=1), _c('b', banos=2), _c('c', banos=None)]
    assert _filtrar(lista, banos=2) == ['b']


def test_similar_covered_and_total_area() -> None:
    lista = [_c('a', m2_cubiertos=108), _c('b', m2_cubiertos=125), _c('c', m2_cubiertos=None)]
    assert _filtrar(lista, cub=10) == ['a']
    lista = [_c('a', m2_terreno=None, m2_total=320), _c('b', m2_terreno=200)]
    assert _filtrar(lista, tot=10) == ['a']


@pytest.mark.parametrize(('ant', 'esperado'), [
    ('estrenar', ['n']), ('hasta10', ['n', 'a']), ('10a30', ['a', 'b']), ('mas30', ['c']),
])
def test_age_buckets(ant: str, esperado: list[str]) -> None:
    lista = [_c('n', antiguedad=0), _c('a', antiguedad=10), _c('b', antiguedad=25),
             _c('c', antiguedad=40), _c('x', antiguedad=None)]
    assert _filtrar(lista, antiguedad=ant) == esperado


def test_amenities_must_all_be_present() -> None:
    lista = [_c('a', amenities=['Jardín', 'Pileta']), _c('b', amenities=['Jardín']),
             _c('c', descripcion='Hermoso jardín con piscina y parrilla')]
    assert _filtrar(lista, comodidades=('jardin', 'piscina')) == ['a', 'c']
    assert _filtrar(lista, comodidades=('parrilla',)) == ['c']


def test_published_within_days_falls_back_to_created_at() -> None:
    lista = [_c('a'), _c('b', publicado_at='2026-01-01T00:00:00+00:00'),
             _c('c', publicado_at=None, created_at='2026-12-01T00:00:00+00:00')]
    assert _filtrar(lista, publicada=30) == ['a', 'c']


def _similares() -> list[dict[str, Any]]:
    return [
        # cerca pero poco parecida en sí misma
        _c('cerca', score=72, distancia_m=50, precio=200_000, m2_cubiertos=100,
           publicado_at='2026-12-01T00:00:00+00:00',
           factores=[{'clave': 'distancia', 'peso': 10, 'similitud': 1.0},
                     {'clave': 'superficie', 'peso': 90, 'similitud': 0.69}]),
        # lejos pero idéntica
        _c('lejos', score=90, distancia_m=900, precio=100_000, m2_cubiertos=40,
           publicado_at='2026-06-01T00:00:00+00:00',
           factores=[{'clave': 'distancia', 'peso': 10, 'similitud': 0.0},
                     {'clave': 'superficie', 'peso': 90, 'similitud': 1.0}]),
        _c('medio', score=80, distancia_m=300, precio=150_000, m2_cubiertos=300,
           publicado_at='2026-11-01T00:00:00+00:00',
           factores=[{'clave': 'distancia', 'peso': 10, 'similitud': 0.6},
                     {'clave': 'superficie', 'peso': 90, 'similitud': 0.82}]),
        _c('sin_precio', score=10, distancia_m=200, precio=None, publicado_at=None,
           factores=[{'clave': 'distancia', 'peso': 10, 'similitud': 1.0},
                     {'clave': 'superficie', 'peso': 90, 'similitud': 0.1}]),
    ]


@pytest.mark.parametrize(('orden', 'esperado'), [
    ('coincidencia', ['lejos', 'medio', 'cerca', 'sin_precio']),
    ('parecidas', ['lejos', 'medio', 'cerca', 'sin_precio']),
    ('cercanas', ['cerca', 'sin_precio', 'medio', 'lejos']),
    ('recientes', ['cerca', 'medio', 'lejos', 'sin_precio']),
    ('precio_asc', ['lejos', 'medio', 'cerca', 'sin_precio']),
    ('precio_desc', ['cerca', 'medio', 'lejos', 'sin_precio']),
    ('m2_asc', ['medio', 'cerca', 'lejos', 'sin_precio']),
    ('m2_desc', ['lejos', 'cerca', 'medio', 'sin_precio']),
])
def test_sort_orders(orden: str, esperado: list[str]) -> None:
    assert _ids(ordenar(_similares(), orden)) == esperado


def test_most_similar_ignores_distance() -> None:
    # Igual score total, pero 'b' lo saca de estar cerca: por parecido gana 'a'.
    a = _c('a', score=80, factores=[{'clave': 'distancia', 'peso': 10, 'similitud': 0.0},
                                    {'clave': 'superficie', 'peso': 90, 'similitud': 0.9}])
    b = _c('b', score=80, factores=[{'clave': 'distancia', 'peso': 10, 'similitud': 1.0},
                                    {'clave': 'superficie', 'peso': 90, 'similitud': 0.8}])
    assert _ids(ordenar([b, a], 'parecidas')) == ['a', 'b']
    assert _ids(ordenar([a, b], 'coincidencia')) == ['a', 'b']


def test_unknown_order_raises() -> None:
    with pytest.raises(ValueError):
        ordenar([], 'azar')


# --- Tipo de propiedad: un ACM de un lote no se compara con casas ---

def _tipos(sujeto_tipo: str, filtro: str | None = None) -> list[str]:
    lista = [_c('casa', tipo_propiedad='casa'), _c('ph', tipo_propiedad='ph'),
             _c('depto', tipo_propiedad='departamento'), _c('lote', tipo_propiedad='terreno'),
             _c('local', tipo_propiedad='local'), _c('ofi', tipo_propiedad='oficina')]
    f = Filtros() if filtro is None else Filtros(tipo=filtro)  # type: ignore[arg-type]
    return _ids(aplicar(lista, {**SUJETO, 'tipo_propiedad': sujeto_tipo}, f, ahora=AHORA))


def test_lot_appraisal_only_shows_lots_by_default() -> None:
    assert _tipos('terreno') == ['lote']


def test_default_type_filter_accepts_similar_types() -> None:
    assert _tipos('casa') == ['casa', 'ph']
    assert _tipos('local') == ['local', 'ofi']


def test_same_type_filter_is_strict() -> None:
    assert _tipos('casa', 'mismo') == ['casa']


def test_all_types_filter_shows_everything() -> None:
    assert _tipos('terreno', 'todos') == ['casa', 'ph', 'depto', 'lote', 'local', 'ofi']


def test_chosen_comparable_survives_type_filter() -> None:
    lista = [_c('casa', tipo_propiedad='casa', elegida=True), _c('lote', tipo_propiedad='terreno')]
    sujeto = {**SUJETO, 'tipo_propiedad': 'terreno'}
    assert _ids(aplicar(lista, sujeto, Filtros(), ahora=AHORA)) == ['casa', 'lote']


def test_type_filter_is_skipped_when_subject_has_no_type() -> None:
    lista = [_c('casa', tipo_propiedad='casa'), _c('lote', tipo_propiedad='terreno')]
    assert _ids(aplicar(lista, SUJETO, Filtros(), ahora=AHORA)) == ['casa', 'lote']


def test_type_query_is_parsed_and_validated() -> None:
    assert desde_query({'tipo': 'todos'}) == Filtros(tipo='todos')
    assert desde_query({'tipo': 'mismo'}) == Filtros(tipo='mismo')
    with pytest.raises(ValueError):
        desde_query({'tipo': 'cualquiera'})
