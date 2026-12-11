-- Three additional La Plata area sources with public, crawlable property listings.
ALTER TABLE public.properties DROP CONSTRAINT IF EXISTS properties_fuente_check;
ALTER TABLE public.properties ADD CONSTRAINT properties_fuente_check
    CHECK (fuente IN ('zonaprop', 'mercadolibre', 'googlemaps', 'instagram',
                     'argenprop', 'remax', 'inmobusqueda', 'mudafy', 'century21',
                     'mauroperri', 'urquiza', 'kwsuma', 'dacalbr', 'keymex',
                     'albertodacal', 'remaxroble', 'axion', 'sabella',
                     'yacoub', 'piazza', 'feysulaj', 'arraras', 'prado',
                     'reyesaversa', 'doorotero', 'oterorossilp', 'peterspuhl',
                     'pabloamado', 'jeronimoponce', 'manuelponce', 'babenco',
                     'nbabenco', 'menacho', 'menachocanale', 'matiasgalan', 'gesino',
                     'manassero', 'camiglia', 'grupourbano', 'manual'));

-- Preserve any existing names, administrative zones and active/inactive choices.
INSERT INTO public.manual_sources (nombre, url)
SELECT source.nombre, source.url
FROM (VALUES
    ('Manassero Propiedades', 'https://manasseropropiedades.com.ar/'),
    ('Camiglia Propiedades', 'https://www.camiglia.com.ar/'),
    ('Grupo Urbano Bertoia', 'https://www.grupourbanobertoia.com.ar/')
) AS source(nombre, url)
WHERE NOT EXISTS (
    SELECT 1 FROM public.manual_sources existing
    WHERE lower(split_part(regexp_replace(existing.url, '^https?://(www\.)?', '', 'i'), '/', 1))
        = lower(split_part(regexp_replace(source.url, '^https?://(www\.)?', '', 'i'), '/', 1))
);
