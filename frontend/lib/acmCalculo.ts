/**
 * Cálculo de homogeneización del ACM (función pura, sin imports).
 *
 *   m2_pond(x)     = cub + semi·k_semi + desc·k_desc
 *   precio_neto_i  = precio_i · (1 − descuento_i)        // el propio o el general
 *   usd_m2_i       = precio_neto_i / m2_pond(comp_i)
 *   usd_m2_hom_i   = usd_m2_i · c_sup_i · c_terreno_i · c_dorm_i · c_antig_i   // vacío = 1
 *   usd_m2_final   = Σ(usd_m2_hom_i · peso_i) / Σ peso_i   // sólo los incluidos
 *   valor          = redondeo a miles de usd_m2_final · m2_pond(propiedad)
 *
 * ES UNA COPIA EXACTA DE backend/app/services/acm_calculo.py: el front recalcula
 * en vivo y el back guarda. Mismas operaciones en el mismo orden; el test
 * backend/tests/services/test_acm_calculo.py corre esta versión con node y la
 * compara contra shared/acm_calculo_casos.json. Si tocás una, tocá la otra.
 */

export type Confianza = 'baja' | 'media' | 'alta'

export type Parametros = {
  aspiracional: number
  negociacion: number
  redondeo: number
  rangos: Record<Confianza, [number, number]>
}

export type ComparableCalculo = {
  id: string
  precio?: number | null
  m2_cubiertos?: number | null
  m2_semicubiertos?: number | null
  m2_descubiertos?: number | null
  descuento?: number | null
  c_sup?: number | null
  c_terreno?: number | null
  c_dorm?: number | null
  c_antig?: number | null
  peso?: number | null
  incluido?: boolean
}

export type EntradaCalculo = {
  propiedad: { m2_cubiertos?: number | null; m2_semicubiertos?: number | null; m2_descubiertos?: number | null }
  k_semi?: number | null
  k_desc?: number | null
  descuento_general?: number | null
  comparables: ComparableCalculo[]
  parametros?: Partial<Parametros>
}

export type FilaCalculo = {
  id: string
  m2_pond: number | null
  descuento: number
  precio_neto: number | null
  usd_m2: number | null
  usd_m2_hom: number | null
  peso: number
  incluido: boolean
}

export type Escenario = { clave: 'aspiracional' | 'mercado' | 'rapida'; nombre: string; plazo: string; destacado: boolean; valor: number }

export type ResultadoCalculo = {
  comparables: FilaCalculo[]
  incluidos: number
  usd_m2_final: number | null
  valor: number | null
  dispersion: number | null
  confianza: Confianza | null
  rango: { min: number; max: number } | null
  escenarios: Escenario[] | null
}

export const PARAMETROS: Parametros = {
  aspiracional: 1.25,
  negociacion: 0.07,
  redondeo: 5000,
  rangos: { baja: [-0.14, 0.2], media: [-0.1, 0.12], alta: [-0.06, 0.08] },
}
const COEFICIENTES = ['c_sup', 'c_terreno', 'c_dorm', 'c_antig'] as const

/** Redondeo "de escuela" (0,5 sube), igual que round_half_up del back. */
export function roundHalfUp(x: number, paso = 1): number {
  return Math.floor(x / paso + 0.5) * paso
}

function num(v: unknown): number | null {
  if (v === null || v === undefined || v === '' || typeof v === 'boolean') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

export function m2Pond(
  x: { m2_cubiertos?: number | null; m2_semicubiertos?: number | null; m2_descubiertos?: number | null },
  kSemi: number,
  kDesc: number,
): number | null {
  const cub = num(x.m2_cubiertos)
  if (cub === null) return null
  return cub + (num(x.m2_semicubiertos) || 0) * kSemi + (num(x.m2_descubiertos) || 0) * kDesc
}

function confianzaDe(n: number, dispersion: number): Confianza {
  if (n < 3 || dispersion > 0.25) return 'baja'
  if (n >= 5 && dispersion < 0.15) return 'alta'
  return 'media'
}

export function calcular(entrada: EntradaCalculo): ResultadoCalculo {
  const kSemi = num(entrada.k_semi) || 0
  const kDesc = num(entrada.k_desc) || 0
  const general = num(entrada.descuento_general) || 0
  const params: Parametros = { ...PARAMETROS, ...(entrada.parametros ?? {}) }

  const filas: FilaCalculo[] = []
  let suma = 0
  let pesos = 0
  const incluidos: number[] = []
  for (const c of entrada.comparables ?? []) {
    const precio = num(c.precio)
    const descPropio = num(c.descuento)
    const descuento = descPropio !== null ? descPropio : general
    const pond = m2Pond(c, kSemi, kDesc)
    const neto = precio === null ? null : precio * (1 - descuento)
    const usdM2 = neto === null || !pond ? null : neto / pond
    let hom = usdM2
    if (hom !== null) {
      for (const k of COEFICIENTES) {
        const coef = num(c[k])
        hom = hom * (coef === null ? 1 : coef)
      }
    }
    const pesoC = num(c.peso)
    const peso = pesoC === null ? 1 : pesoC
    const entra = c.incluido !== false && hom !== null && peso > 0
    if (entra && hom !== null) {
      suma = suma + hom * peso
      pesos = pesos + peso
      incluidos.push(hom)
    }
    filas.push({ id: c.id, m2_pond: pond, descuento, precio_neto: neto, usd_m2: usdM2, usd_m2_hom: hom, peso, incluido: entra })
  }

  const pondProp = m2Pond(entrada.propiedad ?? {}, kSemi, kDesc)
  if (!incluidos.length || pesos <= 0 || !pondProp) {
    return {
      comparables: filas, incluidos: incluidos.length, usd_m2_final: null, valor: null,
      dispersion: null, confianza: null, rango: null, escenarios: null,
    }
  }

  const final = suma / pesos
  const valor = roundHalfUp(final * pondProp, 1000)

  const n = incluidos.length
  let total = 0
  for (const x of incluidos) total = total + x
  const media = total / n
  let varianza = 0
  for (const x of incluidos) varianza = varianza + (x - media) * (x - media)
  const dispersion = media ? Math.sqrt(varianza / n) / media : 0
  const confianza = confianzaDe(n, dispersion)

  const [lo, hi] = params.rangos[confianza]
  const redondeo = params.redondeo
  const escenarios: Escenario[] = [
    { clave: 'aspiracional', nombre: 'Aspiracional', plazo: '4 a 6 meses', destacado: false,
      valor: roundHalfUp(valor * params.aspiracional, redondeo) },
    { clave: 'mercado', nombre: 'Mercado', plazo: '2 a 4 meses', destacado: true,
      valor: roundHalfUp(valor / (1 - params.negociacion), redondeo) },
    { clave: 'rapida', nombre: 'Venta rápida', plazo: '1 a 2 meses', destacado: false,
      valor: Math.floor(valor / redondeo) * redondeo },
  ]
  return {
    comparables: filas, incluidos: n, usd_m2_final: final, valor, dispersion, confianza,
    rango: { min: roundHalfUp(valor * (1 + lo), 1000), max: roundHalfUp(valor * (1 + hi), 1000) },
    escenarios,
  }
}
