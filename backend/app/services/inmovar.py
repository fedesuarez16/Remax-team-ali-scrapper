"""Structured public-catalogue scrapers for Manassero and Grupo Urbano Bertoia."""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag  # type: ignore[import-untyped]

from app.models.property import Moneda, RawProperty, ScrapingFilters, TipoOperacion, TipoPropiedad
from app.services.source_filters import matches_source_filters
from app.services.source_registry import SearchSource

Progress = Callable[[str, str, int], Awaitable[None]]
_PAGE_SIZE = 12
_log = logging.getLogger(__name__)

_OPERATIONS: dict[TipoOperacion, str] = {
    'venta': 'ventas', 'alquiler': 'alquileres', 'alquiler_temp': 'alquileres-temporarios',
}
_GROUP_OPERATIONS: dict[TipoOperacion, str] = {'venta': 'ventas', 'alquiler': 'alquileres'}
_KIND_WORDS: tuple[tuple[tuple[str, ...], TipoPropiedad], ...] = (
    (('departamento', 'monoambiente', 'semipiso', 'piso'), 'departamento'),
    (('casa', 'duplex', 'dúplex', 'quinta', 'triplex'), 'casa'),
    (('ph',), 'ph'),
    (('oficina', 'consultorio'), 'oficina'),
    (('local', 'comercio', 'deposito', 'depósito', 'galpon', 'galpón'), 'local'),
    (('terreno', 'lote', 'fraccion', 'fracción', 'campo'), 'terreno'),
)
_LOCATION_ALIASES = {
    'casco urbano': ('casco urbano', 'la plata'),
    'gonnet': ('gonnet', 'manuel b gonnet', 'manuel b. gonnet'),
    'manuel b gonnet': ('manuel b gonnet', 'manuel b. gonnet', 'gonnet'),
    'grand bell': ('grand bell', 'city bell'),
    'gorina': ('gorina', 'joaquin gorina', 'joaquin gorina'),
    'joaquin gorina': ('joaquin gorina', 'gorina'),
    'jose hernandez': ('jose hernandez', 'jose hernandez'),
}


def _plain(value: object) -> str:
    text = unicodedata.normalize('NFKD', str(value)).encode('ascii', 'ignore').decode()
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', text.lower()).split())


def _number(value: object) -> float | None:
    match = re.search(r'\d[\d.,]*', str(value))
    if not match:
        return None
    text = match.group().rstrip('.,')
    if ',' in text:
        text = text.replace('.', '').replace(',', '.')
    elif '.' in text and all(len(part) == 3 for part in text.split('.')[1:]):
        text = text.replace('.', '')
    try:
        number = float(text)
    except ValueError:
        return None
    return number if number > 0 else None


def _kind(value: str) -> TipoPropiedad:
    normalized = _plain(value)
    return next(
        (kind for words, kind in _KIND_WORDS if any(_plain(word) in normalized for word in words)),
        'otro',
    )


def _currency(value: str) -> Moneda:
    normalized = _plain(value)
    return 'ARS' if '$' in value and not any(token in normalized for token in ('u s', 'usd')) else 'USD'


def _operation(value: str, fallback: TipoOperacion | None = None) -> TipoOperacion | None:
    normalized = _plain(value)
    if 'temporario' in normalized or 'temporal' in normalized:
        return 'alquiler_temp'
    if 'alquiler' in normalized:
        return 'alquiler'
    if 'venta' in normalized:
        return 'venta'
    return fallback


def _text(node: Tag | None) -> str:
    return node.get_text(' ', strip=True) if node else ''


def _requested_zone_parts(filters: ScrapingFilters) -> list[str]:
    requested = [
        *(filters.localidades or []), filters.zona_pedida, filters.zona,
        *(filters.zonas or []),
    ]
    parts: list[str] = []
    seen: set[str] = set()
    for value in requested:
        for part in (piece.strip() for piece in (value or '').split(',')):
            key = _plain(part)
            if key and key not in seen:
                seen.add(key)
                parts.append(part)
    return parts


