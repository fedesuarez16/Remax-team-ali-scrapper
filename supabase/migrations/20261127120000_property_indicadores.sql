-- Indicadores MANUALES de cada propiedad (estilo Mirando): vista, visitada,
-- favorita, descartada, reservada.
--
-- Tabla aparte y no columnas en `properties` a propósito: `properties` es de
-- escritura del scraper, y los indicadores son estado del usuario. Separarlos
-- evita que un upsert del scraper y un toggle de la UI se pisen, y deja la
-- puerta abierta a marcar también `propiedades` (cuyo trigger en UPDATE
-- dispara el webhook de n8n) sin tocar esa tabla.
--
-- Los AUTOMÁTICOS no se guardan, se calculan al leer (app/services/indicadores.py):
--   nueva          → timestamp_scrapeo < 7 días
--   mucho_tiempo   → timestamp_scrapeo > 90 días
--   cambio_precio  → otra fila con el mismo url_origen y otro precio
-- "Enviada" reusa `properties.enviada_at`.

create table if not exists public.property_indicadores (
    property_id uuid primary key references public.properties(id) on delete cascade,
    vista       boolean not null default false,
    visitada    boolean not null default false,
    favorita    boolean not null default false,
    descartada  boolean not null default false,
    reservada   boolean not null default false,
    updated_at  timestamptz not null default now()
);

alter table public.property_indicadores enable row level security;

drop policy if exists "default deny" on public.property_indicadores;
create policy "default deny" on public.property_indicadores
    as restrictive for all using (false);

-- El historial de precio se arma buscando las filas hermanas por url_origen.
create index if not exists properties_url_origen_idx
    on public.properties (url_origen);
