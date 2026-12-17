"""Test-first: los resultados de un job no se cortan en 1000 filas.

PostgREST devuelve como mucho 1000 filas por pedido. La búsqueda "zona 48 y 1"
tenía 3839 resultados y la vista mostraba 1181: 1000 links + las filas de
`scraping_job_id`. Lo que quedaba afuera era al azar, incluidas las del radio.
"""
from __future__ import annotations

from typing import Any

from app.services import dedup
from app.services.job_results import load_job_properties

TOPE = 1000


class _Query:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self._desde = 0
        self._hasta: int | None = None

    def select(self, *_a: Any) -> _Query:
        return self

    def eq(self, *_a: Any) -> _Query:
        return self

    def order(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def range(self, desde: int, hasta: int) -> _Query:
        self._desde, self._hasta = desde, hasta
        return self

    async def execute(self) -> Any:
        hasta = len(self._rows) - 1 if self._hasta is None else self._hasta
        pagina = self._rows[self._desde:hasta + 1][:TOPE]
        return type('R', (), {'data': pagina})()


class _Sb:
    def __init__(self, links: list[dict[str, Any]], owned: list[dict[str, Any]]) -> None:
        self._tablas = {'search_property_results': links, 'properties': owned}

    def table(self, name: str) -> _Query:
        return _Query(self._tablas[name])


def _prop(i: int) -> dict[str, Any]:
    return {'id': f'p{i}', 'url_origen': f'https://x/{i}', 'direccion': f'calle {i}'}


async def test_all_linked_rows_are_loaded_past_the_row_cap(monkeypatch: Any) -> None:
    monkeypatch.setattr(dedup, 'collapse_duplicates', lambda props: props)
    links = [{'property_id': f'p{i}', 'matches_criteria': True, 'properties': _prop(i)}
             for i in range(2500)]

    props = await load_job_properties(_Sb(links, []), 'job')

    assert len(props) == 2500


async def test_all_owned_rows_are_loaded_past_the_row_cap(monkeypatch: Any) -> None:
    monkeypatch.setattr(dedup, 'collapse_duplicates', lambda props: props)
    owned = [_prop(i) for i in range(1800)]

    props = await load_job_properties(_Sb([], owned), 'job')

    assert len(props) == 1800
