"""Superficie y dormitorios deciden qué coincide con la búsqueda.

Comparación con Mirando (2026-12-17), "departamento 2 dormitorios … 48 y 1,
aprox 80 m2": Mirando filtra 72–88 m² y 2+ dormitorios. Nosotros mostrábamos
de 27 a 195 m² porque:
- la superficie sólo miraba `m2_total`, y MercadoLibre trae `m2_cubiertos`;
- los dormitorios no se miraban nunca (los avisos sólo traen ambientes).

Sigue valiendo "un dato ausente nunca excluye".
"""
from app.graphs.extraction.nodes import _matches_filters
from app.models.property import NormalizedProperty, ScrapingFilters


def _depto(**kw: object) -> NormalizedProperty:
    return NormalizedProperty(
        titulo='Depto', direccion='', precio=90000.0, tipo_operacion='venta',
        tipo_propiedad='departamento', fuente='mercadolibre',
        url_origen='https://ml.com.ar/1', **kw,  # type: ignore[arg-type]
    )


_80M2 = ScrapingFilters(m2_min=72, m2_max=88)
_2DORM = ScrapingFilters(dormitorios_min=2, dormitorios_max=2)
_2DORM_O_MAS = ScrapingFilters(dormitorios_min=2)


# ── Superficie ───────────────────────────────────────────────────────────────

def test_covered_area_is_checked_when_total_is_missing() -> None:
    assert _matches_filters(_depto(m2_cubiertos=80), _80M2)
    assert not _matches_filters(_depto(m2_cubiertos=27), _80M2)
    assert not _matches_filters(_depto(m2_cubiertos=195), _80M2)


def test_covered_area_wins_over_total() -> None:
    # 107 cubiertos / 116 totales: no es un depto de 80 m².
    assert not _matches_filters(_depto(m2_cubiertos=107, m2_total=116), _80M2)
    # 76 cubiertos con balcón que suma 90 totales: sí.
    assert _matches_filters(_depto(m2_cubiertos=76, m2_total=90), _80M2)


def test_total_area_is_used_when_covered_is_missing() -> None:
    assert not _matches_filters(_depto(m2_total=150), _80M2)


def test_missing_area_never_excludes() -> None:
    assert _matches_filters(_depto(), _80M2)


# ── Dormitorios, deducidos de los ambientes ──────────────────────────────────

def test_two_bedrooms_is_three_rooms() -> None:
    assert _matches_filters(_depto(ambientes=3), _2DORM)
    assert not _matches_filters(_depto(ambientes=2), _2DORM)   # 1 dormitorio
    assert not _matches_filters(_depto(ambientes=4), _2DORM)   # 3 dormitorios


def test_open_ended_bedrooms_accept_more() -> None:
    assert _matches_filters(_depto(ambientes=4), _2DORM_O_MAS)
    assert not _matches_filters(_depto(ambientes=2), _2DORM_O_MAS)


def test_studio_has_no_bedrooms() -> None:
    assert not _matches_filters(_depto(ambientes=1), ScrapingFilters(dormitorios_min=1))


def test_missing_rooms_never_excludes() -> None:
    assert _matches_filters(_depto(), _2DORM)
