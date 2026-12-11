"""Test-first: score de coincidencia entre la propiedad a tasar y un comparable."""
from __future__ import annotations

import pytest

from app.services.acm_score import etiqueta, puntuar

SUJETO = {
    'tipo_propiedad': 'casa', 'm2_cubiertos': 100, 'm2_semicubiertos': 0, 'm2_descubiertos': 0,
    'm2_terreno': 300, 'dormitorios': 3, 'banos': 2, 'antiguedad': 10,
    'estado_conservacion': 'sin_especificar', 'jardin': True, 'piscina': False, 'cocheras': 1,
}
GEMELA = {
    'tipo_propiedad': 'casa', 'm2_cubiertos': 100, 'm2_terreno': 300, 'dormitorios': 3,
    'banos': 2, 'antiguedad': 10, 'amenities': ['jardin'], 'cocheras': 1, 'distancia_m': 0,
}


def test_identical_listing_scores_high_and_says_so() -> None:
    r = puntuar(SUJETO, GEMELA, radio_m=500)
    # Estado sin dato en ambos lados → 0.5 de 10 puntos: el máximo práctico es 95.
    assert r['score'] == 95
    assert r['etiqueta'] == 'Muy comparable'


@pytest.mark.parametrize(('score', 'esperada'), [
    (70, 'Muy comparable'), (69, 'Usable con reservas'), (50, 'Usable con reservas'),
    (49, 'Poco comparable'),
])
def test_label_thresholds(score: int, esperada: str) -> None:
    assert etiqueta(score) == esperada


def test_covered_area_similarity_drops_linearly_to_zero_at_50_percent() -> None:
    a = puntuar(SUJETO, {**GEMELA, 'm2_cubiertos': 125}, radio_m=500)['factores']
    b = puntuar(SUJETO, {**GEMELA, 'm2_cubiertos': 160}, radio_m=500)['factores']
    assert a['superficie']['similitud'] == pytest.approx(0.5)
    assert b['superficie']['similitud'] == 0


def test_rooms_and_age_and_distance_formulas() -> None:
    f = puntuar(
        SUJETO, {**GEMELA, 'dormitorios': 2, 'banos': 1, 'antiguedad': 25, 'distancia_m': 250},
        radio_m=500,
    )['factores']
    assert f['ambientes']['similitud'] == pytest.approx(1 - 2 / 3)
    assert f['antiguedad']['similitud'] == pytest.approx(0.5)
    assert f['distancia']['similitud'] == pytest.approx(0.5)


def test_missing_age_counts_as_half() -> None:
    f = puntuar(SUJETO, {**GEMELA, 'antiguedad': None}, radio_m=500)['factores']
    assert f['antiguedad']['similitud'] == 0.5


def test_condition_uses_a_distance_table_when_both_sides_know_it() -> None:
    sujeto = {**SUJETO, 'estado_conservacion': 'excelente'}
    f = puntuar(sujeto, {**GEMELA, 'estado_conservacion': 'bueno'}, radio_m=500)['factores']
    assert f['estado']['similitud'] == pytest.approx(0.5)


def test_land_falls_back_to_total_area() -> None:
    sujeto = {**SUJETO, 'm2_terreno': None, 'm2_semicubiertos': 20, 'm2_descubiertos': 30}
    comp = {**GEMELA, 'm2_terreno': None, 'm2_total': 150}
    f = puntuar(sujeto, comp, radio_m=500)['factores']
    assert f['terreno']['similitud'] == 1


def test_different_type_lowers_type_factor() -> None:
    misma = puntuar(SUJETO, GEMELA, radio_m=500)['factores']['tipologia']['similitud']
    ph = puntuar(SUJETO, {**GEMELA, 'tipo_propiedad': 'ph'}, radio_m=500)['factores']
    depto = puntuar(SUJETO, {**GEMELA, 'tipo_propiedad': 'departamento'}, radio_m=500)['factores']
    assert misma == 1
    assert 0 < ph['tipologia']['similitud'] < misma
    assert depto['tipologia']['similitud'] < ph['tipologia']['similitud']


def test_reason_names_the_factor_with_the_biggest_weighted_loss_with_both_values() -> None:
    r = puntuar(SUJETO, {**GEMELA, 'm2_terreno': 107}, radio_m=500)

    assert r['peor'] == 'terreno'
    assert r['motivo'] == (
        f"{r['etiqueta']}. Lo que más pesa: el terreno (107 m² contra 300 m²)."
    )


def test_missing_covered_area_is_half_not_a_crash() -> None:
    r = puntuar(SUJETO, {**GEMELA, 'm2_cubiertos': None}, radio_m=500)
    assert r['factores']['superficie']['similitud'] == 0.5
    assert 0 <= r['score'] <= 100


def test_bedrooms_fall_back_to_rooms_minus_one_like_the_portals() -> None:
    comp = {**GEMELA, 'dormitorios': None, 'ambientes': 4}
    f = puntuar(SUJETO, comp, radio_m=500)['factores']
    assert f['ambientes']['similitud'] == 1
    assert f['ambientes']['comp'] == '3 dorm. y 2 baños'


def test_unknown_bedrooms_are_shown_as_unknown_and_never_named_as_the_reason() -> None:
    comp = {**GEMELA, 'dormitorios': None, 'ambientes': None, 'banos': None}
    r = puntuar(SUJETO, comp, radio_m=500)
    assert r['factores']['ambientes']['comp'] == '—'
    assert r['peor'] != 'ambientes'


def test_one_bathroom_is_singular() -> None:
    from app.services.acm_score import _dorm_banos
    assert _dorm_banos(1, 1) == '1 dorm. y 1 baño'
    assert _dorm_banos(3, 2) == '3 dorm. y 2 baños'
