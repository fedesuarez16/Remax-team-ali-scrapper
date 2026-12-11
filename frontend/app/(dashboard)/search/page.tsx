'use client'
import { useEffect, useRef, useState } from 'react'
import { Check, Loader2, Search, Sparkles, X } from 'lucide-react'
import { PropertyCard } from '@/components/chat/PropertyCard'
import { SelectCheckbox } from '@/components/properties/SelectCheckbox'
import { EnviarFichasBar } from '@/components/properties/EnviarFichasBar'
import type { Property } from '@/hooks/useSSEStream'
import { cn } from '@/lib/utils'

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

type MatchResult = {
  property: Property
  score: number
  match_reasons: string[]
}

export default function SearchPage() {
  const [term, setTerm] = useState('')
  const [submitted, setSubmitted] = useState('')
  const [results, setResults] = useState<MatchResult[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const inputRef = useRef<HTMLInputElement>(null)

  const keyFor = (r: MatchResult, i: number) => r.property.id ?? String(i)

  const toggle = (key: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })

  const allSelected = results.length > 0 && results.every((r, i) => selected.has(keyFor(r, i)))

  const toggleAll = () =>
    setSelected(allSelected ? new Set() : new Set(results.map(keyFor)))

  // Sólo las persistidas se pueden borrar: `keyFor` cae al índice cuando no hay id.
  const selectedIds = results
    .filter((r, i) => selected.has(keyFor(r, i)))
    .map((r) => r.property.id)
    .filter((id): id is string => Boolean(id))

  const onDeleted = (removed: string[]) => {
    const gone = new Set(removed)
    setResults((prev) => prev.filter((r) => !(r.property.id && gone.has(r.property.id))))
    setSelected(new Set())
  }

  // Propiedades marcadas, completas: las que la barra convierte en fichas.
  const seleccionadas = results
    .filter((r, i) => selected.has(keyFor(r, i)))
    .map((r) => r.property)

  /** Refleja el envío en los resultados sin repetir la búsqueda. */
  const onEnviadas = (enviadas: string[], agenteEmail: string) => {
    const sent = new Set(enviadas)
    const marcadas = new Set(seleccionadas.map((p) => p.id).filter(Boolean) as string[])
    const stamp = new Date().toISOString()
    setResults((prev) =>
      prev.map((r) =>
        r.property.id && marcadas.has(r.property.id)
          ? {
              ...r,
              property: {
                ...r.property,
                agente_email: agenteEmail,
                ...(sent.has(r.property.id) ? { enviada_at: stamp } : {}),
              },
            }
          : r
      )
    )
  }

  // Once a search has been submitted the input docks to the top.
  const active = submitted !== '' || loading

  useEffect(() => {
    const q = submitted.trim()
    if (!q) return

    const ctrl = new AbortController()
    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial al montar; reescribirlo cambia el comportamiento de esta pantalla
    setLoading(true)
    setError(null)
    // Los ids seleccionados pertenecen a la búsqueda anterior — arrastrarlos
    // haría que "Eliminar" borre propiedades que ya no están en pantalla.
    setSelected(new Set())

    ;(async () => {
      try {
        const res = await fetch(`${API}/api/v1/properties/match`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: q }),
          signal: ctrl.signal,
        })
        const data = await res.json()
        if (data.error) throw new Error(data.error)
        setResults(data.results ?? [])
      } catch (e) {
        if (e instanceof DOMException && e.name === 'AbortError') return
        setError(e instanceof Error ? e.message : 'Error desconocido')
        setResults([])
      } finally {
        setLoading(false)
      }
    })()

    return () => ctrl.abort()
  }, [submitted])

  const runSearch = () => {
    const q = term.trim()
    if (!q) return
    setSubmitted(q)
  }

  const reset = () => {
    setTerm('')
    setSubmitted('')
    setResults([])
    setError(null)
    setSelected(new Set())
    setTimeout(() => inputRef.current?.focus(), 0)
  }

  const SearchBar = (
    <div className="flex items-center gap-2 rounded-2xl border border-border bg-card px-4 py-3 shadow-sm focus-within:border-foreground/30 focus-within:ring-1 focus-within:ring-foreground/20">
      <Sparkles className="size-4 shrink-0 text-muted-foreground" />
      <input
        ref={inputRef}
        autoFocus
        type="text"
        value={term}
        onChange={(e) => setTerm(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && runSearch()}
        placeholder="Describí lo que buscás: “2 ambientes luminoso en Palermo con balcón”"
        className="w-full bg-transparent text-sm text-foreground placeholder:text-muted-foreground/60 focus:outline-none"
      />
      {term && (
        <button
          onClick={reset}
          className="shrink-0 rounded-md p-0.5 text-muted-foreground transition hover:bg-muted hover:text-foreground"
          aria-label="Limpiar"
        >
          <X className="size-4" />
        </button>
      )}
      <button
        onClick={runSearch}
        disabled={!term.trim()}
        className="shrink-0 rounded-xl bg-foreground px-3 py-1.5 text-xs font-medium text-background transition hover:bg-foreground/85 disabled:opacity-40"
      >
        Buscar
      </button>
    </div>
  )

  // Initial state: a single input centered vertically.
  if (!active) {
    return (
      <div className="flex h-full flex-col items-center justify-center bg-background px-6 text-foreground">
        <div className="w-full max-w-2xl">
          <div className="mb-6 text-center">
            <div className="mx-auto mb-3 flex size-11 items-center justify-center rounded-2xl bg-foreground">
              <Sparkles className="size-5 text-background" />
            </div>
            <h1 className="text-xl font-semibold tracking-tight">Búsqueda semántica</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Describí la propiedad en lenguaje natural y encontrá coincidencias en tu base.
            </p>
          </div>
          {SearchBar}
        </div>
      </div>
    )
  }

  // Active state: input docked at top, results below.
  return (
    <div className="flex h-full flex-col bg-background text-foreground">
      <header className="border-b border-border px-6 py-4">
        <div className="mx-auto w-full max-w-2xl">{SearchBar}</div>
        <div className="mx-auto mt-2 flex w-full max-w-2xl items-center justify-between gap-3">
          <p className="text-xs text-muted-foreground">
            {loading
              ? 'Analizando coincidencias semánticas...'
              : `${results.length} coincidencia${results.length === 1 ? '' : 's'} para “${submitted}”`}
          </p>
          {results.length > 0 && (
            <button
              onClick={toggleAll}
              className="flex shrink-0 items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-muted"
            >
              <Check className="size-3.5" />
              {allSelected ? 'Deseleccionar todo' : 'Seleccionar todo'}
            </button>
          )}
        </div>
      </header>

      <div className="flex-1 overflow-y-auto p-6">
        {loading && results.length === 0 ? (
          <div className="flex h-full items-center justify-center">
            <Loader2 className="size-6 animate-spin text-muted-foreground" />
          </div>
        ) : error ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-center">
            <p className="text-sm text-foreground">No se pudo buscar</p>
            <p className="text-xs text-muted-foreground">{error}</p>
          </div>
        ) : results.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
            <Search className="size-10 text-muted-foreground/40" />
            <div>
              <p className="text-sm font-medium text-foreground">Sin coincidencias para “{submitted}”</p>
              <p className="mt-1 text-xs text-muted-foreground">Probá con otra descripción o barrio.</p>
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {results.map((r, i) => {
              const key = keyFor(r, i)
              const isSel = selected.has(key)
              return (
              <div
                key={key}
                className={cn(
                  'relative rounded-2xl transition',
                  isSel && 'ring-2 ring-foreground ring-offset-2 ring-offset-background'
                )}
              >
                <SelectCheckbox selected={isSel} onToggle={() => toggle(key)} />
                <div className="absolute right-2 top-2 z-10 rounded-full bg-foreground px-2 py-0.5 text-xs font-semibold text-background">
                  {r.score}%
                </div>
                <PropertyCard p={r.property} />
                {r.match_reasons.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1 px-1">
                    {r.match_reasons.map((reason, j) => (
                      <span key={j} className="rounded-md bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                        {reason}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              )
            })}
          </div>
        )}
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
    </div>
  )
}
