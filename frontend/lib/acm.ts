import { z } from 'zod'
import type { EntradaCalculo, Parametros, ResultadoCalculo } from '@/lib/acmCalculo'
import type { Property } from '@/hooks/useSSEStream'

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

export type AcmComparable = Property & {
  id: string
  m2_cubiertos?: number | null
  precio_m2: number
  distancia_km: number | null
  similitud?: number
}

export type AcmEstadisticas = {
  n: number
  precio_m2_mediana: number
  precio_m2_promedio: number
  precio_m2_p25: number
  precio_m2_p75: number
  precio_m2_min: number
  precio_m2_max: number
}

export type AcmPosicion = 'sobre_mercado' | 'en_mercado' | 'bajo_mercado'

export type AcmReporte = {
  sujeto: Property & { m2_cubiertos?: number | null; precio_m2: number | null }
  radio_km: number | null
  criterio_ubicacion: 'radio' | 'localidad'
  candidatos_revisados: number
  comparables: AcmComparable[]
  outliers: AcmComparable[]
  estadisticas: AcmEstadisticas | null
  valuacion: {
    m2_base: number
    moneda: 'USD' | 'ARS'
    valor_sugerido: number
    rango_min: number
    rango_max: number
  } | null
  diagnostico: {
    precio_publicado: number
    diferencia_pct: number
    posicion: AcmPosicion
  } | null
  advertencias: string[]
}

/** Genera el ACM de la ficha del link. Puede tardar: importa la ficha si es nueva. */
export async function generarAcm(url: string): Promise<AcmReporte> {
  const res = await fetch(`${API}/api/v1/acm/link`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
  if (!res.ok) {
    const detail = await res.json().then((b) => b?.detail).catch(() => null)
    throw new Error(
      typeof detail === 'string' ? detail : `No se pudo generar el ACM (HTTP ${res.status}).`,
    )
  }
  return (await res.json()) as AcmReporte
}

export function fmtMonto(n: number | null | undefined, moneda: string | null | undefined): string {
  if (n == null) return '—'
  const v = new Intl.NumberFormat('es-AR', { maximumFractionDigits: 0 }).format(n)
  return `${moneda ?? 'USD'} ${v}`
}

// ── Informes ACM (autosave) ───────────────────────────────────────────────────

export type Operacion = 'venta' | 'alquiler'
export type TipoPropiedad = 'casa' | 'departamento' | 'ph' | 'terreno' | 'local' | 'oficina' | 'otro'
export type Conservacion =
  | 'sin_especificar' | 'a_estrenar' | 'excelente' | 'muy_bueno' | 'bueno' | 'a_reciclar'
export type EstadoInforme = 'falta_propiedad' | 'faltan_comparables' | 'listo'

export type AcmFoto = {
  id: string
  acm_id: string
  url: string
  posicion: number
  es_portada: boolean
}

export type Vendedor = { nombre: string; contacto?: string | null }

export type Acm = {
  id: string
  titulo: string | null
  operacion: Operacion
  vendedor: Vendedor | null
  radio_m: number
  /** Zona dibujada: vértices [lat, lng]. Si hay, manda sobre el radio. */
  zona_poligono: [number, number][] | null
  direccion: string | null
  lat: number | null
  lng: number | null
  tipo_propiedad: TipoPropiedad
  moneda: 'USD' | 'ARS'
  m2_cubiertos: number | null
  m2_semicubiertos: number | null
  m2_descubiertos: number | null
  m2_terreno: number | null
  ambientes: number | null
  dormitorios: number | null
  banos: number | null
  toilettes: number | null
  cocheras: number | null
  antiguedad: number | null
  estado_conservacion: Conservacion
  es_ph: boolean
  jardin: boolean
  piscina: boolean
  descripcion: string | null
  /** Link de la publicación importada, si se importó. */
  url_origen: string | null
  updated_at: string
  created_at: string
  elegidos: number
  estado_informe: EstadoInforme
}

export type AcmDetalle = Acm & { fotos: AcmFoto[] }
export type AcmListItem = Acm & { portada_url?: string | null }
export type AcmListado = { items: AcmListItem[]; total: number; pagina: number; por_pagina: number }

export type AcmAjustes = {
  color: string | null
  tipografia: 'clasica' | 'mirando' | 'elegante' | 'minimal'
  info_ficha: 'completa' | 'simple' | 'personalizada'
  portada: { nombre?: string; inmobiliaria?: string; telefono?: string; email?: string }
  /** Qué muestra cada ficha cuando info_ficha es "personalizada". */
  campos_ficha: CampoFicha[]
}

export const CAMPOS_FICHA = {
  sup_cubierta: 'Sup. cubierta', terreno: 'Terreno', ambientes: 'Ambientes', banos: 'Baños',
  cocheras: 'Cocheras', piso: 'Piso', antiguedad: 'Antigüedad', distancia: 'Distancia',
  caracteristicas: 'Características', expensas: 'Expensas', tiempo: 'Tiempo en el mercado',
  observaciones: 'Observaciones', qr: 'QR al aviso',
} as const
export type CampoFicha = keyof typeof CAMPOS_FICHA

export const OPERACIONES: Record<Operacion, string> = { venta: 'Venta', alquiler: 'Alquiler' }
export const TIPOS: Record<TipoPropiedad, string> = {
  casa: 'Casa', departamento: 'Departamento', ph: 'PH', terreno: 'Terreno',
  local: 'Local', oficina: 'Oficina', otro: 'Otro',
}
export const CONSERVACION: Record<Conservacion, string> = {
  sin_especificar: 'Sin especificar', a_estrenar: 'A estrenar', excelente: 'Excelente',
  muy_bueno: 'Muy bueno', bueno: 'Bueno', a_reciclar: 'A reciclar',
}

const BASE = `${API}/api/v1/acm`

async function pedir<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, init)
  if (!res.ok) {
    const detail = await res.json().then((b) => b?.detail).catch(() => null)
    throw new Error(typeof detail === 'string' ? detail : `Algo falló (HTTP ${res.status}).`)
  }
  return (await res.json()) as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export function listarAcms(
  p: { q?: string; orden?: 'actualizado' | 'comparables'; desc?: boolean; pagina?: number },
  signal?: AbortSignal,
): Promise<AcmListado> {
  const qs = new URLSearchParams()
  if (p.q) qs.set('q', p.q)
  if (p.orden) qs.set('orden', p.orden)
  if (p.desc === false) qs.set('desc', 'false')
  if (p.pagina) qs.set('pagina', String(p.pagina))
  return pedir(`?${qs}`, { signal })
}

