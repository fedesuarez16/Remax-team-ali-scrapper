'use client'
import { useState } from 'react'
import {
  Bath, BedDouble, Check, CheckCircle2, ChevronLeft, ChevronRight, ExternalLink, House,
  LayoutGrid, Loader2, MapPin, Plus, Ruler, Scan, Sparkles, Trash2,
} from 'lucide-react'
import { PropertyPhoto } from '@/components/property/PropertyPhoto'
import type { Property } from '@/hooks/useSSEStream'
import { IndicadoresBar } from '@/components/properties/IndicadoresBar'
import type { Indicadores, PropertyConIndicadores } from '@/lib/indicadores'
import { operacionLabel } from '@/lib/operacion'
import { borrarPropiedades } from '@/lib/properties'
import { cn } from '@/lib/utils'

const fmtNum = (n: number) => new Intl.NumberFormat('es-AR', { maximumFractionDigits: 0 }).format(n)
const simbolo = (p: Property) => (p.moneda === 'ARS' ? '$' : 'US$')

function fmtPrice(p: Property) {
  if (p.precio == null) return 'Consultar'
  return `${simbolo(p)} ${fmtNum(p.precio)}${p.tipo_operacion !== 'venta' ? '/mes' : ''}`
}

/** "Calle 21 A 2249, City Bell" → calle y localidad. Sin coma no hay localidad. */
function partirDireccion(dir: string): { calle: string; localidad: string | null } {
  const [calle, ...resto] = dir.split(',').map((x) => x.trim()).filter(Boolean)
  // Algunos portales pegan texto del aviso tras la coma ("City Bell. Tiene 1.600 M2…").
  const localidad = resto[0]?.split('.')[0].trim() || null
  return { calle: calle ?? dir, localidad: localidad && localidad.length <= 30 ? localidad : null }
}

/** "Hace 8 horas" desde que la propiedad entró a la base. */
function haceCuanto(iso: string): string {
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return ''
  const seg = Math.round((t - Date.now()) / 1000)
  const rtf = new Intl.RelativeTimeFormat('es-AR', { numeric: 'auto' })
  const pasos: [Intl.RelativeTimeFormatUnit, number][] = [
    ['year', 31536000], ['month', 2592000], ['week', 604800],
    ['day', 86400], ['hour', 3600], ['minute', 60],
  ]
  for (const [unidad, s] of pasos) {
    if (Math.abs(seg) >= s) {
      const txt = rtf.format(Math.round(seg / s), unidad)
      return txt.charAt(0).toUpperCase() + txt.slice(1)
    }
  }
  return 'Recién'
}

/** Fotos con flechas y puntitos. Los puntos se cortan en 5 para no tapar la foto. */
function Galeria({ imagenes, alt }: { imagenes: string[]; alt: string }) {
  const [i, setI] = useState(0)
  const total = imagenes.length
  const mover = (e: React.MouseEvent, d: number) => {
    e.stopPropagation()
    setI((prev) => (prev + d + total) % total)
  }
  const desde = Math.min(Math.max(0, i - 2), Math.max(0, total - 5))
  return (
    <>
      <PropertyPhoto
        key={imagenes[i]}
        src={imagenes[i]}
        alt={alt}
        imgClassName="h-full w-full object-cover"
        boxClassName="h-full w-full"
      />
      {total > 1 && (
        <>
          <button
            onClick={(e) => mover(e, -1)}
            aria-label="Foto anterior"
            className="absolute left-2 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-slate-700 opacity-0 shadow transition group-hover:opacity-100"
          >
            <ChevronLeft className="size-4" />
          </button>
          <button
            onClick={(e) => mover(e, 1)}
            aria-label="Foto siguiente"
            className="absolute right-2 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-slate-700 opacity-0 shadow transition group-hover:opacity-100"
          >
            <ChevronRight className="size-4" />
          </button>
          <div className="absolute bottom-2.5 left-1/2 flex -translate-x-1/2 gap-1.5">
            {imagenes.slice(desde, desde + 5).map((src, j) => (
              <span
                key={`${src}-${j}`}
                className={cn(
                  'size-2 rounded-full transition',
                  desde + j === i ? 'bg-white' : 'bg-white/50'
                )}
              />
            ))}
          </div>
        </>
      )}
    </>
  )
}

