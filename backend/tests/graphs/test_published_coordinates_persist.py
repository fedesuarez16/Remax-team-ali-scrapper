"""Coordinates a portal publishes must reach `properties.lat/lng`.

`normalize_properties` only trusted a hard-coded list of sources, and the
insert-ignore upsert never touches an existing row — so a property first
stored without a point stayed unlocated even after a re-scrape carried one.
"""
from app.graphs.extraction.nodes import _fill_missing_coordinates, normalize_properties
from app.models.property import NormalizedProperty, RawProperty


def test_zonaprop_published_point_is_kept() -> None:
    raw = RawProperty(
        fuente='zonaprop', direccion='Calle 476 1200, City Bell', precio=1,
        moneda='USD', tipo_operacion='venta', tipo_propiedad='casa',
        url_origen='https://zp/1', raw={'latitude': -34.8953, 'longitude': -58.0915},
    )
    [prop] = normalize_properties({'collected_properties': [raw]})['normalized_properties']
    assert (prop.lat, prop.lng) == (-34.8953, -58.0915)


def _prop(url: str, lat: float | None, lng: float | None) -> NormalizedProperty:
    return NormalizedProperty(
        direccion='Calle 476 1200, City Bell', precio=1, moneda='USD',
        tipo_operacion='venta', tipo_propiedad='casa', fuente='zonaprop',
        url_origen=url, lat=lat, lng=lng,
    )


class _Query:
    def __init__(self, sb, table):
        self.sb, self.table, self.filters, self.patch = sb, table, [], None

    def select(self, *_a):
        return self

    def in_(self, key, values):
        self.filters.append(('in', key, tuple(values)))
        return self

    def is_(self, key, value):
        self.filters.append(('is', key, value))
        return self

    def eq(self, key, value):
        self.filters.append(('eq', key, value))
        return self

    def update(self, patch):
        self.patch = patch
        return self

    async def execute(self):
        if self.patch is not None:
            self.sb.updates.append((self.patch, self.filters))
            return type('R', (), {'data': []})()
        self.sb.reads.append(self.filters)
        return type('R', (), {'data': self.sb.unlocated})()


class _Sb:
    def __init__(self, unlocated):
        self.unlocated, self.reads, self.updates = unlocated, [], []

    def table(self, name):
        return _Query(self, name)


async def test_stored_row_without_a_point_gets_the_published_one() -> None:
    sb = _Sb([{'id': 'p1', 'url_origen': 'https://zp/1'}])
    await _fill_missing_coordinates(sb, [_prop('https://zp/1', -34.89, -58.09)])
    assert sb.reads == [[('in', 'url_origen', ('https://zp/1',)), ('is', 'lat', 'null')]]
    [(patch, filters)] = sb.updates
    assert (patch['lat'], patch['lng']) == (-34.89, -58.09)
    assert patch['geocoded_at']
    # Guarded again at write time: never overwrite a point stored meanwhile.
    assert filters == [('eq', 'id', 'p1'), ('is', 'lat', 'null')]


async def test_nothing_is_read_when_no_scraped_row_has_a_point() -> None:
    sb = _Sb([])
    await _fill_missing_coordinates(sb, [_prop('https://zp/1', None, None)])
    assert sb.reads == [] and sb.updates == []


async def test_a_database_error_never_fails_the_run() -> None:
    class _Broken:
        def table(self, _name):
            raise RuntimeError('db down')

    await _fill_missing_coordinates(_Broken(), [_prop('https://zp/1', -34.89, -58.09)])
