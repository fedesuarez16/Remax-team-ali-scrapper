'use client'
import { useEffect, useRef, useState } from 'react'
import dynamic from 'next/dynamic'
import Link from 'next/link'
import { ArrowRight, ChevronDown, CircleCheck, Loader2, MapPin, Search } from 'lucide-react'
import { useAcm } from '@/components/acm/AcmContext'
import { Dictado, sumarDictado } from '@/components/acm/Dictado'
import { FotosGrid } from '@/components/acm/FotosGrid'
import { ImportarEnlace } from '@/components/acm/ImportarEnlace'
import { usePlaceSearch, type Place } from '@/hooks/usePlaceSearch'
import {
  CONSERVACION, EVENTO_BUSCAR_DIRECCION, OPERACIONES, TIPOS, propiedadCompleta,
  type Acm, type Conservacion, type Operacion, type TipoPropiedad,
} from '@/lib/acm'

const ZonaMap = dynamic(() => import('@/components/acm/ZonaMap'), {
  ssr: false,
  loading: () => <div className="h-full w-full animate-pulse bg-muted" />,
})

const campo = 'w-full rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring'

/** Pestaña Propiedad: la propiedad a tasar, guardada sola. */
export function PropiedadForm() {
  const { acm } = useAcm()
  const ubicada = Boolean(acm.direccion && acm.lat != null && acm.lng != null)
  const caracteristicas = acm.m2_cubiertos != null && acm.dormitorios != null

  return (
    <div className="mx-auto grid max-w-6xl gap-4 p-4 sm:p-6 lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="space-y-3">
        <Seccion titulo="Importar desde un enlace" completa={Boolean(acm.url_origen)}>
          <ImportarEnlace />
        </Seccion>
        <Seccion titulo="Ubicación" completa={ubicada}>
          <Ubicacion />
        </Seccion>
        <Seccion titulo="Características" completa={caracteristicas}>
          <Caracteristicas />
        </Seccion>
        <Seccion titulo="Fotos" completa={acm.fotos.length > 0}>
          <FotosGrid />
        </Seccion>
        <div className="flex justify-end">
          <Link
            href={`/acm/${acm.id}/comparables`}
            aria-disabled={!propiedadCompleta(acm)}
            className={`flex items-center gap-2 rounded-lg bg-foreground px-4 py-2 text-sm font-medium text-background ${
              propiedadCompleta(acm) ? 'hover:bg-foreground/85' : 'pointer-events-none opacity-40'
            }`}
          >
            Buscar comparables <ArrowRight className="size-4" />
          </Link>
        </div>
        {!propiedadCompleta(acm) && (
          <p className="text-right text-xs text-muted-foreground">
            Completá la ubicación, la superficie cubierta y los dormitorios para buscar comparables.
          </p>
        )}
      </div>

      <aside className="lg:sticky lg:top-4 lg:self-start">
        <ZonaBusqueda />
      </aside>
    </div>
  )
}

function Seccion({ titulo, completa, children }: { titulo: string; completa: boolean; children: React.ReactNode }) {
  const [abierta, setAbierta] = useState(true)
  return (
    <section className="rounded-xl border border-border bg-card">
      <button onClick={() => setAbierta((v) => !v)} className="flex w-full items-center justify-between px-4 py-3">
        <span className="flex items-center gap-2 text-sm font-semibold">
          {completa
            ? <CircleCheck className="size-4 text-emerald-600 dark:text-emerald-400" />
            : <span className="size-4 rounded-full border border-border" />}
          {titulo}
        </span>
        <ChevronDown className={`size-4 text-muted-foreground transition ${abierta ? 'rotate-180' : ''}`} />
      </button>
      {abierta && <div className="border-t border-border px-4 py-4">{children}</div>}
    </section>
  )
}

/** "Calle 13 1234, City Bell, La Plata" → "City Bell, La Plata" (el título por defecto). */
function zonaDe(label: string): string {
  const partes = label.split(',').map((p) => p.trim()).filter(Boolean)
  return partes.length > 1 ? partes.slice(1).join(', ') : label
}

