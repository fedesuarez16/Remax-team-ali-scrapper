'use client'
import { useMemo, useState } from 'react'
import { Trees, X } from 'lucide-react'
import type { BarrioCerrado } from '@/hooks/useBarriosCerrados'
import { cn } from '@/lib/utils'

const MAX_SUGERENCIAS = 8

function normalizar(texto: string): string {
  return texto.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}

/**
 * Pre-search barrio cerrado picker. The picked ids travel to POST
 * /scraping/start as `barrios_cerrados`, and the backend then searches THOSE
 * gated communities on every selected portal instead of the zona in the text.
 */
export function BarrioSelector({
  barrios,
  value,
  onChange,
  disabled = false,
}: {
  barrios: BarrioCerrado[]
  value: string[]
  onChange: (next: string[]) => void
  disabled?: boolean
}) {
  const [filtro, setFiltro] = useState('')
  const activos = useMemo(() => barrios.filter((b) => b.activo), [barrios])
  const elegidos = activos.filter((b) => value.includes(b.id))

  const sugerencias = useMemo(() => {
    const q = normalizar(filtro.trim())
    if (!q) return []
    return activos
      .filter((b) => !value.includes(b.id))
      .filter((b) => normalizar(`${b.nombre} ${b.localidad}`).includes(q))
      .slice(0, MAX_SUGERENCIAS)
  }, [activos, filtro, value])

  if (activos.length === 0) return null

  const agregar = (id: string) => {
    onChange([...value, id])
    setFiltro('')
  }

  return (
    <div className={cn('space-y-2', disabled && 'pointer-events-none opacity-60')}>
      <div className="flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2">
        <Trees className="size-4 shrink-0 text-muted-foreground" />
        <input
          value={filtro}
          onChange={(e) => setFiltro(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && sugerencias[0]) {
              e.preventDefault()
              agregar(sugerencias[0].id)
            }
          }}
          placeholder="Buscar en un barrio cerrado (opcional)"
          className="flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground focus:outline-none"
        />
      </div>

      {sugerencias.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {sugerencias.map((b) => (
            <button
              key={b.id}
              type="button"
              onClick={() => agregar(b.id)}
              className="rounded-full border border-border bg-card px-3 py-1 text-xs font-medium text-muted-foreground transition hover:text-foreground"
            >
              {b.nombre} <span className="opacity-60">· {b.localidad}</span>
            </button>
          ))}
        </div>
      )}

      {elegidos.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {elegidos.map((b) => (
            <button
              key={b.id}
              type="button"
              onClick={() => onChange(value.filter((id) => id !== b.id))}
              className="flex items-center gap-1 rounded-full border border-foreground bg-foreground px-3 py-1 text-xs font-medium text-background transition"
            >
              {b.nombre}
              <X className="size-3" />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
