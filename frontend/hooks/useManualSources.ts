'use client'

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'
const SOURCES_URL = `${API}/api/v1/manual-sources`

export type ManualSource = {
  id: string
  nombre: string
  url: string
  activo: boolean
  scrapeSource: string | null
  /** The zona WE classified this source into. null = no zona bucket. */
  zona: string | null
  date: string
}

/** A zona that actually has inmobiliarias loaded — what the pre-search
 * "elegí la zona" step renders. */
export type SourceZona = {
  zona: string
  zona_norm: string
  count: number
}

type ManualSourceRow = {
  id: string
  nombre: string
  url: string
  activo: boolean
  scrape_source?: string | null
  zona?: string | null
  created_at: string
}

function mapRow(row: ManualSourceRow): ManualSource {
  return {
    id: row.id,
    nombre: row.nombre,
    url: row.url,
    activo: row.activo,
    scrapeSource: row.scrape_source ?? null,
    zona: row.zona ?? null,
    date: row.created_at,
  }
}

// Module-level subscribers set for same-tab live updates without Context
const subscribers = new Set<() => void>()

// Last known list, kept so a failed fetch degrades gracefully instead of
// wiping the tab (server is the source of truth, but a transient network
// error shouldn't blank the UI).
let lastKnown: ManualSource[] = []

function notify(): void {
  subscribers.forEach((fn) => fn())
}

async function fetchSources(): Promise<ManualSource[]> {
  try {
    const res = await fetch(SOURCES_URL)
    if (!res.ok) return lastKnown
    const data = await res.json()
    const rows = (data.sources ?? []) as ManualSourceRow[]
    lastKnown = rows.map(mapRow)
    return lastKnown
  } catch {
    // Backend unreachable — keep the last known list, never throw into the UI.
    return lastKnown
  }
}

/** Registers a source (agency/portal website) so future searches also
 * crawl it — see backend/app/graphs/extraction/nodes.py route_after_review.
 * `zona` is the manual classification: a search scoped to that zona will
 * only consult the sources filed under it.
 * Returns an error message on failure, or null on success. */
export async function addSource(nombre: string, url: string, zona?: string): Promise<string | null> {
  const trimmedNombre = nombre.trim()
  const trimmedUrl = url.trim()
  const trimmedZona = (zona ?? '').trim()
  if (!trimmedNombre || !trimmedUrl) return 'Completá nombre y URL'

  try {
    const res = await fetch(SOURCES_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        nombre: trimmedNombre,
        url: trimmedUrl,
        ...(trimmedZona ? { zona: trimmedZona } : {}),
      }),
    })
    const data = await res.json()
    if (data.error) return data.error as string
    notify()
    return null
  } catch {
    return 'No se pudo conectar con el servidor'
  }
}

/** Flips a source on/off. `activo=false` excludes it from every future search
 * (the scraper only reads active sources). Returns an error message or null. */
