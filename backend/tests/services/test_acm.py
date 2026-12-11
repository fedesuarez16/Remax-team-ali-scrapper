"""Test-first: análisis comparativo de mercado (ACM) a partir de un link.

El ACM toma la propiedad sujeto (la del link), junta comparables de la base
scrapeada — misma operación, tipo y moneda, cerca y de tamaño parecido — y
valúa por mediana de precio por m².
"""
from typing import Any

import pytest

from app.services import acm


def _comp(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        'id': kw.pop('id', 'c1'),
        'url_origen': kw.pop('url_origen', f"https://x/{kw.get('precio')}-{kw.get('m2_total')}"),
        'direccion': 'Calle 7 100, La Plata',
        'tipo_operacion': 'venta',
        'tipo_propiedad': 'departamento',
        'moneda': 'USD',
        'precio': 100_000,
        'm2_total': 50,
        'ambientes': 2,
        'lat': -34.92,
        'lng': -57.95,
    }
    base.update(kw)
    return base


SUJETO = _comp(id='s', url_origen='https://sujeto', precio=120_000, m2_total=60)
ORIGEN = (-34.92, -57.95)


def test_precio_m2_uses_total_and_falls_back_to_cubiertos() -> None:
    assert acm.precio_m2({'precio': 100_000, 'm2_total': 50}) == 2000
    assert acm.precio_m2({'precio': 90_000, 'm2_total': None, 'm2_cubiertos': 45}) == 2000
    assert acm.precio_m2({'precio': None, 'm2_total': 50}) is None
    assert acm.precio_m2({'precio': 100_000, 'm2_total': 0}) is None


def test_haversine_km_one_degree_latitude_is_about_111_km() -> None:
    assert acm.haversine_km((0.0, 0.0), (1.0, 0.0)) == pytest.approx(111.2, abs=0.5)


def test_comparables_exclude_other_operation_type_currency_and_the_subject_itself() -> None:
    candidatos = [
        _comp(id='ok', precio=100_000),
        _comp(id='alq', tipo_operacion='alquiler'),
        _comp(id='casa', tipo_propiedad='casa'),
        _comp(id='ars', moneda='ARS'),
        _comp(id='sin-precio', precio=None),
        _comp(id='s', url_origen='https://sujeto'),
    ]
    out = acm.seleccionar_comparables(SUJETO, candidatos, origen=ORIGEN)
    assert [c['id'] for c in out['comparables']] == ['ok']


def test_comparables_widen_radius_until_enough_are_found() -> None:
    cerca = [_comp(id=f'c{i}', precio=100_000 + i, lat=-34.92, lng=-57.95) for i in range(2)]
    # ~3 km al sur: fuera de 1 km y 2 km, dentro de 4 km.
    lejos = [_comp(id=f'l{i}', precio=110_000 + i, lat=-34.947, lng=-57.95) for i in range(4)]
    out = acm.seleccionar_comparables(SUJETO, cerca + lejos, origen=ORIGEN)
    assert out['radio_km'] == 4
    assert len(out['comparables']) == 6
    assert all(c['distancia_km'] is not None for c in out['comparables'])


def test_comparables_keep_smallest_radius_with_enough_matches() -> None:
    cerca = [_comp(id=f'c{i}', precio=100_000 + i) for i in range(5)]
    lejos = [_comp(id='l', precio=100_000, lat=-34.947)]
    out = acm.seleccionar_comparables(SUJETO, cerca + lejos, origen=ORIGEN)
    assert out['radio_km'] == 1
    assert 'l' not in [c['id'] for c in out['comparables']]


def test_comparables_drop_very_different_sizes() -> None:
    candidatos = [_comp(id=f'c{i}', precio=100_000 + i) for i in range(5)]
    candidatos.append(_comp(id='enorme', m2_total=400, precio=500_000))
    out = acm.seleccionar_comparables(SUJETO, candidatos, origen=ORIGEN)
    assert 'enorme' not in [c['id'] for c in out['comparables']]


def test_comparables_dedupe_same_listing_on_two_portals() -> None:
    a = _comp(id='a', url_origen='https://zonaprop/1', direccion='Calle 7 100, La Plata')
    b = _comp(id='b', url_origen='https://argenprop/1', direccion='calle 7 100, la plata')
    out = acm.seleccionar_comparables(SUJETO, [a, b], origen=ORIGEN)
    assert len(out['comparables']) == 1


def test_comparables_without_origin_are_not_distance_filtered() -> None:
    lejos = [_comp(id=f'l{i}', precio=100_000 + i, lat=-35.5) for i in range(3)]
    out = acm.seleccionar_comparables(SUJETO, lejos, origen=None)
    assert out['radio_km'] is None
    assert len(out['comparables']) == 3
    assert all(c['distancia_km'] is None for c in out['comparables'])


def test_comparables_are_capped_and_most_similar_first() -> None:
    candidatos = [
        _comp(id=f'c{i}', precio=100_000 + i * 1000, m2_total=60 + (i % 7), ambientes=2)
        for i in range(30)
    ]
    candidatos.append(_comp(id='gemelo', precio=99_000, m2_total=60, ambientes=2))
    out = acm.seleccionar_comparables(SUJETO, candidatos, origen=ORIGEN, max_n=10)
    assert len(out['comparables']) == 10
    assert out['comparables'][0]['similitud'] >= out['comparables'][-1]['similitud']