export const crearAcm = () => pedir<AcmDetalle>('', json('POST', {}))
export const leerAcm = (id: string, signal?: AbortSignal) =>
  pedir<AcmDetalle>(`/${encodeURIComponent(id)}`, { signal })
export const guardarAcm = (id: string, patch: Partial<Acm>) =>
  pedir<AcmDetalle>(`/${encodeURIComponent(id)}`, json('PATCH', patch))
export const borrarAcm = (id: string) =>
  pedir<{ ok: boolean }>(`/${encodeURIComponent(id)}`, { method: 'DELETE' })
export const duplicarAcm = (id: string) =>
  pedir<AcmDetalle>(`/${encodeURIComponent(id)}/duplicar`, { method: 'POST' })

export function subirFoto(id: string, file: File): Promise<AcmFoto> {
  return pedir(`/${encodeURIComponent(id)}/fotos?nombre=${encodeURIComponent(file.name)}`, {
    method: 'POST',
    headers: { 'Content-Type': file.type || 'application/octet-stream' },
    body: file,
  })
}
export const elegirPortada = (id: string, fotoId: string) =>
  pedir<{ fotos: AcmFoto[] }>(`/${encodeURIComponent(id)}/fotos/${fotoId}`, json('PATCH', { es_portada: true }))
export const ordenarFotos = (id: string, ids: string[]) =>
  pedir<{ fotos: AcmFoto[] }>(`/${encodeURIComponent(id)}/fotos/orden`, json('PUT', { ids }))
export const borrarFoto = (id: string, fotoId: string) =>
  pedir<{ fotos: AcmFoto[] }>(`/${encodeURIComponent(id)}/fotos/${fotoId}`, { method: 'DELETE' })

