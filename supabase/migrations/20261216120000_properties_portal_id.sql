-- El id del aviso en el portal, para cuando la URL no lo identifica.
--
-- RE/MAX reutiliza URLs: cuando un aviso se da de baja, el próximo con un
-- título parecido hereda su `/listings/<slug>` (medido 2026-12-16: 143 de 3572
-- URLs de RE/MAX con filas de otra dirección y otros m²). Con la regla "misma
-- URL = mismo aviso", la casa nueva marcaba como reemplazada a la vieja,
-- heredaba su "enviada al cliente" y sus indicadores, y el historial mostraba
-- una baja de precio que nunca existió.
--
-- Regla nueva, la misma que `misma_publicacion` en
-- backend/app/services/indicadores.py: misma URL y operación y, si las DOS
-- filas tienen `portal_id`, el mismo. Una fila sin id (todas las de antes de
-- esta migración) sigue agrupando por URL, para no partir el historial de
-- precio existente; `properties_completar_portal_id` les va poniendo el id a
-- medida que el scraping las vuelve a ver.

alter table public.properties add column if not exists portal_id text;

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
          and (portal_id is null or new.portal_id is null or portal_id = new.portal_id)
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
                and (portal_id is null or new.portal_id is null or portal_id = new.portal_id)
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
       and (p.portal_id is null or new.portal_id is null or p.portal_id = new.portal_id)
       and p.id <> new.id
    having count(*) > 0
    on conflict (property_id) do nothing;

    return null;
end
$$;

-- El scraping hace insert-ignore: un aviso que no cambió no genera fila nueva,
-- así que la vieja nunca recibiría su id. Esto se lo pone, matcheando por la
-- clave de dedup COMPLETA y no sólo por URL: una fila de la misma URL con otra
-- dirección o precio puede ser el aviso anterior y no debe heredar el id.
create or replace function public.properties_completar_portal_id(filas jsonb)
returns integer
language sql
set search_path = public
as $$
    with f as (
        select *
          from jsonb_to_recordset(filas) as x(
              url_origen text, direccion text, precio numeric,
              tipo_operacion text, portal_id text)
    ),
    u as (
        update public.properties p
           set portal_id = f.portal_id
          from f
         where p.portal_id is null
           and p.url_origen = f.url_origen
           and p.direccion = f.direccion
           and p.precio is not distinct from f.precio
           and p.tipo_operacion = f.tipo_operacion
        returning 1
    )
    select count(*)::integer from u;
$$;