def test_calcular_values_subject_with_median_price_per_m2() -> None:
    # precio/m² = 1800, 1900, 2000, 2100, 2200 → mediana 2000.
    comps = [
        {**_comp(precio=p * 50, m2_total=50), 'precio_m2': float(p)}
        for p in (1800, 1900, 2000, 2100, 2200)
    ]
    r = acm.calcular_acm(SUJETO, comps)
    est = r['estadisticas']
    assert est['n'] == 5
    assert est['precio_m2_mediana'] == 2000
    assert est['precio_m2_min'] == 1800
    assert est['precio_m2_max'] == 2200
    val = r['valuacion']
    assert val['m2_base'] == 60
    assert val['valor_sugerido'] == 120_000
    assert val['rango_min'] == pytest.approx(est['precio_m2_p25'] * 60)
    assert val['rango_max'] == pytest.approx(est['precio_m2_p75'] * 60)
    assert r['diagnostico']['posicion'] == 'en_mercado'
    assert r['diagnostico']['diferencia_pct'] == pytest.approx(0)


def test_calcular_flags_overpriced_subject() -> None:
    comps = [{**_comp(), 'precio_m2': float(p)} for p in (1800, 1900, 2000, 2100, 2200)]
    caro = {**SUJETO, 'precio': 180_000}
    r = acm.calcular_acm(caro, comps)
    assert r['diagnostico']['posicion'] == 'sobre_mercado'
    assert r['diagnostico']['diferencia_pct'] == pytest.approx(50)


def test_calcular_drops_price_per_m2_outliers() -> None:
    comps = [
        {**_comp(id=f'c{p}'), 'precio_m2': float(p)}
        for p in (1900, 1950, 2000, 2050, 2100, 9000)
    ]
    r = acm.calcular_acm(SUJETO, comps)
    assert r['estadisticas']['n'] == 5
    assert r['estadisticas']['precio_m2_max'] == 2100
    assert [c['id'] for c in r['outliers']] == ['c9000']


def test_calcular_without_subject_m2_has_stats_but_no_valuation() -> None:
    comps = [{**_comp(), 'precio_m2': float(p)} for p in (1800, 2000, 2200)]
    r = acm.calcular_acm({**SUJETO, 'm2_total': None}, comps)
    assert r['estadisticas']['n'] == 3
    assert r['valuacion'] is None
    assert r['diagnostico'] is None
    assert any('m²' in w for w in r['advertencias'])


def test_calcular_warns_when_few_comparables() -> None:
    comps = [{**_comp(), 'precio_m2': 2000.0}]
    r = acm.calcular_acm(SUJETO, comps)
    assert any('comparables' in w for w in r['advertencias'])


def test_calcular_without_comparables_returns_empty_report() -> None:
    r = acm.calcular_acm(SUJETO, [])
    assert r['estadisticas'] is None
    assert r['valuacion'] is None


async def test_generar_acm_imports_link_and_builds_report(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_import(_sb: Any, url: str) -> dict[str, Any]:
        assert url == 'https://portal/aviso'
        return {'property': dict(SUJETO), 'created': True}

    async def fake_origen(_sujeto: dict[str, Any]) -> tuple[float, float] | None:
        return ORIGEN

    pedidos: list[Any] = []

    async def fake_candidatos(
        _sb: Any, sujeto: dict[str, Any], origen: tuple[float, float] | None,
        radio_km: float | None = None,
    ) -> list[dict[str, Any]]:
        pedidos.append((sujeto['id'], origen, radio_km))
        return [_comp(id=f'c{i}', precio=100_000 + i * 2000) for i in range(6)]

    monkeypatch.setattr(acm, 'import_property_from_url', fake_import)
    monkeypatch.setattr(acm, '_ubicar_sujeto', fake_origen)
    monkeypatch.setattr(acm, '_buscar_candidatos', fake_candidatos)

    r = await acm.generar_acm(object(), 'https://portal/aviso')
    assert pedidos == [('s', ORIGEN, 1)]
    assert r['sujeto']['id'] == 's'
    assert r['sujeto']['precio_m2'] == 2000
    assert len(r['comparables']) == 6
    assert r['radio_km'] == 1
    assert r['valuacion']['valor_sugerido'] > 0


async def test_generar_acm_queries_wider_radius_only_when_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_import(_sb: Any, _url: str) -> dict[str, Any]:
        return {'property': dict(SUJETO), 'created': False}

    async def fake_origen(_sujeto: dict[str, Any]) -> tuple[float, float] | None:
        return ORIGEN

    radios: list[float | None] = []

    async def fake_candidatos(
        _sb: Any, _sujeto: dict[str, Any], _origen: Any, radio_km: float | None = None,
    ) -> list[dict[str, Any]]:
        radios.append(radio_km)
        # Sólo el bbox de 4 km trae avisos (a ~3 km).
        if radio_km != 4:
            return []
        return [_comp(id=f'l{i}', precio=100_000 + i, lat=-34.947) for i in range(5)]

    monkeypatch.setattr(acm, 'import_property_from_url', fake_import)
    monkeypatch.setattr(acm, '_ubicar_sujeto', fake_origen)
    monkeypatch.setattr(acm, '_buscar_candidatos', fake_candidatos)

    r = await acm.generar_acm(object(), 'https://portal/aviso')
    assert radios == [1, 2, 4]
    assert r['radio_km'] == 4
    assert len(r['comparables']) == 5
