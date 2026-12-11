"""A search geocodes its own results, after they are linked to it.

Kicking from `_upsert_properties` ran a global 150-row pass before the job's
reused rows were even linked; the drain must start from the link step and be
scoped to the job.
"""
import asyncio

import pytest

import app.services.geocode as geocode
from app.graphs.extraction.nodes import _link_job_properties, _upsert_properties
from app.models.property import NormalizedProperty


def _prop(url: str) -> NormalizedProperty:
    return NormalizedProperty(
        direccion='Calle 12 1234, La Plata', precio=100_000, moneda='USD',
        tipo_operacion='venta', tipo_propiedad='casa', fuente='zonaprop', url_origen=url,
    )


class _Query:
    def __init__(self, table: str):
        self.table = table

    def __getattr__(self, _name):
        return lambda *a, **kw: self

    async def execute(self):
        data = [{'id': 'p1', 'url_origen': 'https://x/1'}] if self.table == 'properties' else []
        return type('R', (), {'data': data})()


class _Sb:
    def table(self, name: str) -> _Query:
        return _Query(name)


@pytest.fixture
def kicks(monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    seen: dict[str, list] = {'job': [], 'global': []}

    async def job(_sb, job_id):
        seen['job'].append(job_id)

    async def global_pass(*_a, **kw):
        seen['global'].append(kw)
        return {}

    monkeypatch.setattr(geocode, 'geocode_job', job)
    monkeypatch.setattr(geocode, 'run_backfill', global_pass)
    return seen


async def test_linking_a_search_drains_that_search(kicks) -> None:
    await _link_job_properties(_Sb(), [_prop('https://x/1')], 'job-1')
    await asyncio.sleep(0)
    assert kicks['job'] == ['job-1']


async def test_upsert_for_a_search_leaves_geocoding_to_the_link_step(kicks) -> None:
    await _upsert_properties(_Sb(), [_prop('https://x/1')], 'job-1')
    await asyncio.sleep(0)
    assert kicks == {'job': [], 'global': []}


async def test_upsert_without_a_search_keeps_the_global_pass(kicks) -> None:
    await _upsert_properties(_Sb(), [_prop('https://x/1')], None)
    await asyncio.sleep(0)
    assert kicks['global'] == [{'limit': 150}]
