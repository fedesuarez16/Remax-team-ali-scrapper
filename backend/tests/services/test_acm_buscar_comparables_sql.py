"""Integración: la RPC `acm_buscar_comparables` contra un Postgres + PostGIS real.

Los tests de `test_acm_listings.py` usan un Supabase falso: prueban qué
parámetros recibe la RPC, no que el SQL de PostGIS funcione. Estos corren el
SQL de verdad sobre una base con la migración del ACM aplicada, cargando el
seed de City Bell (`supabase/seeds/acm_city_bell.sql`) en una transacción que
se revierte al terminar: no queda nada guardado, ni siquiera en la base real.

Se saltean si no hay base: definí `ACM_TEST_DATABASE_URL`.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from collections.abc import AsyncIterator
from typing import Any

import pytest

asyncpg = pytest.importorskip('asyncpg')

DB_URL = os.environ.get('ACM_TEST_DATABASE_URL')
pytestmark = pytest.mark.skipif(not DB_URL, reason='ACM_TEST_DATABASE_URL no definido')

CENTRO = (-34.88, -58.05)
SEED_URL = 'https://example.test/aviso/%'
# Recuadro al noreste del centro, en (lat, lng).
CAJA = [(-34.875, -58.045), (-34.875, -58.030), (-34.865, -58.030), (-34.865, -58.045)]


SEED_SQL = (
    Path(__file__).resolve().parents[3] / 'supabase' / 'seeds' / 'acm_city_bell.sql'
)


@pytest.fixture
async def conn() -> AsyncIterator[Any]:
    """Conexión con el seed de City Bell cargado en una transacción que se revierte.

    Así el test corre igual contra una base vacía o contra la real: los avisos
    ficticios existen sólo durante el test y nunca quedan guardados.
    """
    c = await asyncpg.connect(DB_URL, statement_cache_size=0)
    tx = c.transaction()
    await tx.start()
    try:
        await c.execute(SEED_SQL.read_text())
        yield c
    finally:
        await tx.rollback()
        await c.close()


async def _buscar(conn: Any, **kw: Any) -> list[dict[str, Any]]:
    params = {
        'p_lat': CENTRO[0], 'p_lng': CENTRO[1], 'p_radio_m': 500, 'p_poligono': None,
        'p_tipo_operacion': 'venta', 'p_incluir_bajas': True, 'p_limite': 500,
    }
    params.update(kw)
    poligono = params['p_poligono']
    rows = await conn.fetch(
        'select * from public.acm_buscar_comparables($1, $2, $3, $4::jsonb, $5, $6, $7)',
        params['p_lat'], params['p_lng'], params['p_radio_m'],
        json.dumps(poligono) if poligono is not None else None,
        params['p_tipo_operacion'], params['p_incluir_bajas'], params['p_limite'],
    )
    return [
        r for r in (json.loads(row[0]) for row in rows)
        if r['url_origen'] and r['url_origen'].startswith('https://example.test/aviso/')
    ]


def _caja_geojson() -> dict[str, Any]:
    anillo = [[lng, lat] for lat, lng in CAJA]
    return {'type': 'Polygon', 'coordinates': [anillo + [anillo[0]]]}


async def test_radius_returns_only_listings_inside_it_nearest_first(conn: Any) -> None:
    rows = await _buscar(conn, p_radio_m=500)

    assert rows, 'el seed tiene avisos a menos de 500 m del centro'
    distancias = [r['distancia_m'] for r in rows]
    assert all(d <= 500 for d in distancias)
    assert distancias == sorted(distancias)


async def test_bigger_radius_finds_every_vigente_seed_listing_once(conn: Any) -> None:
    esperados = await conn.fetchval(
        """select count(*) from public.properties
           where url_origen like $1 and tipo_operacion = 'venta' and reemplazada_at is null""",
        SEED_URL,
    )
    rows = await _buscar(conn, p_radio_m=3000)

    urls = [r['url_origen'] for r in rows]
    assert len(urls) == len(set(urls)), 'una fila por aviso: nada de filas reemplazadas'
    assert len(rows) == esperados
    assert len(rows) > len(await _buscar(conn, p_radio_m=500))


async def test_polygon_returns_exactly_the_listings_inside_it(conn: Any) -> None:
    esperados = await conn.fetchval(
        """select count(*) from public.properties
           where url_origen like $1 and tipo_operacion = 'venta' and reemplazada_at is null
             and lat between -34.875 and -34.865 and lng between -58.045 and -58.030""",
        SEED_URL,
    )
    # Radio chico a propósito: con polígono, el radio no cuenta.
    rows = await _buscar(conn, p_radio_m=100, p_poligono=_caja_geojson())

    assert esperados > 0, 'el recuadro tiene que tener avisos del seed'
    assert len(rows) == esperados
    for r in rows:
        assert -34.875 <= r['lat'] <= -34.865
        assert -58.045 <= r['lng'] <= -58.030


async def test_bajas_can_be_excluded(conn: Any) -> None:
    con_bajas = await _buscar(conn, p_radio_m=3000)
    sin_bajas = await _buscar(conn, p_radio_m=3000, p_incluir_bajas=False)

    assert any(r['baja_at'] for r in con_bajas), 'el seed tiene avisos dados de baja'
    assert not any(r['baja_at'] for r in sin_bajas)
    assert len(sin_bajas) == len([r for r in con_bajas if not r['baja_at']])


async def test_operation_filter_keeps_rentals_apart(conn: Any) -> None:
    rows = await _buscar(conn, p_radio_m=3000, p_tipo_operacion='alquiler')

    assert rows
    assert {r['tipo_operacion'] for r in rows} == {'alquiler'}
    assert {r['moneda'] for r in rows} == {'ARS'}


async def test_price_history_feeds_precio_anterior_and_publicado_at(conn: Any) -> None:
    rows = {r['url_origen']: r for r in await _buscar(conn, p_radio_m=3000)}

    bajo = rows['https://example.test/aviso/4']  # i % 4 == 0: antes 6% más caro
    assert bajo['precio_anterior'] is not None
    assert float(bajo['precio_anterior']) > float(bajo['precio'])
    assert bajo['publicado_at'] < bajo['timestamp_scrapeo']

    subio = rows['https://example.test/aviso/10']  # i % 10 == 0: antes 5% más barato
    assert float(subio['precio_anterior']) < float(subio['precio'])

    sin_cambios = rows['https://example.test/aviso/1']
    assert sin_cambios['precio_anterior'] is None


async def test_radius_filter_can_use_the_geographic_index(conn: Any) -> None:
    async with conn.transaction():
        await conn.execute('set local enable_seqscan = off')
        plan = '\n'.join(
            r[0] for r in await conn.fetch(
                """explain select id from public.properties
                   where lat is not null and lng is not null
                     and extensions.st_dwithin(public.punto_geog(lat, lng),
                                               public.punto_geog(-34.88, -58.05), 500)"""
            )
        )
    assert 'properties_geog_idx' in plan
