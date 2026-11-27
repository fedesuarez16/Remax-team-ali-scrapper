import {
  Ban,
  Eye,
  Footprints,
  Hourglass,
  Lock,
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

/** Lo que calcula `app/services/indicadores.py`. Los automáticos (nueva,
 *  mucho_tiempo, cambio_precio) salen del scraper; el resto los marca el usuario. */
export type Indicadores = {
  nueva: boolean
  mucho_tiempo: boolean
  cambio_precio: CambioPrecio | null
  enviada: boolean
  vista: boolean
  visitada: boolean
  favorita: boolean
  descartada: boolean
  reservada: boolean
}

export type IndicadorManual = 'vista' | 'visitada' | 'enviada' | 'favorita' | 'descartada' | 'reservada'

export type PropertyConIndicadores = Property & { indicadores?: Indicadores }

type Def = { label: string; icon: LucideIcon; className: string }

/** Orden = orden en que se muestran los íconos en la card. */
export const MANUALES: (Def & { key: IndicadorManual })[] = [
  { key: 'favorita', label: 'Favorita', icon: Star, className: 'text-yellow-500 fill-yellow-400' },
  { key: 'vista', label: 'Ya vista', icon: Eye, className: 'text-slate-500' },
  { key: 'visitada', label: 'Ya visitada', icon: Footprints, className: 'text-violet-600' },
  { key: 'enviada', label: 'Enviada al cliente', icon: Send, className: 'text-emerald-600' },
  { key: 'descartada', label: 'Descartada', icon: Ban, className: 'text-red-600' },
  { key: 'reservada', label: 'Reservada / no disponible', icon: Lock, className: 'text-orange-600' },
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
