import type { AcmAjustes, CampoFicha } from '@/lib/acm'
import { CAMPOS_FICHA } from '@/lib/acm'

/** Estilo del PDF: lo que se elige en "Estilo de las fichas". */
export type EstiloInforme = Pick<AcmAjustes, 'color' | 'tipografia' | 'info_ficha' | 'campos_ficha'>

/** "Automático" = el color de la marca. */
export const COLOR_MARCA = '#003DA5'
export const PALETA = ['#003DA5', '#DC1C2E', '#0F766E', '#7C3AED', '#B45309', '#1F2937'] as const

export const TIPOGRAFIAS: Record<EstiloInforme['tipografia'], { nombre: string; cuerpo: string; titulos: string; mayusculas: boolean }> = {
  clasica: {
    nombre: 'Clásica',
    cuerpo: '"Helvetica Neue", Helvetica, Arial, "Liberation Sans", sans-serif',
    titulos: '"Helvetica Neue", Helvetica, Arial, "Liberation Sans", sans-serif',
    mayusculas: false,
  },
  mirando: {
    nombre: 'Mirando',
    cuerpo: '"Avenir Next", Avenir, "Trebuchet MS", "DejaVu Sans", sans-serif',
    titulos: '"Avenir Next", Avenir, "Trebuchet MS", "DejaVu Sans", sans-serif',
    mayusculas: false,
  },
  elegante: {
    nombre: 'Elegante',
    cuerpo: 'Georgia, "Liberation Serif", "Times New Roman", serif',
    titulos: 'Didot, "Bodoni 72", Georgia, "Liberation Serif", serif',
    mayusculas: false,
  },
  minimal: {
    nombre: 'Minimal',
    cuerpo: '"Helvetica Neue", Helvetica, Arial, "Liberation Sans", sans-serif',
    titulos: '"Helvetica Neue", Helvetica, Arial, "Liberation Sans", sans-serif',
    mayusculas: true,
  },
}

export const INFO_FICHA: Record<EstiloInforme['info_ficha'], string> = {
  completa: 'Completa',
  simple: 'Simple',
  personalizada: 'Personalizada',
}

const SIMPLE: CampoFicha[] = ['sup_cubierta', 'ambientes', 'banos', 'antiguedad', 'qr']

export function camposVisibles(e: EstiloInforme): Set<CampoFicha> {
  if (e.info_ficha === 'simple') return new Set(SIMPLE)
  if (e.info_ficha === 'personalizada') return new Set(e.campos_ficha)
  return new Set(Object.keys(CAMPOS_FICHA) as CampoFicha[])
}

export const colorDe = (e: Pick<EstiloInforme, 'color'>) => e.color ?? COLOR_MARCA

export const ESTILO_DEFECTO: EstiloInforme = {
  color: null,
  tipografia: 'clasica',
  info_ficha: 'completa',
  campos_ficha: Object.keys(CAMPOS_FICHA) as CampoFicha[],
}

/** Mensajes entre la vista previa (iframe de /print) y la pantalla que la contiene. */
export type MensajePreview =
  | { tipo: 'acm-estilo'; estilo: EstiloInforme }
  | { tipo: 'acm-listo'; alto: number }
