"""Un aviso caído que un ACM eligió como comparable no se borra: queda dado de baja.

El Seguimiento del ACM necesita la fila para mostrar "Fuera del mercado" y el
precio que tenía. Borrarla rompería el informe (y la FK `on delete restrict` de
`acm_comparables` lo impediría igual). Para el listado da lo mismo: las filas
con `baja_at` no se muestran, así que el usuario la ve desaparecer igual que
antes.
"""
from __future__ import annotations

import pytest

from app.services import cleaner

from tests.services.test_cleaner_run import _FakeSupabase, _prop, _verdicts

DEAD = 'https://portal.com/caida'


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    cleaner.reset_state()


async def test_run_cleanup_marks_baja_instead_of_deleting_an_acm_comparable() -> None:
    row = _prop(DEAD)
    sb = _FakeSupabase(
        properties=[row],
        acm_comparables=[{'id': 'c1', 'acm_id': 'a1', 'property_id': row['id']}],
    )

    await cleaner.run_cleanup(sb, checker=_verdicts({DEAD: 'dead'}))

    kept = sb.store('properties')
    assert [r['id'] for r in kept] == [row['id']]
    assert kept[0]['baja_at'] is not None


async def test_delete_dead_links_marks_baja_instead_of_deleting_an_acm_comparable() -> None:
    row = _prop(DEAD)
    sb = _FakeSupabase(
        properties=[row],
        acm_comparables=[{'id': 'c1', 'acm_id': 'a1', 'property_id': row['id']}],
    )

    result = await cleaner.delete_dead_links(sb, [DEAD], checker=_verdicts({DEAD: 'dead'}))

    assert [r['id'] for r in sb.store('properties')] == [row['id']]
    assert sb.store('properties')[0]['baja_at'] is not None
    assert [r['url_origen'] for r in result['eliminadas']] == [DEAD]


async def test_a_dead_listing_no_acm_uses_is_still_deleted() -> None:
    row = _prop(DEAD)
    sb = _FakeSupabase(properties=[row], acm_comparables=[])

    await cleaner.run_cleanup(sb, checker=_verdicts({DEAD: 'dead'}))

    assert sb.store('properties') == []
