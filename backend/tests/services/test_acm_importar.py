"""Test-first: importar la propiedad del ACM desde el link de una publicación.

Se mockea la red (la página del portal, el extractor y las fotos), no el import:
corre el `import_property_from_url` real del repo.
"""
from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.services import acm_importar as imp
from app.services import importer
from tests.api.test_acm_informes_api import _FakeSupabase

URL = 'https://www.argenprop.com/casa-en-venta-en-city-bell-4-ambientes--17012345'
FOTOS = [f'https://static.argenprop.test/foto-{i}.jpg' for i in range(15)]
DATOS = {
    'encontrada': True, 'titulo': 'Casa 4 ambientes en City Bell', 'precio': 180000, 'moneda': 'USD',
    'tipo_operacion': 'venta', 'tipo_propiedad': 'casa', 'ambientes': 4, 'dormitorios': 3,
    'banos': 2, 'cocheras': 1, 'm2': 210, 'm2_cubiertos': 140, 'm2_terreno': 400, 'antiguedad': 12,
    'amenities': ['Pileta', 'Jardín', 'Parrilla'], 'direccion': 'Calle 476 1500, City Bell, La Plata',
    'descripcion': 'Casa luminosa con jardín y pileta.',
}
PAGINA = 'Casa en venta en City Bell. ' * 20


def _acm(**kw: Any) -> dict[str, Any]:
    base = {'id': 'A', 'titulo': None, 'operacion': 'venta', 'tipo_propiedad': 'casa', 'direccion': None,
            'lat': None, 'lng': None, 'm2_cubiertos': None, 'm2_semicubiertos': None,
            'm2_descubiertos': None, 'm2_terreno': None, 'ambientes': None, 'dormitorios': None,
            'banos': None, 'toilettes': None, 'cocheras': None, 'antiguedad': None,
            'estado_conservacion': 'sin_especificar', 'es_ph': False, 'jardin': False, 'piscina': False,
            'descripcion': None, 'url_origen': None}
    return {**base, **kw}


def _sb(acm: dict[str, Any] | None = None, fotos: int = 0) -> _FakeSupabase:
    sb = _FakeSupabase()
    sb.tables['acms'] = [acm or _acm()]
    sb.tables['acm_fotos'] = [{'id': f'f{i}', 'acm_id': 'A', 'url': f'https://cdn.test/{i}.jpg',
                               'storage_path': f'A/{i}.jpg', 'posicion': i, 'es_portada': i == 0}
                              for i in range(fotos)]
    sb.tables['properties'] = []
    return sb


def _http_fotos(pedidas: list[str] | None = None) -> httpx.AsyncClient:
    def responder(req: httpx.Request) -> httpx.Response:
        if pedidas is not None:
            pedidas.append(str(req.url))
        if req.url.path.endswith('foto-3.jpg'):
            return httpx.Response(404)
        return httpx.Response(200, content=b'\xff\xd8jpeg', headers={'content-type': 'image/jpeg'})
    return httpx.AsyncClient(transport=httpx.MockTransport(responder))


