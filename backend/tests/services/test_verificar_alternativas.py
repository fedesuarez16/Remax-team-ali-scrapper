"""Verificador de alternativas: ¿la propiedad de cada link sigue publicada?

La regla: sólo una prueba explícita la da por caída. Un bloqueo o un error del
portal es `sin_verificar`, nunca `caida`.
"""
from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.services import verificar_alternativas as va
from app.services.cleaner import CheckResult
from app.services.importer import PortalBlocked

R1 = 'https://www.remax.com.ar/420161532-16?associate=420161202'
R2 = 'https://www.remax.com.ar/421941033-63?associate=420161202'
UUID = 'fd8d37c9-4bd1-4a47-a54c-15fcbcb7be33'
FICHA = f'https://remax-team-ali-scrapper.vercel.app/p/{UUID}'

ITEM = {
    'internalId': '420161532-16', 'listingStatus': {'id': 1, 'value': 'active'},
    'displayAddress': '39 Entre 19 y 20 1200', 'bedrooms': 2, 'parkingSpaces': 0,
    'price': 79000, 'priceExposure': True, 'currency': {'id': 1, 'value': 'USD'},
    'dimensionTotalBuilt': 59.7, 'dimensionCovered': 56.9, 'dimensionLand': 0,
    'type': {'id': 12, 'value': 'ph'}, 'features': [{'value': 'Patio'}, {'value': 'Cocina'}],
}


def _pagina(path: str, *, status: int = 200, item: Any = None, mensaje: str | None = None) -> dict:
    return {
        'kind': 'page', 'path': path, 'status': status,
        'consultas': [{'item': item, 'mensaje': mensaje}],
    }


class _Query:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def select(self, *_: Any) -> _Query:
        return self

    def in_(self, _col: str, ids: list[str]) -> _Query:
        self._rows = [r for r in self._rows if r['id'] in ids]
        return self

    async def execute(self) -> Any:
        return type('R', (), {'data': self._rows})()


class _SB:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    def table(self, _name: str) -> _Query:
        return _Query(list(self.rows))


@pytest.fixture
def remax(monkeypatch: pytest.MonkeyPatch) -> dict:
    estado: dict = {'calls': [], 'paginas': {}, 'error': None}

    async def _fake(source: str, jobs: list[dict]) -> list[dict]:
        estado['calls'].append((source, jobs))
        if estado['error']:
            raise estado['error']
        return [estado['paginas'][j['path']] for j in jobs if j['path'] in estado['paginas']]

    monkeypatch.setattr(va, '_remax_browser_jobs', _fake)
    monkeypatch.setattr(va, '_remax_via_apify', lambda: True)
    return estado


ZP = 'https://www.zonaprop.com.ar/propiedades/clasificado/veclapin-depto-60309242.html'
# Recorte de una ficha real: el texto "ya no está publicado" viene en TODAS, activas incluidas.
ZP_HTML = '''<script>let postingStatus = ""; postingStatus = "ONLINE"; premier = true;
const mainFeatures = {"CFT100":{"label":"tot.","measure":"m²","value":"70"},
"CFT101":{"label":"cub.","measure":"m²","value":"60"},"CFT2":{"label":"dorm.","value":"2"},
"CFT7":{"label":"coch.","value":"1"}}
CFT3 = 1; const avisoInfo = { 'offline': 'Este aviso ya no está publicado',
'address': {"name":"6 y 55","visibility":"EXACT"}, 'mapZoom': 16,
'realEstateType': {"name":"Apartamento","realEstateTypeId":"2"},
'pricesData': [{"operationType":{"name":"venta"},"prices":[{"isoCode":"USD","amount":87000}]}],
};</script>'''


@pytest.fixture(autouse=True)
def lectura(monkeypatch: pytest.MonkeyPatch) -> dict:
    """La lectura por proxy/browser. Por defecto, el portal bloquea."""
    estado: dict = {'html': None, 'error': PortalBlocked('bloqueado'), 'calls': []}

    async def _fake(url: str) -> str:
        estado['calls'].append(url)
        if estado['html'] is None:
            raise estado['error']
        return estado['html']

    monkeypatch.setattr(va, '_fetch_html', _fake)
    return estado


async def _nunca(_url: str, *, client: Any) -> CheckResult:
    raise AssertionError('no debería pedirse por el camino directo')


