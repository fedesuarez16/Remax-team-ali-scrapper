from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.core.config import settings
from app.graphs.extraction.graph import build_graph

router = APIRouter()

# Strong refs to in-flight graph tasks — asyncio only keeps weak references, so
# without this a run can be garbage-collected mid-stream.
#
# Va por job_id y no en un `set` porque `POST /{job_id}/cancel` necesita frenar
# UNA búsqueda: sobre un set sin llaves, parar una y parar todas eran la misma
# operación. De proceso, igual que `_website_progress` en los nodos — con más
# de un worker, un cancel puede llegarle al que no tiene la tarea, y ahí no hay
# nada que frenar (ver `_cancel_graph_task`).
_graph_tasks: dict[str, asyncio.Task[None]] = {}


def _spawn_graph_task(job_id: str, coro: Any) -> None:
    task = asyncio.ensure_future(coro)
    _graph_tasks[job_id] = task
    # `pop` con default: un resume registra una tarea nueva bajo el mismo job,
    # y el callback de la vieja no debe borrar la que está corriendo.
    task.add_done_callback(
        lambda t: _graph_tasks.pop(job_id, None) if _graph_tasks.get(job_id) is t else None
    )


async def _cancel_graph_task(job_id: str) -> bool:
    """Frena la búsqueda de este job. False si no hay ninguna corriendo acá.

    Que no esté no es un error: la búsqueda ya terminó, o vive en otro worker.
    En los dos casos no hay nada que frenar y el estado que el usuario pidió ya
    es el actual — el endpoint contesta 200 igual.
    """
    task = _graph_tasks.get(job_id)
    if task is None or task.done():
        return False
    task.cancel()
    return True


class SourceSelection(BaseModel):
    """Where to scrape, picked by the user BEFORE the search runs.

    New requests use every portal plus the reviewed agency registry. Historical
    job rows that lack `inmobiliarias` are still interpreted by the graph with
    the former Google Maps/manual_sources behavior.

    `portales=[]` with `buscar_portales=True` means "todos los portales": an
    empty subset is no restriction, not an empty search.
    """
    buscar_portales: bool = True
    portales: list[str] = []
    buscar_inmobiliarias: bool = True
    # Vacío = todas las integraciones revisadas de source_registry. A
    # diferencia del registro histórico de manual_sources, estas fuentes
    # tienen rutas/ids geográficos propios y no usan Google Maps ni LLM.
    inmobiliarias: list[str] = []
    # Legacy fields kept so persisted jobs from the previous selector remain
    # readable. They do not widen a new precise-registry request.
    zona_inmobiliarias: str | None = None
    solo_fuentes_cargadas: bool = False


class StartScrapingRequest(BaseModel):
    query: str
    polygon: list[list[float]] | None = None
    localidades: list[str] = []
    # Ids from the `barrios_cerrados` catalogue. Present = search THESE gated
    # communities instead of the query's zona: they are strictly more specific,
    # and sweeping the surrounding localidad as well hands back exactly the
    # noise the catalogue exists to remove (see nodes.route_after_parse).
    barrios_cerrados: list[str] = []
    source_selection: SourceSelection = SourceSelection()


class StartScrapingResponse(BaseModel):
    job_id: str


class ResumeScrapingRequest(BaseModel):
    selected_agency_ids: list[str]
    # Which manually-registered inmobiliarias (backend/app/api/v1/manual_sources.py)
    # survive the review step. `None` = the client never showed them, so keep
    # every one that the zona filter matched — `[]` means the user unchecked
    # all of them, which is a different thing.
    selected_manual_source_ids: list[str] | None = None


def _sse_headers() -> dict[str, str]:
    return {'Cache-Control': 'no-cache', 'Connection': 'keep-alive', 'X-Accel-Buffering': 'no'}


