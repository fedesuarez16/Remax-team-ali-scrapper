-- Vistas de la ficha de selección: saber si el cliente abrió lo que le mandamos.
--
-- La página pública /s/{id} avisa una vez por sesión de navegador (las visitas
-- del propio agente se descartan en el front). `vista_primera_at` no se pisa
-- nunca; `vista_ultima_at` y `vistas` se actualizan en cada apertura.

alter table public.ficha_colecciones
    add column vista_primera_at timestamptz,
    add column vista_ultima_at  timestamptz,
    add column vistas           integer not null default 0;