async def test_remax_publicada_y_caida_en_una_sola_corrida(remax: dict) -> None:
    remax['paginas'] = {
        '/420161532-16': _pagina('/420161532-16', item=ITEM),
        '/421941033-63': _pagina(
            '/421941033-63', mensaje='No se encuentra propiedad con internalId 421941033-63'),
    }
    r1, r2 = await va.verificar_alternativas(None, [R1, R2], checker=_nunca)

    assert len(remax['calls']) == 1
    assert r1['url'] == R1  # intacto, con su ?associate=
    assert (r1['estado'], r2['estado']) == ('publicada', 'caida')
    assert r1['datos'] == {
        'direccion': '39 Entre 19 y 20 1200', 'tipo': 'ph', 'dormitorios': 2,
        'm2_total': 59.7, 'm2_cubiertos': 56.9, 'm2_terreno': None, 'cocheras': None,
        'extras': ['Patio'], 'precio': 79000, 'moneda': 'USD',
    }
    assert r2['datos'] is None


@pytest.mark.parametrize('pagina', [
    _pagina('/420161532-16', status=403),
    _pagina('/420161532-16', mensaje='Internal server error'),
    {'kind': 'page', 'path': '/420161532-16', 'status': 200, 'consultas': []},
    _pagina('/420161532-16', item={**ITEM, 'listingStatus': {'value': 'reserved'}}),
])
async def test_remax_dudoso_nunca_es_caida(remax: dict, pagina: dict) -> None:
    remax['paginas'] = {'/420161532-16': pagina}
    [r] = await va.verificar_alternativas(None, [R1], checker=_nunca)
    assert r['estado'] == 'sin_verificar'
    assert r['motivo']


async def test_falla_de_apify_deja_todo_sin_verificar(remax: dict) -> None:
    remax['error'] = RuntimeError('tope de gasto')
    res = await va.verificar_alternativas(None, [R1, R2], checker=_nunca)
    assert [r['estado'] for r in res] == ['sin_verificar'] * 2


async def test_subdominio_del_agente_se_consulta_en_el_sitio_principal(remax: dict) -> None:
    await va.verificar_alternativas(
        None, ['https://aliandres.remax.com.ar/listings/duplex-en-venta'], checker=_nunca)
    assert remax['calls'][0][1] == [{'kind': 'page', 'path': '/listings/duplex-en-venta'}]


async def test_dominio_parecido_a_remax_no_va_por_remax(remax: dict) -> None:
    async def vivo(_url: str, *, client: Any) -> CheckResult:
        return CheckResult('alive', 'ok')
    [r] = await va.verificar_alternativas(
        None, ['https://noremax.com.ar/420161532-16'], checker=vivo)
    assert r['estado'] == 'publicada'
    assert remax['calls'] == []


async def test_ficha_inexistente_o_de_baja_es_caida(remax: dict) -> None:
    [r] = await va.verificar_alternativas(_SB([]), [FICHA], checker=_nunca)
    assert r['estado'] == 'caida'
    [r] = await va.verificar_alternativas(
        _SB([{'id': UUID, 'baja_at': '2026-12-01', 'url_origen': 'https://x.com/1'}]),
        [FICHA], checker=_nunca)
    assert r['estado'] == 'caida'


async def test_ficha_vale_lo_que_vale_su_aviso_de_origen(remax: dict) -> None:
    fila = {
        'id': UUID, 'baja_at': None, 'url_origen': 'https://www.inmobiliaria.com.ar/x-1.html',
        'direccion': '70 entre 11 y 12', 'tipo_propiedad': 'departamento', 'dormitorios': 1,
        'm2_total': 42, 'precio': 60000, 'moneda': 'USD',
    }

    async def muerto(url: str, *, client: Any) -> CheckResult:
        assert url == fila['url_origen']
        return CheckResult('dead', 'HTTP 404')

    async def bloqueado(_url: str, *, client: Any) -> CheckResult:
        return CheckResult('unknown', 'HTTP 403')

    [r] = await va.verificar_alternativas(_SB([fila]), [FICHA], checker=muerto)
    assert r['estado'] == 'caida'
    [r] = await va.verificar_alternativas(_SB([fila]), [FICHA], checker=bloqueado)
    assert r['estado'] == 'sin_verificar'
    assert r['datos']['direccion'] == '70 entre 11 y 12'


