-- Seed de desarrollo del ACM: ~60 avisos ficticios alrededor de City Bell.
--
-- SOLO LOCAL: corre con `supabase db reset` (config.toml → [db.seed]). Nunca se
-- aplica al proyecto remoto. Todos los avisos son `fuente = 'manual'` con URLs
-- `example.test`, así que no se confunden con avisos reales.
--
-- Determinístico (sin random()): cada aviso sale de su número `i`, así los
-- tests manuales dan siempre lo mismo. Variedad:
--   * tipologías: casa (la mitad), departamento, PH, terreno;
--   * 1 de cada 12 es alquiler (en ARS), el resto venta (USD);
--   * 1 de cada 9 está dado de baja (`baja_at`);
--   * 1 de cada 4 bajó de precio y 1 de cada 10 subió: tienen una fila vieja
--     con el precio anterior, que el trigger marca como reemplazada.

with base as (
    select
        i,
        case i % 6 when 3 then 'departamento' when 4 then 'ph' when 5 then 'terreno' else 'casa' end
            as tipo,
        case when i % 12 = 0 then 'alquiler' else 'venta' end as operacion,
        -34.88 + (((i * 37) % 101) / 100.0 - 0.5) * 0.03  as lat,
        -58.05 + (((i * 53) % 103) / 102.0 - 0.5) * 0.036 as lng
    from generate_series(1, 60) as i
),
medidas as (
    select
        b.*,
        case b.tipo
            when 'casa' then 80 + (i * 13) % 140
            when 'departamento' then 40 + (i * 7) % 50
            when 'ph' then 60 + (i * 11) % 60
        end as cub,
        case when b.tipo = 'casa' then (i % 3) * 10 else 0 end as semi,
        case when b.tipo = 'casa' then 10 + (i % 5) * 8 when b.tipo = 'ph' then 15 else 0 end as desc_,
        case b.tipo
            when 'casa' then 200 + (i * 29) % 400
            when 'terreno' then 300 + (i * 31) % 600
        end as terreno,
        case b.tipo
            when 'casa' then 3 + i % 3
            when 'departamento' then 1 + i % 3
            when 'ph' then 2 + i % 3
        end as amb
    from base b
),
avisos as (
    select
        m.*,
        case
            when m.operacion = 'alquiler' then 600000 + ((i * 37) % 40) * 25000
            when m.tipo = 'casa' then round(m.cub * (1100 + (i * 17) % 700), -3)
            when m.tipo = 'departamento' then round(m.cub * (1400 + (i * 19) % 600), -3)
            when m.tipo = 'ph' then round(m.cub * (1200 + (i * 23) % 500), -3)
            else round(m.terreno * (60 + (i % 5) * 15), -3)
        end as precio,
        now() - make_interval(days => ((i * 11) % 400) + 5) as visto
    from medidas m
),
filas as (
    -- aviso vigente
    select a.*, a.precio as precio_fila, a.visto as visto_fila from avisos a
    union all
    -- bajó de precio: antes estaba 6% más caro
    select a.*, round(a.precio * 1.06, -3), a.visto - interval '120 days'
    from avisos a where a.i % 4 = 0
    union all
    -- subió de precio: antes estaba 5% más barato
    select a.*, round(a.precio * 0.95, -3), a.visto - interval '90 days'
    from avisos a where a.i % 10 = 0 and a.i % 4 <> 0
)
insert into public.properties (
    titulo, direccion, precio, moneda, tipo_operacion, tipo_propiedad,
    ambientes, dormitorios, banos, toilettes, cocheras,
    m2_cubiertos, m2_semicubiertos, m2_descubiertos, m2_terreno, m2_total,
    antiguedad, amenities, imagenes, fuente, url_origen, lat, lng, geocoded_at,
    timestamp_scrapeo, baja_at, descripcion
)
select
    initcap(f.tipo) || ' en City Bell #' || f.i,
    'Calle ' || (400 + f.i % 40) || ' ' || (1000 + f.i * 17) || ', City Bell, La Plata',
    f.precio_fila,
    case when f.operacion = 'alquiler' then 'ARS' else 'USD' end,
    f.operacion,
    f.tipo,
    f.amb,
    case when f.amb is null then null else greatest(1, f.amb - 1) end,
    case when f.tipo = 'terreno' then null else 1 + f.i % 2 + (case when f.cub > 150 then 1 else 0 end) end,
    case when f.tipo <> 'terreno' and f.i % 4 = 0 then 1 else 0 end,
    case when f.tipo = 'casa' then 1 + f.i % 2 when f.tipo = 'departamento' and f.i % 3 = 0 then 1 else 0 end,
    f.cub,
    nullif(f.semi, 0),
    nullif(f.desc_, 0),
    f.terreno,
    coalesce(f.terreno, f.cub + f.semi + f.desc_),
    case when f.tipo = 'terreno' then null else (f.i * 7) % 45 end,
    case
        when f.tipo = 'casa' and f.i % 4 = 0 then array['pileta', 'jardin', 'parrilla']
        when f.tipo = 'casa' then array['jardin']
        else array[]::text[]
    end,
    array['https://picsum.photos/seed/acm' || f.i || '/800/600',
          'https://picsum.photos/seed/acm' || f.i || 'b/800/600'],
    'manual',
    'https://example.test/aviso/' || f.i,
    f.lat,
    f.lng,
    now(),
    f.visto_fila,
    case when f.i % 9 = 0 then now() - make_interval(days => (f.i % 5 + 1) * 20) end,
    'Aviso ficticio de desarrollo para el ACM (City Bell).'
from filas f
order by f.visto_fila
on conflict (direccion, precio, tipo_operacion, url_origen) do nothing;

-- ACM de desarrollo para la pestaña Seguimiento: elige cuatro avisos del seed,
-- cada uno en un estado distinto, fijados en la fila que se vio al elegirlos
-- (la más vieja del aviso), como hace la app:
--   #4  bajó de precio (tiene una fila vieja 6% más cara);
--   #10 subió de precio (fila vieja 5% más barata);
--   #9  dado de baja (`baja_at`) → "Fuera del mercado";
--   #1  sin cambios.
-- Para simular un cambio nuevo: insertar otra fila del aviso con otro precio y
-- `timestamp_scrapeo = now()` (es lo que escribe el refresco diario).
insert into public.acms (
    id, titulo, operacion, direccion, lat, lng, tipo_propiedad,
    m2_cubiertos, ambientes, dormitorios, banos, antiguedad
)
values (
    '00000000-0000-4000-8000-000000000a01', 'Seed · Seguimiento City Bell', 'venta',
    'Calle 476 1500, City Bell, La Plata', -34.88, -58.05, 'casa', 120, 4, 3, 2, 15
)
on conflict (id) do nothing;

insert into public.acm_comparables (
    acm_id, property_id, posicion, elegida, elegida_at, precio_al_elegir, moneda_al_elegir
)
select '00000000-0000-4000-8000-000000000a01', p.id, x.pos, true,
       p.timestamp_scrapeo + interval '1 day', p.precio, p.moneda
from (values (1, 'https://example.test/aviso/4'), (2, 'https://example.test/aviso/10'),
             (3, 'https://example.test/aviso/9'), (4, 'https://example.test/aviso/1')) as x(pos, url)
join lateral (
    select * from public.properties
    where url_origen = x.url
    order by timestamp_scrapeo asc
    limit 1
) p on true
on conflict (acm_id, property_id) do nothing;
