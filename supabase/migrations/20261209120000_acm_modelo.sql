-- ACM (análisis comparativo de mercado): modelo de datos.
--
-- Los comparables salen de `properties` (no hay tabla `listings` aparte): ya la
-- alimentan el scraping de portales, las inmobiliarias registradas y la carga
-- manual, está geocodificada y deduplicada, y las filas reemplazadas de un
-- mismo aviso ya son su historial de precios. Una tabla paralela sería doble
-- ingesta y dos fuentes de verdad.
--
-- Mismo patrón de acceso que el resto del repo: RLS default-deny en todas las
-- tablas y el backend entra con service_role. No hay usuarios ni orgs; el
-- dueño de un ACM se anota en `agente_email`, igual que en las fichas.

-- PostGIS -----------------------------------------------------------------------
create extension if not exists postgis with schema extensions;

-- Punto geográfico de una fila. IMMUTABLE para poder indexarlo: el índice GIST
-- es POR EXPRESIÓN, así `properties` no gana una columna (no se reescriben las
-- ~35k filas y los `select('*')` existentes no cambian).
create or replace function public.punto_geog(p_lat double precision, p_lng double precision)
returns extensions.geography
language sql
immutable
parallel safe
set search_path = ''
as $$
    select extensions.st_setsrid(extensions.st_makepoint(p_lng, p_lat), 4326)::extensions.geography
$$;

-- properties: datos que pide el ACM ------------------------------------------------
alter table public.properties
    add column if not exists dormitorios       smallint,
    add column if not exists toilettes         smallint,
    add column if not exists m2_semicubiertos  numeric(10,2),
    add column if not exists m2_descubiertos   numeric(10,2),
    add column if not exists m2_terreno        numeric(10,2),
    -- El aviso se cayó. Sólo lo marca el limpiador en avisos que un ACM eligió
    -- (los demás se siguen borrando); el listado y el mapa los ocultan.
    add column if not exists baja_at           timestamptz;

create index if not exists properties_geog_idx
    on public.properties using gist (public.punto_geog(lat, lng))
    where lat is not null and lng is not null;

-- Historial de precios de un aviso: todas sus filas (la vigente y las que dejó
-- atrás un re-scrapeo con otro precio). "Mismo aviso" = misma url_origen y
-- tipo_operacion, salvo googlemaps / instagram (misma regla que
-- `properties_marcar_reemplazadas`).
create or replace view public.property_precio_historial
with (security_invoker = true) as
select p.id                     as property_id,
       p.url_origen,
       p.tipo_operacion,
       p.precio,
       p.moneda,
       p.timestamp_scrapeo      as visto_at,
       p.reemplazada_at is null as vigente
from public.properties p
where p.url_origen is not null
  and p.fuente not in ('googlemaps', 'instagram');

-- updated_at ----------------------------------------------------------------------
create or replace function public.acm_touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

-- acms: el informe + la propiedad a tasar (1:1, por eso va en la misma fila) --------
create table public.acms (
    id                  uuid primary key default gen_random_uuid(),
    agente_email        text,
    titulo              text,
    operacion           text not null default 'venta'
                        check (operacion in ('venta', 'alquiler')),
    estado              text not null default 'borrador'
                        check (estado in ('borrador', 'listo', 'archivado')),
    vendedor            jsonb,                 -- {nombre, contacto_id, ...}; sin CRM todavía
    radio_m             integer not null default 500
                        check (radio_m between 100 and 3000),
    zona_poligono       extensions.geography(Polygon, 4326),
    -- propiedad a tasar
    direccion           text,
    lat                 double precision,
    lng                 double precision,
    tipo_propiedad      text not null default 'casa'
                        check (tipo_propiedad in
                               ('departamento','casa','ph','local','oficina','terreno','otro')),
    moneda              text not null default 'USD' check (moneda in ('USD', 'ARS')),
    m2_cubiertos        numeric(10,2),
    m2_semicubiertos    numeric(10,2),
    m2_descubiertos     numeric(10,2),
    m2_terreno          numeric(10,2),
    ambientes           smallint,
    dormitorios         smallint,
    banos               smallint,
    toilettes           smallint,
    cocheras            smallint,
    antiguedad          smallint,
    estado_conservacion text not null default 'sin_especificar'
                        check (estado_conservacion in
                               ('sin_especificar','a_estrenar','excelente','muy_bueno','bueno','a_reciclar')),
    es_ph               boolean not null default false,
    jardin              boolean not null default false,
    piscina             boolean not null default false,
    descripcion         text,
    url_origen          text,
    created_at          timestamptz not null default now(),
    updated_at          timestamptz not null default now()
);
alter table public.acms enable row level security;
create policy "default deny" on public.acms as restrictive for all using (false);

