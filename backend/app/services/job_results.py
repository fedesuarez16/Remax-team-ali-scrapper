"""Las propiedades que trajo una búsqueda, tal como las ve el operador.

Vive acá y no en el endpoint porque tiene dos lectores: `GET
/scraping/{job_id}/properties` (la vista web) y la tool `listar_resultados` del
copiloto. Con una copia en cada uno, el día que se arregle la unión de abajo en
un lado el otro vuelve a mostrar 30 de 757.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

# PostgREST corta en 1000 filas por pedido: sin paginar, un job de 3839
# resultados mostraba 1181 y lo que quedaba afuera era al azar.
_PAGINA = 1000


async def _todas(build: Callable[[], Any], orden: str) -> list[dict[str, Any]]:
    """Todas las filas de una consulta, de a `_PAGINA`, con orden estable."""
    filas: list[dict[str, Any]] = []
    desde = 0
    while True:
        res = await build().order(orden).range(desde, desde + _PAGINA - 1).execute()
        pagina = res.data or []
        filas.extend(pagina)
        if len(pagina) < _PAGINA:
            return filas
        desde += _PAGINA


async def load_job_properties(sb: Any, job_id: str) -> list[dict[str, Any]]:
    """Filas de `properties` de este job, sin duplicados, con `matches_criteria`.

    Sin orden: rankear cuesta un llamado al LLM y no todos los lectores lo
    necesitan.
    """
    by_id: dict[str, dict[str, Any]] = {}
    try:
        try:
            links = await _todas(lambda: sb.table('search_property_results').select(
                'property_id,matches_criteria,properties(*)'
            ).eq('job_id', job_id), 'property_id')
        except Exception:
            # matches_criteria column missing (migration not applied) — links
            # still exist, fetch them without the flag.
            links = await _todas(lambda: sb.table('search_property_results').select(
                'property_id,properties(*)'
            ).eq('job_id', job_id), 'property_id')
        for row in links:
            prop = row.get('properties')
            if prop:
                prop['matches_criteria'] = row.get('matches_criteria') is not False
                by_id[str(prop.get('id'))] = prop
    except Exception as exc:
        log.warning(
            'search_property_results unavailable (%s) — falling back to scraping_job_id lookup',
            exc,
        )

    # Union, not either/or. Links carry the `matches_criteria` verdict, but a
    # row stamped with this job's id is proof the job scraped it, and the two
    # sets can disagree: link writing is best-effort and has been observed
    # failing PARTWAY (job bb382a74 wrote 757 rows and only 30 links, so the
    # old `if not properties` guard never fired and the view showed 30). A job
    # whose links failed completely was recovered; one that half-succeeded was
    # not. Rows recovered here have no link and therefore no criteria verdict —
    # they count as matching, same as legacy links without the flag.
    try:
        owned = await _todas(
            lambda: sb.table('properties').select('*').eq('scraping_job_id', job_id), 'id')
        for prop in owned:
            by_id.setdefault(str(prop.get('id')), {**prop, 'matches_criteria': True})
    except Exception as exc:
        log.warning('scraping_job_id lookup failed (%s) — serving linked rows only', exc)

    properties = list(by_id.values())

    # `by_id` sólo saca la MISMA fila contada dos veces (por link y por
    # `scraping_job_id`). La misma propiedad publicada por dos inmobiliarias
    # son dos filas distintas con dos ids distintos, y hasta acá pasaban las
    # dos. Se colapsa al servir y no sólo al guardar porque la lista también
    # arrastra filas de corridas anteriores rescatadas por `scraping_job_id`.
    from app.services.dedup import collapse_duplicates
    antes = len(properties)
    properties = collapse_duplicates(properties)
    if antes != len(properties):
        log.info('dedup de resultados: %d -> %d filas', antes, len(properties))
    return properties
