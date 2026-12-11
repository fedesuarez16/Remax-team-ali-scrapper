"""One bad row must not take the whole batch down with it.

`_upsert_properties` wrote a search's rows in ONE request. When a single row
broke a constraint (a `fuente` the `properties_fuente_check` did not list yet),
Postgres rejected the entire statement, the `except` logged and returned, and
every other source's listings were lost. `_link_job_properties` then found only
the rows earlier searches had stored: the chat announced 255 and the results
view showed 87.
"""
import logging
from typing import Any

import pytest

from app.graphs.extraction.nodes import _upsert_properties
from app.models.property import NormalizedProperty


def _prop(fuente: str, url: str) -> NormalizedProperty:
    return NormalizedProperty(
        direccion=f'Calle {url}', precio=150_000.0, moneda='USD',
        tipo_operacion='venta', tipo_propiedad='casa',
        fuente=fuente, url_origen=url,  # type: ignore[arg-type]
    )


class _RejectingQuery:
    """Chainable stand-in for the `properties` builder. An upsert whose payload
    carries a rejected `fuente` raises, like Postgres does for the whole
    statement; any other upsert is recorded as written."""

    def __init__(self, sb: '_RejectingSb') -> None:
        self._sb = sb
        self._pending: list[dict[str, Any]] | None = None

    def upsert(self, data: list[dict[str, Any]], **_kw: Any) -> '_RejectingQuery':
        self._pending = data
        return self

    def __getattr__(self, _name: str) -> Any:
        return lambda *a, **kw: self

    async def execute(self) -> Any:
        if self._pending is not None:
            rows, self._pending = self._pending, None
            if any(r['fuente'] in self._sb.rejected for r in rows):
                raise RuntimeError('violates check constraint "properties_fuente_check"')
            self._sb.written.extend(rows)
        return type('R', (), {'data': []})()


class _RejectingSb:
    def __init__(self, rejected: set[str]) -> None:
        self.rejected = rejected
        self.written: list[dict[str, Any]] = []

    def table(self, _name: str) -> _RejectingQuery:
        return _RejectingQuery(self)


async def test_rows_from_other_sources_survive_a_rejected_row(
    caplog: pytest.LogCaptureFixture,
) -> None:
    props = [
        _prop('argenprop', 'https://ap/1'),
        _prop('argenprop', 'https://ap/2'),
        _prop('camiglia', 'https://cm/1'),
        _prop('mercadolibre', 'https://ml/1'),
    ]
    sb = _RejectingSb(rejected={'camiglia'})

    with caplog.at_level(logging.WARNING, logger='app.graphs.extraction.nodes'):
        await _upsert_properties(sb, props, 'job-1')

    written = sorted(r['url_origen'] for r in sb.written)
    assert written == ['https://ap/1', 'https://ap/2', 'https://ml/1']
    # The loss is attributable without querying the database.
    blob = ' '.join(r.getMessage() for r in caplog.records)
    assert 'camiglia' in blob
    assert 'rechaz' in blob


async def test_a_clean_batch_is_written_in_a_single_request() -> None:
    """The fallback only runs on failure: the happy path stays one round-trip."""
    calls: list[int] = []

    class _CountingSb(_RejectingSb):
        def table(self, _name: str) -> _RejectingQuery:
            q = _RejectingQuery(self)
            original = q.upsert

            def upsert(data: list[dict[str, Any]], **kw: Any) -> _RejectingQuery:
                calls.append(len(data))
                return original(data, **kw)

            q.upsert = upsert  # type: ignore[method-assign]
            return q

    props = [_prop('argenprop', f'https://ap/{i}') for i in range(5)]
    sb = _CountingSb(rejected=set())

    await _upsert_properties(sb, props, 'job-1')

    assert calls == [5]
    assert len(sb.written) == 5
