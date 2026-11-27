-- Una card por aviso: marcar las filas que un re-scrapeo dejó atrás.
--
-- La clave de dedup de `properties` es (direccion, precio, tipo_operacion,
-- url_origen), así que el MISMO aviso genera una fila nueva cada vez que cambia
-- el precio, cambia cómo se normalizó la dirección, o el precio es NULL (en un
-- índice único dos NULL son distintos). Medido el 2026-11-27: 2894 avisos con
-- más de una fila, 7362 filas.
--
-- No se borra nada: las filas viejas son el historial de precio que usa el
-- indicador "cambio de precio", y pueden estar referenciadas por búsquedas y
-- fichas de selección. Sólo se marcan con `reemplazada_at` y el listado / el
-- mapa las ocultan.
--
-- "Mismo aviso" = misma url_origen y misma tipo_operacion, EXCEPTO googlemaps e
-- instagram: ahí la URL es la página de la inmobiliaria / el post y agrupa
-- varios avisos (medido: una misma URL con casa, depto y PH). Es la misma regla
-- que `misma_publicacion` en backend/app/services/indicadores.py.
--
-- La vigente es la más reciente por (timestamp_scrapeo, created_at, id).
-- El estado del usuario es del AVISO, no de la fila: `enviada_at` y los
-- indicadores manuales se heredan a la fila nueva.

alter table public.properties add column if not exists reemplazada_at timestamptz;

-- El listado filtra `reemplazada_at is null` en cada página.
create index if not exists properties_vigentes_created_at_idx
    on public.properties (created_at desc) where reemplazada_at is null;

create or replace function public.properties_marcar_reemplazadas()
returns trigger
language plpgsql
set search_path = public
as $$
begin
    if new.url_origen is null or new.fuente in ('googlemaps', 'instagram') then
        return null;
    end if;

    -- Recalcula el grupo entero: no asume que la fila insertada sea la más nueva.
    with grupo as (
        select id,
               row_number() over (
                   order by timestamp_scrapeo desc, created_at desc, id desc
               ) as rn
        from public.properties
        where url_origen = new.url_origen
          and tipo_operacion = new.tipo_operacion
          and fuente not in ('googlemaps', 'instagram')
    )
    update public.properties p
       set reemplazada_at = case when g.rn = 1 then null else now() end
      from grupo g
     where p.id = g.id
       and ((g.rn = 1 and p.reemplazada_at is not null)
            or (g.rn > 1 and p.reemplazada_at is null));

    -- Heredar "enviada al cliente".
    if new.enviada_at is null then
        update public.properties p
           set enviada_at = s.enviada_at
          from (
              select max(enviada_at) as enviada_at
              from public.properties
              where url_origen = new.url_origen
                and tipo_operacion = new.tipo_operacion
                and fuente not in ('googlemaps', 'instagram')
                and id <> new.id
          ) s
         where p.id = new.id and s.enviada_at is not null;
    end if;

    -- Heredar indicadores manuales (favorita, descartada, …).
    insert into public.property_indicadores
        (property_id, vista, visitada, favorita, descartada, reservada)
    select new.id, bool_or(i.vista), bool_or(i.visitada), bool_or(i.favorita),
           bool_or(i.descartada), bool_or(i.reservada)
      from public.property_indicadores i
      join public.properties p on p.id = i.property_id
     where p.url_origen = new.url_origen
       and p.tipo_operacion = new.tipo_operacion
       and p.fuente not in ('googlemaps', 'instagram')
       and p.id <> new.id
    having count(*) > 0
    on conflict (property_id) do nothing;

    return null;
end
$$;

drop trigger if exists trg_properties_marcar_reemplazadas on public.properties;
-- AFTER INSERT: con `upsert(ignore_duplicates)` las filas descartadas por
-- conflicto NO disparan el trigger, sólo las que de verdad se insertan.
create trigger trg_properties_marcar_reemplazadas
    after insert on public.properties
    for each row execute function public.properties_marcar_reemplazadas();

-- ── Backfill de lo que ya existe ────────────────────────────────────────────

-- 1. Estado del aviso compartido por todas sus filas: enviada_at …
with grupos as (
    select url_origen, tipo_operacion, max(enviada_at) as enviada_at
    from public.properties
    where url_origen is not null and fuente not in ('googlemaps', 'instagram')
    group by url_origen, tipo_operacion
    having count(*) > 1 and max(enviada_at) is not null
)
update public.properties p
   set enviada_at = g.enviada_at
  from grupos g
 where p.url_origen = g.url_origen
   and p.tipo_operacion = g.tipo_operacion
   and p.fuente not in ('googlemaps', 'instagram')
   and p.enviada_at is null;

-- … y los indicadores manuales.
with marcados as (
    select p.url_origen, p.tipo_operacion,
           bool_or(i.vista) vista, bool_or(i.visitada) visitada,
           bool_or(i.favorita) favorita, bool_or(i.descartada) descartada,
           bool_or(i.reservada) reservada
      from public.property_indicadores i
      join public.properties p on p.id = i.property_id
     where p.url_origen is not null and p.fuente not in ('googlemaps', 'instagram')
     group by p.url_origen, p.tipo_operacion
)
insert into public.property_indicadores
    (property_id, vista, visitada, favorita, descartada, reservada)
select p.id, m.vista, m.visitada, m.favorita, m.descartada, m.reservada
  from marcados m
  join public.properties p
    on p.url_origen = m.url_origen and p.tipo_operacion = m.tipo_operacion
 where p.fuente not in ('googlemaps', 'instagram')
on conflict (property_id) do update
   set vista = excluded.vista, visitada = excluded.visitada,
       favorita = excluded.favorita, descartada = excluded.descartada,
       reservada = excluded.reservada, updated_at = now();

-- 2. Marcar todas menos la vigente de cada aviso.
with ranked as (
    select id,
           row_number() over (
               partition by url_origen, tipo_operacion
               order by timestamp_scrapeo desc, created_at desc, id desc
           ) as rn
    from public.properties
    where url_origen is not null and fuente not in ('googlemaps', 'instagram')
)
update public.properties p
   set reemplazada_at = now()
  from ranked r
 where p.id = r.id and r.rn > 1 and p.reemplazada_at is null;