export const leerAjustes = () => pedir<AcmAjustes>('/settings')
export const guardarAjustes = (patch: Partial<AcmAjustes>) =>
  pedir<AcmAjustes>('/settings', json('PATCH', patch))

/** "Hace 2 minutos", "Hace 3 horas", "Hace 5 días". */
export function haceCuanto(iso: string): string {
  const seg = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  const unidades: [number, string, string][] = [
    [60 * 60 * 24 * 365, 'año', 'años'], [60 * 60 * 24 * 30, 'mes', 'meses'],
    [60 * 60 * 24, 'día', 'días'], [60 * 60, 'hora', 'horas'], [60, 'minuto', 'minutos'],
  ]
  for (const [s, uno, varios] of unidades) {
    const n = Math.floor(seg / s)
    if (n >= 1) return `Hace ${n} ${n === 1 ? uno : varios}`
  }
  return 'Recién'
}

/** Lo mínimo para buscar comparables (misma regla que el backend). */
export function propiedadCompleta(a: Pick<Acm, 'direccion' | 'lat' | 'lng' | 'm2_cubiertos' | 'dormitorios'>) {
  return Boolean(a.direccion && a.lat != null && a.lng != null && a.m2_cubiertos != null && a.dormitorios != null)
}

// ── comparables ──────────────────────────────────────────────────────────────

export type Comparable = {
  id: string
  numero: number
  titulo: string | null
  direccion: string | null
  precio: number | null
  moneda: string | null
  tipo_propiedad: string | null
  m2_cubiertos: number | null
  m2_semicubiertos: number | null
  m2_descubiertos: number | null
  m2_terreno: number | null
  m2_total: number | null
  ambientes: number | null
  dormitorios: number | null
  banos: number | null
  toilettes: number | null
  antiguedad: number | null
  lat: number | null
  lng: number | null
  distancia_m: number | null
  imagenes: string[] | null
  fuente: string | null
  url_origen: string | null
  publicado_at: string | null
  created_at: string | null
  baja_at: string | null
  precio_anterior: number | null
  score: number
  etiqueta: string
  motivo: string
  factores: { clave: string; nombre: string; peso: number; similitud: number; comp: string; sujeto: string }[]
  descripcion?: string | null
  elegida: boolean
}

/** "509 e/ 133 y 134, Manuel B Gonnet, Pdo. de La Plata" → "509 e/ 133 y 134 · Manuel B Gonnet · Pdo. de La Plata". */
export function direccionPartes(direccion: string | null): string {
  const partes: string[] = []
  for (const p of (direccion ?? '').split(',').map((s) => s.trim()).filter(Boolean)) {
    if (!partes.some((x) => x.toLowerCase() === p.toLowerCase())) partes.push(p)
  }
  return partes.join(' · ')
}

export type ComparablesRespuesta = {
  comparables: Comparable[]
  total: number
  hay_mas: boolean
  radio_m: number
  zona: boolean
  ordenada_ia: boolean
}

/** `query` son los filtros y el orden tal como están en la URL de la pestaña. */
export const listarComparables = (id: string, query: string, signal?: AbortSignal) =>
  pedir<ComparablesRespuesta>(`/${encodeURIComponent(id)}/comparables${query ? `?${query}` : ''}`, { signal })

export type ComparableDetalle = Comparable & {
  descripcion: string | null
  cocheras: number | null
  tipo_operacion: string | null
  orientacion: string | null
  apto_credito: boolean | null
  descartada: boolean
  historial: { precio: number | null; moneda: string | null; visto_at: string; vigente: boolean }[]
  publicaciones: { id: string; fuente: string | null; url_origen: string | null; precio: number | null; moneda: string | null; baja_at: string | null }[]
}

export const leerComparable = (id: string, propertyId: string, signal?: AbortSignal) =>
  pedir<ComparableDetalle>(`/${encodeURIComponent(id)}/comparables/${encodeURIComponent(propertyId)}`, { signal })

