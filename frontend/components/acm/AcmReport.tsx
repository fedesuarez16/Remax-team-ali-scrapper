import { AlertTriangle, ExternalLink, MapPin } from 'lucide-react'
import { fmtMonto, type AcmComparable, type AcmPosicion, type AcmReporte } from '@/lib/acm'

const POSICION: Record<AcmPosicion, { label: string; className: string }> = {
  sobre_mercado: {
    label: 'Por encima del mercado',
    className: 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30',
  },
  en_mercado: {
    label: 'En precio de mercado',
    className: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30',
  },
  bajo_mercado: {
    label: 'Por debajo del mercado',
    className: 'bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30',
  },
}

function m2(p: { m2_total?: number | null; m2_cubiertos?: number | null }): number | null {
  return p.m2_total || p.m2_cubiertos || null
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl bg-muted/60 px-3 py-3">
      <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className="mt-1 text-lg font-semibold tabular-nums text-foreground">{value}</p>
      {hint && <p className="text-[11px] text-muted-foreground">{hint}</p>}
    </div>
  )
}

/** Banda p25–p75 con la mediana y el precio/m² del sujeto marcados. */
function Banda({ r }: { r: AcmReporte }) {
  const est = r.estadisticas
  if (!est) return null
  const sujeto = r.sujeto.precio_m2
  const lo = Math.min(est.precio_m2_min, sujeto ?? Infinity)
  const hi = Math.max(est.precio_m2_max, sujeto ?? -Infinity)
  const span = hi - lo || 1
  const pos = (v: number) => `${((v - lo) / span) * 100}%`
  const moneda = r.sujeto.moneda
  return (
    <div className="space-y-2">
      <div className="relative h-8">
        <div className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded bg-muted" />
        <div
          className="absolute top-1/2 h-3 -translate-y-1/2 rounded bg-foreground/25"
          style={{ left: pos(est.precio_m2_p25), width: `calc(${pos(est.precio_m2_p75)} - ${pos(est.precio_m2_p25)})` }}
        />
        <div className="absolute top-1 h-6 w-0.5 bg-foreground" style={{ left: pos(est.precio_m2_mediana) }} />
        {sujeto != null && (
          <div
            className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-background bg-blue-600"
            style={{ left: pos(sujeto) }}
            title="Esta propiedad"
          />
        )}
      </div>
      <div className="flex justify-between text-[11px] tabular-nums text-muted-foreground">
        <span>{fmtMonto(lo, moneda)}/m²</span>
        <span className="flex items-center gap-3">
          <span className="flex items-center gap-1"><span className="inline-block h-3 w-0.5 bg-foreground" /> mediana</span>
          <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded bg-foreground/25" /> rango típico</span>
          {sujeto != null && (
            <span className="flex items-center gap-1"><span className="inline-block size-2.5 rounded-full bg-blue-600" /> esta propiedad</span>
          )}
        </span>
        <span>{fmtMonto(hi, moneda)}/m²</span>
      </div>
    </div>
  )
}

function FilaComparable({ c, base }: { c: AcmComparable; base: number | null }) {
  const diff = base ? (c.precio_m2 / base - 1) * 100 : null
  return (
    <tr className="border-t border-border align-top">
      <td className="py-2 pr-3">
        <div className="flex items-start gap-2">
          {c.imagenes?.[0] ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={c.imagenes[0]} alt="" className="size-10 shrink-0 rounded-md object-cover print:hidden" />
          ) : null}
          <div className="min-w-0">
            <p className="line-clamp-2 text-xs font-medium text-foreground">{c.direccion || c.titulo}</p>
            <p className="text-[11px] text-muted-foreground">
              {c.fuente}
              {c.distancia_km != null && ` · ${c.distancia_km.toLocaleString('es-AR')} km`}
            </p>
          </div>
        </div>
      </td>
      <td className="py-2 pr-3 text-right text-xs tabular-nums">{fmtMonto(c.precio, c.moneda)}</td>
      <td className="py-2 pr-3 text-right text-xs tabular-nums">{m2(c) ?? '—'}</td>
      <td className="py-2 pr-3 text-right text-xs tabular-nums">{c.ambientes ?? '—'}</td>
      <td className="py-2 pr-3 text-right text-xs font-medium tabular-nums">
        {fmtMonto(c.precio_m2, c.moneda)}
        {diff != null && (
          <span className={`block text-[10px] ${diff > 0 ? 'text-red-600 dark:text-red-400' : 'text-emerald-700 dark:text-emerald-400'}`}>
            {diff > 0 ? '+' : ''}{diff.toFixed(0)}% vs. mediana
          </span>
        )}
      </td>
      <td className="py-2 text-right print:hidden">
        {c.url_origen && (
          <a href={c.url_origen} target="_blank" rel="noopener" className="inline-flex text-muted-foreground hover:text-foreground">
            <ExternalLink className="size-3.5" />
          </a>
        )}
      </td>
    </tr>
  )
}