@pytest.fixture
def portal(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """La red del import: la página del portal y el extractor."""
    estado: dict[str, Any] = {'pagina': (PAGINA, FOTOS), 'datos': dict(DATOS), 'pedidas': []}

    async def fetch_page(url: str) -> tuple[str, list[str]]:
        estado['pedidas'].append(url)
        if isinstance(estado['pagina'], Exception):
            raise estado['pagina']
        return estado['pagina']

    async def extract(url: str, text: str) -> tuple[dict[str, Any] | None, Any]:
        # Como el extractor real: sin propiedad en la página → None.
        return (estado['datos'] if estado['datos'].get('encontrada') else None), None

    async def nada(*_a: Any, **_kw: Any) -> Any:
        return []

    async def ubicar(sujeto: dict[str, Any]) -> tuple[float, float] | None:
        return (-34.871, -58.045)

    monkeypatch.setattr(importer, '_fetch_page', fetch_page)
    monkeypatch.setattr(importer, '_extract_llm', extract)
    monkeypatch.setattr(importer, 'record_llm_usage', nada)
    monkeypatch.setattr(importer, 'portal_gallery_from_url', nada)
    monkeypatch.setattr(imp, '_ubicar', ubicar)
    return estado


# ── éxito ────────────────────────────────────────────────────────────────────

async def test_import_fills_characteristics_description_location_and_photos(portal: dict[str, Any]) -> None:
    sb = _sb()
    r = await imp.importar(sb, _acm(), URL, http=_http_fotos())

    acm = sb.tables['acms'][0]
    assert (acm['direccion'], acm['lat'], acm['lng']) == ('Calle 476 1500, City Bell, La Plata', -34.871, -58.045)
    assert (acm['m2_cubiertos'], acm['m2_terreno'], acm['ambientes'], acm['dormitorios']) == (140, 400, 4, 3)
    assert (acm['banos'], acm['cocheras'], acm['antiguedad']) == (2, 1, 12)
    assert acm['jardin'] is True and acm['piscina'] is True
    assert acm['descripcion'] == 'Casa luminosa con jardín y pileta.'
    assert acm['url_origen'] == URL
    assert acm['titulo'] == 'City Bell, La Plata'
    assert r['conflictos'] == []
    # Fotos copiadas a Storage (no hotlinkeadas), hasta el tope de 12; una que no baja se salta.
    fotos = sb.tables['acm_fotos']
    assert len(fotos) == 12
    assert all(f['url'].startswith('https://cdn.test/acm-fotos/A/') for f in fotos)
    assert len(sb.files) == 12
    assert [f['es_portada'] for f in fotos].count(True) == 1
    assert r['fotos'] == {'copiadas': 12, 'omitidas': 1}


async def test_photos_respect_the_slots_left(portal: dict[str, Any]) -> None:
    sb = _sb(fotos=10)
    r = await imp.importar(sb, _acm(), URL, http=_http_fotos())
    assert len(sb.tables['acm_fotos']) == 12
    assert r['fotos']['copiadas'] == 2
    assert [f['es_portada'] for f in sb.tables['acm_fotos']].count(True) == 1


async def test_reimporting_the_same_link_does_not_duplicate_photos(portal: dict[str, Any]) -> None:
    sb = _sb()
    await imp.importar(sb, _acm(), URL, http=_http_fotos())
    pedidas: list[str] = []
    r = await imp.importar(sb, sb.tables['acms'][0], URL, http=_http_fotos(pedidas))
    assert len(sb.tables['acm_fotos']) == 12 and pedidas == [] and r['fotos']['copiadas'] == 0


# ── no pisa lo que el usuario ya cargó ───────────────────────────────────────

async def test_what_the_user_already_edited_is_kept_and_reported(portal: dict[str, Any]) -> None:
    acm = _acm(direccion='Calle 13 800, La Plata', lat=-34.9, lng=-57.95, m2_cubiertos=120,
               dormitorios=3, tipo_propiedad='departamento', descripcion='Mi texto.')
    sb = _sb(acm)
    r = await imp.importar(sb, acm, URL, http=_http_fotos())

    guardado = sb.tables['acms'][0]
    # Lo cargado queda como estaba…
    assert (guardado['direccion'], guardado['lat']) == ('Calle 13 800, La Plata', -34.9)
    assert guardado['m2_cubiertos'] == 120 and guardado['tipo_propiedad'] == 'departamento'
    assert guardado['descripcion'] == 'Mi texto.'
    # …lo vacío se completa…
    assert (guardado['m2_terreno'], guardado['banos'], guardado['ambientes']) == (400, 2, 4)
    # …y las diferencias vuelven para que el usuario decida.
    conflictos = {c['campo']: c for c in r['conflictos']}
    # Un tilde vacío en un ACM ya cargado puede ser "no tiene": también se pregunta.
    assert set(conflictos) == {'direccion', 'm2_cubiertos', 'tipo_propiedad', 'descripcion',
                               'jardin', 'piscina'}
    assert conflictos['m2_cubiertos']['actual'] == 120 and conflictos['m2_cubiertos']['nuevo'] == 140
    assert conflictos['direccion']['patch'] == {'direccion': 'Calle 476 1500, City Bell, La Plata',
                                                'lat': -34.871, 'lng': -58.045}
    assert conflictos['m2_cubiertos']['etiqueta'] == 'Sup. cubierta'
    # Dormitorios coincide: no es un conflicto.
    assert 'dormitorios' not in conflictos


def test_a_fresh_report_takes_the_listing_defaults() -> None:
    nuevo = imp.propuesta({'tipo_propiedad': 'departamento', 'tipo_operacion': 'alquiler', 'direccion': 'X 1'})
    aplicar, conflictos = imp.fusionar(_acm(), nuevo)
    assert aplicar['tipo_propiedad'] == 'departamento' and aplicar['operacion'] == 'alquiler'
    assert conflictos == []


def test_square_meters_total_is_not_taken_as_covered_for_a_house() -> None:
    assert 'm2_cubiertos' not in imp.propuesta({'tipo_propiedad': 'casa', 'm2_total': 300})
    assert imp.propuesta({'tipo_propiedad': 'departamento', 'm2_total': 60})['m2_cubiertos'] == 60


# ── errores ──────────────────────────────────────────────────────────────────

async def test_unsupported_site_is_rejected_without_reading_it(portal: dict[str, Any]) -> None:
    with pytest.raises(imp.ImportarError) as e:
        await imp.importar(_sb(), _acm(), 'https://www.instagram.com/p/abc123/', http=_http_fotos())
    assert 'no es de una publicación' in e.value.mensaje
    assert portal['pedidas'] == []


async def test_a_page_that_is_not_a_listing_is_a_clear_error(portal: dict[str, Any]) -> None:
    portal['datos'] = {'encontrada': False}
    with pytest.raises(imp.ImportarError) as e:
        await imp.importar(_sb(), _acm(), 'https://www.google.com/search?q=casa', http=_http_fotos())
    assert e.value.mensaje == imp.NO_PUDIMOS


@pytest.mark.parametrize('falla', [
    httpx.HTTPStatusError('404', request=httpx.Request('GET', URL), response=httpx.Response(404)),
    importer.PortalBlocked('El portal bloqueó el pedido (403)'),
    httpx.ConnectTimeout('timeout'),
])
async def test_a_dead_or_blocked_listing_is_a_clear_error(portal: dict[str, Any], falla: Exception) -> None:
    portal['pagina'] = falla
    sb = _sb()
    with pytest.raises(imp.ImportarError) as e:
        await imp.importar(sb, _acm(), URL, http=_http_fotos())
    assert e.value.mensaje == 'No pudimos leer esa publicación. Probá con otro link o cargala a mano.'
    assert sb.tables['acms'][0] == _acm()


async def test_a_malformed_link_asks_for_the_full_url(portal: dict[str, Any]) -> None:
    with pytest.raises(imp.ImportarError) as e:
        await imp.importar(_sb(), _acm(), 'zonaprop casa city bell', http=_http_fotos())
    assert 'link completo' in e.value.mensaje


async def test_a_sparse_cached_listing_is_read_again_to_fill_the_gaps(portal: dict[str, Any]) -> None:
    sb = _sb()
    # Fila de un scrapeo viejo del mismo link: sin dormitorios ni cubierta, tipología "otro".
    sb.tables['properties'] = [{'id': 'p1', 'url_origen': URL, 'fuente': 'argenprop', 'tipo_operacion': 'venta',
                                'tipo_propiedad': 'otro', 'direccion': 'Calle 476 1500, City Bell, La Plata',
                                'ambientes': 4, 'dormitorios': None, 'm2_cubiertos': None, 'm2_total': None,
                                'descripcion': 'Texto del scrapeo.', 'imagenes': FOTOS[:2], 'amenities': []}]
    await imp.importar(sb, _acm(), URL, http=_http_fotos())
    acm = sb.tables['acms'][0]
    assert portal['pedidas'] == [URL]
    assert (acm['dormitorios'], acm['m2_cubiertos'], acm['tipo_propiedad']) == (3, 140, 'casa')
    # Lo que la fila ya tenía, se respeta.
    assert acm['descripcion'] == 'Texto del scrapeo.'
    # La galería más completa gana.
    assert len(sb.tables['acm_fotos']) == 12


async def test_a_complete_cached_listing_is_not_read_again(portal: dict[str, Any]) -> None:
    sb = _sb()
    sb.tables['properties'] = [{'id': 'p1', 'url_origen': URL, 'fuente': 'argenprop', 'tipo_operacion': 'venta',
                                'tipo_propiedad': 'casa', 'direccion': 'Calle 1 100, La Plata',
                                'dormitorios': 2, 'm2_cubiertos': 90, 'imagenes': [], 'amenities': []}]
    await imp.importar(sb, _acm(), URL, http=_http_fotos())
    assert portal['pedidas'] == []
    assert sb.tables['acms'][0]['dormitorios'] == 2


async def test_an_address_that_cannot_be_placed_on_the_map_is_only_suggested(
        portal: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    async def sin_punto(_p: dict[str, Any]) -> None:
        return None
    monkeypatch.setattr(imp, '_ubicar', sin_punto)
    sb = _sb()
    r = await imp.importar(sb, _acm(), URL, http=_http_fotos())
    acm = sb.tables['acms'][0]
    assert acm['direccion'] is None and acm['lat'] is None and acm['titulo'] is None
    assert r['direccion_sugerida'] == 'Calle 476 1500, City Bell, La Plata'
    assert acm['dormitorios'] == 3


def test_description_is_cleaned_of_portal_markup() -> None:
    sucio = ("Código cap<span class='descripcionDatosAnunciante'><button class='btn' href='#'>Ver datos"
             "</button></span>Contacto<br>Coldwell Banker&#xae; &amp; más\n\n\n\nFin")
    assert imp.propuesta({'descripcion': sucio})['descripcion'] == (
        'Código cap Ver datos Contacto\nColdwell Banker® & más\n\nFin')


@pytest.mark.parametrize('url', [
    'https://www.remax.com.ar/listings/departamento-en-venta-la-plata-99',
    'https://remax.com.ar/listings/casa-1',
    'https://www.inmobiliariax.com.ar/propiedad/1',
])
def test_portal_links_ending_in_x_are_not_mistaken_for_twitter(url: str) -> None:
    # `x.com` se buscaba como substring y `remax.com.ar` lo contiene: el ACM
    # rechazaba TODO link de RE/MAX como "no es una publicación".
    assert imp._validar_url(url) == url


@pytest.mark.parametrize('url', [
    'https://x.com/remax/status/1',
    'https://twitter.com/remax',
    'https://www.instagram.com/p/abc',
    'https://maps.app.goo.gl/abc',
    'https://maps.google.com/?q=la+plata',
])
def test_social_and_map_links_are_still_rejected(url: str) -> None:
    with pytest.raises(imp.ImportarError) as e:
        imp._validar_url(url)
    assert e.value.args[0] == imp.NO_ES_PUBLICACION
