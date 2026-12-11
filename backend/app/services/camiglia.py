"""Camiglia's public catalogue and JSON-backed infinite-scroll endpoint."""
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
_log = logging.getLogger(__name__)

_OPERATION_PATHS: dict[TipoOperacion, str] = {'venta': 'ventas', 'alquiler': 'alquileres'}
_LOCATION_ALIASES = {
    'casco urbano': ('casco urbano', 'la plata'),
    'gonnet': ('manuel b gonnet', 'gonnet'),
    'manuel b gonnet': ('manuel b gonnet', 'gonnet'),
    'grand bell': ('grand bell', 'city bell'),
    'gorina': ('joaquin gorina', 'gorina'),
    'joaquin gorina': ('joaquin gorina', 'gorina'),
}
_KIND_WORDS: tuple[tuple[tuple[str, ...], TipoPropiedad], ...] = (
    (('departamento', 'monoambiente', 'semipiso', 'piso'), 'departamento'),
    (('casa', 'duplex', 'dúplex', 'quinta', 'triplex'), 'casa'),
    (('ph',), 'ph'),
    (('oficina', 'consultorio'), 'oficina'),
    (('local', 'comercio', 'deposito', 'depósito', 'galpon', 'galpón'), 'local'),
    (('terreno', 'lote', 'fraccion', 'fracción', 'campo'), 'terreno'),
)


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


def _operation(value: str, fallback: TipoOperacion | None = None) -> TipoOperacion | None:
    normalized = _plain(value)
    if 'temporario' in normalized or 'temporal' in normalized:
        return 'alquiler_temp'
    if 'alquiler' in normalized:
        return 'alquiler'
    if 'venta' in normalized:
        return 'venta'
    return fallback


def _currency(value: str) -> Moneda:
    normalized = _plain(value)
    return 'ARS' if '$' in value and not any(token in normalized for token in ('u s', 'usd')) else 'USD'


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


def _resolve_zone(html: str, filters: ScrapingFilters) -> tuple[str, str, str] | None:
    soup = BeautifulSoup(html, 'html.parser')
    select = soup.select_one('select#zona')
    if not select:
        raise ValueError('Camiglia: no se encontró el selector de localidades.')
    options = [
        (str(option.get('value') or '').strip(), _text(option))
        for option in select.select('option') if option.get('value')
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


def _listing_id(url: str, card: Tag) -> str:
    code = _text(card.select_one('.property-code'))
    if code:
        return code
    return urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]


def _card(card: Tag, source: SearchSource, fallback_operation: TipoOperacion) -> RawProperty | None:
    link = card.select_one('.property-title a[href], .property-card__media a[href]')
    if not link:
        return None
    url = urljoin(f'{source.base_url}/', str(link.get('href') or ''))
    title = _text(card.select_one('.property-title')) or _text(link)
    category = _text(card.select_one('.property-category'))
    location = _text(card.select_one('.property-location'))
    price_text = _text(card.select_one('.property-price'))
    if not title or not location:
        return None
    image = card.select_one('.property-card__media img[src]')
    bedrooms = baths = None
    area = None
    for feature in card.select('.property-meta li'):
        text = _text(feature)
        number = _number(text)
        normalized = _plain(text)
        if 'dorm' in normalized:
            bedrooms = int(number) if number is not None else None
        elif 'bano' in normalized:
            baths = int(number) if number is not None else None
        elif 'm2' in normalized:
            area = number
    operation = _operation(category, fallback_operation)
    return RawProperty(
        fuente=source.id,
        titulo=title,
        direccion=f'{title}, {location}',
        precio=_number(price_text),
        moneda=_currency(price_text),
        tipo_operacion=operation,
        tipo_propiedad=_kind(f'{category} {title}'),
        banos=baths,
        m2_cubiertos=area,
        imagenes=[urljoin(f'{source.base_url}/', str(image.get('src')))] if image else [],
        url_origen=url,
        raw={
            'source_id': source.id, 'listing_id': _listing_id(url, card),
            'dormitorios': bedrooms,
        },
    )