def _resolve_location(
    soup: BeautifulSoup, source: SearchSource, filters: ScrapingFilters,
) -> tuple[str, str, str] | None:
    selector = '#localidad' if source.id == 'manassero' else '#filter_localidad'
    select = soup.select_one(selector)
    if not select:
        raise ValueError(f'{source.name}: no se encontró el selector de localidades.')
    options = [
        (str(option.get('value') or '').strip(), _text(option))
        for option in select.select('option')
        if option.get('value') and str(option.get('value')) not in {'0', 'todas'}
    ]
    parts = _requested_zone_parts(filters)
    if not parts:
        return '', '', ''
    for part in parts:
        matches = [(slug, label) for slug, label in options if _plain(label) == _plain(part)]
        if len(matches) == 1:
            slug, label = matches[0]
            return slug, label, part
        if len(matches) > 1:
            exact = [(slug, label) for slug, label in matches if _plain(label) == _plain(part)]
            if len(exact) == 1:
                slug, label = exact[0]
                return slug, label, part
    barrio_aliases = {_plain(alias) for alias in filters.barrio_aliases}
    for part in parts:
        aliases = {
            _plain(alias)
            for alias in _LOCATION_ALIASES.get(_plain(part), (part,))
        }
        matches = [(slug, label) for slug, label in options if _plain(label) in aliases]
        if len(matches) == 1:
            slug, label = matches[0]
            scope = label if _plain(part) in barrio_aliases else part
            return slug, label, scope
        if len(matches) > 1:
            exact = [(slug, label) for slug, label in matches if _plain(label) == _plain(part)]
            if len(exact) == 1:
                slug, label = exact[0]
                return slug, label, part
    return None


def _listing_url(source: SearchSource, operation: str, location: str) -> str:
    path = f'/propiedades/{operation}/'
    if location:
        path += f'{location}/'
    return urljoin(f'{source.base_url}/', path.lstrip('/'))


def _empty_page(html: str) -> bool:
    text = _plain(BeautifulSoup(html, 'html.parser').get_text(' ', strip=True))
    return any(message in text for message in (
        'no se encontraron propiedades', 'no hay propiedades', 'sin resultados',
        'no hubo resultados', 'se encontraron 0 propiedades', '0 resultados de busqueda',
    ))


def _listing_id(url: str) -> str:
    path = urlsplit(url).path.rstrip('/')
    match = re.search(r'-(\d+)$', path)
    return match.group(1) if match else path


def _manassero_card(
    card: Tag, source: SearchSource, fallback_operation: TipoOperacion | None,
) -> RawProperty | None:
    details = card.select_one('.list_view_details') or card
    link = details.select_one('h3 a[href]') or card.select_one('a[href*="/propiedad/"]')
    title = _text(details.select_one('h3'))
    if not link or not title:
        return None
    url = urljoin(f'{source.base_url}/', str(link.get('href') or ''))
    if '/propiedad/' not in urlsplit(url).path:
        return None
    address_node = details.select_one('.address_detail1 p')
    location = _text(address_node.select_one('span')) if address_node else ''
    street = address_node.get_text(' ', strip=True) if address_node else ''
    if location:
        street = street.replace(location, '').strip(' ,')
    address = ', '.join(part for part in (street, location) if part)
    price_text = _text(details.select_one('.dollar_rs'))
    image = card.select_one('.list_view_img img[src], .tab_list_box_img img[src]')
    bedrooms = baths = None
    area = None
    for item in details.select('.list_box_footer li, .tab_list_box_footer li'):
        text = _text(item)
        number = _number(text)
        normalized = _plain(text)
        if 'hab' in normalized:
            bedrooms = int(number) if number is not None else None
        elif 'bano' in normalized:
            baths = int(number) if number is not None else None
        elif 'mts' in normalized or 'm2' in normalized:
            area = number
    return RawProperty(
        fuente=source.id,
        titulo=title,
        direccion=address or location or title,
        precio=_number(price_text),
        moneda=_currency(price_text),
        tipo_operacion=_operation(title, fallback_operation),
        tipo_propiedad=_kind(title),
        banos=baths,
        m2_total=area,
        imagenes=[urljoin(f'{source.base_url}/', str(image.get('src')))] if image else [],
        url_origen=url,
        raw={
            'source_id': source.id, 'listing_id': _listing_id(url),
            'dormitorios': bedrooms,
        },
    )


