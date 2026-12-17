from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import BaseModel, BeforeValidator, Field

Fuente = Literal[
    'zonaprop', 'mercadolibre', 'googlemaps', 'instagram', 'argenprop', 'remax',
    'inmobusqueda', 'mudafy', 'century21', 'mauroperri', 'urquiza', 'kwsuma',
    'dacalbr', 'keymex', 'albertodacal', 'remaxroble', 'axion', 'sabella',
    'yacoub', 'piazza', 'feysulaj', 'arraras', 'prado', 'reyesaversa', 'doorotero',
    'oterorossilp', 'peterspuhl', 'pabloamado', 'jeronimoponce', 'manuelponce', 'babenco',
    'nbabenco', 'menacho', 'menachocanale', 'matiasgalan', 'gesino', 'manassero',
    'camiglia', 'grupourbano', 'manual',
]
TipoOperacion = Literal['venta', 'alquiler', 'alquiler_temp']
TipoPropiedad = Literal['departamento', 'casa', 'ph', 'local', 'oficina', 'terreno', 'otro']


def _coerce_moneda(v: object) -> str:
    """Scrapers and LLMs emit free-form currencies ('MXN', 'u$s', '$', None).
    Peso spellings map to ARS; everything else defaults to USD."""
    if isinstance(v, str):
        low = v.strip().lower()
        if low in ('ars', 'ar$', '$', 'peso', 'pesos'):
            return 'ARS'
    return 'USD'


Moneda = Annotated[Literal['USD', 'ARS'], BeforeValidator(_coerce_moneda)]


class RawProperty(BaseModel):
    """Source-shaped payload from a scraper. Loose by design."""
    fuente: Fuente
    titulo: str | None = None
    descripcion: str | None = None
    direccion: str
    precio: float | None = None
    moneda: Moneda = 'USD'
    tipo_operacion: TipoOperacion | None = None
    tipo_propiedad: TipoPropiedad | None = None
    ambientes: int | None = None
    banos: int | None = None
    cocheras: int | None = None
    piso: int | None = None
    expensas: float | None = None
    m2_total: float | None = None
    m2_cubiertos: float | None = None
    antiguedad: int | None = None
    amenities: list[str] = Field(default_factory=list)
    imagenes: list[str] = Field(default_factory=list)
    url_origen: str | None = None
    # Id del aviso en el portal, cuando la URL no alcanza para identificarlo
    # (RE/MAX reutiliza URLs entre avisos). Ver `misma_publicacion`.
    portal_id: str | None = None
    raw: dict = Field(default_factory=dict)


class NormalizedProperty(BaseModel):
    """Unified schema; 1:1 with the properties table columns."""
    titulo: str | None = None
    descripcion: str | None = None
    direccion: str
    direccion_norm: str | None = None
    precio: float | None = None
    moneda: Moneda = 'USD'
    tipo_operacion: TipoOperacion
    tipo_propiedad: TipoPropiedad = 'otro'
    ambientes: int | None = None
    banos: int | None = None
    cocheras: int | None = None
    piso: int | None = None
    expensas: float | None = None
    m2_total: float | None = None
    m2_cubiertos: float | None = None
    antiguedad: int | None = None
    amenities: list[str] = Field(default_factory=list)
    imagenes: list[str] = Field(default_factory=list)
    fuente: Fuente
    url_origen: str | None = None
    portal_id: str | None = None
    lat: float | None = None
    lng: float | None = None
    confianza_extraccion: float = 0.8