export const marcarNoDisponible = (id: string, propertyId: string) =>
  pedir<{ baja_at: string }>(
    `/${encodeURIComponent(id)}/comparables/${encodeURIComponent(propertyId)}/no-disponible`,
    json('POST', {}),
  )

export const marcarComparable = (id: string, propertyId: string, cambio: { elegida?: boolean; descartada?: boolean }) =>
  pedir<{ elegidos: number }>(
    `/${encodeURIComponent(id)}/comparables/${encodeURIComponent(propertyId)}`,
    json('PUT', cambio),
  )

/** "USD 190k", "USD 1,2M", "$ 850k". */
export function precioCorto(precio: number | null, moneda: string | null): string {
  if (precio == null) return 'Consultar'
  const m = moneda === 'USD' ? 'USD' : '$'
  if (precio >= 1_000_000) return `${m} ${(precio / 1_000_000).toLocaleString('es-AR', { maximumFractionDigits: 1 })}M`
  if (precio >= 1_000) return `${m} ${Math.round(precio / 1_000)}k`
  return `${m} ${precio}`
}

/** "1 año", "5 meses", "3 días" — para "Publicada hace …" y "activa …". */
export function duracion(ms: number): string {
  const dias = Math.max(0, Math.floor(ms / 86_400_000))
  if (dias >= 365) { const n = Math.floor(dias / 365); return `${n} ${n === 1 ? 'año' : 'años'}` }
  if (dias >= 30) { const n = Math.floor(dias / 30); return `${n} ${n === 1 ? 'mes' : 'meses'}` }
  if (dias >= 1) return `${dias} ${dias === 1 ? 'día' : 'días'}`
  return 'hoy'
}

/** Radio legible: "500 m", "1,5 km". */
export const radioLegible = (m: number) =>
  m >= 1000 ? `${(m / 1000).toLocaleString('es-AR')} km` : `${m} m`

// ── informe ──────────────────────────────────────────────────────────────────

export type AjusteComparable = {
  incluido?: boolean
  descuento?: number
  c_sup?: number
  c_terreno?: number
  c_dorm?: number
  c_antig?: number
  peso?: number
}

export type ParamsValuacion = {
  k_semi: number
  k_desc: number
  descuento_general: number
  comparables: Record<string, AjusteComparable>
}

/** Lo editable de la ficha de un comparable (vacío = lo publicado). */
export type Overrides = {
  precio?: number
  moneda?: 'USD' | 'ARS'
  m2_cubiertos?: number
  m2_semicubiertos?: number
  m2_descubiertos?: number
  m2_terreno?: number
  dormitorios?: number
  banos?: number
  cocheras?: number
  piso?: string
  expensas?: number
  expensas_moneda?: 'USD' | 'ARS'
  anio?: number
  titulo?: string
  barrio?: string
  ciudad?: string
  tiempo_publicada?: string
  extras?: { clave: string; valor: string }[]
  observaciones?: string
}

export type DatosComparable = Overrides & {
  precio: number | null
  moneda: string | null
  direccion: string | null
  antiguedad: number | null
}

export type InformeComparable = {
  property_id: string
  numero: number
  overrides: Overrides
  fotos_elegidas: string[]
  notas: string | null
  datos: DatosComparable
  publicado: DatosComparable
  sin_precio_usd: boolean
  aviso: {
    imagenes: string[] | null
    url_origen: string | null
    fuente: string | null
    baja_at: string | null
    publicado_at: string | null
    created_at: string | null
    tipo_propiedad: string | null
    ambientes: number | null
    toilettes: number | null
    descripcion: string | null
    amenities?: string[]
    distancia_m?: number | null
  }
}

export type Informe = {
  comparables: InformeComparable[]
  valuacion: {
    version: number
    params: ParamsValuacion
    en_pdf: boolean
    created_at: string | null
    confianza: 'alta' | 'media' | 'baja' | null
    ia: IaRespuesta | null
  }
  parametros: Parametros
  resultado: ResultadoCalculo
}

export const leerInforme = (id: string, signal?: AbortSignal) =>
  pedir<Informe>(`/${encodeURIComponent(id)}/informe`, { signal })

