/* eslint-disable @next/next/no-img-element */
'use client'
import { useEffect, useState } from 'react'
import { ArrowDownRight, ArrowUpRight, ExternalLink, Home, Loader2, Minus, RefreshCw } from 'lucide-react'
import { useAcm } from '@/components/acm/AcmContext'
import {
  actualizarSeguimiento, direccionPartes, fechaCorta, fechaDia, leerSeguimiento,
  type FilaSeguimiento, type Seguimiento,
} from '@/lib/acm'

const precio = (n: number | null, moneda: string | null) =>
  n == null ? '—' : `${moneda === 'ARS' ? '$' : 'USD'} ${Number(n).toLocaleString('es-AR')}`

const pct = (n: number) => `${n > 0 ? '+' : ''}${n.toLocaleString('es-AR', { maximumFractionDigits: 1 })}%`

/** Pestaña Seguimiento: cómo cambiaron los precios de los comparables elegidos. */
export function SeguimientoTab() {
  const { acm } = useAcm()
  const [datos, setDatos] = useState<Seguimiento | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [actualizando, setActualizando] = useState(false)

  useEffect(() => {
    const ctrl = new AbortController()
    leerSeguimiento(acm.id, ctrl.signal)
      .then(setDatos)
      .catch((e) => !ctrl.signal.aborted && setError(e instanceof Error ? e.message : 'No se pudo cargar el seguimiento.'))
    return () => ctrl.abort()
  }, [acm.id])

  const actualizar = async () => {
    setActualizando(true)
    setError(null)
    try {
      setDatos(await actualizarSeguimiento(acm.id))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudieron actualizar los precios.')
    } finally {
      setActualizando(false)
    }
  }

  if (!datos) {
    return <p className="p-8 text-center text-sm text-muted-foreground">{error ?? 'Cargando el seguimiento…'}</p>
  }

  const k = datos.kpis
  return (
    <div className="mx-auto max-w-6xl space-y-5 p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Seguimiento de precios</h2>
          <p className="text-xs text-muted-foreground">
            Cómo cambiaron los precios de las que elegiste.
            {datos.consultado_at ? ` Consultado ${fechaCorta(datos.consultado_at)}.` : ' Todavía no se consultaron.'}
          </p>
        </div>
        <button
          onClick={actualizar}
          disabled={actualizando || datos.filas.length === 0}
          className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-50"
        >
          {actualizando ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
          {actualizando ? 'Actualizando…' : 'Actualizar precios'}
        </button>
      </div>
      {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Kpi etiqueta="Bajaron" valor={k.bajaron} color="text-emerald-600 dark:text-emerald-400" />
        <Kpi etiqueta="Subieron" valor={k.subieron} color="text-red-600 dark:text-red-400" />
        <Kpi etiqueta="Fuera del mercado" valor={k.fuera} color="text-amber-600 dark:text-amber-400" />
        <Kpi etiqueta="Sin cambios" valor={k.sin_cambios} color="text-foreground" />
      </div>

      {datos.filas.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
          Todavía no elegiste comparables. Cuando los elijas, acá vas a ver cómo cambian sus precios.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full min-w-[760px] text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground">
                <th className="px-3 py-2 font-medium">Propiedad</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Al elegirla</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Hoy</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Cambio</th>
                <th className="whitespace-nowrap px-3 py-2 font-medium">Desde que se publicó</th>
              </tr>
            </thead>
            <tbody>
              {datos.filas.map((f) => <Fila key={f.property_id} f={f} />)}
            </tbody>
          </table>
        </div>
      )}

      <p className="text-xs text-muted-foreground">
        El precio publicado puede cambiar si otra publicación pasa a representar la misma propiedad. Los precios
        confirmados por vos se conservan en el informe.
      </p>
    </div>
  )
}

function Kpi({ etiqueta, valor, color }: { etiqueta: string; valor: number; color: string }) {
  return (
    <div className="rounded-xl border border-border bg-card p-3">
      <p className="text-xs text-muted-foreground">{etiqueta}</p>
      <p className={`text-2xl font-semibold ${color}`}>{valor}</p>
    </div>
  )
}

function Fila({ f }: { f: FilaSeguimiento }) {
  const calle = direccionPartes(f.direccion).split(' · ')[0] || f.titulo || 'Comparable'
  return (
    <tr className="border-b border-border align-top last:border-0">
      <td className="px-3 py-2.5">
        <div className="flex min-w-[220px] items-start gap-2.5">
          <div className="relative size-11 shrink-0 overflow-hidden rounded-md bg-muted">
            {f.imagen ? <img src={f.imagen} alt="" referrerPolicy="no-referrer" className="size-full object-cover" /> : <Home className="m-auto mt-3 size-4 text-muted-foreground" />}
            <span className="absolute left-0.5 top-0.5 rounded bg-foreground px-1 text-[10px] font-semibold text-background">{f.numero}</span>
          </div>
          <div className="min-w-0">
            <p className="truncate font-medium">{calle}</p>
            <p className="text-xs text-muted-foreground">
              {f.elegida_at ? `Elegida el ${fechaDia(f.elegida_at)}` : 'Elegida'}
              {f.url_origen && (
                <a href={f.url_origen} target="_blank" rel="noreferrer" className="ml-1.5 inline-flex items-center gap-0.5 hover:text-foreground">
                  aviso <ExternalLink className="size-3" />
                </a>
              )}
            </p>
            {f.estado === 'fuera' && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                Fuera del mercado{f.baja_at ? ` desde el ${fechaDia(f.baja_at)}` : ''}, no confirma una venta o un alquiler.
              </p>
            )}
          </div>
        </div>
      </td>
      <td className="whitespace-nowrap px-3 py-2.5">{precio(f.precio_al_elegir, f.moneda_al_elegir)}</td>
      <td className="whitespace-nowrap px-3 py-2.5 font-medium">{precio(f.precio_hoy, f.moneda_hoy)}</td>
      <td className="whitespace-nowrap px-3 py-2.5"><Cambio f={f} /></td>
      <td className="whitespace-nowrap px-3 py-2.5 text-xs text-muted-foreground"><Historia f={f} /></td>
    </tr>
  )
}

function Cambio({ f }: { f: FilaSeguimiento }) {
  if (f.estado === 'fuera') return <span className="text-amber-700 dark:text-amber-400">Fuera del mercado</span>
  if (f.pct == null || f.pct === 0) {
    return <span className="inline-flex items-center gap-1 text-muted-foreground"><Minus className="size-3.5" /> Sin cambios</span>
  }
  const baja = f.pct < 0
  return (
    <span className={`inline-flex items-center gap-1 font-medium ${baja ? 'text-emerald-700 dark:text-emerald-400' : 'text-red-700 dark:text-red-400'}`}>
      {baja ? <ArrowDownRight className="size-4" /> : <ArrowUpRight className="size-4" />} {pct(f.pct)}
    </span>
  )
}

function Historia({ f }: { f: FilaSeguimiento }) {
  const d = f.desde
  if (!d.desde) return <>—</>
  if (!d.ultimo_cambio_at) return <>Mismo precio desde el {fechaDia(d.desde)}</>
  return (
    <>
      {d.pct != null && d.pct !== 0 ? `${d.pct < 0 ? 'Bajó' : 'Subió'} ${pct(Math.abs(d.pct)).replace('+', '')} desde que se publicó` : 'Volvió al precio de publicación'}
      <br />
      Se publicó a {precio(d.precio_inicial, d.moneda)} · cambió el {fechaDia(d.ultimo_cambio_at)}
    </>
  )
}
