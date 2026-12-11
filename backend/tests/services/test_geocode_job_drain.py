"""A search's results must all reach the geocoder, not the first 150.

Measured 2026-11-11: in recent searches ~55% of the result rows still had
`geocoded_at IS NULL` — never attempted. Each `save_*` kicked one global
`run_backfill(limit=150)` and the lock turned every other kick into a no-op,
so a 2000-row search got ~150 rows located. `geocode_job` drains ONE search
until no pending row is left.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import geocode as service


class _Query:
    def __init__(self, sb, table):
        self.sb, self.table = sb, table
        self.calls: list[tuple] = []

    def select(self, columns):
        self.calls.append(('select', columns))
        return self

    def order(self, *_a, **_kw):
        return self

    def limit(self, *_a):
        return self

    def eq(self, key, value):
        self.calls.append(('eq', key, value))
        return self

    def is_(self, key, value):
        self.calls.append(('is', key, value))
        return self

    async def execute(self):
        self.sb.reads.append((self.table, self.calls))
        return SimpleNamespace(data=[])


class _DB:
    def __init__(self):
        self.reads: list[tuple[str, list[tuple]]] = []

    def table(self, table):
        return _Query(self, table)


async def test_job_pass_filters_pending_rows_in_the_database():
    """Filtering after `limit` hid every pending row past the first page."""
    sb = _DB()
    await service.run_backfill(sb, job_id='job', limit=500)
    linked, direct = sb.reads
    assert linked[0] == 'search_property_results'
    assert ('select', 'properties!inner(id,direccion,titulo,url_origen,lat,lng,geocoded_at)') \
        in linked[1]
    assert ('is', 'properties.geocoded_at', 'null') in linked[1]
    assert direct[0] == 'properties'
    assert ('is', 'geocoded_at', 'null') in direct[1]


async def test_job_force_pass_filters_rows_without_coordinates():
    sb = _DB()
    await service.run_backfill(sb, job_id='job', force=True)
    linked, direct = sb.reads
    assert ('is', 'properties.lat', 'null') in linked[1]
    assert ('is', 'lat', 'null') in direct[1]


async def test_job_recheck_still_reads_located_rows():
    sb = _DB()
    await service.run_backfill(sb, job_id='job', recheck=True)
    assert all(call[0] != 'is' for _, calls in sb.reads for call in calls)


@pytest.fixture
def passes(monkeypatch):
    def install(*results):
        fake = AsyncMock(side_effect=list(results))
        monkeypatch.setattr(service, 'run_backfill', fake)
        monkeypatch.setattr(service, 'DRAIN_POLL_SECONDS', 0)
        return fake
    return install


async def test_drains_until_a_pass_finds_nothing_pending(passes):
    fake = passes({'processed': 500}, {'processed': 120}, {'processed': 0})
    await service.geocode_job(object(), 'job')
    assert fake.await_count == 3
    for call in fake.await_args_list:
        assert call.kwargs['job_id'] == 'job'
        assert not call.kwargs.get('recheck')


async def test_waits_while_another_backfill_holds_the_lock(passes):
    fake = passes({'skipped': True}, {'skipped': True}, {'processed': 3}, {'processed': 0})
    await service.geocode_job(object(), 'job')
    assert fake.await_count == 4


async def test_stops_when_nominatim_keeps_throttling(passes):
    fake = passes({'processed': 10, 'aborted': 'properties: HTTP 429'})
    await service.geocode_job(object(), 'job')
    assert fake.await_count == 1


async def test_kick_during_a_drain_adds_a_pass_instead_of_a_second_drain(passes, monkeypatch):
    """Later `save_*` calls link more rows while the drain runs; the drain must
    look again before stopping, and must never run twice in parallel."""
    calls = 0

    async def fake(*_a, **_kw):
        nonlocal calls
        calls += 1
        if calls == 1:
            await service.geocode_job(object(), 'job')  # concurrent kick
            return {'processed': 0}
        return {'processed': 0}

    monkeypatch.setattr(service, 'run_backfill', fake)
    await service.geocode_job(object(), 'job')
    assert calls == 2


async def test_errors_never_escape_the_background_task(passes):
    passes(RuntimeError('boom'))
    await service.geocode_job(object(), 'job')  # must not raise
    passes({'processed': 0})
    fake = service.run_backfill
    await service.geocode_job(object(), 'job')  # job is not stuck as "draining"
    assert fake.await_count == 1