function Ubicacion() {
  const { acm, guardar } = useAcm()
  const [cambiando, setCambiando] = useState(!acm.direccion)
  const [q, setQ] = useState('')
  const { places, loading, error } = usePlaceSearch(q)

  // Lo que trajo el import y no se pudo ubicar queda escrito en el buscador.
  useEffect(() => {
    const precargar = (e: Event) => {
      setQ(String((e as CustomEvent<string>).detail ?? ''))
      setCambiando(true)
    }
    window.addEventListener(EVENTO_BUSCAR_DIRECCION, precargar)
    return () => window.removeEventListener(EVENTO_BUSCAR_DIRECCION, precargar)
  }, [])

  const elegir = (p: Place) => {
    const patch: Partial<Acm> = { direccion: p.label, lat: p.lat, lng: p.lng }
    if (!acm.titulo) patch.titulo = zonaDe(p.label)
    guardar(patch)
    setCambiando(false)
    setQ('')
  }

  if (!cambiando && acm.direccion && acm.lat != null && acm.lng != null) {
    return (
      <div className="flex items-start justify-between gap-3">
        <div className="flex gap-2">
          <MapPin className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
          <div>
            <p className="text-sm">{acm.direccion}</p>
            <p className="text-xs text-muted-foreground">
              {acm.lat.toFixed(5)}, {acm.lng.toFixed(5)}
            </p>
          </div>
        </div>
        <button onClick={() => setCambiando(true)} className="text-xs font-medium text-muted-foreground hover:text-foreground">
          Cambiar
        </button>
      </div>
    )
  }

  return (
    <div className="relative space-y-1">
      <div className="relative">
        <Search className="absolute left-3 top-2.5 size-4 text-muted-foreground" />
        <input
          autoFocus={Boolean(acm.direccion)}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Escribí la dirección (calle, número y localidad)"
          className={`${campo} pl-9`}
        />
        {loading && <Loader2 className="absolute right-3 top-2.5 size-4 animate-spin text-muted-foreground" />}
      </div>
      {places.length > 0 && (
        <ul className="absolute z-10 w-full overflow-hidden rounded-lg border border-border bg-card shadow-lg">
          {places.map((p) => (
            <li key={p.id}>
              <button onClick={() => elegir(p)} className="w-full px-3 py-2 text-left text-sm hover:bg-muted">
                {p.label}
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
      {acm.direccion && (
        <button onClick={() => setCambiando(false)} className="text-xs text-muted-foreground hover:text-foreground">
          Cancelar
        </button>
      )}
    </div>
  )
}

type CampoNumero = 'm2_cubiertos' | 'm2_semicubiertos' | 'm2_descubiertos' | 'm2_terreno'
  | 'ambientes' | 'dormitorios' | 'banos' | 'toilettes' | 'cocheras' | 'antiguedad'

function Numero({ k, label, obligatorio, sufijo }: { k: CampoNumero; label: string; obligatorio?: boolean; sufijo?: string }) {
  const { acm, guardar } = useAcm()
  const vacio = obligatorio && acm[k] == null
  return (
    <label className="space-y-1">
      <span className="text-xs text-muted-foreground">
        {label}{obligatorio && <span className="text-red-500"> *</span>}
      </span>
      <div className="relative">
        <input
          type="number"
          min={0}
          inputMode="numeric"
          value={acm[k] ?? ''}
          onChange={(e) => guardar({ [k]: e.target.value === '' ? null : Number(e.target.value) })}
          className={`${campo} ${sufijo ? 'pr-9' : ''} ${vacio ? 'border-amber-400' : ''}`}
        />
        {sufijo && <span className="absolute right-3 top-2 text-xs text-muted-foreground">{sufijo}</span>}
      </div>
    </label>
  )
}

function Check({ k, label }: { k: 'es_ph' | 'jardin' | 'piscina'; label: string }) {
  const { acm, guardar } = useAcm()
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={acm[k]} onChange={(e) => guardar({ [k]: e.target.checked })} />
      {label}
    </label>
  )
}

function Caracteristicas() {
  const { acm, guardar } = useAcm()
  // El dictado llega por frases, a veces varias seguidas: se suma sobre el
  // último texto (ref), no sobre el de este render, para no perder ninguna.
  const descripcion = useRef(acm.descripcion ?? '')
  useEffect(() => {
    descripcion.current = acm.descripcion ?? ''
  }, [acm.descripcion])
  const setDescripcion = (f: (actual: string) => string) => {
    descripcion.current = f(descripcion.current)
    guardar({ descripcion: descripcion.current })
  }
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="space-y-1">
          <span className="text-xs text-muted-foreground">Operación</span>
          <select value={acm.operacion} onChange={(e) => guardar({ operacion: e.target.value as Operacion })} className={campo}>
            {Object.entries(OPERACIONES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-muted-foreground">Tipología</span>
          <select value={acm.tipo_propiedad} onChange={(e) => guardar({ tipo_propiedad: e.target.value as TipoPropiedad })} className={campo}>
            {Object.entries(TIPOS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-muted-foreground">Estado</span>
          <select
            value={acm.estado_conservacion}
            onChange={(e) => guardar({ estado_conservacion: e.target.value as Conservacion })}
            className={campo}
          >
            {Object.entries(CONSERVACION).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Numero k="m2_cubiertos" label="Sup. cubierta" sufijo="m²" obligatorio />
        <Numero k="m2_semicubiertos" label="Semicubierta" sufijo="m²" />
        <Numero k="m2_descubiertos" label="Descubierta" sufijo="m²" />
        <Numero k="m2_terreno" label="Terreno" sufijo="m²" />
      </div>

      <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
        <Numero k="ambientes" label="Ambientes" />
        <Numero k="dormitorios" label="Dormitorios" obligatorio />
        <Numero k="banos" label="Baños" />
        <Numero k="toilettes" label="Toilettes" />
        <Numero k="cocheras" label="Cocheras" />
        <Numero k="antiguedad" label="Antigüedad" sufijo="años" />
      </div>

      <div className="flex flex-wrap gap-5">
        <Check k="es_ph" label="Casa tipo PH" />
        <Check k="jardin" label="Jardín" />
        <Check k="piscina" label="Piscina" />
      </div>

      <label className="block space-y-1">
        <span className="flex items-center gap-2 text-xs text-muted-foreground">
          Descripción de la propiedad
          <span className="rounded bg-violet-500/10 px-1.5 py-0.5 text-[10px] font-medium text-violet-600 dark:text-violet-400">
            la usa la IA
          </span>
        </span>
        <textarea
          rows={5}
          value={acm.descripcion ?? ''}
          onChange={(e) => guardar({ descripcion: e.target.value })}
          placeholder="Contá cómo es: orientación, estado, mejoras, lo que la hace distinta."
          className={campo}
        />
      </label>
      <Dictado onTexto={(frase) => setDescripcion((actual) => sumarDictado(actual, frase))} />
    </div>
  )
}

function ZonaBusqueda() {
  const { acm } = useAcm()
  const ubicada = acm.lat != null && acm.lng != null
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between px-4 py-3">
        <span className="text-sm font-semibold">Zona de búsqueda</span>
        <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium">
          {acm.radio_m >= 1000 ? `${(acm.radio_m / 1000).toLocaleString('es-AR')} km` : `${acm.radio_m} m`}
        </span>
      </div>
      <div className="h-48 border-y border-border">
        {ubicada ? (
          <ZonaMap lat={acm.lat!} lng={acm.lng!} radio={acm.radio_m} />
        ) : (
          <div className="flex h-full items-center justify-center bg-muted/50 px-6 text-center text-xs text-muted-foreground">
            Cargá la dirección para ver la zona.
          </div>
        )}
      </div>
      <div className="space-y-1 px-4 py-3">
        <p className="text-sm">{acm.direccion ?? 'Sin dirección'}</p>
        <p className="text-xs text-muted-foreground">
          {TIPOS[acm.tipo_propiedad]} · {OPERACIONES[acm.operacion]}
        </p>
        <p className="pt-1 text-xs text-muted-foreground">El radio se ajusta en la pestaña Comparables.</p>
      </div>
    </div>
  )
}
