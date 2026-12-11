'use client'
import { useCallback, useEffect, useMemo, useState } from 'react'
import dynamic from 'next/dynamic'
import Link from 'next/link'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { ArrowRight, Check, Home, Loader2, Map as MapIcon, Pencil, Plus, Search, Trash2, X } from 'lucide-react'
import { useAcm } from '@/components/acm/AcmContext'
import { ComparableDetalle } from '@/components/acm/ComparableDetalle'
import { CLAVES_FILTRO, FiltrosMenu, OrdenMenu } from '@/components/acm/FiltrosComparables'
import {
  direccionPartes, duracion, guardarAcm, listarComparables, marcarComparable, propiedadCompleta,
  radioLegible, type Comparable, type ComparablesRespuesta,
} from '@/lib/acm'

const ComparablesMap = dynamic(() => import('@/components/acm/ComparablesMap'), {
  ssr: false,
  loading: () => <div className="h-full w-full animate-pulse bg-muted" />,
})

const sinTildes = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

/**
 * Pestaña Comparables: buscar en el radio (o en la zona dibujada), puntuar,
 * filtrar, ordenar y elegir los que van al informe.
 *
 * Todo el estado de la vista vive en la URL (filtros, orden, IA, búsqueda,
 * Todas/Elegidas, mapa y el detalle abierto en `?prop=`): refrescar o compartir
 * el link deja la pantalla igual. El radio y la zona se guardan en el ACM.
 */
