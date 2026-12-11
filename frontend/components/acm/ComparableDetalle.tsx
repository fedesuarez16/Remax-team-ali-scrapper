'use client'
import { useEffect, useState } from 'react'
import dynamic from 'next/dynamic'
import { Check, ExternalLink, Home, Loader2, Plus, Printer, X } from 'lucide-react'
import {
  direccionPartes, duracion, leerComparable, marcarNoDisponible, OPERACIONES, TIPOS,
  type ComparableDetalle as Detalle, type Operacion, type TipoPropiedad,
} from '@/lib/acm'

const ZonaMap = dynamic(() => import('@/components/acm/ZonaMap'), {
  ssr: false,
  loading: () => <div className="h-full w-full animate-pulse bg-muted" />,
})

const fmt = (precio: number | null, moneda: string | null) =>
  precio == null ? 'Preguntar precio' : `${moneda ?? ''} ${precio.toLocaleString('es-AR')}`

/** Overlay con la ficha completa de un comparable. Vive en `?prop={id}`: se comparte y se recarga. */
export function ComparableDetalle({
  acmId, propId, onCerrar, onElegir,
}: {
  acmId: string
  propId: string
  onCerrar: () => void
  onElegir: (elegida: boolean) => Promise<void>
}) {
  const [d, setD] = useState<Detalle | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [foto, setFoto] = useState(0)
  const [trabajando, setTrabajando] = useState(false)
  const [ahora] = useState(() => Date.now())

  useEffect(() => {
    const ctrl = new AbortController()
    leerComparable(acmId, propId, ctrl.signal)
      .then((x) => {
        setD(x)
        setFoto(0)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudo cargar el aviso.')
      })
    return () => ctrl.abort()
  }, [acmId, propId])

  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onCerrar()
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [onCerrar])

  const noDisponible = async () => {
    if (!d) return
    setTrabajando(true)
    try {
      const { baja_at } = await marcarNoDisponible(acmId, d.id)
      setD({ ...d, baja_at })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo marcar.')
    } finally {
      setTrabajando(false)
    }
  }

  const elegir = async () => {
    if (!d) return
    setTrabajando(true)
    try {
      await onElegir(!d.elegida)
      setD({ ...d, elegida: !d.elegida })
    } finally {
      setTrabajando(false)
    }
  }

  const fotos = d?.imagenes ?? []
  const desde = d?.publicado_at ?? d?.created_at
  const dato = (label: string, valor: string | number | null | undefined) => (
    <div key={label}>
      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="text-sm font-medium">{valor == null || valor === '' ? '—' : valor}</p>
    </div>
  )

  return (
    <div className="fixed inset-0 z-[2000] flex justify-end bg-black/40 print:static print:bg-white" onClick={onCerrar}>
      <div
        className="h-full w-full max-w-2xl overflow-y-auto bg-background shadow-2xl print:max-w-none print:shadow-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-border bg-background/95 px-4 py-2.5 print:hidden">
          <span className="text-sm font-semibold">{d ? `Comparable ${d.numero ?? ''}`.trim() : 'Comparable'}</span>
          <div className="flex items-center gap-1">
            <button onClick={() => window.print()} className="flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground">
              <Printer className="size-3.5" /> Imprimir
            </button>
            <button onClick={onCerrar} aria-label="Cerrar" className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
              <X className="size-4" />
            </button>
          </div>
        </div>

        {!d ? (
          <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
            {error ?? <Loader2 className="size-5 animate-spin" />}
          </div>
        ) : (
          <div className="space-y-5 p-4">
            <div className="space-y-2">
              <div className="aspect-[16/10] overflow-hidden rounded-xl bg-muted">
                {fotos[foto] ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={fotos[foto]} alt="" className="size-full object-cover" />
                ) : (
                  <div className="flex size-full items-center justify-center text-muted-foreground/50"><Home className="size-10" /></div>
                )}
              </div>
              {fotos.length > 1 && (
                <div className="flex gap-1.5 overflow-x-auto print:hidden">
                  {fotos.map((src, i) => (
                    <button key={src + i} onClick={() => setFoto(i)} className={`size-14 shrink-0 overflow-hidden rounded-md border-2 ${i === foto ? 'border-foreground' : 'border-transparent'}`}>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={src} alt="" className="size-full object-cover" />
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-xl font-semibold">{fmt(d.precio, d.moneda)}</p>
                <p className="text-sm text-muted-foreground">{direccionPartes(d.direccion) || d.titulo}</p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {[
                    TIPOS[d.tipo_propiedad as TipoPropiedad] ?? d.tipo_propiedad,
                    OPERACIONES[d.tipo_operacion as Operacion] ?? d.tipo_operacion,
                    desde && `Hace ${duracion(ahora - new Date(desde).getTime())}`,
                  ].filter(Boolean).join(' · ')}
                </p>
                {d.baja_at && <p className="mt-1 text-xs font-medium text-orange-600">● Dada de baja hace {duracion(ahora - new Date(d.baja_at).getTime())}</p>}
              </div>
              <button
                onClick={elegir}
                disabled={trabajando}
                className={`flex items-center gap-1 rounded-lg px-3 py-1.5 text-sm font-medium print:hidden ${
                  d.elegida ? 'bg-emerald-600 text-white' : 'border border-border hover:bg-muted'
                }`}
              >
                {d.elegida ? <><Check className="size-4" /> Elegida</> : <><Plus className="size-4" /> Elegir</>}
              </button>
            </div>

            <p className="rounded-lg bg-muted/60 px-3 py-2 text-xs"><span className="font-semibold">{d.score}%</span> · {d.motivo}</p>

            <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
              {dato('Ambientes', d.ambientes)}
              {dato('Dormitorios', d.dormitorios)}
              {dato('Baños', d.banos != null ? `${d.banos}${d.toilettes ? ` + ${d.toilettes} toil.` : ''}` : null)}
              {dato('Área total', (d.m2_terreno ?? d.m2_total) != null ? `${d.m2_terreno ?? d.m2_total} m²` : null)}
              {dato('Área cubierta', d.m2_cubiertos != null ? `${d.m2_cubiertos.toLocaleString('es-AR')} m²` : null)}
              {dato('Antigüedad', d.antiguedad != null ? `${d.antiguedad} años` : null)}
              {dato('Orientación', d.orientacion)}
              {dato('Precio/m²', d.precio && d.m2_cubiertos ? `${d.moneda} ${Math.round(d.precio / d.m2_cubiertos).toLocaleString('es-AR')}` : null)}
              {dato('Cocheras', d.cocheras)}
              {dato('Apto crédito', d.apto_credito == null ? null : d.apto_credito ? 'Sí' : 'No')}
            </div>

            {d.descripcion && (
              <section className="space-y-1">
                <h3 className="text-sm font-semibold">Descripción</h3>
                <p className="whitespace-pre-line text-sm text-muted-foreground">{d.descripcion}</p>
              </section>
            )}

            {d.lat != null && d.lng != null && (
              <div className="h-48 overflow-hidden rounded-xl border border-border">
                <ZonaMap lat={d.lat} lng={d.lng} radio={150} />
              </div>
            )}

            <section className="space-y-1.5">
              <h3 className="text-sm font-semibold">Dónde está publicada</h3>
              <ul className="divide-y divide-border rounded-lg border border-border text-sm">
                {d.publicaciones.map((p) => (
                  <li key={p.id} className="flex items-center justify-between gap-2 px-3 py-2">
                    <span className="capitalize">{p.fuente ?? 'Sin fuente'}{p.baja_at && <span className="ml-2 text-xs text-orange-600">dada de baja</span>}</span>
                    <span className="flex items-center gap-3">
                      <span className="text-xs text-muted-foreground">{fmt(p.precio, p.moneda)}</span>
                      {p.url_origen && (
                        <a href={p.url_origen} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-xs underline-offset-2 hover:underline">
                          Ver listado original <ExternalLink className="size-3" />
                        </a>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </section>

            <section className="space-y-1.5">
              <h3 className="text-sm font-semibold">Historial de precios</h3>
              {d.historial.length === 0 ? (
                <p className="text-xs text-muted-foreground">Sin cambios registrados.</p>
              ) : (
                <ul className="divide-y divide-border rounded-lg border border-border text-sm">
                  {d.historial.map((h, i) => (
                    <li key={`${h.visto_at}-${i}`} className="flex justify-between px-3 py-2">
                      <span className="text-xs text-muted-foreground">{new Date(h.visto_at).toLocaleDateString('es-AR')}</span>
                      <span className={h.vigente ? 'font-medium' : 'text-muted-foreground line-through'}>{fmt(h.precio, h.moneda)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {!d.baja_at && (
              <button
                onClick={noDisponible}
                disabled={trabajando}
                className="text-xs text-muted-foreground underline-offset-2 hover:text-red-600 hover:underline print:hidden"
              >
                Marcar como no disponible
              </button>
            )}
            {error && <p className="text-xs text-red-600">{error}</p>}
          </div>
        )}
      </div>
    </div>
  )
}
