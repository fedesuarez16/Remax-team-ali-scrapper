'use client'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Agency, ReviewManualSource } from '@/components/chat/AgencySelector'
import type { SourceSelection } from '@/lib/sources'
import type { ApifyCostBreakdown } from '@/lib/apifyCost'

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

export type Property = {
  id?: string
  titulo: string | null; descripcion: string | null; direccion: string; precio: number | null; moneda: 'USD' | 'ARS'
  tipo_operacion: string; tipo_propiedad: string; ambientes: number | null
  banos: number | null; cocheras: number | null; piso: number | null; expensas: number | null
  m2_total: number | null; antiguedad: number | null; amenities: string[]
  m2_cubiertos?: number | null; dormitorios?: number | null
  /** Cuándo entró a la base: el "Hace X horas" de la tarjeta. */
  created_at?: string | null
  destacados?: { label: string; value: string }[]
  imagenes: string[]; fuente: string; url_origen: string | null
  confianza_extraccion: number
  match_score?: number | null; match_reasons?: string[]
  matches_criteria?: boolean
  /** Sólo en resultados de un job con radio/zona: true dentro, false fuera, null sin ubicar. */
  in_polygon?: boolean | null
  lat?: number | null; lng?: number | null
  /** Instante en que se preparó/envió al cliente. null = todavía no enviada. */
  enviada_at?: string | null
  /** Email del agente del equipo a cuyo nombre se generó la Ficha Propio. */
  agente_email?: string | null
  /** Carpeta de la pestaña Ficha Propio (cliente, búsqueda…). null = sin carpeta. */
  ficha_folder_id?: string | null
}
export type SourceStatus = 'pending' | 'running' | 'done' | 'error'
/** `done`/`total` sólo vienen en las fuentes que trabajan sobre un universo
 * conocido — `inmobiliarias` (cuántos sitios de los seleccionados ya se
 * scrapearon) y `extraccion` (cuántas páginas ya se analizaron). El resto de
 * los portales no sabe su total de antemano y los deja en undefined. */
export type SourceProgress = {
  status: SourceStatus; count: number; message: string
  done?: number; total?: number
}
export type ProgressMap = Record<string, SourceProgress>

export type Message =
  | { id: string; type: 'user'; text: string }
  | { id: string; type: 'agent'; text: string }
  | { id: string; type: 'progress'; progress: ProgressMap; matchedCount: number; totalCount: number }
  | {
      id: string; type: 'done'; jobId: string; matchedCount: number; totalCount: number
      // Lo que la búsqueda gastó en Apify, tal cual lo reporta el `done` del
      // backend. `0` = salió gratis (caché o fuentes directas); `null` =
      // desconocido (backend anterior a este campo) y no se muestra.
      apifyCostUsd: number | null; apifyCostBreakdown: ApifyCostBreakdown | null
      /** La búsqueda se detuvo a pedido del usuario. Los resultados son los que
       * había hasta ese momento — completos hasta donde llegó, no parciales por
       * una falla. Cambia el copy, no el camino: una búsqueda detenida cierra
       * por `done` como cualquier otra. */
      cancelled?: boolean
    }
  | {
      id: string; type: 'agencies'; agencies: Agency[]
      /** Inmobiliarias cargadas a mano en Fuentes que entran en esta búsqueda.
       * Se muestran junto a las descubiertas para que el operador vea (y pueda
       * destildar) TODO lo que se va a scrapear, no solo lo de Google Maps. */
      manualSources: ReviewManualSource[]
      /** USD estimados por inmobiliaria, del backend. `null` = backend viejo. */
      usdPorSitio: number | null
      message: string; jobId: string
    }

export const INITIAL_SOURCES = ['zonaprop', 'mercadolibre', 'googlemaps']

/** Lo que viene en el evento `done` del backend (SSE y resume comparten forma). */
type DonePayload = {
  job_id?: string
  apify_cost_usd?: number | null
  apify_cost_breakdown?: ApifyCostBreakdown | null
  cancelled?: boolean
}