export function ComparablesTab() {
  const { acm, guardar, setAcm } = useAcm()
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const [radio, setRadio] = useState(acm.radio_m)
  const [datos, setDatos] = useState<ComparablesRespuesta | null>(null)
  const [cargando, setCargando] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [q, setQ] = useState(params.get('q') ?? '')
  const [dibujo, setDibujo] = useState<[number, number][] | null>(null)
  const listo = propiedadCompleta(acm)
  const filtro = params.get('ver') === 'elegidas' ? 'elegidas' : 'todas'
  const conMapa = params.get('mapa') !== '0'
  const propAbierta = params.get('prop')
  const zona = acm.zona_poligono && acm.zona_poligono.length >= 3 ? acm.zona_poligono : null

  const setParams = useCallback((cambios: Record<string, string | null>) => {
    const sp = new URLSearchParams(window.location.search)
    for (const [k, v] of Object.entries(cambios)) {
      if (v === null || v === '') sp.delete(k)
      else sp.set(k, v)
    }
    const qs = sp.toString()
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
  }, [pathname, router])

  // La búsqueda por texto se tipea: va a la URL con debounce.
  useEffect(() => {
    const t = setTimeout(() => {
      if (q !== (params.get('q') ?? '')) setParams({ q: q || null })
    }, 300)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q])

  // Lo que viaja al backend: filtros + orden + IA + radio. La zona sale del ACM guardado.
  const consulta = useMemo(() => {
    const sp = new URLSearchParams()
    for (const k of [...CLAVES_FILTRO, 'orden', 'ia'] as const) {
      const v = params.get(k)
      if (v) sp.set(k, v)
    }
    if (!zona) sp.set('radio_m', String(radio))
    return sp.toString()
  }, [params, radio, zona])
  const claveZona = JSON.stringify(zona)

  // Vuelve a buscar cuando cambian filtros, orden, radio o zona (con debounce: el slider dispara mucho).
  useEffect(() => {
    if (!listo) return
    const ctrl = new AbortController()
    const t = setTimeout(() => {
      setCargando(true)
      listarComparables(acm.id, consulta, ctrl.signal)
        .then((d) => {
          setDatos(d)
          setError(null)
        })
        .catch((e) => {
          if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudieron buscar comparables.')
        })
        .finally(() => {
          if (!ctrl.signal.aborted) setCargando(false)
        })
    }, 400)
    return () => {
      clearTimeout(t)
      ctrl.abort()
    }
  }, [acm.id, consulta, claveZona, listo])

  const cambiarRadio = (m: number) => {
    setRadio(m)
    guardar({ radio_m: m })
  }

  // La zona se guarda en el momento (no por el autosave): la búsqueda la lee de la base.
  const guardarZona = async (puntos: [number, number][] | null) => {
    try {
      await guardarAcm(acm.id, { zona_poligono: puntos })
      setAcm({ ...acm, zona_poligono: puntos })
      setDibujo(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo guardar la zona.')
    }
  }

  const actualizar = (id: string, cambio: Partial<Comparable> | null) =>
    setDatos((d) => {
      if (!d) return d
      const comparables = cambio === null
        ? d.comparables.filter((c) => c.id !== id)
        : d.comparables.map((c) => (c.id === id ? { ...c, ...cambio } : c))
      return { ...d, comparables, total: comparables.length }
    })

  const marcar = async (id: string, eraElegida: boolean, cambio: { elegida?: boolean; descartada?: boolean }) => {
    const antes = datos
    const elegidosAntes = acm.elegidos
    // Optimista: el contador de la pestaña y del botón cambian al instante.
    if (cambio.descartada) actualizar(id, null)
    else actualizar(id, { elegida: Boolean(cambio.elegida) })
    const delta = cambio.elegida ? (eraElegida ? 0 : 1) : eraElegida ? -1 : 0
    setAcm({ ...acm, elegidos: elegidosAntes + delta })
    try {
      const { elegidos } = await marcarComparable(acm.id, id, cambio)
      setAcm({ ...acm, elegidos })
    } catch (e) {
      setDatos(antes)
      setAcm({ ...acm, elegidos: elegidosAntes })
      setError(e instanceof Error ? e.message : 'No se pudo guardar.')
    }
  }

  const visibles = useMemo(() => {
    const t = sinTildes((params.get('q') ?? '').trim())
    return (datos?.comparables ?? []).filter((c) =>
      (filtro === 'todas' || c.elegida)
      && (!t || sinTildes(`${c.direccion ?? ''} ${c.titulo ?? ''}`).includes(t)))
  }, [datos, filtro, params])

  const irATarjeta = (id: string) =>
    document.getElementById(`comp-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })

  if (!listo) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
        <p className="text-sm font-medium">Primero completá la propiedad</p>
        <p className="max-w-sm text-xs text-muted-foreground">
          Necesitamos la ubicación, la superficie cubierta y los dormitorios para buscar comparables.
        </p>
        <Link href={`/acm/${acm.id}/propiedad`} className="text-sm underline underline-offset-2">Ir a Propiedad</Link>
      </div>
    )
  }

  const total = datos?.total ?? 0
  const elegidas = datos?.comparables.filter((c) => c.elegida).length ?? acm.elegidos
  const enDetalle = datos?.comparables.find((c) => c.id === propAbierta)

  return (
    <div className="flex h-full flex-col">
      <div className="space-y-3 border-b border-border bg-background px-4 py-3 sm:px-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold">
              {total} comparables {cargando && <Loader2 className="size-4 animate-spin text-muted-foreground" />}
              {datos?.ordenada_ia && (
                <span className="rounded-full bg-violet-500/10 px-2 py-0.5 text-[11px] font-medium text-violet-700 dark:text-violet-300">
                  ✓ Ordenada con IA
                </span>
              )}
            </h2>
            <p className="text-xs text-muted-foreground">
              {zona ? 'Dentro de la zona que dibujaste.' : `A ${radioLegible(radio)} de tu propiedad.`} Marcá las que van al informe.
            </p>
          </div>
          <Link
            href={`/acm/${acm.id}/informe`}
            className="flex items-center gap-2 rounded-lg bg-foreground px-4 py-2 text-sm font-medium text-background hover:bg-foreground/85"
          >
            Armar informe · {acm.elegidos} <ArrowRight className="size-4" />
          </Link>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-border bg-card p-0.5 text-xs">
            {(['todas', 'elegidas'] as const).map((f) => (
              <button
                key={f}
                onClick={() => setParams({ ver: f === 'todas' ? null : f })}
                className={`rounded-md px-2.5 py-1 ${filtro === f ? 'bg-foreground text-background' : 'text-muted-foreground'}`}
              >
                {f === 'todas' ? `Todas ${total}` : `Elegidas ${elegidas}`}
              </button>
            ))}
          </div>
          <div className="relative min-w-48 flex-1 sm:max-w-xs">
            <Search className="absolute left-2.5 top-2 size-4 text-muted-foreground" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Buscar dirección o barrio"
              className="w-full rounded-lg border border-border bg-card py-1.5 pl-8 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring"
            />
          </div>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <FiltrosMenu params={params} set={setParams} />
            <OrdenMenu params={params} set={setParams} />
            <button
              onClick={() => setParams({ mapa: conMapa ? '0' : null })}
              className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs ${
                conMapa ? 'border-foreground bg-foreground text-background' : 'border-border bg-card text-muted-foreground'
              }`}
            >
              <MapIcon className="size-3.5" /> Mapa
            </button>
          </div>
        </div>
        {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
      </div>

      <div className={`grid min-h-0 flex-1 ${conMapa ? 'lg:grid-cols-2' : ''}`}>
        {conMapa && (
          <div className="relative h-72 border-b border-border lg:h-auto lg:border-b-0 lg:border-r">
            <ComparablesMap
              lat={acm.lat!}
              lng={acm.lng!}
              radio={radio}
              zona={zona}
              dibujo={dibujo}
              onPunto={(p) => setDibujo((d) => [...(d ?? []), p])}
              comparables={visibles}
              onElegirTarjeta={irATarjeta}
            />
            {dibujo ? (
              <div className="absolute inset-x-3 top-3 z-[500] space-y-2 rounded-lg border border-border bg-card/95 p-3 shadow">
                <p className="text-xs">Marcá la zona en el mapa. Tocá al menos 3 puntos alrededor del área que te interesa.</p>
                <div className="flex gap-2">
                  <button
                    disabled={dibujo.length < 3}
                    onClick={() => guardarZona(dibujo)}
                    className="rounded-md bg-foreground px-3 py-1 text-xs font-medium text-background disabled:opacity-40"
                  >
                    Listo
                  </button>
                  <button
                    disabled={dibujo.length === 0}
                    onClick={() => setDibujo((d) => (d ?? []).slice(0, -1))}
                    className="rounded-md border border-border px-3 py-1 text-xs disabled:opacity-40"
                  >
                    Deshacer
                  </button>
                  <button onClick={() => setDibujo(null)} className="rounded-md px-3 py-1 text-xs text-muted-foreground hover:text-foreground">
                    Cancelar
                  </button>
                </div>
              </div>
            ) : (
              <div className="absolute left-3 top-3 z-[500] w-56 space-y-2 rounded-lg border border-border bg-card/95 p-3 shadow">
                {zona ? (
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold">Zona dibujada</span>
                    <button onClick={() => guardarZona(null)} className="flex items-center gap-1 text-muted-foreground hover:text-red-600">
                      <X className="size-3.5" /> Borrar zona
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="flex items-center justify-between text-[11px] font-semibold tracking-wide">
                      <span>RADIO</span>
                      <span>{radioLegible(radio)}</span>
                    </div>
                    <input
                      type="range"
                      min={100}
                      max={3000}
                      step={100}
                      value={radio}
                      onChange={(e) => cambiarRadio(Number(e.target.value))}
                      className="w-full"
                    />
                  </>
                )}
                <button onClick={() => setDibujo([])} className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
                  <Pencil className="size-3" /> {zona ? 'Dibujar otra zona' : 'Dibujar zona'}
                </button>
              </div>
            )}
            {datos?.hay_mas && !dibujo && (
              <div className="absolute inset-x-3 bottom-3 z-[500] rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900 shadow dark:bg-amber-950 dark:text-amber-100">
                Hay más resultados en esta zona. Achicá el radio o afiná los filtros para verlos todos.
              </div>
            )}
          </div>
        )}
        <div className="min-h-0 space-y-3 overflow-y-auto p-4 sm:p-6">
          {visibles.map((c) => (
            <Tarjeta
              key={c.id}
              c={c}
              onAbrir={() => setParams({ prop: c.id })}
              onElegir={() => marcar(c.id, c.elegida, { elegida: !c.elegida })}
              onDescartar={() => marcar(c.id, c.elegida, { descartada: true })}
            />
          ))}
          {datos && visibles.length === 0 && (
            <p className="py-10 text-center text-sm text-muted-foreground">
              {filtro === 'elegidas'
                ? 'Todavía no elegiste ninguna.'
                : params.get('q') ? 'Ninguna coincide con la búsqueda.' : 'No hay avisos con estos filtros. Probá agrandar el radio o sacar filtros.'}
            </p>
          )}
          {!datos && !error && <p className="py-10 text-center text-sm text-muted-foreground">Buscando comparables…</p>}
        </div>
      </div>

      {propAbierta && (
        <ComparableDetalle
          key={propAbierta}
          acmId={acm.id}
          propId={propAbierta}
          onCerrar={() => setParams({ prop: null })}
          onElegir={(elegida) => marcar(propAbierta, enDetalle?.elegida ?? !elegida, { elegida })}
        />
      )}
    </div>
  )
}

function Estado({ c }: { c: Comparable }) {
  const [ahora] = useState(() => Date.now())
  const desde = c.publicado_at ?? c.created_at
  const bajo = c.precio_anterior && c.precio && c.precio_anterior > c.precio
    ? Math.round(((c.precio_anterior - c.precio) / c.precio_anterior) * 100)
    : 0
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      {c.baja_at ? (
        <span className="flex items-center gap-1.5 text-orange-700 dark:text-orange-400">
          <span className="size-1.5 rounded-full bg-orange-500" />
          Dada de baja hace {duracion(ahora - new Date(c.baja_at).getTime())}
          {desde && ` · activa ${duracion(new Date(c.baja_at).getTime() - new Date(desde).getTime())}`}
        </span>
      ) : desde ? (
        <span className="flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400">
          <span className="size-1.5 rounded-full bg-emerald-500" />
          Publicada hace {duracion(ahora - new Date(desde).getTime())}
        </span>
      ) : null}
      {bajo > 0 && (
        <span className="rounded bg-sky-500/10 px-1.5 py-0.5 font-medium text-sky-700 dark:text-sky-400">Bajó {bajo}%</span>
      )}
    </div>
  )
}

