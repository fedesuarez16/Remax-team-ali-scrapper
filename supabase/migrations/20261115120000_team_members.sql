-- Copiloto por WhatsApp: quién puede hablarle y qué mensajes ya se procesaron.

-- team_members ----------------------------------------------------------------
-- La allowlist del webhook. El número de teléfono ES la autenticación: un
-- mensaje de un número que no está acá (o está inactivo) se ignora en silencio.
create table public.team_members (
    id        uuid primary key default gen_random_uuid(),
    phone     text not null unique
              check (phone ~ '^\+[1-9][0-9]{6,14}$'),   -- E.164
    nombre    text not null,
    activo    boolean not null default true,
    creado_at timestamptz not null default now()
);
alter table public.team_members enable row level security;

create policy "default deny" on public.team_members
    as restrictive for all using (false);

comment on table public.team_members is
  'Allowlist del copiloto por WhatsApp: sólo estos números (activos) reciben respuesta.';

-- whatsapp_inbound_messages -----------------------------------------------------
-- Dedupe de webhooks: YCloud reintenta lo que no recibió 2xx a tiempo, y un
-- turno repetido puede lanzar (y cobrar) una segunda búsqueda. La PK es el id
-- del mensaje de YCloud; el insert que choca con ella es el duplicado.
create table public.whatsapp_inbound_messages (
    id          text primary key,
    phone       text not null,
    received_at timestamptz not null default now()
);
alter table public.whatsapp_inbound_messages enable row level security;

create policy "default deny" on public.whatsapp_inbound_messages
    as restrictive for all using (false);

create index idx_whatsapp_inbound_messages_received_at
    on public.whatsapp_inbound_messages (received_at desc);
