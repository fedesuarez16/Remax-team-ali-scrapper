'use client'
import { IndicadorGuardado } from '@/components/acm/AcmShell'
import { EstiloFichas, useEstiloInforme } from '@/components/acm/informe/EstiloFichas'
import { VistaA4 } from '@/components/acm/print/VistaA4'

/** Pestaña Estilo (modal Editar informe y Ficha): controles + vista previa en vivo.
 * Con `solo`, la vista previa es sólo la página de ese comparable. */
export function PestanaEstilo({ acmId, solo }: { acmId: string; solo?: string }) {
  const { estilo, cambiar, estado, error } = useEstiloInforme()
  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
      <div className="space-y-3">
        <IndicadorGuardado estado={estado} error={error} />
        {estilo ? <EstiloFichas estilo={estilo} onCambio={cambiar} /> : <p className="text-xs text-muted-foreground">{error ?? 'Cargando…'}</p>}
      </div>
      <div className="max-h-[65vh] overflow-y-auto rounded-lg bg-muted/60 p-3">
        <VistaA4 acmId={acmId} estilo={estilo} solo={solo} />
      </div>
    </div>
  )
}

