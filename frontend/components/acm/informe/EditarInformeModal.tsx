'use client'
import { X } from 'lucide-react'
import { IndicadorGuardado } from '@/components/acm/AcmShell'
import { PestanaEstilo } from '@/components/acm/informe/PestanaEstilo'
import { NumInput } from '@/components/acm/informe/NumInput'
import {
  direccionPartes, usd,
  type Acm, type AjusteComparable, type InformeComparable, type ParamsValuacion,
} from '@/lib/acm'
import type { ResultadoCalculo } from '@/lib/acmCalculo'

export type PestanaEditar = 'precio' | 'calculo' | 'estilo'

const CONFIANZA = { baja: 'confianza baja', media: 'confianza media', alta: 'confianza alta' } as const
const COEFS: [keyof AjusteComparable, string][] = [
  ['c_sup', 'Sup. cubierta'], ['c_terreno', 'Terreno'], ['c_dorm', 'Dormitorios'], ['c_antig', 'Antigüedad'],
]

/** Pie fijo del cálculo: se recalcula en vivo con cada cambio. */
export function ResumenValor({ r }: { r: ResultadoCalculo }) {
  if (r.valor == null || r.usd_m2_final == null) {
    return <span className="text-muted-foreground">Sin valor: incluí al menos un comparable con precio en USD y superficie.</span>
  }
  return (
    <span>
      Valor estimado <strong>{usd(r.valor)}</strong> · {usd(r.usd_m2_final)}/m² · {r.confianza && CONFIANZA[r.confianza]}
    </span>
  )
}