export const guardarValuacion = (id: string, params: ParamsValuacion, en_pdf: boolean) =>
  pedir<{ version: number; created_at: string | null; resultado: ResultadoCalculo }>(
    `/${encodeURIComponent(id)}/valuacion`, json('PUT', { params, en_pdf }),
  )

export const guardarFicha = (
  id: string, propertyId: string,
  cambios: { overrides?: Overrides; fotos_elegidas?: string[]; notas?: string | null },
) =>
  pedir<Informe>(
    `/${encodeURIComponent(id)}/comparables/${encodeURIComponent(propertyId)}/ficha`,
    json('PATCH', cambios),
  )

/** Misma forma que `entrada()` de backend/app/services/acm_informe.py. */
export function entradaCalculo(
  acm: Pick<Acm, 'm2_cubiertos' | 'm2_semicubiertos' | 'm2_descubiertos'>,
  comps: InformeComparable[],
  params: ParamsValuacion,
  parametros: Parametros,
): EntradaCalculo {
  return {
    propiedad: { m2_cubiertos: acm.m2_cubiertos, m2_semicubiertos: acm.m2_semicubiertos, m2_descubiertos: acm.m2_descubiertos },
    k_semi: params.k_semi,
    k_desc: params.k_desc,
    descuento_general: params.descuento_general,
    parametros,
    comparables: comps.map((c) => ({
      id: c.property_id,
      precio: c.datos.precio,
      m2_cubiertos: c.datos.m2_cubiertos,
      m2_semicubiertos: c.datos.m2_semicubiertos,
      m2_descubiertos: c.datos.m2_descubiertos,
      ...(params.comparables[c.property_id] ?? {}),
    })),
  }
}

/** "USD 116.000" */
export const usd = (n: number | null | undefined) =>
  n == null ? '—' : `USD ${Math.round(n).toLocaleString('es-AR')}`

// ── ACM con IA ───────────────────────────────────────────────────────────────
// Lo que vuelve de la IA se valida con Zod antes de mostrarse: si el backend o el
// modelo cambiaran de forma, la pantalla no queda rota en silencio.

const zConfianza = z.enum(['alta', 'media', 'baja'])

const zIa = z.object({
  pedido: z.string(),
  metodo: z.string(),
  resumen: z.string(),
  preguntas: z.array(z.string()),
  sugerencias: z.array(z.string()),
  confianza: zConfianza,
})

const zAjuste = z.object({
  incluido: z.boolean().optional(),
  descuento: z.number().optional(),
  c_sup: z.number().optional(),
  c_terreno: z.number().optional(),
  c_dorm: z.number().optional(),
  c_antig: z.number().optional(),
  peso: z.number().optional(),
})

const zParams = z.object({
  k_semi: z.number(),
  k_desc: z.number(),
  descuento_general: z.number(),
  comparables: z.record(z.string(), zAjuste),
})

const zResultado = z.object({
  valor: z.number().nullable(),
  usd_m2_final: z.number().nullable(),
  incluidos: z.number(),
  confianza: zConfianza.nullable(),
  rango: z.object({ min: z.number(), max: z.number() }).nullable(),
  escenarios: z.array(z.object({
    clave: z.enum(['aspiracional', 'mercado', 'rapida']),
    nombre: z.string(),
    plazo: z.string(),
    destacado: z.boolean(),
    valor: z.number(),
  })).nullable(),
}).passthrough()

export const zVersion = z.object({
  version: z.number().int(),
  created_at: z.string().nullable(),
  en_pdf: z.boolean(),
  confianza: zConfianza.nullable(),
  params: zParams,
  resultado: zResultado,
  ia: zIa.nullable(),
})

export type VersionValuacion = z.infer<typeof zVersion>
export type IaRespuesta = z.infer<typeof zIa>

export async function calcularConIA(id: string, mensaje: string): Promise<VersionValuacion> {
  return zVersion.parse(await pedir<unknown>(`/${encodeURIComponent(id)}/ia`, json('POST', { mensaje })))
}

export async function listarValuaciones(id: string, signal?: AbortSignal): Promise<VersionValuacion[]> {
  return z.array(zVersion).parse(await pedir<unknown>(`/${encodeURIComponent(id)}/valuaciones`, { signal }))
}

