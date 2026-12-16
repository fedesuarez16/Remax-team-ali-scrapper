from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""
    DATABASE_URL: str = ""               # asyncpg dsn (app pool)
    CHECKPOINTER_DSN: str = ""            # psycopg dsn; falls back to DATABASE_URL
    REDIS_URL: str = "redis://localhost:6379"
    ANTHROPIC_API_KEY: str = ""
    # ── Copiloto interno ──────────────────────────────────────────────────────
    # El agente conversacional que lanza búsquedas y consulta resultados
    # (app/graphs/copilot). Modelo y esfuerzo por env para poder bajar el costo
    # sin deploy de código.
    COPILOT_MODEL: str = "claude-opus-5-5"
    COPILOT_EFFORT: str = "medium"         # low | medium | high | xhigh | max
    # Base pública del frontend, para que el copiloto mande links a los
    # resultados. Vacío = no manda links.
    FRONTEND_URL: str = ""
    # Token que otro sistema (el copiloto del CRM, por WhatsApp) manda como
    # Bearer para usar las tools de ACM vía /copilot/tools. Vacío = cerrado.
    COPILOT_SERVICE_TOKEN: str = ""
    # ── WhatsApp vía YCloud (canal del copiloto) ─────────────────────────────
    YCLOUD_API_KEY: str = ""
    YCLOUD_API_BASE: str = "https://api.ycloud.com/v2"
    # Secreto de firma del endpoint de webhook (`whsec_...`). Vacío = el
    # webhook rechaza todo: sin secreto no hay forma de saber quién manda.
    YCLOUD_WEBHOOK_SECRET: str = ""
    # Número de negocio conectado en YCloud, en E.164 (`+549...`).
    WHATSAPP_FROM_NUMBER: str = ""
    APIFY_API_TOKEN: str = ""
    APIFY_USE_MOCK: bool = True
    APIFY_DISABLED: bool = False         # skip los actores de Apify (googlemaps, instagram) — quedan los scrapers directos (zonaprop, mercadolibre, inmobusqueda, mudafy)
    SCRAPE_ZONAPROP_ONLY: bool = False   # test mode: only fan out ZonaProp, skip ML + agencies
    SCRAPE_GOOGLEMAPS_ONLY: bool = False  # test mode: agencies-only — skip portal + Instagram scrapers
    MAX_WEBSITE_URLS: int = 0            # 0 = NO CAP: scrape every selected agency/curated website
    # ── Fase 2: fan-out de inmobiliarias ──────────────────────────────────────
    # Cuántos sitios de inmobiliarias se scrapean EN PARALELO. Sin tope, una
    # búsqueda con 260 inmobiliarias tildadas abría ~1500 requests HTTP de una
    # (cada sitio son 1 home + hasta 5 sub-páginas) y el proceso se quedaba sin
    # sockets antes de terminar. El tope NO recorta resultados: sólo pone los
    # sitios en fila.
    WEBSITE_SCRAPE_CONCURRENCY: int = 12
    # Lo mismo para Instagram, que había quedado afuera de esa lección. Cada
    # perfil es un RUN DE APIFY que pollea hasta 300 s, y `route_after_review`
    # emite uno por inmobiliaria con handle: con 390 agencias eran 390 runs
    # simultáneos y la búsqueda parecía colgada esperándolos a todos.
    # Más bajo que el de sitios web porque acá cada unidad es un actor pago,
    # no un GET. `0` NO significa "sin tope": se lee como 1.
    INSTAGRAM_SCRAPE_CONCURRENCY: int = 6
    # Los sitios de inmobiliarias salen por el MISMO proxy residencial que los
    # portales (`SCRAPER_PROXY_URL`) y con UA de browser real. Antes iban con
    # `PropSearchBot/1.0` y salida directa: desde Railway (datacenter) eso es
    # un 403 o un HTML vacío en la mayoría de los sitios, y la búsqueda volvía
    # sin una sola propiedad sin decir por qué.
    #
    # Renderizar galerías con Chromium POR SITIO era lo que colgaba y lo que
    # gastaba: un Chromium por inmobiliaria, hasta 6 páginas con
    # `wait_until='networkidle'` (25 s cada una) y TODAS las imágenes bajadas
    # por el proxio residencial, que se factura por GB. Con 260 inmobiliarias
    # eran 260 Chromiums y decenas de GB. Las fotos ya salen del HTML
    # (`og:image` + `<img>`) y las fichas que quedan cortas las recupera
    # `harvest_page_images`, que rinde con presupuesto acotado.
    WEBSITE_RENDER_GALLERIES: bool = False
    # Los sitios de INMOBILIARIAS por el Website Content Crawler de Apify en vez
    # de httpx directo. Los portales NO se tocan: siguen por su camino directo.
    #
    # Por qué existe: la mayoría de estos sitios es JS-renderizada y a httpx le
    # contesta un cascarón vacío — sin texto y sin fotos. Apify pone el
    # navegador; la limpieza y las imágenes las seguimos haciendo nosotros
    # sobre el HTML que devuelve (ver `_scrape_website_apify`).
    #
    # CUESTA: el actor es pay-per-usage (USD 0.25/CU; ~USD 0.5-5 por cada 1.000
    # páginas con navegador). Un run POR SITIO — con 552 inmobiliarias y
    # `WEBSITE_APIFY_MAX_PAGES` páginas cada uno, el gasto es de otro orden que
    # el camino directo. `APIFY_MAX_USD_PER_SEARCH` lo corta: con el tope en 1
    # USD sólo alcanza para las primeras inmobiliarias y el resto se rechaza.
    WEBSITE_USE_APIFY: bool = False
    # Medido sobre sitios reales de La Plata (2026-09-02): con 5 páginas por
    # sitio, Dacal pasó de 28 caracteres a 14.970 y Keymex de 180 a 28.068 —
    # 3 a 5 páginas útiles cada uno. Las 15 del camino viejo triplicaban el
    # gasto sin traer nada que el LLM fuera a leer.
    WEBSITE_APIFY_MAX_PAGES: int = 5     # páginas por sitio; PAGO por página
    # Cuántas fichas se visitan para traerles la galería. Estaba clavado en 30
    # dentro del nodo: una búsqueda que devuelve 300 propiedades le buscaba
    # fotos a 30 y las otras 270 salían sin una sola imagen — que es como se
    # veían la mayoría de los resultados.
    #
    # Esto NO gasta Apify ni tokens: es un GET por ficha con `httpx` (5 en
    # paralelo) por el proxy residencial, que se factura por GB. Es la plata
    # más barata del pipeline, pero no es gratis — de ahí que sea un knob.
    # `0` = sin tope.
    FICHA_IMAGE_HARVEST_MAX: int = 150
    # Segundos por request a un sitio de inmobiliaria. Por proxy residencial
    # una home tarda más que directo, pero un sitio muerto no puede comerse
    # minutos: son `1 + WEBSITE_MAX_SUBPAGES` requests por sitio.
    WEBSITE_HTTP_TIMEOUT: float = 20.0
    WEBSITE_MAX_SUBPAGES: int = 5
    TOKKO_MAX_PAGES: int = 0  # 0 = walk the registered agency's entire filtered listing
    AGENCY_MAX_PAGES: int = 0  # 0 = walk the full listing for other structured agencies
    # Llamadas de extracción al LLM en paralelo. El bucle era SECUENCIAL: 1500
    # páginas × ~4 s = más de una hora con el stream abierto, que es lo que
    # terminaba muriendo. 8 en paralelo lo bajan a minutos.
    WEBSITE_EXTRACT_CONCURRENCY: int = 8
    # Segundos máximos por llamada de extracción: una que se cuelga no puede
    # frenar la búsqueda entera.
    WEBSITE_EXTRACT_TIMEOUT: float = 90.0
    # Cada cuántos segundos de silencio el stream manda un frame de keepalive.
    # Railway/Vercel cortan una conexión ociosa y el cliente lo ve como "error".
    SSE_KEEPALIVE_SECONDS: float = 15.0
    LOG_LEVEL: str = 'INFO'              # `app.*` logger level — INFO surfaces the scrape funnels
    # ── Portal paging depth ───────────────────────────────────────────────────
    # `0` means NO CAP on every source below: page until the portal itself runs
    # out (totalPages / an empty page / a short page / a page with nothing new).
    # These used to ship with low defaults, which is why a search topped out at
    # exactly 100 RE/MAX items (5 pages × 20) — a self-imposed ceiling, never a
    # portal constraint. Set a positive value to re-cap a source (cost/latency).
    # ZonaProp se lee DIRECTO (HTML + __PRELOADED_STATE__ vía SCRAPER_PROXY_URL).
    # `true` devuelve la fuente al actor de Apify `crawlerbros/zonaprop-scraper`,
    # que quedó intacto: su browser de Playwright crashea enriqueciendo fichas
    # y eso le trunca la paginación ("Reached last page (1)"), pero sirve como
    # marcha atrás si el scraping directo se rompe.
    ZONAPROP_USE_APIFY: bool = False
    # Avisos por búsqueda de ZonaProp (30 por página → ~27 páginas). El costo ya
    # no son runs pagos de Apify sino ancho de banda del proxy residencial y,
    # sobre todo, TIEMPO: ~1.3 MB y ~4 s por página, medido en producción. Sin
    # tope, una búsqueda de La Plata son 67 páginas ≈ 87 MB y 4½ minutos sólo
    # de este portal, en paralelo con los otros seis. 0 = sin tope.
    ZONAPROP_MAX_RESULTS: int = 800
    # Argenprop se pide DIRECTO por httpx con UA de browser, y el actor de
    # Apify quedó como marcha atrás — misma inversión que ZonaProp, por el
    # mismo motivo: el camino barato mide mejor. Medido 2026-09-18, el actor
    # come captcha en 10 de 10 páginas (HTTP 405 + "Human Verification") porque
    # Argenprop rechaza la IP de datacenter de Apify, así que cada búsqueda
    # pagaba ~US$0.0066 por un run inservible y después hacía el fetch directo
    # igual. El mismo pedido con UA de browser trae 673 KB de listado real.
    #
    # `true` vuelve a poner el actor primero: el bloqueo depende de la IP de
    # SALIDA, así que en otro deploy puede quemarse el directo antes.
    ARGENPROP_USE_APIFY: bool = False
    ARGENPROP_MAX_PAGES: int = 0         # 0 = the robots.txt ceiling (Allow: pagina-1..pagina-10)
    REMAX_MAX_PAGES: int = 0             # pages per RE/MAX search (API serves 3300+; verified live)
    REMAX_PAGE_SIZE: int = 200           # items per RE/MAX API page — 200 is the max the API honours
    REMAX_UNLOCATED_MAX_PAGES: int = 15  # ceiling ONLY for the nationwide fallback (zona unresolved)
    # La API de RE/MAX está detrás de un AWS WAF que corta a todo lo que no sea
    # un browser real desde IP residencial (medido 2026-12-16). `true` la
    # consulta con fetch() dentro de www.remax.com.ar, en un browser de Apify
    # con proxy residencial AR: ~USD 0,01-0,03 por corrida. `false` = httpx
    # directo, que hoy recibe 403.
    REMAX_USE_APIFY: bool = True
    REMAX_APIFY_ACTOR: str = 'apify~playwright-scraper'
    MERCADOLIBRE_MAX_PAGES: int = 0      # páginas por búsqueda de MercadoLibre (48 tarjetas c/u, ~2 MB por página vía proxy residencial). 0 = sin tope.
    INMOBUSQUEDA_MAX_PAGES: int = 0      # pages per InmoBusqueda search (15 items each)
    MUDAFY_MAX_PAGES: int = 0            # pages per Mudafy search (25 items each)
    CENTURY21_MAX_PAGES: int = 0         # 0 = hasta el techo del portal (`/pagina_16` rechaza; 15 × 100 avisos)
    # `0` = NO CAP on both actors below: the input key is OMITTED so the actor
    # runs to its own exhaustion. These are PAID per result — a positive value
    # re-caps the spend per zona/profile.
    #
    # El cap de Google Maps es un TOPE DE GASTO expresado en la única unidad que
    # el actor entiende. `compass/crawler-google-places` cobra USD 1.50 / 1.000
    # lugares (pay-per-event; verificado en apify.com/compass/crawler-google-places
    # el 2026-09-01), o sea USD 0.0015 por lugar:
    #
    #     200 lugares x 0.0015 = USD 0.30 por zona
    #
    # En `0` una zona grande fijaba el gasto por su cuenta y nosotros nos
    # enterábamos al cerrar el job. Los 200 dejan los otros ~0.70 del
    # presupuesto de la búsqueda para los runs de Instagram, que vienen después
    # y son uno POR inmobiliaria: el que se queda sin nafta ahí es el track
    # entero, no una rama.
    GOOGLEMAPS_MAX_PLACES: int = 200     # places per zona in agency discovery; PAID per place (~USD 0.30)
    # Techo de gasto de TODA la búsqueda, sumando los dos actores. El cap de
    # arriba acota un run; éste acota el total, que es lo que aparece en la
    # factura: el track abre un run de Instagram POR inmobiliaria con handle, y
    # ahí el número de runs lo pone la zona, no nosotros.
    #
    # Es un tope BLANDO: se consulta ANTES de arrancar cada run y no arranca
    # ninguno nuevo una vez alcanzado, pero un run ya en vuelo termina. O sea
    # que el total puede pasarse por lo que cueste ese run. Frenar en seco
    # exigiría abortarlo en Apify y leer el dataset parcial.
    # `0` = sin tope, misma convención que el resto de los knobs.
    APIFY_MAX_USD_PER_SEARCH: float = 1.0
    # Techo de tokens de Anthropic por búsqueda, hermano del de arriba. El loop
    # de extracción corre UNA llamada a Haiku por página y el fan-in trae ~1500:
    # medido en producción, una búsqueda venía costando ~USD 4 sin que nadie
    # hubiera elegido ese número — lo elegía el tamaño de la zona.
    #
    # También BLANDO: se consulta antes de cada llamada, las que ya están en
    # vuelo terminan. Lo extraído hasta el corte no se pierde, porque cada
    # página se persiste apenas sale.
    # `0` = sin tope.
    LLM_MAX_USD_PER_SEARCH: float = 1.0
    INSTAGRAM_RESULTS_LIMIT: int = 0     # posts per agency profile; PAID per post
    AGENCY_CACHE_TTL_DAYS: int = 30      # reuse cached agencies per zona within N days (skip paid Google Maps actor)
    # MercadoLibre bloquea por IP de DATACENTER y lo hace con un 200: misma URL
    # y mismos headers devuelven 1.98 MB de listado desde una IP residencial y
    # 39 KB de /gz/account-verification desde una de datacenter (medido en vivo,
    # 2026-08-20). Railway sale por datacenter, así que producción reportaba
    # `0 propiedades` en TODA búsqueda mientras local traía 96.
    # Formato Apify: http://groups-RESIDENTIAL:<proxy_password>@proxy.apify.com:8000
    # (la password del proxy NO es el APIFY_API_TOKEN — está en Apify → Proxy).
    # Vacío = salida directa, que es lo correcto en local: el tráfico residencial
    # se factura por GB y una página de ML pesa ~2 MB.
    SCRAPER_PROXY_URL: str = ""
    ALLOWED_ORIGINS: str = "http://localhost:3000"

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


settings = Settings()  # type: ignore[call-arg]