async def test_ficha_con_origen_remax_comparte_la_corrida(remax: dict) -> None:
    remax['paginas'] = {
        '/420161532-16': _pagina('/420161532-16', item=ITEM),
        '/listings/ph-1': _pagina('/listings/ph-1', item={**ITEM, 'price': 50000}),
    }
    fila = {'id': UUID, 'baja_at': None, 'url_origen': 'https://www.remax.com.ar/listings/ph-1'}
    res = await va.verificar_alternativas(_SB([fila]), [R1, FICHA], checker=_nunca)
    assert len(remax['calls']) == 1
    assert [r['estado'] for r in res] == ['publicada', 'publicada']
    assert res[1]['url'] == FICHA
    assert res[1]['datos']['precio'] == 50000


async def test_sin_base_la_ficha_queda_sin_verificar(remax: dict) -> None:
    [r] = await va.verificar_alternativas(None, [FICHA], checker=_nunca)
    assert r['estado'] == 'sin_verificar'


async def test_limites() -> None:
    with pytest.raises(ValueError):
        await va.verificar_alternativas(None, [])
    with pytest.raises(ValueError):
        await va.verificar_alternativas(None, [f'https://x.com/{i}' for i in range(51)])


def _http_error(status: int) -> httpx.HTTPStatusError:
    req = httpx.Request('GET', ZP)
    return httpx.HTTPStatusError('x', request=req, response=httpx.Response(status, request=req))


async def test_zonaprop_publicada_con_datos(lectura: dict) -> None:
    lectura['html'] = ZP_HTML
    [r] = await va.verificar_alternativas(None, [ZP], checker=_nunca)
    assert r['estado'] == 'publicada'
    assert r['datos'] == {
        'direccion': '6 y 55', 'tipo': 'Apartamento', 'dormitorios': 2, 'm2_total': 70,
        'm2_cubiertos': 60, 'm2_terreno': None, 'cocheras': 1, 'extras': [],
        'precio': 87000, 'moneda': 'USD',
    }


@pytest.mark.parametrize('status', [404, 410])
async def test_zonaprop_finalizada_es_caida(lectura: dict, status: int) -> None:
    lectura['error'] = _http_error(status)
    [r] = await va.verificar_alternativas(None, [ZP], checker=_nunca)
    assert r['estado'] == 'caida'


@pytest.mark.parametrize('caso', ['bloqueo', '500', 'sin_estado', 'otro_estado'])
async def test_zonaprop_dudoso_nunca_es_caida(lectura: dict, caso: str) -> None:
    if caso == '500':
        lectura['error'] = _http_error(500)
    elif caso == 'sin_estado':
        lectura['html'] = '<html>otra cosa</html>'
    elif caso == 'otro_estado':
        lectura['html'] = ZP_HTML.replace('"ONLINE"', '"PAUSED"')
    [r] = await va.verificar_alternativas(None, [ZP], checker=_nunca)
    assert r['estado'] == 'sin_verificar'


def test_zonaprop_no_toma_hectareas_como_m2() -> None:
    datos = va._datos_zonaprop(ZP_HTML.replace('"m²"', '"ha"'))
    assert datos['m2_total'] is None
    assert datos['m2_cubiertos'] is None


async def _bloqueado(_url: str, *, client: Any) -> CheckResult:
    return CheckResult('unknown', 'HTTP 403')


async def test_otro_portal_bloqueado_se_reintenta_por_el_camino_de_importacion(
    lectura: dict,
) -> None:
    url = 'https://www.argenprop.com/depto--1'
    lectura['html'] = '<html><body>Departamento en venta</body></html>'
    [r] = await va.verificar_alternativas(None, [url], checker=_bloqueado)
    assert r['estado'] == 'publicada'
    lectura['html'] = '<html><body>La propiedad que buscas ya no está disponible</body></html>'
    [r] = await va.verificar_alternativas(None, [url], checker=_bloqueado)
    assert r['estado'] == 'caida'


async def test_los_reintentos_pagos_tienen_tope(lectura: dict) -> None:
    urls = [f'https://www.argenprop.com/depto--{i}' for i in range(va._MAX_REINTENTOS + 3)]
    res = await va.verificar_alternativas(None, urls, checker=_bloqueado)
    assert len(lectura['calls']) == va._MAX_REINTENTOS
    assert {r['estado'] for r in res} == {'sin_verificar'}
