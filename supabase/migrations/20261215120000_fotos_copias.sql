-- Copias propias de las fotos de los comparables del ACM (caché global por URL).
-- El informe imprime la copia: un portal que bloquea su CDN (RE/MAX, 403 desde
-- octubre de 2026) o da de baja el aviso no deja huecos en el PDF.
-- copia null = no se pudo bajar en `intento_at`; se reintenta pasado un día.
create table public.fotos_copias (
    url           text primary key,
    copia         text,
    storage_path  text,
    intento_at    timestamptz not null default now()
);
alter table public.fotos_copias enable row level security;
create policy "default deny" on public.fotos_copias as restrictive for all using (false);