export function useSSEStream() {
  const [messages, setMessages] = useState<Message[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  const [lastJobId, setLastJobId] = useState<string | null>(null)
  const esRef = useRef<EventSource | null>(null)
  const progressMsgId = useRef<string | null>(null)
  const matchedCountRef = useRef(0)
  const totalCountRef = useRef(0)
  // El job que está corriendo AHORA. `lastJobId` no sirve para esto: se setea
  // recién en el `done`, y detener sólo tiene sentido antes de que eso pase.
  const runningJobId = useRef<string | null>(null)

  const close = useCallback(() => {
    esRef.current?.close(); esRef.current = null; setIsStreaming(false)
  }, [])

  useEffect(() => () => close(), [close])

  const upsertProgress = useCallback((
    source: string, status: SourceStatus, count: number, message: string,
    done?: number, total?: number,
  ) => {
    setMessages((prev) => prev.map((m) =>
      m.id === progressMsgId.current && m.type === 'progress'
        ? { ...m, progress: { ...m.progress, [source]: { status, count, message, done, total } } }
        : m
    ))
  }, [])

  const addMatched = useCallback((count: number, total?: number) => {
    matchedCountRef.current += count
    totalCountRef.current += total ?? count
    setMessages((prev) => prev.map((m) =>
      m.id === progressMsgId.current && m.type === 'progress'
        ? { ...m, matchedCount: matchedCountRef.current, totalCount: totalCountRef.current }
        : m
    ))
  }, [])

  // Un solo armador para los dos caminos (EventSource y resume-por-fetch): el
  // costo tiene que llegar igual por ambos o el operador ve un número distinto
  // según haya elegido inmobiliarias o no.
  const doneMessage = useCallback((jobId: string, d: DonePayload): Message => ({
    id: crypto.randomUUID(),
    type: 'done',
    jobId,
    matchedCount: matchedCountRef.current,
    totalCount: totalCountRef.current,
    // El backend manda 0 explícito cuando la búsqueda salió gratis; `null`
    // queda para "el campo no vino" y ahí no se muestra nada.
    apifyCostUsd: typeof d.apify_cost_usd === 'number' ? d.apify_cost_usd : null,
    apifyCostBreakdown: d.apify_cost_breakdown ?? null,
    cancelled: d.cancelled === true,
  }), [])

  /** Detiene la búsqueda en curso y conserva lo encontrado hasta acá.
   *
   * No cierra el stream: el backend contesta el corte por el MISMO stream con
   * un `done` que trae `cancelled: true`, y ese camino ya sabe armar el
   * mensaje final y traer las propiedades. Cerrarlo desde acá sería quedarse
   * sin el costo de la búsqueda y sin el conteo final.
   *
   * Las propiedades ya están en la base — se persisten a medida que se
   * extraen — así que detener no descarta nada de lo scrapeado.
   */
  const stopScraping = useCallback(async () => {
    const jobId = runningJobId.current
    if (!jobId) return
    try {
      await fetch(`${API}/api/v1/scraping/${jobId}/cancel`, { method: 'POST' })
    } catch {
      // El backend puede haber cerrado ya. Si el stream no contesta, el
      // `finally` del lector y el `close()` del EventSource igual bajan
      // `isStreaming` — el usuario no queda con un botón muerto.
      close()
    }
  }, [close])

  const openSSE = useCallback((url: string) => {
    const es = new EventSource(url)
    esRef.current = es

    es.addEventListener('progress', (e) => {
      const d = JSON.parse((e as MessageEvent).data)
      upsertProgress(d.source, d.status, d.count, d.message, d.done, d.total)
    })

    es.addEventListener('property_batch', (e) => {
      const d = JSON.parse((e as MessageEvent).data)
      addMatched(d.count, d.total)
    })

    es.addEventListener('agencies_review', (e) => {
      const d = JSON.parse((e as MessageEvent).data)
      const jobId = url.match(/scraping\/([^/]+)\//)?.[1] ?? ''
      setMessages((p) => [...p, {
        id: crypto.randomUUID(),
        type: 'agencies',
        agencies: d.agencies,
        // Un backend anterior a este campo no lo manda: `[]` deja la tarjeta
        // igual que antes en vez de romper el render.
        manualSources: d.manual_sources ?? [],
        usdPorSitio: typeof d.usd_por_sitio === 'number' ? d.usd_por_sitio : null,
        message: d.message,
        jobId,
      }])
      // Stream pauses here (interrupt) — close the SSE, user will resume manually
      es.close(); esRef.current = null
      setIsStreaming(false)
    })

    es.addEventListener('clarification', (e) => {
      const d = JSON.parse((e as MessageEvent).data)
      setMessages((p) => [...p, { id: crypto.randomUUID(), type: 'agent', text: d.message }])
      close()
    })

    es.addEventListener('done', (e) => {
      const me = e as MessageEvent
      let jobId = url.match(/scraping\/([^/]+)\//)?.[1] ?? ''
      let d: DonePayload = {}
      if (me.data) {
        try {
          d = JSON.parse(me.data)
          if (d.job_id) jobId = d.job_id
        } catch { /* ignore */ }
      }
      setLastJobId(jobId)
      setMessages((p) => [...p, doneMessage(jobId, d)])
      close()
    })

    // `error` en un EventSource son DOS cosas distintas y antes se trataban
    // igual, cerrando el stream en ambos casos:
    //
    // 1. sin `data` → falla de transporte (la conexión se cortó). Ahí cerrar es
    //    correcto: si no, EventSource reconecta solo y en loop.
    // 2. con `data` → un `event: error` que mandó el backend. Y esos vienen
    //    casi siempre con `recoverable: true`: es UN portal o UNA inmobiliaria
    //    que falló, con la búsqueda viva y el resto de las fuentes todavía
    //    corriendo del otro lado.
    //
    // Cerrar en el caso 2 era el bug: un portal con captcha colgaba el
    // teléfono y el usuario se quedaba sin los resultados de los otros seis,
    // sin `done`, sin conteo final y sin el costo — mientras el backend seguía
    // scrapeando y guardando en la base. La búsqueda no se detenía: dejábamos
    // de escucharla.
    //
    // El default es SEGUIR: el backend usa el mismo criterio
    // (`data.get('recoverable', True)`), y sólo su error terminal manda
    // `recoverable: false` explícito.
    es.addEventListener('error', (e) => {
      const me = e as MessageEvent
      if (!me.data) { close(); return }
      let d: { message?: string; recoverable?: boolean } = {}
      try { d = JSON.parse(me.data) } catch { close(); return }
      // Un error recuperable es una fuente caída: se omite en silencio, la
      // búsqueda sigue con el resto. Sólo el terminal llega al usuario.
      if (d.recoverable !== false) return
      setMessages((p) => [...p, {
        id: crypto.randomUUID(), type: 'agent', text: `Error: ${d.message}`,
      }])
      close()
    })

    return es
  }, [close, upsertProgress, addMatched, doneMessage])

  const startScraping = useCallback(async (
    query: string,
    polygon?: [number, number][],
    localidades?: string[],
    // Where to scrape, picked before submit. Omitted → backend default
    // (every portal + all inmobiliarias), i.e. the pre-selector behaviour.
    sourceSelection?: SourceSelection,
    // Ids from the barrios cerrados catalogue. Present → the backend searches
    // these gated communities instead of the zona named in `query`.
    barriosCerrados?: string[]
  ) => {
    setMessages((p) => [...p, { id: crypto.randomUUID(), type: 'user', text: query }])
    setIsStreaming(true)
    setLastJobId(null)
    matchedCountRef.current = 0
    totalCountRef.current = 0

    let jobId: string
    try {
      const res = await fetch(`${API}/api/v1/scraping/start`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query,
          ...(polygon ? { polygon } : {}),
          ...(localidades && localidades.length > 0 ? { localidades } : {}),
          ...(sourceSelection ? { source_selection: sourceSelection } : {}),
          ...(barriosCerrados && barriosCerrados.length > 0
            ? { barrios_cerrados: barriosCerrados }
            : {}),
        }),
      })
      const data = await res.json()
      if (!res.ok || !data.job_id) {
        // 400 = the source selection can't produce a search (e.g. no track
        // enabled). Surface the backend's reason instead of hanging on a
        // stream that will never open.
        setMessages((p) => [...p, {
          id: crypto.randomUUID(), type: 'agent',
          text: data?.detail ?? 'No se pudo iniciar la búsqueda.',
        }])
        setIsStreaming(false)
        return
      }
      jobId = data.job_id
      runningJobId.current = jobId
    } catch { setIsStreaming(false); return }

    const pid = crypto.randomUUID()
    progressMsgId.current = pid
    const initial: ProgressMap = Object.fromEntries(
      INITIAL_SOURCES.map((s) => [s, { status: 'pending' as SourceStatus, count: 0, message: '' }])
    )
    setMessages((p) => [...p, { id: pid, type: 'progress', progress: initial, matchedCount: 0, totalCount: 0 }])
    openSSE(`${API}/api/v1/scraping/${jobId}/stream?query=${encodeURIComponent(query)}`)
  }, [openSSE])

  const resumeScraping = useCallback(async (
    jobId: string,
    selectedAgencyIds: string[],
    // Omitido = el cliente nunca mostró las inmobiliarias cargadas a mano, así
    // que el backend las incluye todas. `[]` es "las destildó a todas".
    selectedManualSourceIds?: string[]
  ) => {
    setIsStreaming(true)
    // La fase 2 es la larga — el fan-out de inmobiliarias — o sea justo donde
    // el botón de detener hace falta. Sin esto, resumir dejaba el botón sin
    // job al que apuntar.
    runningJobId.current = jobId

    // Burbuja NUEVA, abajo de la tarjeta de inmobiliarias.
    //
    // Antes el resume seguía actualizando la burbuja de la fase 1, que quedó
    // ARRIBA del selector de inmobiliarias. El usuario tildaba 260, apretaba
    // Continuar, y se quedaba mirando la tarjeta con el spinner "Procesando..."
    // mientras la barra avanzaba fuera de pantalla, scrolleada hacia arriba:
    // desde su lugar, la búsqueda no mostraba absolutamente nada.
    const pid = crypto.randomUUID()
    progressMsgId.current = pid
    setMessages((p) => [...p, {
      id: pid, type: 'progress',
      progress: {
        inmobiliarias: { status: 'running', count: 0, message: 'Preparando inmobiliarias...' },
      },
      matchedCount: matchedCountRef.current,
      totalCount: totalCountRef.current,
    }])

    // POST /resume returns a StreamingResponse — consume it with fetch
    let resp: Response
    try {
      resp = await fetch(`${API}/api/v1/scraping/${jobId}/resume`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          selected_agency_ids: selectedAgencyIds,
          ...(selectedManualSourceIds ? { selected_manual_source_ids: selectedManualSourceIds } : {}),
        }),
      })
    } catch { setIsStreaming(false); return }

    if (!resp.body) { setIsStreaming(false); return }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''

    const processLine = (line: string) => {
      if (!line.startsWith('data:')) return
      try {
        const d = JSON.parse(line.slice(5).trim())
        if (d.event === 'progress') upsertProgress(d.source, d.status, d.count, d.message, d.done, d.total)
        else if (d.event === 'property_batch')
          addMatched(d.count, d.total)
        else if (d.event === 'agent_message')
          setMessages((p) => [...p, { id: crypto.randomUUID(), type: 'agent', text: d.message }])
        else if (d.event === 'done') {
          const resolvedJobId = d.job_id ?? jobId
          setLastJobId(resolvedJobId)
          setMessages((p) => [...p, doneMessage(resolvedJobId, d)])
          setIsStreaming(false)
        } else if (d.event === 'error' && d.recoverable === false)
          setMessages((p) => [...p, { id: crypto.randomUUID(), type: 'agent', text: `Error: ${d.message}` }])
      } catch { /* ignore parse errors */ }
    }

    try {
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() ?? ''
        lines.forEach(processLine)
      }
    } finally {
      setIsStreaming(false)
    }
  }, [upsertProgress, addMatched, doneMessage])

  return { messages, isStreaming, lastJobId, startScraping, resumeScraping, stopScraping }
}