export async function toggleSource(id: string, activo: boolean): Promise<string | null> {
  try {
    const res = await fetch(`${SOURCES_URL}/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ activo }),
    })
    const data = await res.json()
    if (data.error) return data.error as string
    notify()
    return null
  } catch {
    return 'No se pudo conectar con el servidor'
  }
}

/** Outcome of a bulk paste: partial success is the norm, so the caller has to
 * be able to tell the user what got skipped and why. */
export type BulkResult = {
  agregadas: number
  duplicadas: string[]
  invalidas: string[]
  error?: string
}

/** Registers many URLs at once, one source per URL, with no nombre and no
 * zona — the backend derives a label from each URL. `raw` is the pasted text
 * as-is (newline/comma/space separated); the backend does the splitting so
 * both ends agree on what counts as a separator. */
export async function addSourcesBulk(raw: string): Promise<BulkResult> {
  if (!raw.trim()) {
    return { agregadas: 0, duplicadas: [], invalidas: [], error: 'No pegaste ninguna URL' }
  }

  try {
    const res = await fetch(`${SOURCES_URL}/bulk`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ urls: raw }),
    })
    const data = (await res.json()) as BulkResult
    if (data.agregadas > 0) notify()
    return data
  } catch {
    return {
      agregadas: 0,
      duplicadas: [],
      invalidas: [],
      error: 'No se pudo conectar con el servidor',
    }
  }
}

/** Fields the Fuentes tab lets you edit. Omitted keys are left untouched by
 * the backend (its PATCH is presence-checked), so this is a real partial
 * update — editing the nombre never resets `activo` or the zona bucket. */
export type SourceEdit = {
  nombre?: string
  url?: string
  /** Empty string clears the zona bucket; the backend recomputes `zona_norm`. */
  zona?: string
}

/** Edits a source's nombre/url/zona. Returns an error message or null. */
export async function updateSource(id: string, edit: SourceEdit): Promise<string | null> {
  const body: SourceEdit = {}
  if (edit.nombre !== undefined) {
    const nombre = edit.nombre.trim()
    if (!nombre) return 'El nombre no puede estar vacío'
    body.nombre = nombre
  }
  if (edit.url !== undefined) {
    const url = edit.url.trim()
    if (!/^https?:\/\//.test(url)) return 'La URL debe empezar con http:// o https://'
    body.url = url
  }
  if (edit.zona !== undefined) body.zona = edit.zona.trim()

  if (Object.keys(body).length === 0) return null

  try {
    const res = await fetch(`${SOURCES_URL}/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    const data = await res.json()
    if (data.error) return data.error as string
    notify()
    return null
  } catch {
    return 'No se pudo conectar con el servidor'
  }
}

export async function deleteSource(id: string): Promise<void> {
  try {
    const res = await fetch(`${SOURCES_URL}/${encodeURIComponent(id)}`, { method: 'DELETE' })
    if (!res.ok) return
    notify()
  } catch {
    // Swallow — list keeps its last known state
  }
}

import { useEffect, useState } from 'react'

export function useManualSources() {
  const [sources, setSources] = useState<ManualSource[]>(lastKnown)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false

    const refresh = () => {
      fetchSources().then((entries) => {
        if (!cancelled) setSources(entries)
      })
    }

    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial al montar; reescribirlo cambia el comportamiento de esta pantalla
    setLoading(true)
    fetchSources().then((entries) => {
      if (!cancelled) {
        setSources(entries)
        setLoading(false)
      }
    })

    subscribers.add(refresh)

    return () => {
      cancelled = true
      subscribers.delete(refresh)
    }
  }, [])

  return { sources, addSource, addSourcesBulk, deleteSource, toggleSource, updateSource, loading }
}

// ── Zonas ────────────────────────────────────────────────────────────────────

let lastKnownZonas: SourceZona[] = []

async function fetchZonas(): Promise<SourceZona[]> {
  try {
    const res = await fetch(`${SOURCES_URL}/zonas`)
    if (!res.ok) return lastKnownZonas
    const data = await res.json()
    lastKnownZonas = (data.zonas ?? []) as SourceZona[]
    return lastKnownZonas
  } catch {
    return lastKnownZonas
  }
}

/** Zonas that have inmobiliarias loaded. Subscribes to the same notify() bus
 * as the source list, so loading a source in the Fuentes tab immediately
 * refreshes the zona step of the search selector. */
export function useSourceZonas() {
  const [zonas, setZonas] = useState<SourceZona[]>(lastKnownZonas)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false

    const refresh = () => {
      fetchZonas().then((entries) => {
        if (!cancelled) setZonas(entries)
      })
    }

    // `loading` already starts true and this effect runs once on mount, so
    // there is nothing to re-set here.
    fetchZonas().then((entries) => {
      if (!cancelled) {
        setZonas(entries)
        setLoading(false)
      }
    })

    subscribers.add(refresh)

    return () => {
      cancelled = true
      subscribers.delete(refresh)
    }
  }, [])

  return { zonas, loading }
}
