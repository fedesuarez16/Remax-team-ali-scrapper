'use client'
import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { IndicadorGuardado } from '@/components/acm/AcmShell'
import { guardarAjustes, leerAjustes, type AcmAjustes } from '@/lib/acm'

const TIPOGRAFIAS: Record<AcmAjustes['tipografia'], string> = {
  clasica: 'Clásica', mirando: 'Mirando', elegante: 'Elegante', minimal: 'Minimal',
}
const INFO: Record<AcmAjustes['info_ficha'], string> = {
  completa: 'Completa', simple: 'Simple', personalizada: 'Personalizada',
}
const PORTADA: [keyof AcmAjustes['portada'], string][] = [
  ['nombre', 'Tu nombre'], ['inmobiliaria', 'Inmobiliaria'], ['telefono', 'Teléfono'], ['email', 'Email'],
]

/** Ajustes de todos los informes: marca, tipografía y datos de portada. Se guardan solos. */
export function AjustesModal({ onCerrar }: { onCerrar: () => void }) {
  const [a, setA] = useState<AcmAjustes | null>(null)
  const [estado, setEstado] = useState<'guardado' | 'guardando' | 'error'>('guardado')
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    leerAjustes().then(setA).catch((e) => setError(e instanceof Error ? e.message : 'No se pudieron cargar.'))
  }, [])

  const guardar = (patch: Partial<AcmAjustes>) => {
    if (!a) return
    const nuevo = { ...a, ...patch }
    setA(nuevo)
    setEstado('guardando')
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => {
      // Un color a medio tipear no se manda: el backend sólo acepta #rrggbb.
      if (nuevo.color && !/^#[0-9a-fA-F]{6}$/.test(nuevo.color)) return
      guardarAjustes({
        color: nuevo.color || null, tipografia: nuevo.tipografia, info_ficha: nuevo.info_ficha, portada: nuevo.portada,
      })
        .then(() => {
          setEstado('guardado')
          setError(null)
        })
        .catch((e) => {
          setEstado('error')
          setError(e instanceof Error ? e.message : 'No se pudo guardar.')
        })
    }, 500)
  }

  const input = 'w-full rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onCerrar}>
      <div className="w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <h2 className="text-sm font-semibold">Ajustes de todos los informes</h2>
            <p className="mt-0.5 text-xs text-muted-foreground">Se aplican a cada PDF que descargues.</p>
          </div>
          <div className="flex items-center gap-3">
            {a && <IndicadorGuardado estado={estado} error={error} />}
            <button onClick={onCerrar} aria-label="Cerrar" className="text-muted-foreground hover:text-foreground">
              <X className="size-4" />
            </button>
          </div>
        </div>

        {!a ? (
          <p className="text-sm text-muted-foreground">{error ?? 'Cargando…'}</p>
        ) : (
          <>
            <label className="block space-y-1">
              <span className="text-xs text-muted-foreground">Color de la marca (vacío = automático)</span>
              <div className="flex gap-2">
                <input
                  type="color"
                  value={a.color && /^#[0-9a-fA-F]{6}$/.test(a.color) ? a.color : '#111111'}
                  onChange={(e) => guardar({ color: e.target.value })}
                  className="h-9 w-12 cursor-pointer rounded border border-border bg-background"
                />
                <input value={a.color ?? ''} onChange={(e) => guardar({ color: e.target.value })} placeholder="#1f6feb" className={input} />
              </div>
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="space-y-1">
                <span className="text-xs text-muted-foreground">Tipografía</span>
                <select value={a.tipografia} onChange={(e) => guardar({ tipografia: e.target.value as AcmAjustes['tipografia'] })} className={input}>
                  {Object.entries(TIPOGRAFIAS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-xs text-muted-foreground">Información por ficha</span>
                <select value={a.info_ficha} onChange={(e) => guardar({ info_ficha: e.target.value as AcmAjustes['info_ficha'] })} className={input}>
                  {Object.entries(INFO).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </label>
            </div>
            <div className="space-y-2">
              <p className="text-xs font-medium">Datos de la portada</p>
              {PORTADA.map(([k, label]) => (
                <input
                  key={k}
                  value={a.portada?.[k] ?? ''}
                  onChange={(e) => guardar({ portada: { ...a.portada, [k]: e.target.value } })}
                  placeholder={label}
                  className={input}
                />
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
