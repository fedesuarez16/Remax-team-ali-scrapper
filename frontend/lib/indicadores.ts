import {
  Award,
  BadgeCheck,
  Ban,
  CircleCheck,
  Construction,
  Eye,
  Footprints,
  Handshake,
  Hourglass,
  KeyRound,
  Landmark,
  Lock,
  RefreshCw,
  Send,
  Sparkles,
  Star,
  TrendingDown,
  TrendingUp,
  type LucideIcon,
} from 'lucide-react'
import type { Property } from '@/hooks/useSSEStream'

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

export type CambioPrecio = {
  precio_anterior: number
  moneda: 'USD' | 'ARS' | null
  /** null = cambió la moneda, no se puede decir si subió o bajó. */
  direccion: 'baja' | 'sube' | null
}

/** Lo que calcula `app/services/indicadores.py`. Los automáticos salen del
 *  scraper y del texto del aviso; el resto los marca el usuario. */
export type Indicadores = {
  nueva: boolean
  mucho_tiempo: boolean
  cambio_precio: CambioPrecio | null
  scrapeada: boolean
  apto_credito: boolean
  en_pozo: boolean
  exclusiva: boolean
  enviada: boolean
  vista: boolean
  visitada: boolean
  favorita: boolean
  descartada: boolean
  reservada: boolean
  destacada: boolean
  negociacion: boolean
  vendida: boolean
  exclusiva_remax: boolean
}

export type IndicadorManual =
  | 'vista'
  | 'visitada'
  | 'enviada'
  | 'favorita'
  | 'descartada'
  | 'reservada'
  | 'destacada'
  | 'negociacion'
  | 'vendida'
  | 'exclusiva_remax'

export type IndicadorTexto = 'scrapeada' | 'apto_credito' | 'en_pozo' | 'exclusiva'

export type PropertyConIndicadores = Property & { indicadores?: Indicadores }

type Def = { label: string; icon: LucideIcon; className: string }

/** Orden = orden en que se muestran los íconos en la card. */
export const MANUALES: (Def & { key: IndicadorManual })[] = [
  { key: 'destacada', label: 'Destacada', icon: Award, className: 'text-amber-500' },
  { key: 'exclusiva_remax', label: 'Exclusiva RE/MAX', icon: BadgeCheck, className: 'text-red-600' },
  { key: 'negociacion', label: 'En negociación', icon: Handshake, className: 'text-blue-600' },
  { key: 'vendida', label: 'Vendida', icon: CircleCheck, className: 'text-emerald-600' },
  { key: 'favorita', label: 'Favorita', icon: Star, className: 'text-yellow-500 fill-yellow-400' },
  { key: 'vista', label: 'Ya vista', icon: Eye, className: 'text-slate-500' },
  { key: 'visitada', label: 'Ya visitada', icon: Footprints, className: 'text-violet-600' },
  { key: 'enviada', label: 'Enviada al cliente', icon: Send, className: 'text-emerald-600' },
  { key: 'descartada', label: 'Descartada', icon: Ban, className: 'text-red-600' },
  { key: 'reservada', label: 'Reservada / no disponible', icon: Lock, className: 'text-orange-600' },
]

/** Automáticos sin dato propio: el orden es el de la card. */
export const AUTOMATICOS_TEXTO: (Def & { key: IndicadorTexto })[] = [
  { key: 'exclusiva', label: 'Exclusiva (lo dice el aviso)', icon: KeyRound, className: 'text-purple-600' },
  { key: 'apto_credito', label: 'Apto crédito', icon: Landmark, className: 'text-teal-600' },
  { key: 'en_pozo', label: 'En pozo / preventa', icon: Construction, className: 'text-orange-500' },
  { key: 'scrapeada', label: 'Scrapeada de un portal', icon: RefreshCw, className: 'text-slate-400' },
]

export const NUEVA: Def = { label: 'Nueva (scrapeada hace menos de 7 días)', icon: Sparkles, className: 'text-sky-500' }
export const MUCHO_TIEMPO: Def = {
  label: 'Mucho tiempo en mercado (más de 90 días)',
  icon: Hourglass,
  className: 'text-amber-600',
}

function fmtMonto(n: number, moneda: string | null): string {
  return `${moneda ?? ''} ${new Intl.NumberFormat('es-AR', { maximumFractionDigits: 0 }).format(n)}`.trim()
}

export function cambioPrecioDef(c: CambioPrecio): Def {
  const antes = `antes ${fmtMonto(c.precio_anterior, c.moneda)}`
  if (c.direccion === 'baja') return { label: `Bajó de precio (${antes})`, icon: TrendingDown, className: 'text-green-600' }
  if (c.direccion === 'sube') return { label: `Subió de precio (${antes})`, icon: TrendingUp, className: 'text-red-500' }
  return { label: `Cambió de precio (${antes})`, icon: TrendingUp, className: 'text-muted-foreground' }
}

/**
 * Guarda los indicadores manuales que cambian. Devuelve los indicadores
 * completos tal como quedaron en el backend. Los errores SE PROPAGAN para que
 * la UI pueda revertir el cambio optimista.
 */
export async function guardarIndicadores(
  propertyId: string,
  cambios: Partial<Record<IndicadorManual, boolean>>,
): Promise<Indicadores> {
  const res = await fetch(`${API}/api/v1/properties/${propertyId}/indicadores`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cambios),
  })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  const data = await res.json()
  if (data.error) throw new Error(data.error)
  return data.indicadores as Indicadores
}
