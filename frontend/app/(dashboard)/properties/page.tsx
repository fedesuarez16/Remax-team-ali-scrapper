'use client'
import { Suspense, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import dynamic from 'next/dynamic'
import { useSearchParams } from 'next/navigation'
import { Check, ChevronLeft, ChevronRight, Database, Loader2, MapPinOff, RefreshCw } from 'lucide-react'
import { PropertyCard } from '@/components/chat/PropertyCard'
import { EnviarFichasBar } from '@/components/properties/EnviarFichasBar'
import type { Property } from '@/hooks/useSSEStream'
import { estaUbicada } from '@/lib/geo'
import type { Indicadores, PropertyConIndicadores } from '@/lib/indicadores'
import { sortVentaFirst } from '@/lib/operacion'
import { EMPTY_FILTER, FilterBar, matchesFilter, type Filter } from '@/lib/propertyFilters'
import { cn } from '@/lib/utils'

const keyFor = (p: Property, i: number) => p.id ?? String(i)

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

const PAGE_SIZE = 50

/** El mapa sólo existe en pantallas `lg` o más: en mobile se come media
 *  pantalla y la lista queda apretada. Se lee en JS (no con `hidden lg:block`)
 *  para no montar Leaflet ni atar el click de la card a un mapa invisible. */
const DESKTOP = '(min-width: 1024px)'
const subscribeDesktop = (cb: () => void) => {
  const mq = window.matchMedia(DESKTOP)
  mq.addEventListener('change', cb)
  return () => mq.removeEventListener('change', cb)
}
const useEsDesktop = () =>
  useSyncExternalStore(subscribeDesktop, () => window.matchMedia(DESKTOP).matches, () => false)

// Leaflet toca `window` al cargar el módulo: sólo cliente.
const ResultsMap = dynamic(() => import('@/components/map/ResultsMap'), {
  ssr: false,
  loading: () => (
    <div className="flex h-full items-center justify-center">
      <Loader2 className="size-6 animate-spin text-muted-foreground" />
    </div>
  ),
})

function PropertiesPage() {
  const searchParams = useSearchParams()
  const jobId = searchParams.get('job_id')

  const [properties, setProperties] = useState<PropertyConIndicadores[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<Filter>(EMPTY_FILTER)
  // Radio o zona del job ("zona 48 y 1" → círculo de 600 m): manda sobre la lista.
  const [polygon, setPolygon] = useState<[number, number][] | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())

  // Propiedad resaltada en lista + mapa. NO es lo mismo que `selected` (la
  // selección múltiple para fichas): esta es una sola y sólo sirve para ubicar.
  const [activeId, setActiveId] = useState<string | null>(null)
  // De dónde vino la última activación: si vino del mapa hay que traer la
  // tarjeta a la vista; si vino de la lista, el usuario ya la está mirando.
  const activeFrom = useRef<'map' | 'list'>('list')
  const cardRefs = useRef(new Map<string, HTMLDivElement>())
  const [fueraOpen, setFueraOpen] = useState(false)

  const toggle = (key: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })

  // Base list is already filtered server-side; job results arrive unfiltered
  // (full `properties(*)` for one job) so we narrow them client-side here.
  const shown = jobId ? properties.filter((p) => matchesFilter(p, filter)) : properties

  const enviadasCount = shown.filter((p) => p.enviada_at).length

  // Lo que el backend marcó como fuera de criterio (otra zona, precio fuera de
  // rango) baja a un desplegable cerrado. No se descarta: una dirección que el
  // LLM leyó sin ciudad puede haber caído acá siendo de la zona, y perderla
  // sería peor que mostrarla escondida.
  //
  // El índice original viaja con cada propiedad porque `keyFor(p, i)` lo usa
  // para la selección: reindexar cada grupo desde cero haría que tildar una de
  // arriba tildara otra de abajo.
  const conIndice = shown.map((p, i) => ({ p, i }))
  // Con radio, lo que quedó afuera (o no se pudo ubicar) también baja al
  // desplegable: el usuario pidió "cerca de 48 y 1", no todo el casco.
  const enCriterio = (p: Property) => p.matches_criteria !== false && (!polygon || p.in_polygon === true)
  const coinciden = conIndice.filter(({ p }) => enCriterio(p))
  const fuera = conIndice.filter(({ p }) => !enCriterio(p))

  // Con radio, el mapa se queda con las de adentro: si no, encuadra hasta Mar del Plata.
  const ubicadas = (polygon ? coinciden.map(({ p }) => p) : shown).filter(estaUbicada)
  const esDesktop = useEsDesktop()
  const showMap = esDesktop && !error && ubicadas.length > 0

  const selectFromList = (id: string) => {
    activeFrom.current = 'list'
    setActiveId(id)
  }

  const selectFromMap = (id: string) => {
    activeFrom.current = 'map'
    setActiveId(id)
    // Si la propiedad está en el desplegable "fuera de criterios", abrirlo:
    // si no, la tarjeta a la que hay que scrollear no existe en pantalla.
    if (fuera.some(({ p }) => p.id === id)) setFueraOpen(true)
  }

  useEffect(() => {
    if (!activeId || activeFrom.current !== 'map') return
    cardRefs.current.get(activeId)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [activeId, fueraOpen])

  /** Una tarjeta del listado. Vive acá porque las dos secciones — las que
   *  coinciden y el desplegable — muestran exactamente la misma tarjeta, y
   *  duplicar el JSX garantizaba que una de las dos se quedara sin el
   *  checkbox o sin el botón del mapa. */
  const setIndicadores = (id: string, indicadores: Indicadores) =>
    setProperties((prev) =>
      prev.map((x) =>
        x.id === id
          ? {
              ...x,
              indicadores,
              // `enviada` vive en enviada_at: mantener el banner en sincronía.
              enviada_at: indicadores.enviada ? (x.enviada_at ?? new Date().toISOString()) : null,
            }
          : x
      )
    )

  const renderCard = (p: PropertyConIndicadores, i: number) => {
    const key = keyFor(p, i)
    const isSel = selected.has(key)
    // Sin mapa (mobile) no hay nada que marcar: la card abre la publicación.
    const ubicada = showMap && estaUbicada(p)
    const isActive = ubicada && p.id === activeId
    return (
      <div
        key={key}
        ref={(el) => {
          if (!p.id) return
          if (el) cardRefs.current.set(p.id, el)
          else cardRefs.current.delete(p.id)
        }}
        className={cn(
          'relative scroll-m-4 rounded-2xl transition',
          isActive && !isSel && 'ring-2 ring-blue-600 ring-offset-2 ring-offset-background'
        )}
      >
        {showMap && !ubicada && (
          <span
            title="Sin ubicación: no aparece en el mapa"
            className="absolute right-3 top-12 z-20 flex size-6 items-center justify-center rounded-md border border-border bg-background/90 text-muted-foreground backdrop-blur-sm"
          >
            <MapPinOff className="size-3.5" />
          </span>
        )}
        <PropertyCard
          p={p}
          onSelect={ubicada ? () => selectFromList(p.id!) : undefined}
          onIndicadoresChange={p.id ? (next) => setIndicadores(p.id!, next) : undefined}
          selected={isSel}
          onToggleSelect={() => toggle(key)}
          onDeleted={(id) => onDeleted([id])}
        />
      </div>
    )
  }

  const allSelected =
    shown.length > 0 && shown.every((p, i) => selected.has(keyFor(p, i)))

  const toggleAll = () =>
    setSelected(allSelected ? new Set() : new Set(shown.map((p, i) => keyFor(p, i))))

  // Sólo las persistidas se pueden borrar: `keyFor` cae al índice cuando no hay id.
  const selectedIds = shown
    .filter((p, i) => selected.has(keyFor(p, i)))
    .map((p) => p.id)
    .filter((id): id is string => Boolean(id))

  const onDeleted = (removed: string[]) => {
    const gone = new Set(removed)
    setProperties((prev) => prev.filter((p) => !(p.id && gone.has(p.id))))
    setTotal((prev) => Math.max(0, prev - gone.size))
    setSelected(new Set())
  }

  // Propiedades marcadas, completas: las que la barra convierte en fichas.
  const seleccionadas = shown.filter((p, i) => selected.has(keyFor(p, i)))

  /** Refleja el envío en la grilla sin recargar: enviadas + perfil sellado. */
  const onEnviadas = (enviadas: string[], agenteEmail: string) => {
    const sent = new Set(enviadas)
    const marcadas = new Set(seleccionadas.map((p) => p.id).filter(Boolean) as string[])
    const stamp = new Date().toISOString()
    setProperties((prev) =>
      prev.map((p) =>
        p.id && marcadas.has(p.id)
          ? { ...p, agente_email: agenteEmail, ...(sent.has(p.id) ? { enviada_at: stamp } : {}) }
          : p
      )
    )
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  const load = async (targetPage = page) => {
    setLoading(true)
    setError(null)
    try {
      let url: string
      if (jobId) {
        url = `${API}/api/v1/scraping/${encodeURIComponent(jobId)}/properties`
      } else {
        const params = new URLSearchParams({
          limit: String(PAGE_SIZE),
          offset: String(targetPage * PAGE_SIZE),
        })
        for (const [key, value] of Object.entries(filter)) {
          if (value.trim()) params.set(key, value.trim())
        }
        url = `${API}/api/v1/properties?${params}`
      }
      const res = await fetch(url)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      if (data.error) throw new Error(data.error)
      setProperties(sortVentaFirst<Property>(data.properties ?? []))
      setPolygon(jobId && Array.isArray(data.polygon) && data.polygon.length >= 3 ? data.polygon : null)
      setTotal(data.total ?? 0)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Error desconocido')
      setProperties([])
    } finally {
      setLoading(false)
    }
  }

  const goToPage = (p: number) => {
    setPage(p)
    void load(p)
  }

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial al montar; reescribirlo cambia el comportamiento de esta pantalla
    setPage(0)
    setSelected(new Set())
    setActiveId(null)
    // Debounced so typing in the free-text/numeric filters doesn't fire a
    // request per keystroke.
    const t = setTimeout(() => void load(0), 350)
    return () => clearTimeout(t)
  }, [filter, jobId])

  return (
    <div className="flex h-full flex-col bg-background text-foreground">
      {/* Header */}
      <header className="border-b border-border px-6 py-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex size-8 items-center justify-center rounded-lg bg-foreground">
              <Database className="size-4 text-background" />
            </div>
            <div>
              <h1 className="text-sm font-semibold">
                {jobId ? 'Resultados de búsqueda' : 'Propiedades'}
              </h1>
              <p className="text-xs text-muted-foreground">
                {loading
                  ? 'Cargando...'
                  : `${polygon ? coinciden.length : jobId ? shown.length : total} propiedades${polygon ? ' en el radio' : ''}${
                      enviadasCount > 0 ? ` · ${enviadasCount} enviada${enviadasCount === 1 ? '' : 's'}` : ''
                    }`}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={toggleAll}
              disabled={loading || shown.length === 0}
              className="flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-muted disabled:opacity-50"
            >
              <Check className="size-3.5" />
              {allSelected ? 'Deseleccionar todo' : 'Seleccionar todo'}
            </button>
            <button
              onClick={() => load()}
              disabled={loading}
              className="flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-muted disabled:opacity-50"
            >
              <RefreshCw className={`size-3.5 ${loading ? 'animate-spin' : ''}`} />
              Actualizar
            </button>
          </div>
        </div>

        <div className="mt-4">
          <FilterBar filter={filter} onChange={setFilter} />
        </div>
      </header>

      {/* Content: listado | mapa en la misma pantalla. En mobile, sólo el listado. */}
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
      {showMap && (
        <div className="relative isolate order-2 w-[45%] shrink-0 border-l border-border">
          <ResultsMap propiedades={ubicadas} activeId={activeId} onSelect={selectFromMap} polygon={polygon} />
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6 lg:order-1">
        {loading && properties.length === 0 ? (
          <div className="flex h-full items-center justify-center">
            <Loader2 className="size-6 animate-spin text-muted-foreground" />
          </div>
        ) : error ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-center">
            <p className="text-sm text-foreground">No se pudieron cargar las propiedades</p>
            <p className="text-xs text-muted-foreground">{error}</p>
          </div>
        ) : shown.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
            <Database className="size-10 text-muted-foreground/40" />
            <div>
              <p className="text-sm font-medium text-foreground">
                {properties.length > 0
                  ? 'Ninguna propiedad coincide con los filtros'
                  : jobId
                    ? 'Esta búsqueda no tiene propiedades guardadas'
                    : 'Aún no hay propiedades guardadas'}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                {properties.length > 0
                  ? 'Ajustá o limpiá los filtros para ver más resultados.'
                  : jobId
                    ? 'Las propiedades se guardan al completarse la búsqueda.'
                    : 'Ejecutá una búsqueda en el chat para empezar a llenar la base.'}
              </p>
            </div>
          </div>
        ) : (
          <>
            <div className={cn('grid grid-cols-1 gap-4 sm:grid-cols-2', showMap ? '2xl:grid-cols-3' : 'lg:grid-cols-3 xl:grid-cols-4')}>
              {coinciden.map(({ p, i }) => renderCard(p, i))}
            </div>

            {/* Lo scrapeado que NO cumple los criterios (otra zona, precio fuera
                de rango). Se guarda y se muestra porque una dirección mal leída
                puede haberlo mandado acá por error — pero cerrado, para que no
                compita con lo que el usuario realmente pidió. */}
            {fuera.length > 0 && (
              <details
                open={fueraOpen}
                onToggle={(e) => setFueraOpen(e.currentTarget.open)}
                className="mt-6 rounded-2xl border border-border bg-card"
              >
                <summary className="cursor-pointer select-none px-4 py-3 text-sm font-medium text-foreground marker:text-muted-foreground">
                  Otras {fuera.length} {fuera.length === 1 ? 'propiedad encontrada' : 'propiedades encontradas'} fuera de tus criterios
                  <span className="ml-2 font-normal text-muted-foreground">
                    ({polygon ? 'fuera del radio, sin ubicación o fuera de rango' : 'otra zona o precio fuera de rango'})
                  </span>
                </summary>
                <div className={cn('grid grid-cols-1 gap-4 border-t border-border p-4 sm:grid-cols-2', showMap ? '2xl:grid-cols-3' : 'lg:grid-cols-3 xl:grid-cols-4')}>
                  {fuera.map(({ p, i }) => renderCard(p, i))}
                </div>
              </details>
            )}
          </>
        )}
      </div>
      </div>

      {/* Action bar — selección → borrar / enviar fichas (con paso de perfil) */}
      {selected.size > 0 && (
        <EnviarFichasBar
          seleccionadas={seleccionadas}
          ids={selectedIds}
          onClear={() => setSelected(new Set())}
          onDeleted={onDeleted}
          onEnviadas={onEnviadas}
        />
      )}

      {/* Pagination — only when not scoped to a job and there's more than one page */}
      {!jobId && !error && totalPages > 1 && (
        <div className="flex items-center justify-center gap-3 border-t border-border px-6 py-3">
          <button
            onClick={() => goToPage(page - 1)}
            disabled={page === 0 || loading}
            className="flex items-center gap-1 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-muted disabled:opacity-40"
          >
            <ChevronLeft className="size-3.5" />
            Anterior
          </button>

          <span className="text-xs text-muted-foreground">
            Página <span className="font-medium text-foreground">{page + 1}</span> de{' '}
            <span className="font-medium text-foreground">{totalPages}</span>
          </span>

          <button
            onClick={() => goToPage(page + 1)}
            disabled={page >= totalPages - 1 || loading}
            className="flex items-center gap-1 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-muted disabled:opacity-40"
          >
            Siguiente
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      )}
    </div>
  )
}

export default function PropertiesPageWrapper() {
  return (
    <Suspense fallback={null}>
      <PropertiesPage />
    </Suspense>
  )
}