class ScrapingFilters(BaseModel):
    """Parsed from natural language by Claude tool_use."""
    zona: str | None = None          # single zona used per fan-out branch
    # What the user actually asked for, stamped once by `scrape_source` and
    # never rewritten. `zona` moves as the candidate chain widens the SEARCH
    # URL (a retrieval strategy); the zona guard filters on this instead, so
    # widening the query can never widen the answer.
    zona_pedida: str | None = None
    # Phrases that identify a GATED COMMUNITY inside `zona`, from the
    # `barrios_cerrados` catalogue (`barrio_cerrado.barrio_aliases`).
    #
    # Set only for a barrio-cerrado search, and it is what makes the candidate
    # chain safe to walk for one. A country degrades "Grand Bell, City Bell,
    # La Plata" → "City Bell, La Plata", and that second candidate is a real
    # zona search: it returns every house in City Bell. `scrape_source` filters
    # the RESULTS on these phrases, so degrading widens the QUERY without ever
    # widening the answer — the same separation `zona_pedida` draws for the
    # zona guard. Empty means "not a barrio search": nothing is filtered.
    barrio_aliases: list[str] = []
    # `portal -> ref`: the handle a portal's own resolver would have returned
    # for this gated community, taken from `barrio_cerrado_portal_refs` and
    # carrying ONLY rows a human confirmed.
    #
    # It exists because the two degradation paths disagree. `zona_candidates`
    # shortens the HEAD ("Grand Bell, City Bell, La Plata" → "City Bell, La
    # Plata"), which loses the barrio; the probe shortens the TAIL, which keeps
    # it. Argenprop files gated communities under the PARTIDO, so the search
    # chain's first candidate never matched and every Argenprop country search
    # walked the whole localidad and threw ~95% away by name — correct, but
    # paying pages for listings it discards, with a paging ceiling that can cut
    # real ones before the filter sees them.
    #
    # Confirmed-only is the safety rule, and it is not caution for its own
    # sake: the alias filter CANNOT catch a wrong ref. A ref pointing at the
    # "Los Ceibos" in Tigre returns listings that genuinely say "Los Ceibos",
    # so they pass every downstream guard. Human confirmation is the only thing
    # that separates the two, so it is what gates the override.
    barrio_portal_refs: dict[str, str] = {}
    zonas: list[str] = []            # all zonas parsed from the query
    # Esquina o dirección puntual ("48 y 1"): se vuelve un círculo de 600 m en el job.
    referencia: str | None = None
    localidades: list[str] = []      # localidades (partido/ciudad) for polygon searches; empty on chat path
    tipo_operacion: TipoOperacion | None = None
    tipos_propiedad: list[TipoPropiedad] = []
    precio_min: float | None = None
    precio_max: float | None = None
    ambientes_min: int | None = None
    ambientes_max: int | None = None
    # Dormitorios are NOT ambientes and the portals filter on them separately:
    # ZonaProp serves `-2-habitaciones-` (523 listings) beside `-2-ambientes-`
    # (1012) on the same page. Folding "2 dormitorios" into `ambientes_min`
    # threw the distinction away and asked a question three times wider.
    dormitorios_min: int | None = None
    dormitorios_max: int | None = None
    m2_min: float | None = None
    m2_max: float | None = None


class Agency(BaseModel):
    """Real estate agency discovered via Google Maps."""
    id: str
    nombre: str
    direccion: str | None = None
    telefono: str | None = None
    sitio_web: str | None = None
    google_maps_url: str | None = None
    instagram_handle: str | None = None
    calificacion: float | None = None
    zona: str = ''


class ScrapingJob(BaseModel):
    id: str
    query_raw: str
    zona: str | None = None
    fuentes: list[str] = Field(default_factory=list)
    filters: dict | None = None
    estado: Literal['pending', 'running', 'done', 'error'] = 'pending'
    prop_count: int = 0
    error_msg: str | None = None
    creado_at: datetime | None = None
    completado_at: datetime | None = None


# ---- SSE wire events (discriminated union on `event`) ----
class ProgressEvent(BaseModel):
    event: Literal['progress'] = 'progress'
    source: str
    status: Literal['running', 'done', 'error']
    count: int = 0
    message: str = ''


class PropertyBatchEvent(BaseModel):
    event: Literal['property_batch'] = 'property_batch'
    source: str
    count: int
    properties: list[NormalizedProperty]


class DoneEvent(BaseModel):
    event: Literal['done'] = 'done'
    job_id: str
    total_count: int
    sources: list[str]


class ErrorEvent(BaseModel):
    event: Literal['error'] = 'error'
    source: str | None = None
    message: str
    recoverable: bool = True


class ClarificationEvent(BaseModel):
    event: Literal['clarification'] = 'clarification'
    message: str


class AgenciesReviewEvent(BaseModel):
    event: Literal['agencies_review'] = 'agencies_review'
    agencies: list[Agency]
    message: str = ''


SSEEvent = Union[
    ProgressEvent, PropertyBatchEvent, DoneEvent, ErrorEvent,
    ClarificationEvent, AgenciesReviewEvent,
]


class MatchCriteria(BaseModel):
    zonas: list[str] = []
    tipos_propiedad: list[TipoPropiedad] = []
    precio_min: float | None = None
    precio_max: float | None = None
    moneda: Moneda = 'USD'
    ambientes_min: int | None = None
    amenities_required: list[str] = []
    amenities_desired: list[str] = []


class ScoreBreakdown(BaseModel):
    zone: int = 0
    tipo_propiedad: int = 0
    ambientes: int = 0
    precio: int = 0
    amenities_required: int = 0
    amenities_desired: int = 0


class ScoredProperty(BaseModel):
    property: dict
    score: int
    breakdown: ScoreBreakdown
    match_reasons: list[str]