def _parse_cards(html: str, source: SearchSource,
                 operation: TipoOperacion) -> tuple[list[RawProperty], BeautifulSoup]:
    soup = BeautifulSoup(html, 'html.parser')
    cards = soup.select('.property-card')
    properties = [
        prop for card in cards
        if isinstance(card, Tag) and (prop := _card(card, source, operation)) is not None
    ]
    if not properties and not cards:
        page_text = _plain(soup.get_text(' ', strip=True))
        if not re.search(r'0 propiedades|no se encontraron|sin resultados', page_text):
            raise ValueError('Camiglia: no se reconoció el catálogo de propiedades.')
    return properties, soup


def _detail(html: str, prop: RawProperty, source: SearchSource) -> RawProperty:
    soup = BeautifulSoup(html, 'html.parser')
    main = soup.select_one('section.property-detail')
    if not main:
        raise ValueError('La ficha de Camiglia no contiene el detalle esperado.')
    facts: dict[str, str] = {}
    for feature in main.select('.features-grid .feature-item'):
        label, separator, value = _text(feature).partition(':')
        if separator:
            facts[_plain(label)] = value.strip()
    quick_facts = _text(main.select_one('.quick-facts'))
    raw = dict(prop.raw)
    update: dict[str, Any] = {}
    bedrooms = _number(facts.get('dormitorios', ''))
    bathrooms = _number(facts.get('banos', '')) or _number(facts.get('baños', ''))
    garages = _number(facts.get('cocheras', ''))
    rooms = _number(facts.get('ambientes', ''))
    covered = _number(facts.get('cubiertos', ''))
    total = _number(facts.get('terreno', '')) or _number(facts.get('superficie total', ''))
    if bedrooms is not None:
        raw['dormitorios'] = int(bedrooms)
    if bathrooms is not None:
        update['banos'] = int(bathrooms)
    if garages is not None:
        update['cocheras'] = int(garages)
    if rooms is not None:
        update['ambientes'] = int(rooms)
    if covered is not None:
        update['m2_cubiertos'] = covered
    if total is not None:
        update['m2_total'] = total
    elif covered is not None:
        update['m2_total'] = covered
    type_value = facts.get('tipo', '')
    if type_value and _kind(type_value) != 'otro':
        update['tipo_propiedad'] = _kind(type_value)
    description = _text(main.select_one('article.description, .description.tab-panel'))
    if description:
        update['descripcion'] = description
    gallery = main.select(
        '.main-photo img[src], .thumb-row img[src], .thumb-more img[src]'
    )
    images = [
        urljoin(f'{source.base_url}/', str(image.get('src')))
        for image in gallery
        if image.get('src') and not any(bad in str(image.get('src')).lower() for bad in ('logo', 'icon'))
    ]
    if images:
        update['imagenes'] = list(dict.fromkeys(images))
    update['raw'] = raw
    if quick_facts and 'dormitorios' not in raw:
        match = re.search(r'(\d+)\s*Dormitorios?', quick_facts, re.I)
        if match:
            raw['dormitorios'] = int(match.group(1))
    return prop.model_copy(update=update)


