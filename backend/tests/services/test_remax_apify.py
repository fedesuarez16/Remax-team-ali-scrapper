"""RE/MAX vía actor de Apify con browser.

api-ar.redremax.com está detrás de un AWS WAF que corta a cualquier cliente que
no sea un browser real, Y a las IPs de datacenter (medido 2026-12-16: httpx por
6 IPs residenciales AR distintas → 403; playwright-scraper por datacenter → 403
en el sitio; playwright-scraper por residencial AR → 200 en la API). Así que la
API se consulta con `fetch()` DESDE ADENTRO de www.remax.com.ar, en un browser
de Apify con proxy residencial argentino, y Python normaliza lo que vuelve.
"""
import pytest

from app.core.config import settings
from app.models.property import ScrapingFilters
from app.services import apify


def _item(id_: int, office: str = 'of-1') -> dict:
    return {
        'id': id_,
        'operation': {'id': 1, 'value': 'sale'},
        'currency': {'id': 1, 'value': 'USD'},
        'type': {'id': 2, 'value': 'departamento_estandar'},
        'title': f'Depto {id_}',
        'slug': f'depto-{id_}',
        'totalRooms': 3,
        'bathrooms': 1,
        'bedrooms': 2,
        'price': 100_000 + id_,
        'displayAddress': f'Calle {id_}',
        'geoLabel': 'La Plata, Buenos Aires',
        'associate': {'officeId': office},
    }


async def _noop_progress(_src: str, _status: str, _count: int) -> None:
    return None