def _validated_selection(selection: SourceSelection) -> dict[str, Any]:
    """Reject selections that can only produce an empty search, then hand back
    the normalized dict that gets persisted on the job row."""
    from app.services.apify import PORTAL_SOURCES
    from app.services.source_registry import AGENCY_SEARCH_SOURCES

    if not selection.buscar_portales and not selection.buscar_inmobiliarias:
        raise HTTPException(
            status_code=400,
            detail='Elegí al menos una fuente: portales inmobiliarios o inmobiliarias.',
        )
    unknown = [p for p in selection.portales if p not in PORTAL_SOURCES]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f'Portales desconocidos: {", ".join(unknown)}. '
                   f'Disponibles: {", ".join(PORTAL_SOURCES)}.',
        )
    registered_ids = {source.id for source in AGENCY_SEARCH_SOURCES}
    unknown_agencies = [
        source for source in selection.inmobiliarias if source not in registered_ids
    ]
    if unknown_agencies:
        raise HTTPException(
            status_code=400,
            detail=f'Inmobiliarias desconocidas: {", ".join(unknown_agencies)}. '
                   f'Disponibles: {", ".join(source.id for source in AGENCY_SEARCH_SOURCES)}.',
        )
    zona = (selection.zona_inmobiliarias or '').strip()
    return {
        'buscar_portales': selection.buscar_portales,
        'portales': selection.portales,
        'buscar_inmobiliarias': selection.buscar_inmobiliarias,
        'inmobiliarias': selection.inmobiliarias,
        'zona_inmobiliarias': zona or None,
        'solo_fuentes_cargadas': selection.solo_fuentes_cargadas,
    }


class SearchJobError(RuntimeError):
    """No se pudo crear la fila del job."""


async def create_search_job(
    sb: Any,
    query: str,
    source_selection: dict[str, Any],
    *,
    polygon: list[list[float]] | None = None,
    localidades: list[str] | None = None,
    barrios_cerrados: list[str] | None = None,
) -> str:
    """Crea la fila `pending` de una búsqueda y devuelve su id.

    La comparten `/start` (chat y mapa) y el copiloto: es el único lugar que
    sabe la forma de la fila. Sin Supabase no persiste nada, igual que antes.
    """
    job_id = str(uuid.uuid4())
    if sb is None:
        return job_id
    try:
        await sb.table('scraping_jobs').insert({
            'id': job_id, 'query_raw': query, 'estado': 'pending',
            'polygon': polygon, 'localidades': localidades or None,
            # NULL, not `[]`, so a job with no barrios reads identically to
            # a legacy row — `_read_job_inputs` omits falsy keys.
            'barrios_cerrados': barrios_cerrados or None,
            'source_selection': source_selection,
        }).execute()
    except Exception as exc:
        # Without the job row every downstream FK write fails — fail loudly.
        import logging
        logging.getLogger(__name__).exception('scraping_jobs insert failed for job %s', job_id)
        raise SearchJobError(f'No se pudo crear el job: {exc}') from exc
    return job_id


@router.post('/start', response_model=StartScrapingResponse)
async def start_scraping(body: StartScrapingRequest, request: Request) -> StartScrapingResponse:
    source_selection = _validated_selection(body.source_selection)
    try:
        job_id = await create_search_job(
            request.app.state.supabase, body.query, source_selection,
            polygon=body.polygon, localidades=body.localidades,
            barrios_cerrados=body.barrios_cerrados,
        )
    except SearchJobError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return StartScrapingResponse(job_id=job_id)


async def _write_job_terminal(
    sb: Any,
    job_id: str,
    estado: str,
    prop_count: int = 0,
    cost_ledger: dict[str, dict[str, Any]] | None = None,
) -> None:
    """Close the job row. When a `cost_ledger` is handed in, its tally lands on
    the row too — including an explicit 0 for searches served from cache or from
    the direct (non-Apify) sources, since "this search was free" is the number
    that justifies the cache. NULL stays reserved for "unknown" (legacy rows)."""
    if sb is None:
        return
    from datetime import datetime, timezone
    payload: dict[str, Any] = {
        'estado': estado,
        'prop_count': prop_count,
        'completado_at': datetime.now(timezone.utc).isoformat(),
    }
    if cost_ledger is not None:
        from app.services.apify import ledger_total_usd
        payload['apify_cost_usd'] = ledger_total_usd(cost_ledger)
        payload['apify_cost_breakdown'] = cost_ledger

    try:
        await sb.table('scraping_jobs').update(payload).eq('id', job_id).execute()
    except Exception as exc:
        import logging
        log = logging.getLogger(__name__)
        if 'apify_cost_usd' not in payload:
            log.warning('job status write-back failed: %s', exc)
            return
        # Cost migration not applied yet — never lose the estado/prop_count write
        # over an optional column.
        log.warning('job cost write-back failed (%s); retrying without cost columns', exc)
        for key in ('apify_cost_usd', 'apify_cost_breakdown'):
            payload.pop(key, None)
        try:
            await sb.table('scraping_jobs').update(payload).eq('id', job_id).execute()
        except Exception as retry_exc:
            log.warning('job status write-back failed: %s', retry_exc)