const FUENTE_LABEL: Record<string, string> = {
  zonaprop: 'ZonaProp',
  mercadolibre: 'MercadoLibre',
  argenprop: 'Argenprop',
  remax: 'RE/MAX',
  century21: 'CENTURY 21',
  inmobusqueda: 'InmoBúsqueda',
  mauroperri: 'Mauro Perri',
  urquiza: 'Urquiza Propiedades',
  kwsuma: 'KW Suma',
  dacalbr: 'Dacal Bienes Raíces',
  keymex: 'Keymex La Plata',
  albertodacal: 'Alberto Dacal',
  remaxroble: 'RE/MAX Roble',
  axion: 'Axion Group',
  sabella: 'Sabella Propiedades',
  yacoub: 'Yacoub',
  piazza: 'Piazza Propiedades',
  feysulaj: 'Feysulaj Propiedades',
  arraras: 'Arrarás Propiedades',
  prado: 'Prado Propiedades',
  reyesaversa: 'Reyes Aversa Propiedades',
  doorotero: 'Door Otero Rossi CB',
  oterorossilp: 'Otero Rossi LP',
  peterspuhl: 'Peter Puhl Company',
  pabloamado: 'Pablo Amado Propiedades',
  jeronimoponce: 'Jerónimo Ponce Propiedades',
  manuelponce: 'Manuel Ponce Propiedades',
  babenco: 'Babenco Propiedades',
  nbabenco: 'N Babenco Propiedades',
  menacho: 'Menacho',
  menachocanale: 'Menacho Canale',
  matiasgalan: 'Matias Galan Propiedades',
  gesino: 'Gesino Propiedades',
  manassero: 'Manassero Propiedades',
  camiglia: 'Camiglia Propiedades',
  grupourbano: 'Grupo Urbano Bertoia',
  googlemaps: 'Google Maps',
}

/** Fecha corta del envío, p. ej. "1 ago". Vacío si la marca no es parseable. */
function fmtEnviada(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return new Intl.DateTimeFormat('es-AR', { day: 'numeric', month: 'short' }).format(d)
}

