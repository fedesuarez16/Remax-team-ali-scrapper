"""En La Plata una dirección es un cruce: "5 y 45", "5 esq. 45", "5 e/ 45 y 46".

Nominatim no ubica cruces (y `geocode` los rechaza a propósito, porque devolvería
el centro de toda la calle), así que una propiedad de La Plata sin altura nunca
tenía punto en el mapa y el ACM no podía buscar comparables. Lo que fija esto:

- El parser entiende las formas en que el equipo escribe un cruce.
- El punto sale de la tabla de cruces de OSM: el nodo que comparten las calles;
  para "entre", el medio de la cuadra.
- La misma esquina existe en varias localidades: la localidad elige; sin
  localidad, el casco. Si igual no es única, no se inventa: None.
"""
from __future__ import annotations

import pytest

from app.services.esquinas import Esquina, indexar, parsear_esquina, ubicar_esquina


# ── parser ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(('texto', 'esperado'), [
    ('5 e/ 45 y 46, La Plata', Esquina('5', ('45', '46'))),
    ('Calle 5 entre 45 y 46, La Plata', Esquina('5', ('45', '46'))),
    ('5 y 45, La Plata', Esquina('5', ('45',))),
    ('Calle 5 esq. 45, La Plata', Esquina('5', ('45',))),
    ('45 esquina 5, La Plata, Buenos Aires', Esquina('45', ('5',))),
    ('C. 45 & C. 5', Esquina('45', ('5',))),
    ('Av. 7 y 44, La Plata', Esquina('7', ('44',))),
    ('Diagonal 74 y 5, La Plata', Esquina('74', ('5',))),
    ('Calle 5 y Calle 45, La Plata, Buenos Aires, Argentina', Esquina('5', ('45',))),
    ('476 e/ 15 y 16, City Bell', Esquina('476', ('15', '16'))),
])
def test_parses_how_the_team_writes_a_corner(texto: str, esperado: Esquina) -> None:
    assert parsear_esquina(texto) == esperado


@pytest.mark.parametrize('texto', [
    'Calle 5 1234, La Plata',          # altura: eso lo resuelve el geocoder común
    'Belgrano y Mitre, Quilmes',       # calles con nombre: fuera del esquema numerado
    '',
    'Departamento en venta en La Plata',
])
def test_ignores_what_is_not_a_numbered_corner(texto: str) -> None:
    assert parsear_esquina(texto) is None


# ── con una tabla chica ───────────────────────────────────────────────────────
# Datos reales de OSM: la 5 y la 45 se cruzan en el casco y en Villa Elisa.

CASCO_5_45 = (-34.909716, -57.952032)
CASCO_5_46 = (-34.910480, -57.950950)
VILLA_ELISA_5_45 = (-34.850836, -58.081359)

INDICE = indexar([
    (*CASCO_5_45, 'Calle 45|Calle 5'),
    (*CASCO_5_46, 'Calle 46|Calle 5'),
    (*VILLA_ELISA_5_45, 'Calle 45|Calle 5'),
    # Avenida de doble mano: dos nodos pegados para la misma esquina.
    (-34.9205, -57.9550, 'Avenida 7|Avenida 50'),
    (-34.9207, -57.9548, 'Avenida 50|Avenida 7'),
    # "74" es calle y diagonal; cruzan a la 5 en lugares distintos.
    (-34.9150, -57.9600, 'Calle 5|Diagonal 74'),
    (-34.9300, -57.9400, 'Calle 5|Calle 74'),
])


@pytest.mark.parametrize(('texto', 'esperado'), [
    ('Calle 5 esq. 45, La Plata', CASCO_5_45),
    ('C. 45 & C. 5', CASCO_5_45),                         # sin localidad: el casco
    ('45 esq. 5, La Plata, Buenos Aires', CASCO_5_45),
    ('5 y 45, Villa Elisa, La Plata', VILLA_ELISA_5_45),
    ('Av. 7 y 50, La Plata', (-34.9206, -57.9549)),       # doble mano: promedio
    ('Diagonal 74 y 5, La Plata', (-34.9150, -57.9600)),  # el prefijo elige
])
def test_finds_the_corner(texto: str, esperado: tuple[float, float]) -> None:
    assert ubicar_esquina(texto, indice=INDICE) == pytest.approx(esperado, abs=1e-5)


def test_between_is_the_middle_of_the_block() -> None:
    p = ubicar_esquina('5 e/ 45 y 46, La Plata', indice=INDICE)
    medio = ((CASCO_5_45[0] + CASCO_5_46[0]) / 2, (CASCO_5_45[1] + CASCO_5_46[1]) / 2)
    assert p == pytest.approx(medio, abs=1e-5)


def test_between_with_one_corner_missing_uses_the_other() -> None:
    # En OSM a veces dos calles no comparten nodo (plaza, rotonda). Media cuadra
    # de error no mueve los comparables (radio de 500 m); quedarse sin punto, sí.
    assert ubicar_esquina('5 e/ 45 y 99, La Plata', indice=INDICE) == pytest.approx(
        CASCO_5_45, abs=1e-5)


@pytest.mark.parametrize('texto', [
    '5 y 45, Pueblo Desconocido',     # dos esquinas y nada que elija
    '5 y 74, La Plata',               # sin prefijo, calle y diagonal: ambiguo
    '5 y 99, La Plata',               # no se cruzan
    '5 e/ 98 y 99, La Plata',         # no está ninguna de las dos esquinas
    'Calle 5 1234, La Plata',         # no es un cruce
])
def test_does_not_invent_a_point(texto: str) -> None:
    assert ubicar_esquina(texto, indice=INDICE) is None


def test_bundled_table_has_the_real_casco_corner() -> None:
    p = ubicar_esquina('5 y 45, La Plata')
    assert p == pytest.approx(CASCO_5_45, abs=1e-5)