export function AcmReport({ r }: { r: AcmReporte }) {
  const s = r.sujeto
  const est = r.estadisticas
  const val = r.valuacion
  const diag = r.diagnostico
  const moneda = s.moneda

  return (
    <div className="mx-auto max-w-4xl space-y-4 print:space-y-3">
      {/* Sujeto */}
      <section className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 sm:flex-row">
        {s.imagenes?.[0] && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={s.imagenes[0]} alt="" className="h-40 w-full shrink-0 rounded-xl object-cover sm:w-56" />
        )}
        <div className="min-w-0 flex-1 space-y-2">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">Propiedad analizada</p>
          <h2 className="text-base font-semibold leading-snug">{s.titulo || s.direccion}</h2>
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <MapPin className="size-3.5 shrink-0" /> {s.direccion}
          </p>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-foreground">
            <span className="font-semibold">{fmtMonto(s.precio, moneda)}</span>
            <span className="capitalize">{s.tipo_propiedad} · {s.tipo_operacion}</span>
            {m2(s) && <span>{m2(s)} m²</span>}
            {s.ambientes != null && <span>{s.ambientes} amb.</span>}
            {s.banos != null && <span>{s.banos} {s.banos === 1 ? 'baño' : 'baños'}</span>}
            {s.precio_m2 != null && <span>{fmtMonto(s.precio_m2, moneda)}/m²</span>}
          </div>
          {s.url_origen && (
            <a href={s.url_origen} target="_blank" rel="noopener" className="inline-flex items-center gap-1 text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline print:hidden">
              <ExternalLink className="size-3.5" /> Ver aviso original
            </a>
          )}
        </div>
      </section>

      {r.advertencias.length > 0 && (
        <section className="space-y-1 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2">
          {r.advertencias.map((w) => (
            <p key={w} className="flex gap-2 text-xs text-amber-800 dark:text-amber-300">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> {w}
            </p>
          ))}
        </section>
      )}

      {/* Valuación */}
      {val && (
        <section className="space-y-4 rounded-2xl border border-border bg-card p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">Valor sugerido</p>
              <p className="text-3xl font-semibold tabular-nums">{fmtMonto(val.valor_sugerido, val.moneda)}</p>
              <p className="text-xs text-muted-foreground">
                Rango de mercado {fmtMonto(val.rango_min, val.moneda)} – {fmtMonto(val.rango_max, val.moneda)} · base {val.m2_base} m²
              </p>
            </div>
            {diag && (
              <div className={`rounded-xl border px-3 py-2 text-right ${POSICION[diag.posicion].className}`}>
                <p className="text-sm font-semibold">{POSICION[diag.posicion].label}</p>
                <p className="text-xs tabular-nums">
                  Publicado {fmtMonto(diag.precio_publicado, val.moneda)} ({diag.diferencia_pct > 0 ? '+' : ''}{diag.diferencia_pct.toLocaleString('es-AR')}% vs. sugerido)
                </p>
              </div>
            )}
          </div>
          <Banda r={r} />
        </section>
      )}

      {/* Estadísticas */}
      {est && (
        <section className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label="Mediana /m²" value={fmtMonto(est.precio_m2_mediana, moneda)} />
          <Stat label="Promedio /m²" value={fmtMonto(est.precio_m2_promedio, moneda)} />
          <Stat label="Rango típico /m²" value={`${fmtMonto(est.precio_m2_p25, moneda)}–${Math.round(est.precio_m2_p75).toLocaleString('es-AR')}`} hint="percentiles 25–75" />
          <Stat
            label="Comparables"
            value={String(est.n)}
            hint={r.criterio_ubicacion === 'radio' && r.radio_km != null ? `radio ${r.radio_km} km` : 'misma localidad'}
          />
        </section>
      )}

      {/* Comparables */}
      {r.comparables.length > 0 && (
        <section className="overflow-x-auto rounded-2xl border border-border bg-card p-4">
          <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
            Comparables ({r.comparables.length}) · ordenados por similitud
          </p>
          <table className="w-full min-w-[560px]">
            <thead>
              <tr className="text-left text-[10px] uppercase tracking-wider text-muted-foreground">
                <th className="pb-1 pr-3 font-medium">Propiedad</th>
                <th className="pb-1 pr-3 text-right font-medium">Precio</th>
                <th className="pb-1 pr-3 text-right font-medium">m²</th>
                <th className="pb-1 pr-3 text-right font-medium">Amb.</th>
                <th className="pb-1 pr-3 text-right font-medium">Precio /m²</th>
                <th className="pb-1 print:hidden" />
              </tr>
            </thead>
            <tbody>
              {r.comparables.map((c) => (
                <FilaComparable key={c.id} c={c} base={est?.precio_m2_mediana ?? null} />
              ))}
            </tbody>
          </table>
          {r.outliers.length > 0 && (
            <p className="mt-2 text-[11px] text-muted-foreground">
              Se excluyeron {r.outliers.length} {r.outliers.length === 1 ? 'aviso' : 'avisos'} con precio/m² fuera de rango (outliers).
            </p>
          )}
        </section>
      )}

      <p className="text-center text-[10px] text-muted-foreground">
        Análisis basado en precios publicados (no de cierre) de {r.candidatos_revisados} avisos revisados.
      </p>
    </div>
  )
}