function Dato({ label, valor, extra }: { label: string; valor: string; extra?: string }) {
  return (
    <div>
      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="text-sm font-medium">
        {valor}
        {extra && <span className="ml-1 text-xs font-normal text-muted-foreground">{extra}</span>}
      </p>
    </div>
  )
}

function Tarjeta({ c, onAbrir, onElegir, onDescartar }: { c: Comparable; onAbrir: () => void; onElegir: () => void; onDescartar: () => void }) {
  const n = (v: number | null, suf = '') => (v == null ? '—' : `${v}${suf}`)
  const extraM2 = (c.m2_semicubiertos ?? 0) + (c.m2_descubiertos ?? 0)
  // Misma superficie que usa el cálculo: la cubierta.
  const usdM2 = c.precio && c.m2_cubiertos ? Math.round(c.precio / c.m2_cubiertos) : null
  const color = c.score >= 70 ? 'bg-emerald-600' : c.score >= 50 ? 'bg-amber-500' : 'bg-red-500'
  const foto = c.imagenes?.[0]

  return (
    <article
      id={`comp-${c.id}`}
      className={`overflow-hidden rounded-xl border bg-card ${c.elegida ? 'border-emerald-500 ring-1 ring-emerald-500' : 'border-border'}`}
    >
      <div className="flex gap-3 p-3">
        <button onClick={onAbrir} aria-label="Ver detalle" className="relative size-24 shrink-0 overflow-hidden rounded-lg bg-muted">
          {foto ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={foto} alt="" className="size-full object-cover" />
          ) : (
            <div className="flex size-full items-center justify-center text-muted-foreground/50"><Home className="size-6" /></div>
          )}
          <span className={`absolute left-1 top-1 rounded px-1.5 text-[11px] font-bold text-white ${c.elegida ? 'bg-emerald-600' : 'bg-black/70'}`}>
            {c.numero}
          </span>
        </button>
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-start justify-between gap-2">
            <p onClick={onAbrir} className="cursor-pointer text-base font-semibold hover:underline">
              {c.precio != null ? `${c.moneda ?? ''} ${c.precio.toLocaleString('es-AR')}` : 'Preguntar precio'}
              {usdM2 != null && (
                <span className="ml-2 text-xs font-normal text-muted-foreground">
                  {c.moneda} {usdM2.toLocaleString('es-AR')}/m²
                </span>
              )}
            </p>
            <span
              title={[
                `${c.etiqueta} (${c.score}%)`,
                ...c.factores.map((f) =>
                  `${f.nombre[0].toUpperCase()}${f.nombre.slice(1)} · peso ${f.peso}: ${Math.round(f.similitud * 100)}% (${f.comp} contra ${f.sujeto})`),
              ].join('\n')}
              className={`shrink-0 cursor-help rounded-full px-2 py-0.5 text-xs font-semibold text-white ${color}`}
            >
              {c.score}%
            </span>
          </div>
          <p className="truncate text-xs text-muted-foreground">{direccionPartes(c.direccion) || c.titulo || 'Sin dirección'}</p>
          <Estado c={c} />
        </div>
      </div>

      <div className="grid grid-cols-3 gap-x-3 gap-y-2 border-t border-border px-3 py-2.5 sm:grid-cols-6">
        <Dato label="Superficie" valor={n(c.m2_cubiertos, ' m²')} extra={extraM2 ? `+${extraM2} m²` : undefined} />
        <Dato label="Ambientes" valor={n(c.ambientes)} />
        <Dato label="Dormitorios" valor={n(c.dormitorios)} />
        <Dato label="Baños" valor={n(c.banos)} extra={c.toilettes ? `+${c.toilettes} toilette` : undefined} />
        <Dato label="Antigüedad" valor={n(c.antiguedad, ' años')} />
        <Dato label="Distancia" valor={c.distancia_m == null ? '—' : `${c.distancia_m} m`} />
      </div>

      <p className="border-t border-border px-3 py-2 text-xs text-muted-foreground">{c.motivo}</p>

      <div className="flex items-center justify-between gap-2 border-t border-border px-3 py-2">
        <span className="truncate text-xs text-muted-foreground">
          {c.url_origen ? (
            <a href={c.url_origen} target="_blank" rel="noreferrer" className="hover:underline">{c.fuente ?? 'Ver aviso'}</a>
          ) : c.fuente}
        </span>
        <div className="flex items-center gap-2">
          {!c.elegida && (
            <button onClick={onDescartar} aria-label="Descartar" title="Descartar" className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-red-600">
              <Trash2 className="size-4" />
            </button>
          )}
          <button
            onClick={onElegir}
            className={`flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium ${
              c.elegida ? 'bg-emerald-600 text-white' : 'border border-border hover:bg-muted'
            }`}
          >
            {c.elegida ? <><Check className="size-3.5" /> Elegida</> : <><Plus className="size-3.5" /> Elegir</>}
          </button>
        </div>
      </div>
    </article>
  )
}