def _group_card(
    card: Tag, source: SearchSource, fallback_operation: TipoOperacion | None, location: str,
) -> RawProperty | None:
    link = card.select_one('a[href*="/propiedad/"]')
    heading = card.select_one('.neighborhoods-top p')
    title = _text(heading)
    if not link or not title:
        return None
    url = urljoin(f'{source.base_url}/', str(link.get('href') or ''))
    street_nodes = card.select('.neighborhoods-top p')
    street = _text(street_nodes[1]) if len(street_nodes) > 1 else ''
    zone = location or _location_from_title(title)
    address = ', '.join(part for part in (street, zone) if part)
    price_text = _text(card.select_one('.neighborhoods-top h4'))
    image = card.select_one('img.adaptable-img[src]')
    operation = _operation(title, fallback_operation)
    return RawProperty(
        fuente=source.id,
        titulo=title,
        direccion=address or zone or title,
        precio=_number(price_text),
        moneda=_currency(price_text),
        tipo_operacion=operation,
        tipo_propiedad=_kind(title),
        imagenes=[urljoin(f'{source.base_url}/', str(image.get('src')))] if image else [],
        url_origen=url,
        raw={'source_id': source.id, 'listing_id': _listing_id(url), 'dormitorios': None},
    )


def _location_from_title(title: str) -> str:
    match = re.search(r'\ben\s+(.+?)(?:\s+\d|\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+\s+e/)', title)
    return match.group(1).strip(' ,.-') if match else ''


def _parse_listing(html: str, source: SearchSource, operation: TipoOperacion | None,
                   location: str) -> tuple[list[RawProperty], list[str]]:
    soup = BeautifulSoup(html, 'html.parser')
    if source.id == 'manassero':
        cards = soup.select('.list_view_listing')
        def parser(card: Tag) -> RawProperty | None:
            return _manassero_card(card, source, operation)
        next_pages = [
            urljoin(source.base_url, str(link.get('href') or ''))
            for link in soup.select('.listing_pagination a[href]')
        ]
    else:
        cards = soup.select('.neighborhoods-list')
        def parser(card: Tag) -> RawProperty | None:
            return _group_card(card, source, operation, location)
        next_pages = []
    properties = [prop for card in cards if isinstance(card, Tag) and (prop := parser(card))]
    if not properties and not _empty_page(html):
        if 'se encontraron 0 propiedades' not in _plain(soup.get_text(' ', strip=True)):
            raise ValueError(f'{source.name}: no se reconoció el catálogo de propiedades.')
    return properties, list(dict.fromkeys(next_pages))


def _data_value(html: str, key: str, default: str = '') -> str:
    pattern = rf"data\[['\"]{re.escape(key)}['\"]\]\s*=\s*['\"]([^'\"]*)['\"]"
    match = re.search(pattern, html)
    return match.group(1) if match else default


def _group_api_params(html: str, page: int) -> dict[str, str]:
    company = re.search(r"\bconst\s+ID_EMPRESA\s*=\s*['\"](\d+)['\"]", html)
    if not company:
        raise ValueError('Grupo Urbano: no se encontró el identificador del catálogo Inmovar.')
    params = {
        'id_empresa': company.group(1), 'page': str(page), 'order': '8',
        'offset': str(_PAGE_SIZE), 'id_localidad': _data_value(html, 'id_localidad', '0'),
        'tipo_operacion': _data_value(html, 'tipo_operacion', 'ventas'),
    }
    for key, default in (
        ('vc_ids_tipo_operacion', ''), ('vc_in_ids_localidades', ''),
        ('vc_in_ids_tipo_inmueble', ''), ('vc_in_dormitorios', ''),
        ('vc_solo_propias', '0'), ('vc_es_oferta', '-1'),
    ):
        params[key] = _data_value(html, key, default)
    return params