export const marcarVersionPdf = (id: string, version: number, en_pdf: boolean) =>
  pedir<{ version: number; en_pdf: boolean }>(
    `/${encodeURIComponent(id)}/valuaciones/${version}/pdf`, json('POST', { en_pdf }),
  )

/** "9 dic., 14:49" */
export const fechaCorta = (iso: string | null | undefined) =>
  iso
    ? new Date(iso).toLocaleString('es-AR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
    : ''

// ── PDF ──────────────────────────────────────────────────────────────────────

export type Impresion = {
  acm: Acm
  fotos: AcmFoto[]
  informe: Informe
  ajustes: AcmAjustes
}

export const leerImpresion = (id: string, signal?: AbortSignal) =>
  pedir<Impresion>(`/${encodeURIComponent(id)}/impresion`, { signal })

/** Genera el PDF en el backend (Chromium sobre /acm/[id]/print) y lo descarga. */
export async function descargarPdf(id: string): Promise<void> {
  const res = await fetch(`${BASE}/${encodeURIComponent(id)}/pdf`, { method: 'POST' })
  if (!res.ok) {
    const body = await res.json().catch(() => null) as { detail?: string } | null
    throw new Error(body?.detail ?? 'No pudimos generar el PDF.')
  }
  const blob = await res.blob()
  const nombre = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') ?? '')?.[1] ?? 'ACM.pdf'
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = nombre
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

// ── Seguimiento de precios ───────────────────────────────────────────────────

export type EstadoSeguimiento = 'bajo' | 'subio' | 'fuera' | 'sin_cambios'

export type FilaSeguimiento = {
  property_id: string
  numero: number
  titulo: string | null
  direccion: string | null
  imagen: string | null
  url_origen: string | null
  fuente: string | null
  elegida_at: string | null
  precio_al_elegir: number | null
  moneda_al_elegir: string | null
  precio_hoy: number | null
  moneda_hoy: string | null
  baja_at: string | null
  estado: EstadoSeguimiento
  pct: number | null
  desde: {
    desde: string | null
    precio_inicial: number | null
    moneda: string | null
    pct: number | null
    ultimo_cambio_at: string | null
  }
  consultado_at: string | null
}

export type Seguimiento = {
  consultado_at: string | null
  kpis: { bajaron: number; subieron: number; fuera: number; sin_cambios: number }
  filas: FilaSeguimiento[]
}

export type AlertaSeguimiento = {
  acm_id: string
  titulo: string | null
  bajaron: { property_id: string; numero: number; pct: number; precio_hoy: number; moneda: string; cambio_at: string }[]
}

export const leerSeguimiento = (id: string, signal?: AbortSignal) =>
  pedir<Seguimiento>(`/${encodeURIComponent(id)}/seguimiento`, { signal })

export const actualizarSeguimiento = (id: string) =>
  pedir<Seguimiento>(`/${encodeURIComponent(id)}/seguimiento/actualizar`, { method: 'POST' })

export const leerAlertas = (signal?: AbortSignal) => pedir<AlertaSeguimiento[]>('/alertas', { signal })

/** "9 dic." */
export const fechaDia = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString('es-AR', { day: 'numeric', month: 'short' }) : ''

// ── Importar desde un enlace ─────────────────────────────────────────────────

export type ConflictoImport = {
  campo: keyof Acm
  etiqueta: string
  actual: unknown
  nuevo: unknown
  /** Lo que se guarda si el usuario elige el valor de la publicación. */
  patch: Partial<Acm>
}

export type ResultadoImport = {
  acm: AcmDetalle
  aplicados: string[]
  conflictos: ConflictoImport[]
  fotos: { copiadas: number; omitidas: number }
  /** La dirección de la publicación cuando no se pudo ubicar en el mapa. */
  direccion_sugerida: string | null
}

/** Evento para precargar el buscador de Ubicación con la dirección importada. */
export const EVENTO_BUSCAR_DIRECCION = 'acm:buscar-direccion'

export const importarPublicacion = (id: string, url: string) =>
  pedir<ResultadoImport>(`/${encodeURIComponent(id)}/importar`, json('POST', { url }))