async def scrape_camiglia(
    source: SearchSource, filters: ScrapingFilters, on_progress: Progress,
) -> list[RawProperty]:
    if filters.tipo_operacion is None:
        total = 0
        combined: list[RawProperty] = []
        await on_progress(source.id, 'running', 0)

        async def aggregate_progress(_source: str, status: str, count: int) -> None:
            nonlocal total
            if status in {'done', 'error'}:
                total += count
                await on_progress(source.id, 'running', total)

        for operation in ('venta', 'alquiler'):
            combined.extend(await scrape_camiglia(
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

    operation = filters.tipo_operacion or 'venta'
    operation_path = _OPERATION_PATHS.get(operation)
    if not operation_path:
        await on_progress(source.id, 'done', 0)
        return []
    await on_progress(source.id, 'running', 0)
    list_url = urljoin(f'{source.base_url}/', operation_path)
    results: list[RawProperty] = []
    seen: set[str] = set()
    failures = 0
    async with httpx.AsyncClient(
        timeout=settings.WEBSITE_HTTP_TIMEOUT, follow_redirects=True,
        headers={'User-Agent': _BROWSER_UA, 'Accept-Language': 'es-AR,es;q=0.9'},
        proxy=_proxy_with_session(settings.SCRAPER_PROXY_URL, _next_proxy_session(source.id)),
    ) as client:
        initial = await client.get(list_url)
        initial.raise_for_status()
        zone = _resolve_zone(initial.text, filters)
        if zone is None:
            await on_progress(source.id, 'done', 0)
            return []
        zone_slug, _zone_label, zone_scope = zone
        params = {
            'operacion': operation_path, 'tipo': '', 'zona': zone_slug,
            'dormitorios': '0', 'min_price': '0', 'max_price': '0',
            'orden': 'precio-desc',
        }
        response = await client.get(list_url, params=params)
        response.raise_for_status()
        page_html = response.text
        cards, soup = _parse_cards(page_html, source, operation)
        all_cards = list(cards)
        more = soup.select_one('#propertiesLoadMore')
        endpoint = ''
        page_size = 6
        offset = len(cards)
        has_more = False
        api_params: dict[str, str] = dict(params)
        if more:
            endpoint = urljoin(str(response.url), str(more.get('data-endpoint') or ''))
            page_size = int(str(more.get('data-page-size') or '6'))
            offset = int(str(more.get('data-offset') or str(len(cards))))
            has_more = str(more.get('data-has-more') or '') == '1'
            for attr, key in (
                ('data-operacion', 'operacion'), ('data-tipo', 'tipo'),
                ('data-zona', 'zona'), ('data-dormitorios', 'dormitorios'),
                ('data-min-price', 'min_price'), ('data-max-price', 'max_price'),
                ('data-orden', 'orden'),
            ):
                if more.has_attr(attr):
                    api_params[key] = str(more.get(attr) or '')

        page_limit = settings.AGENCY_MAX_PAGES
        pages_fetched = 1
        while endpoint and has_more and (page_limit <= 0 or pages_fetched < page_limit):
            query = {**api_params, 'offset': str(offset), 'limit': str(page_size)}
            page_response = await client.get(
                endpoint, params=query, headers={'X-Requested-With': 'XMLHttpRequest'},
            )
            page_response.raise_for_status()
            try:
                payload = page_response.json()
            except ValueError as exc:
                raise ValueError('Camiglia: cambió el formato JSON de la paginación.') from exc
            if not isinstance(payload, dict) or not isinstance(payload.get('html'), str):
                raise ValueError('Camiglia: la respuesta de paginación no contiene HTML.')
            page_html = str(payload.get('html') or '')
            if not page_html.strip():
                break
            cards, _ = _parse_cards(page_html, source, operation)
            if not cards:
                break
            before = len(all_cards)
            all_cards.extend(cards)
            pages_fetched += 1
            offset = int(payload.get('nextOffset') or offset + page_size)
            has_more = bool(payload.get('hasMore'))
            if len(all_cards) == before:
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
                    detail_response = await client.get(str(prop.url_origen))
                    detail_response.raise_for_status()
                if urlsplit(str(detail_response.url)).hostname != urlsplit(source.base_url).hostname:
                    raise ValueError('La ficha redirigió fuera del sitio de Camiglia.')
                return _detail(detail_response.text, prop, source)
            except (httpx.HTTPError, ValueError):
                failures += 1
                return prop

        detailed = await asyncio.gather(*(read_detail(prop) for prop in candidates))
        results = [prop for prop in detailed if matches_source_filters(prop, scoped_filters)]

    if failures:
        _log.warning('camiglia: no se pudieron leer %d fichas individuales.', failures)
        await on_progress(source.id, 'error', len(results))
    else:
        await on_progress(source.id, 'done', len(results))
    return results