create index acms_updated_at_idx on public.acms (updated_at desc);
create trigger trg_acms_updated_at
    before update on public.acms
    for each row execute function public.acm_touch_updated_at();

-- acm_fotos: fotos de la propiedad a tasar (bucket `acm-fotos`) ---------------------
create table public.acm_fotos (
    id            uuid primary key default gen_random_uuid(),
    acm_id        uuid not null references public.acms(id) on delete cascade,
    url           text not null,
    storage_path  text,
    posicion      integer not null default 0,
    es_portada    boolean not null default false,
    created_at    timestamptz not null default now()
);
alter table public.acm_fotos enable row level security;
create policy "default deny" on public.acm_fotos as restrictive for all using (false);

create index acm_fotos_acm_idx on public.acm_fotos (acm_id, posicion);
create unique index acm_fotos_una_portada_idx on public.acm_fotos (acm_id) where es_portada;

-- acm_comparables -------------------------------------------------------------------
-- `on delete restrict`: un aviso que un ACM eligió no se puede borrar (el
-- limpiador lo marca `baja_at`). Si el aviso se re-scrapea con otro precio, la
-- fila apuntada queda reemplazada y el aviso vigente se encuentra por url_origen.
create table public.acm_comparables (
    id                uuid primary key default gen_random_uuid(),
    acm_id            uuid not null references public.acms(id) on delete cascade,
    property_id       uuid not null references public.properties(id) on delete restrict,
    posicion          integer not null default 0,
    elegida           boolean not null default false,
    descartada        boolean not null default false,
    elegida_at        timestamptz,
    precio_al_elegir  numeric(14,2),
    moneda_al_elegir  text check (moneda_al_elegir in ('USD', 'ARS')),
    overrides         jsonb not null default '{}'::jsonb,   -- datos corregidos en la Ficha
    fotos_elegidas    jsonb not null default '[]'::jsonb,   -- hasta 6 urls, en orden
    notas             text,
    match_score       smallint check (match_score between 0 and 100),
    match_motivo      text,
    created_at        timestamptz not null default now(),
    updated_at        timestamptz not null default now(),
    unique (acm_id, property_id)
);
alter table public.acm_comparables enable row level security;
create policy "default deny" on public.acm_comparables as restrictive for all using (false);

create index acm_comparables_acm_idx on public.acm_comparables (acm_id, posicion);
create index acm_comparables_property_idx on public.acm_comparables (property_id);
create trigger trg_acm_comparables_updated_at
    before update on public.acm_comparables
    for each row execute function public.acm_touch_updated_at();

-- acm_valuations: cada cálculo (IA o edición manual) es una versión ----------------
create table public.acm_valuations (
    id          uuid primary key default gen_random_uuid(),
    acm_id      uuid not null references public.acms(id) on delete cascade,
    version     integer not null check (version > 0),
    params      jsonb not null default '{}'::jsonb,   -- coeficientes, pesos, descuentos
    resultado   jsonb not null default '{}'::jsonb,   -- valor, rango, escenarios
    confianza   text check (confianza in ('alta', 'media', 'baja')),
    resumen     text,
    en_pdf      boolean not null default false,
    created_at  timestamptz not null default now(),
    unique (acm_id, version)
);
alter table public.acm_valuations enable row level security;
create policy "default deny" on public.acm_valuations as restrictive for all using (false);

-- acm_report_settings: ajustes de todos los informes (fila única) -------------------
create table public.acm_report_settings (
    id          text primary key default 'default' check (id = 'default'),
    color       text,                              -- null = color de la marca
    tipografia  text not null default 'clasica'
                check (tipografia in ('clasica', 'mirando', 'elegante', 'minimal')),
    info_ficha  text not null default 'completa'
                check (info_ficha in ('completa', 'simple', 'personalizada')),
    portada     jsonb not null default '{}'::jsonb,
    escenarios  jsonb not null default
                '{"aspiracional": 1.25, "negociacion": 0.07, "redondeo": 5000}'::jsonb,
    updated_at  timestamptz not null default now()
);
alter table public.acm_report_settings enable row level security;
create policy "default deny" on public.acm_report_settings as restrictive for all using (false);

