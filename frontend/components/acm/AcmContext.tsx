'use client'
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { guardarAcm, leerAcm, type Acm, type AcmDetalle } from '@/lib/acm'

export type EstadoGuardado = 'guardado' | 'guardando' | 'error'

type Ctx = {
  acm: AcmDetalle
  /** Aplica el cambio en pantalla al instante y lo guarda en segundo plano. */
  guardar: (patch: Partial<Acm>) => void
  /** Reemplaza el ACM entero (después de subir fotos, duplicar, etc.). */
  setAcm: (acm: AcmDetalle) => void
  estado: EstadoGuardado
  error: string | null
}

const AcmCtx = createContext<Ctx | null>(null)

export function useAcm(): Ctx {
  const ctx = useContext(AcmCtx)
  if (!ctx) throw new Error('useAcm fuera de <AcmProvider>')
  return ctx
}

const DEBOUNCE_MS = 600

/** Carga el ACM y lo guarda solo: junta los cambios que llegan seguidos y
 *  manda UN patch cuando el usuario deja de tipear. */
export function AcmProvider({ id, children }: { id: string; children: React.ReactNode }) {
  const [acm, setAcm] = useState<AcmDetalle | null>(null)
  const [cargaError, setCargaError] = useState<string | null>(null)
  const [estado, setEstado] = useState<EstadoGuardado>('guardado')
  const [error, setError] = useState<string | null>(null)
  const pendiente = useRef<Partial<Acm>>({})
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    leerAcm(id, ctrl.signal)
      .then(setAcm)
      .catch((e) => {
        if (!ctrl.signal.aborted) setCargaError(e instanceof Error ? e.message : 'No se pudo cargar el ACM.')
      })
    return () => ctrl.abort()
  }, [id])

  const enviar = useCallback(async () => {
    const patch = pendiente.current
    pendiente.current = {}
    if (Object.keys(patch).length === 0) return
    try {
      const guardado = await guardarAcm(id, patch)
      // De la respuesta sólo se toma lo que calcula el backend: lo editable ya
      // está en pantalla, y pisarlo borraría lo que se tipeó mientras tanto
      // (p. ej. el espacio final que el backend recorta).
      setAcm((prev) =>
        prev
          ? { ...prev, estado_informe: guardado.estado_informe, elegidos: guardado.elegidos, updated_at: guardado.updated_at }
          : guardado,
      )
      if (Object.keys(pendiente.current).length === 0) setEstado('guardado')
      setError(null)
    } catch (e) {
      setEstado('error')
      setError(e instanceof Error ? e.message : 'No se pudo guardar.')
    }
  }, [id])

  const guardar = useCallback(
    (patch: Partial<Acm>) => {
      setAcm((prev) => (prev ? { ...prev, ...patch } : prev))
      pendiente.current = { ...pendiente.current, ...patch }
      setEstado('guardando')
      if (timer.current) clearTimeout(timer.current)
      timer.current = setTimeout(enviar, DEBOUNCE_MS)
    },
    [enviar],
  )

  // Al salir de la página no se pierde lo último que se tipeó.
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current)
      void enviar()
    },
    [enviar],
  )

  if (cargaError) {
    return <p className="p-6 text-sm text-red-600 dark:text-red-400">{cargaError}</p>
  }
  if (!acm) {
    return <p className="p-6 text-sm text-muted-foreground">Cargando el informe…</p>
  }
  return (
    <AcmCtx.Provider value={{ acm, guardar, setAcm, estado, error }}>{children}</AcmCtx.Provider>
  )
}
