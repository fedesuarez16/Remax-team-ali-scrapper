"""Pasada offline: las propiedades de La Plata sin coordenadas, por la tabla de esquinas.

Había 8632 departamentos de La Plata sin `lat`. Ya pasaron por Nominatim (tienen
`geocoded_at`), así que el backfill común no los vuelve a mirar.
"""
from __future__ import annotations

from typing import Any

from app.services import geocode as service

TOPE = 1000


class _Q:
    def __init__(self, db: _Db) -> None:
        self._db = db
        self._update: dict[str, Any] | None = None
        self._eq: tuple[str, Any] | None = None
        self._gt = ''
        self._limit = TOPE

    def select(self, *_a: Any) -> _Q:
        return self

    def is_(self, *_a: Any) -> _Q:
        return self

    def gt(self, _col: str, val: str) -> _Q:
        self._gt = val
        return self

    def order(self, *_a: Any) -> _Q:
        return self

    def limit(self, n: int) -> _Q:
        self._limit = n
        return self

    def update(self, data: dict[str, Any]) -> _Q:
        self._update = data
        return self

    def eq(self, col: str, val: Any) -> _Q:
        self._eq = (col, val)
        return self

    async def execute(self) -> Any:
        if self._update is not None:
            fila = self._db.filas[self._eq[1]]  # type: ignore[index]
            if fila['lat'] is None:
                fila.update(self._update)
            return type('R', (), {'data': []})()
        pendientes = sorted(
            (f for f in self._db.filas.values() if f['lat'] is None and f['id'] > self._gt),
            key=lambda f: f['id'])
        return type('R', (), {'data': pendientes[:min(self._limit, TOPE)]})()


class _Db:
    def __init__(self, filas: list[dict[str, Any]]) -> None:
        self.filas = {f['id']: {'lat': None, 'lng': None, 'titulo': '', **f} for f in filas}

    def table(self, _name: str) -> _Q:
        return _Q(self)


async def test_locates_la_plata_corners_and_skips_the_rest() -> None:
    db = _Db([
        {'id': 'a', 'direccion': '48 E/ 3 y 4 400, La Plata, La Plata'},
        {'id': 'b', 'direccion': 'Calle 47 366, La Plata'},           # altura: no es cruce
        {'id': 'c', 'direccion': '5 y 45, Quilmes'},                  # fuera de La Plata
    ])

    r = await service.ubicar_cruces_sin_coordenadas(db)

    assert r == {'revisadas': 3, 'ubicadas': 1}
    assert db.filas['a']['lat'] is not None
    assert db.filas['b']['lat'] is None and db.filas['c']['lat'] is None


async def test_dry_run_writes_nothing() -> None:
    db = _Db([{'id': 'a', 'direccion': '48 E/ 3 y 4 400, La Plata'}])

    r = await service.ubicar_cruces_sin_coordenadas(db, dry_run=True)

    assert r['ubicadas'] == 1
    assert db.filas['a']['lat'] is None


async def test_goes_past_the_row_cap() -> None:
    filas = [{'id': f'{i:05d}', 'direccion': '48 E/ 3 y 4 400, La Plata'} for i in range(2300)]
    db = _Db(filas)

    r = await service.ubicar_cruces_sin_coordenadas(db)

    assert r == {'revisadas': 2300, 'ubicadas': 2300}
