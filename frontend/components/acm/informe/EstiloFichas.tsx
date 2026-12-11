'use client'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Check } from 'lucide-react'
import { CAMPOS_FICHA, guardarAjustes, leerAjustes, type CampoFicha } from '@/lib/acm'
import {
  COLOR_MARCA, ESTILO_DEFECTO, INFO_FICHA, PALETA, TIPOGRAFIAS, colorDe, type EstiloInforme,
} from '@/lib/acmEstilo'

const HEX = /^#[0-9a-fA-F]{6}$/

export type EstadoGuardado = 'guardado' | 'guardando' | 'error'

/**
 * Estilo del PDF guardado en los ajustes del equipo (color, tipografía e
 * información por ficha). Autosave con debounce; `asegurar()` espera lo que
 * falte guardar, para que el PDF salga con lo que se ve en la vista previa.
 */
export function useEstiloInforme() {
  const [estilo, setEstilo] = useState<EstiloInforme | null>(null)
  const [estado, setEstado] = useState<EstadoGuardado>('guardado')
  const [error, setError] = useState<string | null>(null)
  const pendiente = useRef<EstiloInforme | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const enVuelo = useRef<Promise<void>>(Promise.resolve())

  /** Relee los ajustes (p. ej. después de editarlos en "Ajustes de todos los informes"). */
  const recargar = useCallback(() => {
    leerAjustes()
      .then(({ color, tipografia, info_ficha, campos_ficha }) =>
        setEstilo({ color, tipografia, info_ficha, campos_ficha: campos_ficha ?? ESTILO_DEFECTO.campos_ficha }))
      .catch((e) => setError(e instanceof Error ? e.message : 'No se pudo cargar el estilo.'))
  }, [])

  useEffect(recargar, [recargar])

  const mandar = useCallback(() => {
    const e = pendiente.current
    if (!e) return enVuelo.current
    pendiente.current = null
    // Un #hex a medio tipear no se guarda (el backend sólo acepta #rrggbb).
    const color = e.color && HEX.test(e.color) ? e.color : e.color ? undefined : null
    enVuelo.current = guardarAjustes({
      ...(color !== undefined ? { color } : {}),
      tipografia: e.tipografia, info_ficha: e.info_ficha, campos_ficha: e.campos_ficha,
    })
      .then(() => {
        setEstado('guardado')
        setError(null)
      })
      .catch((err) => {
        setEstado('error')
        setError(err instanceof Error ? err.message : 'No se pudo guardar el estilo.')
      })
    return enVuelo.current
  }, [])

  const cambiar = useCallback((patch: Partial<EstiloInforme>) => {
    setEstilo((actual) => {
      if (!actual) return actual
      const nuevo = { ...actual, ...patch }
      pendiente.current = nuevo
      return nuevo
    })
    setEstado('guardando')
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => void mandar(), 500)
  }, [mandar])

  const asegurar = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current)
    await mandar()
    await enVuelo.current
  }, [mandar])

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current)
    void mandar()
  }, [mandar])

  return { estilo, cambiar, estado, error, asegurar, recargar }
}

/** Controles de "Estilo de las fichas". Sólo presentación: el estado vive en useEstiloInforme. */
export function EstiloFichas({ estilo, onCambio }: { estilo: EstiloInforme; onCambio: (p: Partial<EstiloInforme>) => void }) {
  const [hex, setHex] = useState(estilo.color ?? '')
  const auto = estilo.color == null
  const seg = (activo: boolean) =>
    `rounded-md px-2.5 py-1 text-xs ${activo ? 'bg-foreground font-medium text-background' : 'text-muted-foreground hover:text-foreground'}`

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <p className="text-xs font-medium">Color</p>
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => {
              setHex('')
              onCambio({ color: null })
            }}
            className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs ${auto ? 'border-foreground font-medium' : 'border-border text-muted-foreground'}`}
          >
            <span className="size-3.5 rounded-full" style={{ background: COLOR_MARCA }} /> Automático
          </button>
          {PALETA.map((c) => (
            <button
              key={c}
              aria-label={`Color ${c}`}
              onClick={() => {
                setHex(c)
                onCambio({ color: c })
              }}
              className="flex size-7 items-center justify-center rounded-full ring-offset-2 ring-offset-card"
              style={{ background: c, boxShadow: !auto && estilo.color?.toLowerCase() === c.toLowerCase() ? `0 0 0 2px var(--card), 0 0 0 4px ${c}` : undefined }}
            >
              {!auto && estilo.color?.toLowerCase() === c.toLowerCase() && <Check className="size-3.5 text-white" />}
            </button>
          ))}
          <label className="flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5">
            <span className="size-3.5 rounded-full border border-border" style={{ background: HEX.test(hex) ? hex : colorDe(estilo) }} />
            <input
              value={hex}
              onChange={(e) => {
                const v = e.target.value.trim()
                setHex(v)
                if (HEX.test(v)) onCambio({ color: v })
              }}
              placeholder="#hex"
              maxLength={7}
              className="w-16 bg-transparent text-xs outline-none"
            />
          </label>
        </div>
      </div>

      <div className="space-y-1.5">
        <p className="text-xs font-medium">Tipografía</p>
        <div className="inline-flex flex-wrap gap-1 rounded-lg border border-border p-0.5">
          {(Object.keys(TIPOGRAFIAS) as EstiloInforme['tipografia'][]).map((t) => (
            <button key={t} onClick={() => onCambio({ tipografia: t })} className={seg(estilo.tipografia === t)} style={{ fontFamily: TIPOGRAFIAS[t].titulos }}>
              {TIPOGRAFIAS[t].nombre}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-1.5">
        <p className="text-xs font-medium">Información por ficha</p>
        <div className="inline-flex gap-1 rounded-lg border border-border p-0.5">
          {(Object.keys(INFO_FICHA) as EstiloInforme['info_ficha'][]).map((k) => (
            <button key={k} onClick={() => onCambio({ info_ficha: k })} className={seg(estilo.info_ficha === k)}>{INFO_FICHA[k]}</button>
          ))}
        </div>
        {estilo.info_ficha === 'personalizada' && (
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 pt-1 sm:grid-cols-3">
            {(Object.keys(CAMPOS_FICHA) as CampoFicha[]).map((k) => (
              <label key={k} className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  checked={estilo.campos_ficha.includes(k)}
                  onChange={(e) =>
                    onCambio({
                      campos_ficha: e.target.checked
                        ? [...estilo.campos_ficha, k]
                        : estilo.campos_ficha.filter((x) => x !== k),
                    })
                  }
                />
                {CAMPOS_FICHA[k]}
              </label>
            ))}
          </div>
        )}
      </div>
      <p className="text-[11px] text-muted-foreground">Se aplica a todos tus informes.</p>
    </div>
  )
}