export function PropertyCard({
  p,
  onSelect,
  onIndicadoresChange,
  selected,
  onToggleSelect,
  onDeleted,
}: {
  p: PropertyConIndicadores
  /** Si viene, la card muestra el botón para editar los indicadores manuales
   *  y avisa acá cada cambio (optimista y luego el valor guardado). */
  onIndicadoresChange?: (next: Indicadores) => void
  /** Si viene, el click en la tarjeta SELECCIONA (p. ej. para marcarla en el
   *  mapa) y la publicación original pasa a un botón propio. Sin él, el click
   *  abre la publicación como siempre. */
  onSelect?: () => void
  /** Selección para enviar fichas / borrar en lote: el botón "Seleccionar propiedad". */
  selected?: boolean
  onToggleSelect?: () => void
  /** Si viene (y la propiedad tiene id), aparece el tacho: confirma y la borra. */
  onDeleted?: (id: string) => void
}) {
  const [confirmando, setConfirmando] = useState(false)
  const [borrando, setBorrando] = useState(false)
  const [errorBorrar, setErrorBorrar] = useState<string | null>(null)

  const fuente = p.fuente ?? ''
  const enviadaEl = p.enviada_at ? fmtEnviada(p.enviada_at) : ''
  const openOrigen = () => p.url_origen && window.open(p.url_origen, '_blank', 'noopener')
  const clickable = Boolean(onSelect || p.url_origen)
  const ind = p.indicadores
  // Descartada / reservada: siguen en la lista pero se apagan. Favorita resalta.
  const atenuada = Boolean(ind?.descartada || ind?.reservada)
  const favorita = Boolean(ind?.favorita) && !atenuada
  const editable = Boolean(onIndicadoresChange && p.id)

  const { calle, localidad } = partirDireccion(p.direccion ?? '')
  const tipo = p.tipo_propiedad && p.tipo_propiedad !== 'otro'
    ? p.tipo_propiedad.charAt(0).toUpperCase() + p.tipo_propiedad.slice(1)
    : null
  const m2 = p.m2_total ?? p.m2_cubiertos ?? null
  const porM2 = p.tipo_operacion === 'venta' && p.precio && m2 ? p.precio / m2 : null
  const creada = p.created_at ? haceCuanto(p.created_at) : ''
  const razones = p.match_reasons ?? []
  const hayAcciones = Boolean(onToggleSelect || (onDeleted && p.id))

  const borrar = async (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!p.id || borrando) return
    setBorrando(true)
    setErrorBorrar(null)
    try {
      const removed = await borrarPropiedades([p.id])
      if (removed.includes(p.id)) onDeleted?.(p.id)
      else setErrorBorrar('No se eliminó')
    } catch (err) {
      setErrorBorrar(err instanceof Error ? err.message : 'Error desconocido')
    } finally {
      setBorrando(false)
      setConfirmando(false)
    }
  }

  return (
    <div
      className={cn(
        'group relative flex h-full flex-col rounded-2xl border border-border bg-card transition-all duration-200 hover:shadow-lg hover:shadow-black/5',
        selected && 'border-blue-700 ring-1 ring-blue-700',
        atenuada && 'opacity-50 grayscale hover:opacity-90 hover:grayscale-0',
        favorita && !selected && 'border-yellow-400 ring-1 ring-yellow-400/70 shadow-md shadow-yellow-500/10'
      )}
      onClick={onSelect ?? openOrigen}
      style={clickable ? { cursor: 'pointer' } : undefined}
    >
      {/* Sólo la parte de arriba recorta: el menú de indicadores tiene que poder
          desbordar la card por abajo. */}
      <div className="overflow-hidden rounded-t-2xl">
        {/* Ya se le mandó al cliente — la señal más importante al volver a una búsqueda */}
        {p.enviada_at && (
          <div className="flex items-center gap-1.5 border-b border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5">
            <CheckCircle2 className="size-3.5 text-emerald-600 dark:text-emerald-400" />
            <span className="text-xs font-medium text-emerald-700 dark:text-emerald-400">
              Enviada{enviadaEl && ` · ${enviadaEl}`}
            </span>
          </div>
        )}

        {/* Scraped in the search but outside the user's criteria (price/rooms) */}
        {p.matches_criteria === false && (
          <div className="border-b border-border bg-muted/40 px-3 py-1.5">
            <span className="text-xs text-muted-foreground">Fuera de tus criterios</span>
          </div>
        )}

        <div className="relative aspect-[4/3] overflow-hidden bg-muted">
          <Galeria imagenes={p.imagenes ?? []} alt={p.titulo ?? p.direccion} />

          <div className="absolute left-3 top-3 flex flex-col items-start gap-1.5">
            <span className="inline-flex items-center rounded-lg bg-blue-700 px-2.5 py-1 text-xs font-semibold text-white shadow-sm">
              {FUENTE_LABEL[fuente] ?? fuente}
            </span>
            {creada && (
              <span className="inline-flex items-center gap-1 rounded-lg bg-white px-2 py-1 text-xs font-medium text-slate-700 shadow-sm">
                <Sparkles className="size-3.5 text-emerald-600" />
                {creada}
              </span>
            )}
          </div>

          {operacionLabel(p) && (
            <span className="absolute right-3 top-3 inline-flex items-center rounded-lg bg-white/90 px-2 py-1 text-xs font-medium text-slate-700 shadow-sm backdrop-blur-sm">
              {operacionLabel(p)}
            </span>
          )}
        </div>
      </div>

      <div className="flex flex-1 flex-col p-4">
        {(editable || (ind && Object.values(ind).some(Boolean))) && (
          <div className="mb-2">
            <IndicadoresBar
              propertyId={editable ? p.id : undefined}
              indicadores={ind}
              onChange={onIndicadoresChange}
            />
          </div>
        )}

        <div className="flex items-start justify-between gap-2">
          <p className="text-xl font-bold tracking-tight text-foreground">{fmtPrice(p)}</p>
          {onSelect && p.url_origen && (
            <button
              onClick={(e) => {
                e.stopPropagation()
                openOrigen()
              }}
              aria-label="Ver publicación original"
              title="Ver publicación original"
              className="flex size-7 shrink-0 items-center justify-center rounded-md border border-border text-muted-foreground transition hover:border-foreground/40 hover:text-foreground"
            >
              <ExternalLink className="size-3.5" />
            </button>
          )}
        </div>

        {calle && (
          <p className="mt-1 line-clamp-1 text-base font-semibold text-foreground" title={p.direccion}>
            {calle}
          </p>
        )}

        {(tipo || localidad) && (
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
            {tipo && (
              <span className="flex items-center gap-1.5">
                <House className="size-4" /> {tipo}
              </span>
            )}
            {localidad && (
              <span className="flex min-w-0 items-center gap-1.5">
                <MapPin className="size-4 shrink-0" />
                <span className="truncate">{localidad}</span>
              </span>
            )}
          </div>
        )}

        {(p.ambientes != null || p.dormitorios != null || p.banos != null || m2 != null) && (
          <div className="mt-2 flex flex-wrap items-center gap-x-3.5 gap-y-1 text-sm text-muted-foreground">
            {p.ambientes != null && (
              <span className="flex items-center gap-1.5" title="Ambientes">
                <LayoutGrid className="size-4" /> {p.ambientes} <span className="text-xs">amb.</span>
              </span>
            )}
            {p.dormitorios != null && (
              <span className="flex items-center gap-1.5" title="Dormitorios">
                <BedDouble className="size-4" /> {p.dormitorios}
              </span>
            )}
            {p.banos != null && (
              <span className="flex items-center gap-1.5" title="Baños">
                <Bath className="size-4" /> {p.banos}
              </span>
            )}
            {m2 != null && (
              <span className="flex items-center gap-1.5" title="Superficie">
                <Scan className="size-4" /> {m2} <span className="text-xs">m²</span>
              </span>
            )}
          </div>
        )}

        {porM2 != null && (
          <div className="mt-2 flex items-center gap-1.5 text-sm text-muted-foreground">
            <Ruler className="size-4" />
            {simbolo(p)} {fmtNum(porM2)} <span className="text-xs">/ m²</span>
          </div>
        )}

        {(razones.length > 0 || p.match_score != null) && (
          <div className="mt-3 border-t border-dashed border-border pt-3">
            {p.match_score != null && (
              <div className="mb-1.5 flex items-center justify-between text-xs text-muted-foreground">
                <span>Coincidencia</span>
                <span className="font-semibold text-foreground">{p.match_score}%</span>
              </div>
            )}
            <ul className="space-y-1.5">
              {razones.slice(0, 4).map((r) => (
                <li key={r} className="flex items-center gap-2 text-sm text-foreground">
                  <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15">
                    <Check className="size-3" strokeWidth={3} />
                  </span>
                  <span className="line-clamp-1">{r}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {hayAcciones && (
          <div className="mt-auto pt-4">
            <div className="flex items-stretch gap-2">
              {onToggleSelect && (
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    onToggleSelect()
                  }}
                  aria-pressed={selected}
                  className={cn(
                    'flex flex-1 items-center justify-center gap-2 rounded-xl border px-3 py-2.5 text-sm font-semibold transition',
                    selected
                      ? 'border-blue-700 bg-blue-700 text-white hover:bg-blue-800'
                      : 'border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-300'
                  )}
                >
                  {selected ? <Check className="size-4" /> : <Plus className="size-4" />}
                  {selected ? 'Seleccionada' : 'Seleccionar propiedad'}
                </button>
              )}
              {onDeleted && p.id && (
                confirmando ? (
                  <button
                    onClick={borrar}
                    disabled={borrando}
                    className="flex items-center justify-center gap-1.5 rounded-xl border border-red-300 bg-red-600 px-3 text-sm font-semibold text-white transition hover:bg-red-700 disabled:opacity-60"
                  >
                    {borrando ? <Loader2 className="size-4 animate-spin" /> : <Trash2 className="size-4" />}
                    Eliminar
                  </button>
                ) : (
                  <button
                    onClick={(e) => {
                      e.stopPropagation()
                      setConfirmando(true)
                    }}
                    aria-label="Eliminar propiedad"
                    title="Eliminar propiedad"
                    className="flex w-12 items-center justify-center rounded-xl border border-red-200 bg-red-50 text-red-600 transition hover:bg-red-100 dark:border-red-500/30 dark:bg-red-500/10"
                  >
                    <Trash2 className="size-4" />
                  </button>
                )
              )}
            </div>
            {confirmando && !borrando && (
              <button
                onClick={(e) => {
                  e.stopPropagation()
                  setConfirmando(false)
                }}
                className="mt-1.5 w-full text-center text-xs text-muted-foreground hover:text-foreground"
              >
                Cancelar
              </button>
            )}
            {errorBorrar && (
              <p className="mt-1.5 text-xs text-destructive">No se pudo eliminar: {errorBorrar}</p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
