-- Etiquetas manuales nuevas: las marca el agente, igual que favorita/reservada.
-- Las automáticas (scrapeada, apto crédito, en pozo, exclusiva) no se guardan:
-- se calculan al leer en app/services/indicadores.py.
alter table public.property_indicadores
    add column if not exists destacada       boolean not null default false,
    add column if not exists negociacion     boolean not null default false,
    add column if not exists vendida         boolean not null default false,
    add column if not exists exclusiva_remax boolean not null default false;
