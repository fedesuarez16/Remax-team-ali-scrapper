'use client'
import { useState } from 'react'
import { Check, ChevronDown, FileDown, Loader2, Settings2, UserRound } from 'lucide-react'
import { AjustesModal } from '@/components/acm/AjustesModal'
import { IndicadorGuardado } from '@/components/acm/AcmShell'
import { EstiloFichas, useEstiloInforme } from '@/components/acm/informe/EstiloFichas'
import { VistaA4 } from '@/components/acm/print/VistaA4'
import { descargarPdf } from '@/lib/acm'

/** Bloque 3 "Informe listo": qué incluye el PDF, su estilo, vista previa y descarga. */
export function InformeListo({
  acmId, n, operacion, enPdf, ocupado, versionPreview, onPreview,
}: {
  acmId: string
  n: number
  operacion: string
  enPdf: boolean
  /** Hay una edición del cálculo sin guardar todavía. */
  ocupado: boolean
  versionPreview: number
  onPreview: () => void
}) {
  const { estilo, cambiar, estado, error, asegurar, recargar } = useEstiloInforme()
  const [abierto, setAbierto] = useState(false)
  const [ajustes, setAjustes] = useState<'portada' | 'todos' | null>(null)
  const [descargando, setDescargando] = useState(false)
  const [falla, setFalla] = useState<string | null>(null)

  const descargar = async () => {
    setDescargando(true)
    setFalla(null)
    try {
      await asegurar() // el PDF sale con el estilo que se ve en la vista previa
      await descargarPdf(acmId)
    } catch (e) {
      setFalla(e instanceof Error ? e.message : 'No pudimos generar el PDF.')
    } finally {
      setDescargando(false)
    }
  }

  const incluye = [
    'Portada con tus datos',
    'Lectura de mercado y cuadro comparativo',
    `${n} ${n === 1 ? 'ficha' : 'fichas'} de comparables, una por página`,
    'Resumen del conjunto',
    enPdf ? 'Precio sugerido y escenarios' : null,
  ].filter(Boolean) as string[]

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm font-medium">{n} {n === 1 ? 'propiedad' : 'propiedades'} · {operacion} · PDF A4 con tu marca</p>
          <ul className="mt-1.5 space-y-0.5 text-xs text-muted-foreground">
            {incluye.map((t) => (
              <li key={t} className="flex items-center gap-1.5"><Check className="size-3.5 text-emerald-600" /> {t}</li>
            ))}
            {!enPdf && <li className="pl-5">El precio sugerido no va: prendelo en Editar informe.</li>}
          </ul>
        </div>
        <div className="flex flex-col items-end gap-2">
          <IndicadorGuardado estado={ocupado ? 'guardando' : estado} error={error} />
          <button
            onClick={descargar}
            disabled={descargando || n === 0 || ocupado}
            className="flex items-center gap-1.5 rounded-lg bg-foreground px-3 py-1.5 text-sm font-medium text-background disabled:opacity-40"
          >
            {descargando ? <Loader2 className="size-4 animate-spin" /> : <FileDown className="size-4" />}
            {descargando ? 'Generando PDF…' : 'Descargar PDF'}
          </button>
          {falla && <p className="max-w-64 text-right text-xs text-red-600 dark:text-red-400">{falla}</p>}
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        <button onClick={() => setAjustes('portada')} className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-muted">
          <UserRound className="size-3.5" /> Editar portada
        </button>
        <button onClick={() => setAjustes('todos')} className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-muted">
          <Settings2 className="size-3.5" /> Ajustes de todos los informes
        </button>
      </div>

      <div className="rounded-lg border border-border">
        <button onClick={() => setAbierto((x) => !x)} className="flex w-full items-center justify-between px-4 py-2.5 text-left">
          <span className="text-sm font-medium">Estilo de las fichas <span className="font-normal text-muted-foreground">— Personalizar</span></span>
          <ChevronDown className={`size-4 text-muted-foreground transition-transform ${abierto ? 'rotate-180' : ''}`} />
        </button>
        {abierto && (
          <div className="grid gap-5 border-t border-border p-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
            {estilo ? <EstiloFichas estilo={estilo} onCambio={cambiar} /> : <p className="text-xs text-muted-foreground">{error ?? 'Cargando…'}</p>}
            <div className="max-h-[70vh] overflow-y-auto rounded-lg bg-muted/60 p-3">
              <VistaA4 acmId={acmId} estilo={estilo} version={versionPreview} />
            </div>
          </div>
        )}
      </div>

      {ajustes && (
        <AjustesModal
          onCerrar={() => {
            setAjustes(null)
            recargar()
            onPreview()
          }}
        />
      )}
    </div>
  )
}
