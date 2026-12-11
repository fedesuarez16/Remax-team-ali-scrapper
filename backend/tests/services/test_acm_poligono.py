"""Test-first: la zona dibujada viaja como puntos y se guarda como geography."""
from __future__ import annotations

import pytest

from app.services.acm_informes import limpiar_patch
from app.services.acm_listings import poligono_desde_ewkb, poligono_wkt

# Lo que devuelve PostgREST para
# 'SRID=4326;POLYGON((-57.95 -34.92,-57.94 -34.92,-57.94 -34.91,-57.95 -34.92))'
HEX = ('0103000020E610000001000000040000009A99999999F94CC0F6285C8FC27541C0B81E85EB51F84CC0'
       'F6285C8FC27541C0B81E85EB51F84CC014AE47E17A7441C09A99999999F94CC0F6285C8FC27541C0')
PUNTOS = [[-34.92, -57.95], [-34.92, -57.94], [-34.91, -57.94]]


def test_points_become_closed_wkt_in_lng_lat_order() -> None:
    assert poligono_wkt(PUNTOS) == (
        'SRID=4326;POLYGON((-57.95 -34.92,-57.94 -34.92,-57.94 -34.91,-57.95 -34.92))'
    )


def test_ewkb_from_postgrest_becomes_open_lat_lng_points() -> None:
    puntos = poligono_desde_ewkb(HEX)
    assert puntos is not None
    assert [p for par in puntos for p in par] == pytest.approx([p for par in PUNTOS for p in par])


def test_empty_or_garbage_ewkb_is_no_polygon() -> None:
    assert poligono_desde_ewkb(None) is None
    assert poligono_desde_ewkb('zz') is None


def test_patch_accepts_a_zone_and_clears_it_with_null() -> None:
    assert limpiar_patch({'zona_poligono': PUNTOS})['zona_poligono'].startswith('SRID=4326;POLYGON')
    assert limpiar_patch({'zona_poligono': None}) == {'zona_poligono': None}


def test_patch_rejects_a_zone_with_less_than_three_points() -> None:
    with pytest.raises(ValueError):
        limpiar_patch({'zona_poligono': PUNTOS[:2]})
