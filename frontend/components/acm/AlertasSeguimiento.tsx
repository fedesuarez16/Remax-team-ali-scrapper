'use client'
import { useEffect, useState } from 'react'
import Link from 'next/link'
import { ArrowDownRight, X } from 'lucide-react'
import { leerAlertas, type AlertaSeguimiento } from '@/lib/acm'

const VISTAS = 'acm.alertas.vistas'

const clave = (a: AlertaSeguimiento, b: AlertaSeguimiento['bajaron'][number]) => `${a.acm_id}:${b.property_id}:${b.cambio_at}`

/**
 * Notificación en la app: "bajó el precio de un comparable". Sale del refresco
 * diario (o de "Actualizar precios"). Cerrarla la marca como vista en este
 * navegador; una baja nueva del mismo aviso vuelve a avisar.
 */
export function AlertasSeguimiento() {
  const [alertas, setAlertas] = useState<AlertaSeguimiento[]>([])
  const [vistas, setVistas] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    const ctrl = new AbortController()
    leerAlertas(ctrl.signal)
      .then((a) => {
        setVistas(new Set(JSON.parse(window.localStorage.getItem(VISTAS) ?? '[]') as string[]))
        setAlertas(a)
      })
      .catch(() => {})
    return () => ctrl.abort()
  }, [])

  const pendientes = alertas
    .map((a) => ({ ...a, bajaron: a.bajaron.filter((b) => !vistas.has(clave(a, b))) }))
    .filter((a) => a.bajaron.length > 0)
  if (!pendientes.length) return null

  const cerrar = (a: AlertaSeguimiento) => {
    const nuevas = new Set(vistas)
    a.bajaron.forEach((b) => nuevas.add(clave(a, b)))
    window.localStorage.setItem(VISTAS, JSON.stringify([...nuevas]))
    setVistas(nuevas)
  }

  return (
    <div className="space-y-2">
      {pendientes.map((a) => (
        <div key={a.acm_id} className="flex items-start justify-between gap-3 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm dark:border-emerald-900 dark:bg-emerald-950/40">
          <p className="flex items-start gap-2">
            <ArrowDownRight className="mt-0.5 size-4 shrink-0 text-emerald-700 dark:text-emerald-400" />
            <span>
              {a.bajaron.length === 1
                ? `Bajó el precio del comparable ${a.bajaron[0].numero} (${a.bajaron[0].pct.toLocaleString('es-AR')}%)`
                : `Bajaron ${a.bajaron.length} comparables`}{' '}
              en <strong>{a.titulo || 'un ACM'}</strong>.{' '}
              <Link href={`/acm/${a.acm_id}/seguimiento`} onClick={() => cerrar(a)} className="underline underline-offset-2">Ver seguimiento</Link>
            </span>
          </p>
          <button onClick={() => cerrar(a)} aria-label="Cerrar" className="text-muted-foreground hover:text-foreground"><X className="size-4" /></button>
        </div>
      ))}
    </div>
  )
}