@pytest.fixture
def actor(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Reemplaza la corrida del actor: guarda los jobs y devuelve `records`."""
    state: dict = {'calls': [], 'records': []}

    async def _fake(source: str, jobs: list[dict]) -> list[dict]:
        state['calls'].append((source, jobs))
        return state['records']

    monkeypatch.setattr(settings, 'REMAX_USE_APIFY', True)
    monkeypatch.setattr(settings, 'APIFY_API_TOKEN', 'tok')
    monkeypatch.setattr(settings, 'APIFY_USE_MOCK', False)
    monkeypatch.setattr(settings, 'APIFY_DISABLED', False)
    monkeypatch.setattr(apify, '_remax_browser_jobs', _fake)
    monkeypatch.setattr(apify, '_REMAX_LOCATION_CACHE', {})
    return state


async def test_search_paginates_inside_the_browser_and_normalizes(
    monkeypatch: pytest.MonkeyPatch, actor: dict,
) -> None:
    async def _loc(_filters, _zona):
        return 'in:::1066::::'
    monkeypatch.setattr(apify, '_resolve_remax_location', _loc)
    actor['records'] = [
        {'job': 0, 'kind': 'item', 'item': _item(1)},
        {'job': 0, 'kind': 'item', 'item': _item(2)},
        {'job': 0, 'kind': 'item', 'item': _item(2)},  # repetido entre páginas
        {'job': 0, 'kind': 'end', 'pages': 1, 'status': 200},
    ]

    props = await apify._scrape_remax_api(
        ScrapingFilters(zona='La Plata', tipo_operacion='venta'), _noop_progress,
    )

    assert [p.url_origen for p in props] == [
        'https://www.remax.com.ar/listings/depto-1',
        'https://www.remax.com.ar/listings/depto-2',
    ]
    source, jobs = actor['calls'][0]
    assert source == 'remax'
    assert jobs == [{
        'kind': 'listings',
        'params': {
            'pageSize': settings.REMAX_PAGE_SIZE, 'sort': '-createdAt',
            'in': ['operationId:1'], 'locations': 'in:::1066::::',
        },
        'maxPages': settings.REMAX_MAX_PAGES,
    }]


async def test_office_search_sends_one_job_per_office_and_drops_strangers(
    monkeypatch: pytest.MonkeyPatch, actor: dict,
) -> None:
    async def _loc(_filters, _zona):
        return None
    monkeypatch.setattr(apify, '_resolve_remax_location', _loc)
    actor['records'] = [
        {'job': 0, 'kind': 'item', 'item': _item(1, 'of-a')},
        {'job': 0, 'kind': 'item', 'item': _item(2, 'otra')},
        {'job': 1, 'kind': 'item', 'item': _item(3, 'of-b')},
    ]

    props = await apify._scrape_remax_api(
        ScrapingFilters(zona='La Plata', tipo_operacion='venta'), _noop_progress,
        source_id='remaxroble', office_ids=('of-a', 'of-b'),
    )

    assert sorted(p.url_origen for p in props) == [
        'https://www.remax.com.ar/listings/depto-1',
        'https://www.remax.com.ar/listings/depto-3',
    ]
    _, jobs = actor['calls'][0]
    assert [j['params']['eq'] for j in jobs] == ['officeId:of-a', 'officeId:of-b']
    # Sin `locations` el portal sirve todo el país: el techo del fallback manda.
    assert all(j['maxPages'] == settings.REMAX_UNLOCATED_MAX_PAGES for j in jobs)


async def test_location_is_resolved_through_the_browser(actor: dict) -> None:
    actor['records'] = [{'job': 0, 'kind': 'geo', 'status': 200, 'geoSearch': [
        {'label': '<b>La</b> <b>Plata</b>, Buenos Aires', 'level': 2, 'countyId': 68},
        {'label': '<b>La</b> <b>Plata</b>, <b>La</b> <b>Plata</b>, Buenos Aires',
         'level': 3, 'cityId': 1066},
    ]}]

    assert await apify._remax_resolve_location('La Plata') == 'in::::1066:::'
    assert actor['calls'][0][1] == [{'kind': 'geo', 'query': 'La Plata'}]
    # Cacheado: la segunda búsqueda no paga otra corrida.
    assert await apify._remax_resolve_location('La Plata') == 'in::::1066:::'
    assert len(actor['calls']) == 1


async def test_failed_location_lookup_is_not_cached(actor: dict) -> None:
    actor['records'] = [{'job': 0, 'kind': 'geo', 'status': 403, 'geoSearch': []}]

    assert await apify._remax_resolve_location('La Plata') is None
    assert 'la-plata' not in apify._REMAX_LOCATION_CACHE


def test_actor_input_uses_residential_ar_and_blocks_heavy_assets() -> None:
    jobs = [{'kind': 'geo', 'query': 'La Plata'}]
    inp = apify._remax_actor_input(jobs)

    assert inp['proxyConfiguration'] == {
        'useApifyProxy': True, 'apifyProxyGroups': ['RESIDENTIAL'], 'apifyProxyCountry': 'AR',
    }
    assert inp['startUrls'][0]['userData'] == {'jobs': jobs}
    assert inp['startUrls'][0]['url'].startswith('https://www.remax.com.ar/')
    assert "'image'" in inp['preNavigationHooks']
    # `networkidle` nunca llega en la SPA: el primer goto se colgaba 90 s.
    assert inp['waitUntil'] == 'domcontentloaded'
    # Sin `credentials: 'include'`: con cookies el CORS de la API rechaza el fetch.
    assert 'credentials' not in inp['pageFunction']


async def test_direct_path_when_flag_is_off(
    monkeypatch: pytest.MonkeyPatch, actor: dict,
) -> None:
    monkeypatch.setattr(settings, 'REMAX_USE_APIFY', False)
    assert apify._remax_via_apify() is False


# ── Ficha por link: galería y lectura del aviso ───────────────────────────────

_LINK = 'https://www.remax.com.ar/listings/depto-1?utm_source=whatsapp'


def _slug_item() -> dict:
    return {
        **_item(1),
        'description': 'Luminoso, con balcón al frente.',
        'photos': [{'rawValue': 'listings/abc/p1'}, {'rawValue': 'listings/abc/p2'}],
    }


async def test_gallery_reads_the_listing_through_the_browser(actor: dict) -> None:
    monkey_records = [{'job': 0, 'kind': 'slug', 'status': 200, 'item': _slug_item()}]
    actor['records'] = monkey_records
    apify._REMAX_SLUG_CACHE.clear()

    gallery = await apify.remax_gallery_from_url(_LINK)

    assert gallery == [
        f'{apify._REMAX_CDN}/listings/abc/{apify._REMAX_PHOTO_SIZE}/p1.jpg',
        f'{apify._REMAX_CDN}/listings/abc/{apify._REMAX_PHOTO_SIZE}/p2.jpg',
    ]
    assert actor['calls'][0][1] == [{'kind': 'slug', 'slug': 'depto-1'}]
    # La ficha pide datos y galería por separado: una sola corrida paga.
    await apify.remax_listing_from_url(_LINK)
    assert len(actor['calls']) == 1


async def test_gallery_without_escalation_never_pays_the_actor(actor: dict) -> None:
    apify._REMAX_SLUG_CACHE.clear()
    assert await apify.remax_gallery_from_url(_LINK, allow_escalation=False) == []
    assert actor['calls'] == []


async def test_listing_not_found_is_none_and_not_cached(actor: dict) -> None:
    actor['records'] = [{'job': 0, 'kind': 'slug', 'status': 404, 'item': None}]
    apify._REMAX_SLUG_CACHE.clear()
    assert await apify.remax_listing_from_url(_LINK) is None
    assert 'depto-1' not in apify._REMAX_SLUG_CACHE


async def test_import_falls_back_to_the_api_when_the_page_is_blocked(
    monkeypatch: pytest.MonkeyPatch, actor: dict,
) -> None:
    from app.services import importer

    async def _blocked(_url: str) -> str:
        raise importer.PortalBlocked('El portal bloqueó el pedido (403)')
    monkeypatch.setattr(importer, '_fetch_html', _blocked)
    actor['records'] = [{'job': 0, 'kind': 'slug', 'status': 200, 'item': _slug_item()}]
    apify._REMAX_SLUG_CACHE.clear()

    text, images = await importer._fetch_page(_LINK)

    assert 'Luminoso, con balcón al frente.' in text
    assert 'Depto 1' in text
    assert len(images) == 2


async def test_import_of_other_portals_still_raises_when_blocked(
    monkeypatch: pytest.MonkeyPatch, actor: dict,
) -> None:
    from app.services import importer

    async def _blocked(_url: str) -> str:
        raise importer.PortalBlocked('bloqueado')
    monkeypatch.setattr(importer, '_fetch_html', _blocked)

    with pytest.raises(importer.PortalBlocked):
        await importer._fetch_page('https://www.argenprop.com/depto-1')
    assert actor['calls'] == []