export function EditarInformeModal({
  pestana, onPestana, onCerrar, acm, guardarAcm, comparables, params, setParams, enPdf, setEnPdf,
  resultado, estado, error,
}: {
  pestana: PestanaEditar
  onPestana: (p: PestanaEditar) => void
  onCerrar: () => void
  acm: Acm
  guardarAcm: (patch: Partial<Acm>) => void
  comparables: InformeComparable[]
  params: ParamsValuacion
  setParams: (p: ParamsValuacion) => void
  enPdf: boolean
  setEnPdf: (v: boolean) => void
  resultado: ResultadoCalculo
  estado: string
  error: string | null
}) {
  const ajustar = (pid: string, cambio: Partial<AjusteComparable>) => {
    const actual = { ...(params.comparables[pid] ?? {}), ...cambio }
    for (const k of Object.keys(actual) as (keyof AjusteComparable)[]) {
      if (actual[k] == null) delete actual[k]
    }
    setParams({ ...params, comparables: { ...params.comparables, [pid]: actual } })
  }
  const filas = Object.fromEntries(resultado.comparables.map((f) => [f.id, f]))

  return (
    <div className="fixed inset-0 z-[2000] flex items-center justify-center bg-black/40 p-3" onClick={onCerrar}>
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <div className="flex items-center gap-5">
            <h2 className="text-sm font-semibold">Editar informe</h2>
            <nav className="flex gap-3 text-sm">
              {([['precio', 'Precio sugerido'], ['calculo', 'Cálculo'], ['estilo', 'Estilo']] as const).map(([k, l]) => (
                <button
                  key={k}
                  onClick={() => onPestana(k)}
                  className={`border-b-2 pb-0.5 ${pestana === k ? 'border-foreground font-medium' : 'border-transparent text-muted-foreground hover:text-foreground'}`}
                >
                  {l}
                </button>
              ))}
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <IndicadorGuardado estado={estado} error={error} />
            <button onClick={onCerrar} aria-label="Cerrar" className="text-muted-foreground hover:text-foreground"><X className="size-4" /></button>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          {pestana === 'precio' && <PrecioSugerido enPdf={enPdf} setEnPdf={setEnPdf} resultado={resultado} />}
          {pestana === 'estilo' && (
            <PestanaEstilo acmId={acm.id} />
          )}
          {pestana === 'calculo' && (
            <div className="space-y-5">
              <div className="grid gap-4 md:grid-cols-3">
                <Bloque titulo="La propiedad" ayuda="Superficies de la propiedad que tasás.">
                  <div className="grid grid-cols-3 gap-2">
                    {([['m2_cubiertos', 'Cub.'], ['m2_semicubiertos', 'Semi'], ['m2_descubiertos', 'Desc.']] as const).map(([k, l]) => (
                      <label key={k} className="space-y-1">
                        <span className="text-[11px] text-muted-foreground">{l}</span>
                        <NumInput valor={acm[k]} onCambio={(n) => guardarAcm({ [k]: n })} sufijo="m²" />
                      </label>
                    ))}
                  </div>
                </Bloque>
                <Bloque titulo="Ponderación" ayuda="Cuánto vale un m² semicubierto o descubierto contra uno cubierto. 0,5 es la mitad.">
                  <div className="grid grid-cols-2 gap-2">
                    <label className="space-y-1">
                      <span className="text-[11px] text-muted-foreground">Semicubierta</span>
                      <NumInput valor={params.k_semi} onCambio={(n) => setParams({ ...params, k_semi: n ?? 0 })} />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[11px] text-muted-foreground">Descubierta</span>
                      <NumInput valor={params.k_desc} onCambio={(n) => setParams({ ...params, k_desc: n ?? 0 })} />
                    </label>
                  </div>
                </Bloque>
                <Bloque titulo="Descuento general" ayuda="Se resta al precio publicado de cada comparable.">
                  <NumInput
                    valor={params.descuento_general}
                    escala={100}
                    sufijo="%"
                    onCambio={(n) => setParams({ ...params, descuento_general: n ?? 0 })}
                  />
                </Bloque>
              </div>

              <div className="space-y-2">
                <p className="text-xs text-muted-foreground">
                  {resultado.incluidos} de {comparables.length} en el cálculo. Coeficiente vacío = 1,00; descuento vacío = el general.
                </p>
                <div className="overflow-x-auto rounded-lg border border-border">
                  <table className="w-full min-w-[980px] text-sm">
                    <thead className="bg-muted/40 text-left text-[11px] text-muted-foreground">
                      <tr>
                        <th className="w-8 px-2 py-2" />
                        <th className="px-2 py-2 font-medium">Comparable</th>
                        <th className="px-2 py-2 font-medium">Cub. / semi / desc.</th>
                        <th className="w-20 px-2 py-2 font-medium">Descuento</th>
                        {COEFS.map(([, l]) => <th key={l} className="w-20 px-2 py-2 font-medium">{l}</th>)}
                        <th className="w-16 px-2 py-2 font-medium">Peso</th>
                        <th className="w-28 px-2 py-2 text-right font-medium">USD/m² homog.</th>
                      </tr>
                    </thead>
                    <tbody>
                      {comparables.map((c) => {
                        const a = params.comparables[c.property_id] ?? {}
                        const f = filas[c.property_id]
                        const fuera = a.incluido === false
                        return (
                          <tr key={c.property_id} className={`border-t border-border ${fuera ? 'opacity-50' : ''}`}>
                            <td className="px-2 py-1.5">
                              <input
                                type="checkbox"
                                checked={!fuera}
                                onChange={(e) => ajustar(c.property_id, { incluido: e.target.checked ? undefined : false })}
                                aria-label="Incluir en el cálculo"
                              />
                            </td>
                            <td className="max-w-56 px-2 py-1.5">
                              <p className="truncate text-xs font-medium">{c.numero}. {direccionPartes(c.datos.direccion).split(' · ')[0] || c.datos.titulo}</p>
                              <p className="text-[11px] text-muted-foreground">
                                {c.datos.precio != null ? usd(c.datos.precio) : c.sin_precio_usd ? 'Precio en ARS: cargalo en USD en la ficha' : 'Sin precio'}
                              </p>
                            </td>
                            <td className="px-2 py-1.5 text-xs tabular-nums text-muted-foreground">
                              {c.datos.m2_cubiertos?.toLocaleString('es-AR') ?? '—'} / {(c.datos.m2_semicubiertos ?? 0).toLocaleString('es-AR')} / {(c.datos.m2_descubiertos ?? 0).toLocaleString('es-AR')}
                            </td>
                            <td className="px-2 py-1.5">
                              <NumInput valor={a.descuento} escala={100} sufijo="%" placeholder={String(Math.round(params.descuento_general * 1000) / 10).replace('.', ',')} onCambio={(n) => ajustar(c.property_id, { descuento: n ?? undefined })} />
                            </td>
                            {COEFS.map(([k]) => (
                              <td key={k} className="px-2 py-1.5">
                                <NumInput valor={a[k] as number | undefined} placeholder="1,00" onCambio={(n) => ajustar(c.property_id, { [k]: n ?? undefined })} />
                              </td>
                            ))}
                            <td className="px-2 py-1.5">
                              <NumInput valor={a.peso} placeholder="1" onCambio={(n) => ajustar(c.property_id, { peso: n ?? undefined })} />
                            </td>
                            <td className="px-2 py-1.5 text-right font-medium tabular-nums">
                              {f?.usd_m2_hom == null ? '—' : usd(f.usd_m2_hom)}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="border-t border-border bg-muted/40 px-5 py-3 text-sm">
          <ResumenValor r={resultado} />
        </div>
      </div>
    </div>
  )
}

function Bloque({ titulo, ayuda, children }: { titulo: string; ayuda: string; children: React.ReactNode }) {
  return (
    <div className="space-y-2 rounded-lg border border-border p-3">
      <div>
        <p className="text-xs font-semibold">{titulo}</p>
        <p className="text-[11px] text-muted-foreground">{ayuda}</p>
      </div>
      {children}
    </div>
  )
}

function PrecioSugerido({ enPdf, setEnPdf, resultado }: { enPdf: boolean; setEnPdf: (v: boolean) => void; resultado: ResultadoCalculo }) {
  return (
    <div className="space-y-5">
      <label className="flex cursor-pointer items-start justify-between gap-4 rounded-lg border border-border p-4">
        <div>
          <p className="text-sm font-medium">{enPdf ? 'El precio sugerido va en el PDF' : 'El precio sugerido no va en el PDF'}</p>
          <p className="text-xs text-muted-foreground">
            {enPdf ? 'Apagalo si preferís mostrar sólo los comparables.' : 'Prendelo para sumar tu valor y los escenarios de precio.'}
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={enPdf}
          onClick={() => setEnPdf(!enPdf)}
          className={`relative h-6 w-11 shrink-0 rounded-full transition ${enPdf ? 'bg-emerald-600' : 'bg-muted-foreground/30'}`}
        >
          <span className={`absolute top-0.5 size-5 rounded-full bg-white shadow transition ${enPdf ? 'left-[22px]' : 'left-0.5'}`} />
        </button>
      </label>

      {resultado.valor != null && resultado.rango && resultado.escenarios ? (
        <div className={`space-y-4 ${enPdf ? '' : 'opacity-60'}`}>
          <div>
            <p className="text-xs text-muted-foreground">Valor estimado</p>
            <p className="text-2xl font-semibold">{usd(resultado.valor)}</p>
            <p className="text-xs text-muted-foreground">
              Rango {usd(resultado.rango.min)} – {usd(resultado.rango.max)} · {resultado.confianza && CONFIANZA[resultado.confianza]}
            </p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            {resultado.escenarios.map((e) => (
              <div key={e.clave} className={`rounded-lg border p-3 ${e.destacado ? 'border-foreground ring-1 ring-foreground' : 'border-border'}`}>
                <p className="text-xs text-muted-foreground">{e.nombre}</p>
                <p className="text-lg font-semibold">{usd(e.valor)}</p>
                <p className="text-[11px] text-muted-foreground">{e.plazo}</p>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">Todavía no hay valor: revisá la pestaña Cálculo.</p>
      )}
    </div>
  )
}