def _stamp_cost(data: dict[str, Any], cost_ledger: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Attach the search's Apify spend to a `done` payload so the operator sees
    it the moment the search ends, not only later in the historial.

    Only `done` gets stamped: mid-run the tally is half-formed, and a number that
    isn't yet the search's cost is worse than no number. The value is always
    present (0.0 for a cache-served or direct-source search) — an absent field
    reads as "unknown", which is a different fact.
    """
    from app.services.apify import ledger_total_usd

    return {
        **data,
        'apify_cost_usd': ledger_total_usd(cost_ledger),
        'apify_cost_breakdown': cost_ledger,
    }


async def _run_graph_into_queue(
    graph: Any,
    inputs: Any,
    config: dict[str, Any],
    queue: asyncio.Queue[Any],
    sb: Any,
    job_id: str,
    cost_ledger: dict[str, dict[str, Any]] | None = None,
    llm_ledger: dict[str, float] | None = None,
) -> None:
    """Run astream_events in a standalone task so client disconnects don't cancel it.

    `cost_ledger` is owned by the caller: this task SPENDS (every Apify run
    started under it books itself into the dict), while the SSE generator READS
    it to close the job row. Same object, two tasks — which is why the ledger is
    passed in rather than created here.

    `llm_ledger` es el equivalente para los tokens de Anthropic. A diferencia
    del de Apify no lo lee nadie afuera: existe para que `llm_budget_exhausted`
    tenga contra qué comparar. Se instala acá — y no más adentro — porque tiene
    que cubrir TODAS las llamadas de la búsqueda, no las de un nodo."""
    from app.services.apify import use_cost_ledger
    from app.services.llm_costs import use_llm_ledger

    try:
        with use_cost_ledger(cost_ledger if cost_ledger is not None else {}), \
                use_llm_ledger(llm_ledger if llm_ledger is not None else {}):
            async for ev in graph.astream_events(inputs, config, version='v2'):
                await queue.put(('event', ev))
        await queue.put(('done', None))
    except asyncio.CancelledError:
        # `POST /{job_id}/cancel`. Va explícito porque `CancelledError` hereda
        # de `BaseException`: el `except Exception` de abajo NO la atrapa, y sin
        # avisar por la cola el generador SSE se queda mandando keepalives para
        # siempre contra una tarea que ya no existe.
        await queue.put(('cancelled', None))
        raise
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception('graph run failed for job %s', job_id)
        await queue.put(('error', exc))


async def _read_job_inputs(sb: Any, job_id: str) -> dict[str, Any]:
    """Best-effort read of the persisted job row's `localidades`, `polygon` and
    `source_selection` for injection into the graph's initial `inputs`. Any
    failure (no sb, no row, chat-originated job) returns `{}` so `inputs` stays
    exactly as it was pre-change — the chat path must be byte-identical.

    Keys with no value are omitted rather than set to `None`: the graph reads
    them with `.get(...)` defaults, and a legacy row lacking `source_selection`
    must fall through to "search everything"."""
    if sb is None:
        return {}
    try:
        res = await (
            sb.table('scraping_jobs')
            .select('localidades,polygon,source_selection,barrios_cerrados,query_raw')
            .eq('id', job_id)
            .execute()
        )
    except Exception:
        # `source_selection`/`barrios_cerrados` column not applied yet — retry
        # without them so the polygon/localidades injection (already in
        # production) keeps working. A search that dies because a SELECT named
        # an unapplied column is a worse regression than one that ignores a
        # feature the deployment has not migrated to yet.
        try:
            res = await sb.table('scraping_jobs').select('localidades,polygon').eq('id', job_id).execute()
        except Exception:
            return {}
    if not res.data:
        return {}
    row = res.data[0]
    inputs = {
        k: row[k] for k in ('localidades', 'polygon', 'source_selection') if row.get(k)
    }

    # Catalogue ROWS, never ids. `route_after_parse` needs `nombre`/`localidad`/
    # `aliases` to build a fan-out unit, and resolving them here rather than in
    # the graph keeps routing a pure function of its inputs — same reason
    # `localidades` arrives resolved.
    #
    # Two ways in, and the explicit one wins: ids picked by the operator name a
    # concrete row, and guessing from text on top of that would override a
    # decision that was already made.
    try:
        barrios = (
            await _barrios_por_id(sb, barrio_ids)
            if (barrio_ids := row.get('barrios_cerrados'))
            else await _barrios_nombrados_en(sb, str(row.get('query_raw') or ''))
        )
        if barrios:
            inputs['barrios_cerrados'] = await _con_portal_refs(sb, barrios)
    except Exception:
        pass  # catalogue unavailable → an ordinary zona search, not a 500
    return inputs


async def _barrios_por_id(sb: Any, barrio_ids: list[str]) -> list[dict]:
    res = await sb.table('barrios_cerrados').select('*').in_('id', barrio_ids).execute()
    return res.data or []


async def _barrios_nombrados_en(sb: Any, query: str) -> list[dict]:
    """The catalogue rows this query NAMES, matched on the barrio's aliases.

    WHY THE TEXT AND NOT A PICKER. `barrios_cerrados` only ever arrived as
    explicit ids in the start body, and nothing in the frontend sends them —
    the body carries `query`, `polygon`, `localidades` and `source_selection`,
    full stop. So the catalogue, probe included, was built and wired to
    nothing: filing a club de campo could not change a single search.

    What the row supplies is the one fact no parser can derive: the localidad
    that CONTAINS the barrio. Free text alone gives `zona_candidates` a
    one-link chain ("club de campo miralagos" and nowhere to fall back to), and
    a portal that misses it returns nothing at all; `barrio_zona` splices the
    localidad back in and the chain gets its second link.

    Matching runs on `barrio_aliases`, which already expands the identity into
    the forms a person actually types — nobody says "Miralagos" on its own,
    they say "el club de campo Miralagos" — and `barrio_matches` anchors on
    word boundaries so "El Rodeo" cannot swallow "Rodeo de la Cruz".

    HOMONYMS ARE NOT GUESSED. Two rows sharing a name means the text cannot
    choose between them, and choosing wrong sends the search to another
    province. Both are dropped and the search stays an ordinary zona search —
    exactly what it was before this existed. Naming two DIFFERENT barrios is
    not that: the fan-out already iterates the list, so both are searched.

    The cost is one SELECT per search on a table that holds a handful of rows,
    on the path that previously skipped it. That is the price of the catalogue
    being reachable at all from the only entry point the product actually uses.
    """
    if not query.strip():
        return []
    from app.services.barrio_cerrado import barrio_aliases, barrio_matches

    res = await sb.table('barrios_cerrados').select('*').eq('activo', True).execute()
    nombrados = [
        row for row in (res.data or [])
        if barrio_matches(query, barrio_aliases(
            str(row.get('nombre') or ''), row.get('aliases') or []))
    ]
    from collections import Counter
    veces = Counter(_norm_nombre(row) for row in nombrados)
    return [row for row in nombrados if veces[_norm_nombre(row)] == 1]


def _norm_nombre(row: dict) -> str:
    from app.services.zona import normalize_address

    return normalize_address(str(row.get('nombre') or ''))


async def _con_portal_refs(sb: Any, barrios: list[dict]) -> list[dict]:
    """Each barrio with its own confirmed portal refs attached.

    `route_after_parse` decides the resolver override off `portal_refs`.
    Without them the probe is decorative: the search walks the candidate chain
    and never uses the native page the probe already found.

    A failure here degrades to "no refs", never to "no barrio": losing the refs
    costs efficiency (the chain still finds the listings), losing the barrio
    costs the whole search.
    """
    por_barrio: dict[str, list[dict]] = {}
    try:
        refs = await (
            sb.table('barrio_cerrado_portal_refs')
            .select('*').in_('barrio_id', [b.get('id') for b in barrios]).execute()
        )
        for ref in refs.data or []:
            por_barrio.setdefault(str(ref.get('barrio_id')), []).append(ref)
    except Exception:
        pass
    return [
        {**b, 'portal_refs': por_barrio.get(str(b.get('id')), [])}
        for b in barrios
    ]


async def _stream_graph_events(
    queue: asyncio.Queue[Any],
    sb: Any,
    job_id: str,
    cost_ledger: dict[str, dict[str, Any]],
) -> AsyncGenerator[str, None]:
    """El cuerpo SSE compartido por /stream y /resume.

    Los dos endpoints tenían el mismo generador copiado, y sólo uno de los dos
    se arreglaba cada vez. Uno solo también garantiza que el keepalive esté en
    ambos: una búsqueda con 260 inmobiliarias pasa minutos sin emitir nada
    mientras el fan-out corre, y Railway/Vercel cortan una conexión ociosa —
    el cliente lo veía como 'error' con la búsqueda todavía viva del lado del
    servidor.
    """
    seq = 0
    try:
        while True:
            try:
                kind, payload = await asyncio.wait_for(
                    queue.get(), timeout=settings.SSE_KEEPALIVE_SECONDS
                )
            except asyncio.TimeoutError:
                # Frame de comentario SSE: mantiene viva la conexión y los
                # parsers (EventSource y el lector de `data:` del cliente) lo
                # ignoran por completo.
                yield ': keepalive\n\n'
                continue
            if kind == 'done':
                break
            if kind == 'cancelled':
                # Sale por `done`, no por `error`: una búsqueda detenida a
                # propósito no falló, y el cliente ya sabe cerrar un `done` y
                # traer las propiedades. `cancelled` distingue el copy sin
                # duplicar el camino.
                await _write_job_terminal(sb, job_id, 'cancelled', 0, cost_ledger)
                seq += 1
                payload_out = _stamp_cost({
                    'event': 'done', 'job_id': job_id, 'cancelled': True,
                    'message': 'Búsqueda detenida. Te dejo lo que encontré hasta acá.',
                }, cost_ledger)
                yield f'id: {seq}\nevent: done\ndata: {json.dumps(payload_out)}\n\n'
                break
            if kind == 'error':
                raise payload
            ev = payload
            if ev['event'] != 'on_custom_event':
                continue
            name = ev['name']
            data = ev['data']
            if name == 'done':
                await _write_job_terminal(sb, job_id, 'done', data.get('total_count', 0), cost_ledger)
                data = _stamp_cost(data, cost_ledger)
            elif name == 'error' and not data.get('recoverable', True):
                await _write_job_terminal(sb, job_id, 'error', 0, cost_ledger)
            seq += 1
            yield f'id: {seq}\nevent: {name}\ndata: {json.dumps(data)}\n\n'
    except GeneratorExit:
        # Client disconnected — graph task keeps running and will save the checkpoint
        return
    except Exception as exc:
        await _write_job_terminal(sb, job_id, 'error', 0, cost_ledger)
        seq += 1
        yield f'id: {seq}\nevent: error\ndata: {json.dumps({"event":"error","message":str(exc),"recoverable":False})}\n\n'


@router.get('/{job_id}/stream')
async def stream_scraping(job_id: str, query: str, request: Request) -> StreamingResponse:
    checkpointer = request.app.state.checkpointer
    sb = request.app.state.supabase
    graph = build_graph(checkpointer=checkpointer)
    config = {'configurable': {'thread_id': job_id, 'supabase': sb}}
    inputs: dict[str, Any] = {'query': query, 'job_id': job_id}
    inputs.update(await _read_job_inputs(sb, job_id))

    queue: asyncio.Queue[Any] = asyncio.Queue()
    cost_ledger: dict[str, dict[str, Any]] = {}
    _spawn_graph_task(
        job_id,
        _run_graph_into_queue(graph, inputs, config, queue, sb, job_id, cost_ledger, {}),
    )

    return StreamingResponse(
        _stream_graph_events(queue, sb, job_id, cost_ledger),
        media_type='text/event-stream', headers=_sse_headers(),
    )


async def _seed_cost_ledger(sb: Any, job_id: str) -> dict[str, dict[str, Any]]:
    """Resume is a SEPARATE request with a fresh ledger — starting it empty would
    make the terminal write overwrite (and so lose) what the original run spent.
    Seed it from what the row already booked so the total keeps accumulating
    across every resume round. Best-effort: an unreadable row just starts at 0."""
    if sb is None:
        return {}
    try:
        res = await sb.table('scraping_jobs').select('apify_cost_breakdown').eq('id', job_id).execute()
    except Exception:
        return {}
    if not res.data:
        return {}
    booked = res.data[0].get('apify_cost_breakdown')
    return dict(booked) if isinstance(booked, dict) else {}


async def _seed_llm_ledger(sb: Any, job_id: str) -> dict[str, float]:
    """Lo que esta búsqueda ya gastó en tokens, de `llm_usage`.

    La fase cara (el fan-out de inmobiliarias) corre bajo `/resume`, que es un
    request SEPARADO. Con un contador en cero ahí, el tope pasaría a ser "un
    dólar por request" en vez de "un dólar por búsqueda" — y cada resume
    renovaría el presupuesto.

    Best-effort: una tabla ilegible arranca en cero, que es el comportamiento
    de antes de este tope.
    """
    if sb is None:
        return {}
    try:
        res = await sb.table('llm_usage').select('scope,cost_usd').eq('job_id', job_id).execute()
    except Exception:
        return {}
    ledger: dict[str, float] = {}
    for row in (res.data or []):
        scope = row.get('scope') or 'desconocido'
        ledger[scope] = round(ledger.get(scope, 0.0) + float(row.get('cost_usd') or 0.0), 8)
    return ledger


@router.post('/{job_id}/resume')
async def resume_scraping(job_id: str, body: ResumeScrapingRequest, request: Request) -> StreamingResponse:
    from langgraph.types import Command
    checkpointer = request.app.state.checkpointer
    sb = request.app.state.supabase
    graph = build_graph(checkpointer=checkpointer)
    config = {'configurable': {'thread_id': job_id, 'supabase': sb}}

    queue: asyncio.Queue[Any] = asyncio.Queue()
    cost_ledger = await _seed_cost_ledger(sb, job_id)
    llm_ledger = await _seed_llm_ledger(sb, job_id)
    _spawn_graph_task(
        job_id,
        _run_graph_into_queue(
            graph,
            Command(resume={
                'agency_ids': body.selected_agency_ids,
                'manual_source_ids': body.selected_manual_source_ids,
            }),
            config, queue, sb, job_id, cost_ledger, llm_ledger,
        ),
    )

    return StreamingResponse(
        _stream_graph_events(queue, sb, job_id, cost_ledger),
        media_type='text/event-stream', headers=_sse_headers(),
    )


# ── Búsqueda headless (copiloto) ──────────────────────────────────────────────
#
# El grafo arranca cuando alguien abre `/stream`; el copiloto no tiene navegador
# que lo abra. Esto corre la MISMA tubería (`_run_graph_into_queue` +
# `_stream_graph_events`, que es quien cierra la fila del job) pero consume el
# stream acá, sin cliente HTTP del otro lado.

# Referencias fuertes a las corridas headless, por lo mismo que `_graph_tasks`:
# asyncio sólo guarda referencias débiles y una tarea suelta puede ser
# recolectada a mitad de la búsqueda.
_headless_runs: set[asyncio.Task[None]] = set()

# El copiloto nunca elige inmobiliarias a mano. Si el grafo pausa para
# revisarlas (flujo histórico), se sigue sin ninguna: lo que trajeron los
# portales ya está guardado.
_SIN_INMOBILIARIAS: dict[str, list[str]] = {'agency_ids': [], 'manual_source_ids': []}


def _parse_sse_frame(frame: str) -> tuple[str, dict[str, Any]] | None:
    """`(evento, data)` de un frame de `_stream_graph_events`; None para keepalives."""
    name: str | None = None
    data: dict[str, Any] = {}
    for line in frame.splitlines():
        if line.startswith('event: '):
            name = line[len('event: '):]
        elif line.startswith('data: '):
            try:
                data = json.loads(line[len('data: '):])
            except ValueError:
                data = {}
    return (name, data) if name else None


async def _drain_headless(
    graph: Any,
    inputs: Any,
    config: dict[str, Any],
    sb: Any,
    job_id: str,
    cost_ledger: dict[str, dict[str, Any]],
    llm_ledger: dict[str, float],
) -> tuple[str | None, str | None]:
    """Corre una vuelta del grafo y dice cómo terminó: `(desenlace, mensaje)`.

    `done` / `error` ya dejaron la fila cerrada (lo hace `_stream_graph_events`).
    `clarification` y `agencies_review` NO: son pausas pensadas para un humano
    mirando la pantalla, y las resuelve quien llama.
    """
    queue: asyncio.Queue[Any] = asyncio.Queue()
    _spawn_graph_task(
        job_id,
        _run_graph_into_queue(graph, inputs, config, queue, sb, job_id, cost_ledger, llm_ledger),
    )
    outcome: str | None = None
    message: str | None = None
    async for frame in _stream_graph_events(queue, sb, job_id, cost_ledger):
        parsed = _parse_sse_frame(frame)
        if parsed is None:
            continue
        name, data = parsed
        if name == 'done':
            outcome = 'done'
        elif name == 'error' and not data.get('recoverable', True):
            outcome, message = 'error', data.get('message')
        elif name == 'clarification':
            outcome, message = 'clarification', data.get('message')
        elif name == 'agencies_review' and outcome is None:
            outcome = 'agencies_review'
    return outcome, message


async def _write_job_failed(sb: Any, job_id: str, message: str) -> None:
    """Cierra el job en `error` con el motivo legible en `error_msg`."""
    if sb is None:
        return
    from datetime import datetime, timezone
    try:
        await sb.table('scraping_jobs').update({
            'estado': 'error', 'error_msg': message,
            'completado_at': datetime.now(timezone.utc).isoformat(),
        }).eq('id', job_id).execute()
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning('job %s failure write-back failed: %s', job_id, exc)


async def _run_search_headless(sb: Any, checkpointer: Any, job_id: str, query: str) -> None:
    from langgraph.types import Command

    try:
        graph = build_graph(checkpointer=checkpointer)
        config = {'configurable': {'thread_id': job_id, 'supabase': sb}}
        inputs: dict[str, Any] = {'query': query, 'job_id': job_id}
        inputs.update(await _read_job_inputs(sb, job_id))
        # Los dos ledgers cubren la búsqueda entera, reanudación incluida: es
        # el mismo proceso, no hace falta sembrarlos desde la base.
        cost_ledger: dict[str, dict[str, Any]] = {}
        llm_ledger: dict[str, float] = {}

        outcome, message = await _drain_headless(
            graph, inputs, config, sb, job_id, cost_ledger, llm_ledger,
        )
        if outcome == 'agencies_review':
            outcome, message = await _drain_headless(
                graph, Command(resume=_SIN_INMOBILIARIAS), config, sb, job_id,
                cost_ledger, llm_ledger,
            )

        if outcome == 'clarification':
            await _write_job_failed(sb, job_id, message or 'La búsqueda necesita más datos.')
        elif outcome is None:
            await _write_job_failed(sb, job_id, 'La búsqueda terminó sin un resultado final.')
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception('headless search failed for job %s', job_id)
        await _write_job_failed(sb, job_id, f'La búsqueda falló: {exc}')


async def launch_search_headless(sb: Any, checkpointer: Any, query: str) -> str:
    """Crea el job, deja la búsqueda corriendo en segundo plano y devuelve el id.

    Fuentes por defecto: todos los portales y el registro revisado de
    inmobiliarias (la clave `inmobiliarias` presente apaga el descubrimiento
    por Google Maps). Lanza `SearchJobError` si no se pudo crear la fila.
    """
    job_id = await create_search_job(sb, query, _validated_selection(SourceSelection()))
    # Que aparezca en el historial del sidebar como las que se lanzan desde la web.
    # Es un extra: si falla, la búsqueda corre igual.
    try:
        from app.api.v1.search_history import upsert_search_entry

        await upsert_search_entry(sb, query, job_id=job_id)
    except Exception:
        logging.getLogger(__name__).warning(
            'no se pudo guardar en el historial la búsqueda %s', job_id, exc_info=True,
        )
    task = asyncio.ensure_future(_run_search_headless(sb, checkpointer, job_id, query))
    _headless_runs.add(task)
    task.add_done_callback(_headless_runs.discard)
    return job_id


@router.post('/{job_id}/cancel')
async def cancel_scraping(job_id: str, request: Request) -> dict[str, Any]:
    """Frena la búsqueda y deja lo ya guardado donde está.

    No borra ni revierte nada: las propiedades se persisten a medida que se
    extraen, así que detener conserva todo lo que llegó a la base. El cliente
    sigue leyendo su stream — el `done` con `cancelled: true` sale por ahí, no
    por esta respuesta.

    `stopped=False` significa que no había nada corriendo en ESTE worker (ya
    terminó, o vive en otro): no es un error, el estado pedido ya es el actual.
    """
    stopped = await _cancel_graph_task(job_id)
    if not stopped:
        # El stream que la estaba siguiendo puede haber muerto con su worker,
        # y entonces nadie va a cerrar la fila. Cerrarla acá deja el historial
        # consistente en vez de un job colgado en `running` para siempre.
        await _write_job_terminal(request.app.state.supabase, job_id, 'cancelled')
    return {'job_id': job_id, 'stopped': stopped}


def _classify_properties(
    properties: list[dict[str, Any]], polygon: list[Any] | None,
) -> tuple[list[dict[str, Any]], dict[str, int] | None]:
    """Tag each row `in_polygon` (True/False/None-for-ungeocoded) and compute
    per-bucket counts. Rows are never dropped — outside-polygon rows stay in
    the payload for map dimming. Falls back to `(properties, None)` (no
    classification, chat-like/backward-compat shape) when the polygon is
    missing/empty/malformed (`point_in_polygon`'s own MIN_POLYGON_POINTS gate
    covers malformed, but we short-circuit here to skip tagging entirely)."""
    from app.services.polygon import MIN_POLYGON_POINTS, point_in_polygon

    if not polygon or len(polygon) < MIN_POLYGON_POINTS:
        return properties, None

    inside = outside = ungeocoded = 0
    tagged: list[dict[str, Any]] = []
    for row in properties:
        lat, lng = row.get('lat'), row.get('lng')
        if lat is None or lng is None:
            row = {**row, 'in_polygon': None}
            ungeocoded += 1
        elif point_in_polygon(float(lat), float(lng), polygon):
            row = {**row, 'in_polygon': True}
            inside += 1
        else:
            row = {**row, 'in_polygon': False}
            outside += 1
        tagged.append(row)

    counts = {'inside': inside, 'outside': outside, 'ungeocoded': ungeocoded, 'total': len(tagged)}
    return tagged, counts


# Ancho de la banda de coincidencia, sobre `match_score` (0-100). Un punto de
# diferencia no debería decidir cuál de las dos ve primero el operador; tener
# fotos sí. Bandas más anchas hacen pesar más la foto, más angostas menos.
_BANDA_COINCIDENCIA = 10


def _photo_aware_sort(properties: list[dict[str, Any]]) -> None:
    """Ordena in-place: criterios, banda de coincidencia, y recién ahí fotos.

    Una propiedad sin foto es casi invendible en la primera pasada — el
    operador la saltea. Pero poner la foto POR ENCIMA de la coincidencia sería
    peor: un 40% con fotos le ganaría a un 95% sin fotos y el usuario dejaría
    de ver lo que pidió. Por eso la foto desempata DENTRO de la banda.

    El `sort` de Python es estable, así que dentro de cada grupo sobrevive el
    orden exacto que dejó `rank_properties`.
    """
    def clave(p: dict[str, Any]) -> tuple[bool, int, bool, float]:
        score = p.get('match_score')
        exacto = float(score) if isinstance(score, (int, float)) else -1.0
        banda = int(exacto // _BANDA_COINCIDENCIA) if exacto >= 0 else -1
        return (
            # Regla previa, intacta: lo que no cumple criterios va al final.
            # Filas sin la marca (links viejos) cuentan como que cumplen.
            p.get('matches_criteria', True) is False,
            -banda,
            not (p.get('imagenes') or []),
            # El score exacto cierra el orden. Va acá y no se delega al orden de
            # entrada para que la función no dependa de que el llamador ya haya
            # ordenado: esa precondición es invisible y se rompe sola el día que
            # alguien mueva la llamada.
            -exacto,
        )

    properties.sort(key=clave)


@router.get('/{job_id}/properties')
async def get_job_properties(job_id: str, request: Request) -> dict[str, Any]:
    import logging
    log = logging.getLogger(__name__)

    sb = request.app.state.supabase
    if sb is None:
        return {'properties': [], 'polygon': None, 'counts': None}

    job_res = await sb.table('scraping_jobs').select('id,query_raw,polygon').eq('id', job_id).execute()
    if not job_res.data:
        raise HTTPException(status_code=404, detail='Job not found')
    query_raw = job_res.data[0].get('query_raw')
    polygon = job_res.data[0].get('polygon')

    from app.services.job_results import load_job_properties
    properties = await load_job_properties(sb, job_id)

    # Rank by relevance to the original query so the best matches surface first.
    if query_raw and properties:
        try:
            from app.services.matcher import rank_properties
            properties = await rank_properties(query_raw, properties, sb=sb, job_id=job_id)
        except Exception as exc:
            log.warning('match ranking failed (%s) — returning unranked properties', exc)

    _photo_aware_sort(properties)

    properties, counts = _classify_properties(properties, polygon)
    from app.services.indicadores import adjuntar as _adjuntar_indicadores
    await _adjuntar_indicadores(sb, properties)
    return {'properties': properties, 'polygon': polygon, 'counts': counts}
