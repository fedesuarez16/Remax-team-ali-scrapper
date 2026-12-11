"""Test-first: reglas del listado de ACMs y del autosave de la propiedad."""
from __future__ import annotations

import pytest

from app.services.acm_informes import (
    estado_informe,
    limpiar_patch,
    listar,
    propiedad_completa,
)

COMPLETA = {
    'direccion': 'Calle 13 1234, City Bell', 'lat': -34.88, 'lng': -58.05,
    'm2_cubiertos': 120, 'dormitorios': 3,
}


# ── estado ────────────────────────────────────────────────────────────────────


def test_property_needs_location_covered_area_and_bedrooms() -> None:
    assert propiedad_completa(COMPLETA)
    for falta in ('direccion', 'lat', 'm2_cubiertos', 'dormitorios'):
        assert not propiedad_completa({**COMPLETA, falta: None})


def test_estado_follows_property_then_comparables() -> None:
    assert estado_informe({}, elegidos=3) == 'falta_propiedad'
    assert estado_informe(COMPLETA, elegidos=0) == 'faltan_comparables'
    assert estado_informe(COMPLETA, elegidos=2) == 'listo'


# ── autosave ──────────────────────────────────────────────────────────────────


def test_patch_keeps_only_editable_fields() -> None:
    patch = limpiar_patch({'titulo': 'Casa', 'id': 'x', 'created_at': 'y', 'agente_email': 'z'})
    assert patch == {'titulo': 'Casa', 'agente_email': 'z'}


def test_patch_turns_blank_numbers_into_null_and_parses_numbers() -> None:
    patch = limpiar_patch({'m2_cubiertos': '', 'dormitorios': '3', 'm2_terreno': 300.5})
    assert patch == {'m2_cubiertos': None, 'dormitorios': 3, 'm2_terreno': 300.5}


@pytest.mark.parametrize('body', [
    {'operacion': 'permuta'},
    {'tipo_propiedad': 'castillo'},
    {'estado_conservacion': 'roto'},
    {'dormitorios': -1},
    {'dormitorios': 'muchos'},
    {'lat': 120},
    {'radio_m': 50},
    {'jardin': 'si'},
])
def test_patch_rejects_invalid_values(body: dict) -> None:
    with pytest.raises(ValueError):
        limpiar_patch(body)


# ── listado ───────────────────────────────────────────────────────────────────


def _acm(i: int, **kw: object) -> dict:
    return {
        'id': f'a{i}', 'titulo': f'ACM {i}', 'direccion': f'Calle {i}', 'vendedor': None,
        'updated_at': f'2026-12-{i:02d}T10:00:00+00:00', **kw,
    }


def test_list_searches_title_address_and_seller_without_accents() -> None:
    acms = [
        _acm(1, titulo='City Bell, Buenos Aires'),
        _acm(2, direccion='Calle 476 2300, Gonnet'),
        _acm(3, vendedor={'nombre': 'Romina García'}),
        _acm(4),
    ]
    assert [a['id'] for a in listar(acms, {}, q='city bell')['items']] == ['a1']
    assert [a['id'] for a in listar(acms, {}, q='gonnet')['items']] == ['a2']
    assert [a['id'] for a in listar(acms, {}, q='garcia')['items']] == ['a3']


def test_list_sorts_by_updated_desc_by_default_and_by_comparables() -> None:
    acms = [_acm(1), _acm(2), _acm(3)]
    elegidos = {'a1': 5, 'a3': 1}

    assert [a['id'] for a in listar(acms, elegidos)['items']] == ['a3', 'a2', 'a1']
    por_comp = listar(acms, elegidos, orden='comparables')['items']
    assert [a['id'] for a in por_comp] == ['a1', 'a3', 'a2']
    asc = listar(acms, elegidos, orden='comparables', desc=False)['items']
    assert [a['id'] for a in asc] == ['a2', 'a3', 'a1']


def test_list_paginates_ten_per_page_and_reports_total() -> None:
    acms = [_acm(i) for i in range(1, 24)]

    page3 = listar(acms, {}, pagina=3)
    assert page3['total'] == 23
    assert len(page3['items']) == 3
    assert len(listar(acms, {}, pagina=1)['items']) == 10


def test_list_items_carry_comparables_count_and_estado() -> None:
    acms = [_acm(1, **COMPLETA)]
    item = listar(acms, {'a1': 2})['items'][0]
    assert item['elegidos'] == 2
    assert item['estado_informe'] == 'listo'
