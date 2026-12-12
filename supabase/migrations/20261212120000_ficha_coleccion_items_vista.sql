-- Qué propiedades de la selección miró el cliente.
--
-- La página pública /s/{id} abre cada propiedad en un detalle; al abrirla
-- sella `vista_at` la primera vez (nunca se pisa). Las visitas del agente se
-- descartan en el front, igual que en ficha_colecciones.vistas.

alter table public.ficha_coleccion_items
    add column vista_at timestamptz;