def _detail_inmovar(html: str, prop: RawProperty, source: SearchSource) -> RawProperty:
    soup = BeautifulSoup(html, 'html.parser')
    full_text = soup.get_text(' ', strip=True)
    raw = dict(prop.raw)
    update: dict[str, Any] = {}
    if source.id == 'manassero':
        images = [
            urljoin(f'{source.base_url}/', str(image.get('src')))
            for image in soup.select('img[alt^="detailspop_img"][src]')
        ]
        bedroom_match = re.search(r'(\d+)\s*Hab\b', full_text, re.I)
        bath_match = re.search(r'(\d+)\s*Baños?\b', full_text, re.I)
        area_match = re.search(r'(\d[\d.,]*)\s*Mts2\b', full_text, re.I)
        if bedroom_match:
            raw['dormitorios'] = int(bedroom_match.group(1))
        if bath_match:
            update['banos'] = int(bath_match.group(1))
        if area_match:
            update['m2_total'] = _number(area_match.group(1)) or prop.m2_total
        description = next((
            _text(node) for node in soup.select('.description, .description_property, .info_content p')
            if _text(node)
        ), '')
        if description:
            update['descripcion'] = description
        update['imagenes'] = list(dict.fromkeys(images)) or prop.imagenes
    else:
        images = [
            urljoin(f'{source.base_url}/', str(image.get('src')))
            for image in soup.select('.img-listing img[src*="/propiedades/"]')
        ]
        bedrooms = re.search(r'(?:Habitaciones\s*:\s*|)(\d+)\s*Dormitorios?\b', full_text, re.I)
        if not bedrooms:
            bedrooms = re.search(r'Habitaciones\s*:\s*(\d+)', full_text, re.I)
        baths = re.search(r'Baños\s*:\s*(\d+)', full_text, re.I)
        rooms = re.search(r'(\d+)\s*ambientes?\b', full_text, re.I)
        covered = re.search(r'Cubierto\s*:\s*(\d[\d.,]*)\s*m', full_text, re.I)
        total = re.search(r'Total\s*:\s*(\d[\d.,]*)\s*m', full_text, re.I)
        garages = re.search(r'(\d+)\s*Cocheras?\b', full_text, re.I)
        if bedrooms:
            raw['dormitorios'] = int(bedrooms.group(1))
        if rooms:
            update['ambientes'] = int(rooms.group(1))
        if baths:
            update['banos'] = int(baths.group(1))
        if garages:
            update['cocheras'] = int(garages.group(1))
        if covered:
            update['m2_cubiertos'] = _number(covered.group(1)) or prop.m2_cubiertos
        if total:
            update['m2_total'] = _number(total.group(1)) or prop.m2_total
        description = ''
        for section in soup.select('.info-details'):
            heading = section.find(['h3', 'h4', 'h5'])
            if heading and 'descripcion de propiedad' in _plain(_text(heading)):
                description = ' '.join(
                    _text(node) for node in section.find_all(['p', 'div'], recursive=False)
                    if _text(node)
                )
                break
        if description:
            update['descripcion'] = description
        update['imagenes'] = list(dict.fromkeys(images)) or prop.imagenes
    raw['dormitorios'] = raw.get('dormitorios')
    update['raw'] = raw
    return prop.model_copy(update=update)