insert into public.acm_report_settings (id) values ('default') on conflict (id) do nothing;

create trigger trg_acm_report_settings_updated_at
    before update on public.acm_report_settings
    for each row execute function public.acm_touch_updated_at();

-- Storage: fotos de la propiedad a tasar ---------------------------------------------
-- Público para que la ficha y el PDF las muestren sin firmar URLs; se sube sólo
-- desde el backend (service_role).
insert into storage.buckets (id, name, public)
values ('acm-fotos', 'acm-fotos', true)
on conflict (id) do nothing;

-- Búsqueda de comparables -------------------------------------------------------------
-- Con polígono busca adentro del polígono; sin polígono, dentro del radio.
-- Para geography se usa ST_Covers (el equivalente de ST_Within con los
-- argumentos invertidos), porque ST_Within sólo existe para geometry y no
-- usaría el índice geográfico.
-- Devuelve la fila completa del aviso vigente + distancia_m, publicado_at
-- (primera vez que se vio el aviso) y precio_anterior (el último precio
-- distinto, para "Bajó 5%"), ordenado por distancia.
create or replace function public.acm_buscar_comparables(
    p_lat             double precision,
    p_lng             double precision,
    p_radio_m         integer default 500,
    p_poligono        jsonb default null,
    p_tipo_operacion  text default 'venta',
    p_incluir_bajas   boolean default true,
    p_limite          integer default 200
)
returns setof jsonb
language plpgsql
stable
set search_path = ''
as $$
declare
    v_centro extensions.geography := public.punto_geog(p_lat, p_lng);
    v_radio  integer := greatest(100, least(3000, coalesce(p_radio_m, 500)));
    v_zona   extensions.geography;
begin
    if p_poligono is not null then
        v_zona := extensions.st_setsrid(
            extensions.st_geomfromgeojson(p_poligono::text), 4326
        )::extensions.geography;
    end if;

    return query
    with candidatos as (
        select p.*
        from public.properties p
        where p.lat is not null
          and p.lng is not null
          and p.reemplazada_at is null
          and p.tipo_operacion = p_tipo_operacion
          and (p_incluir_bajas or p.baja_at is null)
          and (
              (v_zona is null
               and extensions.st_dwithin(public.punto_geog(p.lat, p.lng), v_centro, v_radio))
              or
              (v_zona is not null
               and extensions.st_covers(v_zona, public.punto_geog(p.lat, p.lng)))
          )
    )
    select to_jsonb(c) || jsonb_build_object(
               'distancia_m',
               round(extensions.st_distance(public.punto_geog(c.lat, c.lng), v_centro)::numeric),
               'publicado_at',
               coalesce(h.primera_vez, c.timestamp_scrapeo),
               'precio_anterior',
               h.precio_anterior
           )
    from candidatos c
    left join lateral (
        select min(o.timestamp_scrapeo) as primera_vez,
               (select o2.precio
                  from public.properties o2
                 where o2.url_origen = c.url_origen
                   and o2.tipo_operacion = c.tipo_operacion
                   and o2.id <> c.id
                   and o2.moneda = c.moneda
                   and o2.precio is distinct from c.precio
                 order by o2.timestamp_scrapeo desc
                 limit 1) as precio_anterior
        from public.properties o
        where c.url_origen is not null
          and c.fuente not in ('googlemaps', 'instagram')
          and o.url_origen = c.url_origen
          and o.tipo_operacion = c.tipo_operacion
    ) h on true
    order by extensions.st_distance(public.punto_geog(c.lat, c.lng), v_centro)
    limit greatest(1, coalesce(p_limite, 200));
end;
$$;

revoke all on function public.acm_buscar_comparables(
    double precision, double precision, integer, jsonb, text, boolean, integer
) from public, anon, authenticated;
grant execute on function public.acm_buscar_comparables(
    double precision, double precision, integer, jsonb, text, boolean, integer
) to service_role;
