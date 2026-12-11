'use client'
import { useEffect, useRef, useState } from 'react'
import { Loader2, Tags } from 'lucide-react'
import {
  AUTOMATICOS_TEXTO,
  MANUALES,
  MUCHO_TIEMPO,
  NUEVA,
  cambioPrecioDef,
  guardarIndicadores,
  type IndicadorManual,
  type Indicadores,
} from '@/lib/indicadores'
import { cn } from '@/lib/utils'

const VACIOS: Indicadores = {
  nueva: false,
  mucho_tiempo: false,
  cambio_precio: null,
  scrapeada: false,
  apto_credito: false,
  en_pozo: false,
  exclusiva: false,
  enviada: false,
  vista: false,
  visitada: false,
  favorita: false,
  descartada: false,
  reservada: false,
  destacada: false,
  negociacion: false,
  vendida: false,
  exclusiva_remax: false,
}

/**
 * Íconos chicos con los indicadores activos de una propiedad + un botón que
 * abre el editor de los manuales. Todo dentro corta la propagación del click:
 * la card ya usa su click para seleccionar en el mapa o abrir el aviso.
 */
export function IndicadoresBar({
  propertyId,
  indicadores,
  onChange,
}: {
  propertyId?: string
  indicadores?: Indicadores
  onChange?: (next: Indicadores) => void
}) {
  const ind = indicadores ?? VACIOS
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState<IndicadorManual | null>(null)
  const [error, setError] = useState<string | null>(null)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const toggle = async (key: IndicadorManual) => {
    if (!propertyId || saving) return
    const prev = ind
    const value = !ind[key]
    setError(null)
    setSaving(key)
    onChange?.({ ...ind, [key]: value }) // optimista
    try {
      onChange?.(await guardarIndicadores(propertyId, { [key]: value }))
    } catch {
      onChange?.(prev)
      setError('No se pudo guardar')
    } finally {
      setSaving(null)
    }
  }

  const activos = [
    ind.nueva && { key: 'nueva', ...NUEVA },
    ind.mucho_tiempo && { key: 'mucho_tiempo', ...MUCHO_TIEMPO },
    ind.cambio_precio && { key: 'cambio_precio', ...cambioPrecioDef(ind.cambio_precio) },
    ...MANUALES.filter((m) => ind[m.key]),
    ...AUTOMATICOS_TEXTO.filter((a) => ind[a.key]),
  ].filter(Boolean) as { key: string; label: string; icon: typeof NUEVA.icon; className: string }[]

  return (
    <div ref={ref} className="relative flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
      {activos.map(({ key, label, icon: Icon, className }) => (
        <span
          key={key}
          title={label}
          aria-label={label}
          className="flex size-6 items-center justify-center rounded-md border border-border bg-background/90"
        >
          <Icon className={cn('size-3.5', className)} />
        </span>
      ))}

      {propertyId && (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          title="Editar indicadores"
          aria-label="Editar indicadores"
          aria-expanded={open}
          className="flex size-6 items-center justify-center rounded-md border border-dashed border-border text-muted-foreground transition hover:border-foreground/40 hover:text-foreground"
        >
          <Tags className="size-3.5" />
        </button>
      )}

      {open && (
        <div
          role="menu"
          className="absolute left-0 top-full z-30 mt-1 w-56 rounded-xl border border-border bg-popover p-1 text-popover-foreground shadow-lg"
        >
          {MANUALES.map(({ key, label, icon: Icon, className }) => {
            const on = ind[key]
            return (
              <button
                key={key}
                type="button"
                role="menuitemcheckbox"
                aria-checked={on}
                disabled={saving !== null}
                onClick={() => toggle(key)}
                className={cn(
                  'flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm transition hover:bg-muted disabled:opacity-60',
                  on && 'bg-muted/60 font-medium'
                )}
              >
                <Icon className={cn('size-4 shrink-0', on ? className : 'text-muted-foreground')} />
                <span className="flex-1">{label}</span>
                {saving === key ? (
                  <Loader2 className="size-3.5 animate-spin text-muted-foreground" />
                ) : (
                  <span
                    className={cn(
                      'size-3.5 rounded-sm border',
                      on ? 'border-foreground bg-foreground' : 'border-muted-foreground/50'
                    )}
                  />
                )}
              </button>
            )
          })}
          <p className="border-t border-border px-2 pb-1 pt-1.5 text-[11px] leading-snug text-muted-foreground">
            Nueva, Mucho tiempo, Cambio de precio, Scrapeada, Apto crédito, En pozo y Exclusiva se
            calculan solas a partir del aviso.
          </p>
          {error && <p className="px-2 pb-1 text-xs text-red-600">{error}</p>}
        </div>
      )}
    </div>
  )
}