async def scrape_inmovar(
    source: SearchSource, filters: ScrapingFilters, on_progress: Progress,
) -> list[RawProperty]:
    if filters.tipo_operacion is None:
        operations: list[TipoOperacion] = ['venta', 'alquiler']
        if source.id == 'manassero':
            operations.append('alquiler_temp')
        total = 0
        combined: list[RawProperty] = []
        await on_progress(source.id, 'running', 0)

        async def aggregate_progress(_source: str, status: str, count: int) -> None:
            nonlocal total
            if status in {'done', 'error'}:
                total += count
                await on_progress(source.id, 'running', total)

        for operation in operations:
            combined.extend(await scrape_inmovar(
                source,
                filters.model_copy(update={'tipo_operacion': operation}),
                aggregate_progress,
            ))
        unique = {
            (prop.url_origen, prop.tipo_operacion): prop
            for prop in combined if prop.url_origen
        }
        await on_progress(source.id, 'done', len(unique))
        return list(unique.values())

    from app.core.config import settings
    from app.services.apify import _BROWSER_UA, _next_proxy_session, _proxy_with_session

    if source.id == 'manassero':
        ruta_operacion = _OPERATIONS.get(filters.tipo_operacion or 'venta')
    else:
        ruta_operacion = _GROUP_OPERATIONS.get(filters.tipo_operacion or 'venta')
    if ruta_operacion is None:
        await on_progress(source.id, 'done', 0)
        return []

    await on_progress(source.id, 'running', 0)
    base_route = _listing_url(source, ruta_operacion, '')
    results: list[RawProperty] = []
    seen: set[str] = set()
    failures = 0
    async with httpx.AsyncClient(
        timeout=settings.WEBSITE_HTTP_TIMEOUT, follow_redirects=True,
        headers={
            'User-Agent': _BROWSER_UA, 'Accept-Language': 'es-AR,es;q=0.9',
            'X-Requested-With': 'XMLHttpRequest',
        },
        proxy=_proxy_with_session(settings.SCRAPER_PROXY_URL, _next_proxy_session(source.id)),
    ) as client:
        catalogue = await client.get(base_route)
        catalogue.raise_for_status()
        zone = _resolve_location(BeautifulSoup(catalogue.text, 'html.parser'), source, filters)
        if zone is None:
            await on_progress(source.id, 'done', 0)
            return []
        zone_slug, zone_label, zone_scope = zone
        listing_url = _listing_url(source, ruta_operacion, zone_slug)
        first_response = await client.get(listing_url)
        first_response.raise_for_status()
        first_page = first_response.text
        parsed, next_pages = _parse_listing(first_page, source, filters.tipo_operacion, zone_label)
        all_cards = list(parsed)
        seen_pages = {str(first_response.url)}

        if source.id == 'manassero':
            page_limit = settings.AGENCY_MAX_PAGES
            current_pages = 1
            while next_pages and (page_limit <= 0 or current_pages < page_limit):
                next_url = next((url for url in next_pages if url not in seen_pages), None)
                if not next_url:
                    break
                response = await client.get(next_url)
                response.raise_for_status()
                page_url = str(response.url)
                if page_url in seen_pages:
                    break
                seen_pages.add(page_url)
                cards, next_pages = _parse_listing(
                    response.text, source, filters.tipo_operacion, zone_label,
                )
                before = len(all_cards)
                all_cards.extend(cards)
                current_pages += 1
                if len(all_cards) == before:
                    break
        else:
            page_limit = settings.AGENCY_MAX_PAGES
            page = 1
            endpoint = urljoin(source.base_url + '/', 'web/get_list/')
            while page_limit <= 0 or page < page_limit:
                params = _group_api_params(first_page, page)
                response = await client.get(endpoint, params=params, headers={'Referer': listing_url})
                response.raise_for_status()
                page_html = response.text
                if not page_html.strip():
                    break
                cards, _ = _parse_listing(page_html, source, filters.tipo_operacion, zone_label)
                if not cards:
                    break
                before = len(all_cards)
                all_cards.extend(cards)
                page += 1
                if len(all_cards) == before or len(cards) < _PAGE_SIZE:
                    break

        scoped_filters = filters.model_copy(update={
            'zona_pedida': zone_scope or filters.zona_pedida,
        })
        card_filters = scoped_filters.model_copy(update={
            'ambientes_min': None, 'ambientes_max': None,
            'dormitorios_min': None, 'dormitorios_max': None,
            'm2_min': None, 'm2_max': None, 'barrio_aliases': [],
        })
        candidates = []
        for prop in all_cards:
            url = str(prop.url_origen or '')
            if not url or url in seen or not matches_source_filters(prop, card_filters):
                continue
            seen.add(url)
            candidates.append(prop)

        semaphore = asyncio.Semaphore(3)

        async def read_detail(prop: RawProperty) -> RawProperty:
            nonlocal failures
            try:
                async with semaphore:
                    response = await client.get(str(prop.url_origen))
                    response.raise_for_status()
                if urlsplit(str(response.url)).hostname != urlsplit(source.base_url).hostname:
                    raise ValueError('La ficha redirigió fuera del sitio de la inmobiliaria.')
                return _detail_inmovar(response.text, prop, source)
            except (httpx.HTTPError, ValueError):
                failures += 1
                return prop

        detailed = await asyncio.gather(*(read_detail(prop) for prop in candidates))
        results = [prop for prop in detailed if matches_source_filters(prop, scoped_filters)]

    if failures:
        _log.warning('%s: no se pudieron leer %d fichas individuales.', source.id, failures)
        await on_progress(source.id, 'error', len(results))
    else:
        await on_progress(source.id, 'done', len(results))
    return results
