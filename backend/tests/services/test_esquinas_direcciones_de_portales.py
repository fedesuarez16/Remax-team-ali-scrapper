"""Los cruces como los escriben los portales, no sólo como los escribe el equipo.

En la base había 8632 departamentos de La Plata sin coordenadas, y muchos eran
cruces que la tabla de esquinas ya conoce pero que el parser no leía por la
altura pegada al final ("48 E/ 3 y 4 400"), un "N°" en el medio, la cola de
piso/depto, o un "entre" sin barra ("Diag 80 46 y 47"). Comparando con Mirando
(2026-12-17), esos avisos son los que faltaban en el radio de 48 y 1.
"""
from __future__ import annotations

import pytest

from app.services.esquinas import Esquina, parsear_esquina


@pytest.mark.parametrize(('texto', 'esperado'), [
    # Altura al final.
    ('48 E/ 3 y 4 400, La Plata, La Plata', Esquina('48', ('3', '4'))),
    ('Calle 48 E 3 Y 4 400, La Plata', Esquina('48', ('3', '4'))),
    ('Calle 2 Entre 46 Y 47 712, La Plata', Esquina('2', ('46', '47'))),
    ('3 E/45 Y 46 689, La Plata, Bs.As.', Esquina('3', ('45', '46'))),
    ('Diagonal 77 E/ 11 Y 12 1047, La Plata', Esquina('77', ('11', '12'))),
    ('Diagonal 80 Esquina 3 700, La Plata, Bs.', Esquina('80', ('3',))),
    ('Diagonal 80 Esq 3 Nº 700', Esquina('80', ('3',))),
    ('1 Esquina 49 800, La Plata', Esquina('1', ('49',))),
    ('47 Y Calle 4 Al 400, La Plata', Esquina('47', ('4',))),
    # Altura en el medio.
    ('55 N° 316 E/ 1 Y 2 316, La Plata', Esquina('55', ('1', '2'))),
    ('8 N 790 e 47 y 48, La Plata, La Plata', Esquina('8', ('47', '48'))),
    # Cola de piso / depto.
    ('7 e/ 45 y 46 n 662 1/2 Piso 3', Esquina('7', ('45', '46'))),
    ('5 e/ 53 y 54 N° 1032 Piso pb Depto. 1.', Esquina('5', ('53', '54'))),
    # "entre" sin barra.
    ('Diag 80 46 y 47, La Plata', Esquina('80', ('46', '47'))),
    ('Diag 80 46 Y 47, La Plata, Bs.As. G.B.A.', Esquina('80', ('46', '47'))),
])
def test_reads_corners_as_portals_write_them(texto: str, esperado: Esquina) -> None:
    assert parsear_esquina(texto) == esperado


@pytest.mark.parametrize('texto', [
    'Calle 5 1234, La Plata',     # altura sin cruce: lo resuelve el geocoder común
    'Calle 47 366, La Plata',
    'Avenida 1 713, La Plata',
    'Diagonal 80 46',             # calle + altura, no un cruce
    'C. 45 473, La Plata',
])
def test_street_with_number_is_still_not_a_corner(texto: str) -> None:
    assert parsear_esquina(texto) is None
