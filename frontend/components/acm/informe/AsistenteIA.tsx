'use client'
import { useEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { ArrowUp, Check, FileDown, Sparkles, X } from 'lucide-react'
import {
  calcularConIA, fechaCorta, listarValuaciones, marcarVersionPdf, usd,
  type VersionValuacion,
} from '@/lib/acm'

const CONFIANZA = {
  alta: ['Alta', 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'],
  media: ['Media', 'bg-amber-500/10 text-amber-700 dark:text-amber-300'],
  baja: ['Baja', 'bg-red-500/10 text-red-700 dark:text-red-300'],
} as const

/**
 * Panel lateral "Asistente IA". La conversación ES el historial de versiones:
 * cada pedido y su tarjeta salen de una versión de acm_valuations, así que
 * sobrevive a un refresh. Del modelo sólo se muestra el resumen en español
 * que devuelve en el JSON; nunca su razonamiento interno.
 */
export function AsistenteIA({
  acmId, versionActual, onCerrar, onVersion, onPdf, onVerEnInforme, pedidoInicial,
}: {
  acmId: string
  versionActual: number
  onCerrar: () => void
  /** Llegó una versión nueva de la IA: el informe pasa a usar sus coeficientes. */
  onVersion: (v: VersionValuacion) => void
  onPdf: (version: number, enPdf: boolean) => void
  onVerEnInforme: () => void
  /** "Haceme el ACM" al abrir desde "Calcular con IA". */
  pedidoInicial: string | null
}) {
  const router = useRouter()
  const [versiones, setVersiones] = useState<VersionValuacion[] | null>(null)
  const [texto, setTexto] = useState('')
  const [pendiente, setPendiente] = useState<string | null>(null)
  const [fase, setFase] = useState<'pensando' | 'trabajando'>('pensando')
  const [error, setError] = useState<string | null>(null)
  const fin = useRef<HTMLDivElement>(null)
  const inicial = useRef(pedidoInicial)

  const enviar = async (mensaje: string) => {
    const m = mensaje.trim()
    if (!m || pendiente) return
    setPendiente(m)
    setFase('pensando')
    setError(null)
    setTexto('')
    const t = setTimeout(() => setFase('trabajando'), 2500)
    try {
      const v = await calcularConIA(acmId, m)
      setVersiones((vs) => [...(vs ?? []), v])
      onVersion(v)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'La IA no pudo calcular. Probá de nuevo.')
      setTexto(m)
    } finally {
      clearTimeout(t)
      setPendiente(null)
    }
  }

  useEffect(() => {
    const ctrl = new AbortController()
    listarValuaciones(acmId, ctrl.signal)
      .then((vs) => {
        setVersiones(vs)
        if (inicial.current) {
          const p = inicial.current
          inicial.current = null
          void enviar(p)
        }
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudo cargar la conversación.')
      })
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [acmId])

  useEffect(() => {
    fin.current?.scrollIntoView({ behavior: 'smooth' })
  }, [versiones, pendiente])

  const agregarAlPdf = async (v: VersionValuacion) => {
    try {
      await marcarVersionPdf(acmId, v.version, true)
      setVersiones((vs) => vs?.map((x) => (x.version === v.version ? { ...x, en_pdf: true } : x)) ?? vs)
      onPdf(v.version, true)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo sumar al PDF.')
    }
  }

  const chip = (s: string, v: VersionValuacion) => {
    const t = s.toLowerCase()
    if (t.includes('pdf')) return void agregarAlPdf(v)
    if (t.includes('comparable') && (t.includes('agreg') || t.includes('más') || t.includes('sum'))) {
      return router.push(`/acm/${acmId}/comparables`)
    }
    void enviar(s)
  }

  const conIa = (versiones ?? []).filter((v) => v.ia)

  return (
    <aside className="flex h-full w-full flex-col border-l border-border bg-background">
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <h3 className="flex items-center gap-2 text-sm font-semibold"><Sparkles className="size-4 text-violet-600" /> Asistente IA</h3>
        <button onClick={onCerrar} aria-label="Cerrar" className="text-muted-foreground hover:text-foreground"><X className="size-4" /></button>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        {versiones && conIa.length === 0 && !pendiente && (
          <div className="rounded-lg bg-muted/50 p-3 text-xs text-muted-foreground">
            Pedile el ACM y la IA ajusta cada comparable (descuento, coeficientes y peso). El valor lo calculan las mismas fórmulas del informe.
            <button onClick={() => enviar('Haceme el ACM')} className="mt-2 block rounded-md bg-foreground px-2.5 py-1 font-medium text-background">
              Haceme el ACM
            </button>
          </div>
        )}
        {conIa.map((v) => (
          <div key={v.version} className="space-y-2">
            <Burbuja texto={v.ia!.pedido} />
            <Tarjeta
              v={v}
              actual={v.version === versionActual}
              onVer={onVerEnInforme}
              onPdf={() => agregarAlPdf(v)}
              onChip={(s) => chip(s, v)}
              onPregunta={(p) => setTexto(`${p} `)}
            />
          </div>
        ))}
        {pendiente && (
          <div className="space-y-2">
            <Burbuja texto={pendiente} />
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <span className="size-2 animate-pulse rounded-full bg-violet-500" />
              {fase === 'pensando' ? 'Pensando…' : 'Trabajando…'}
            </p>
          </div>
        )}
        {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
        <div ref={fin} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault()
          void enviar(texto)
        }}
        className="flex items-end gap-2 border-t border-border p-3"
      >
        <textarea
          rows={2}
          value={texto}
          onChange={(e) => setTexto(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              void enviar(texto)
            }
          }}
          placeholder={conIa.length ? 'Pedí un cambio: "bajale el peso al 3", "el terreno tiene 300 m²"…' : 'Haceme el ACM'}
          className="min-h-0 flex-1 resize-none rounded-lg border border-border bg-card px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring"
        />
        <button
          type="submit"
          disabled={!texto.trim() || Boolean(pendiente)}
          aria-label="Enviar"
          className="rounded-lg bg-foreground p-2 text-background disabled:opacity-40"
        >
          <ArrowUp className="size-4" />
        </button>
      </form>
    </aside>
  )
}

function Burbuja({ texto }: { texto: string }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[85%] rounded-2xl rounded-br-sm bg-foreground px-3 py-1.5 text-sm text-background">{texto}</p>
    </div>
  )
}

function Tarjeta({
  v, actual, onVer, onPdf, onChip, onPregunta,
}: {
  v: VersionValuacion
  actual: boolean
  onVer: () => void
  onPdf: () => void
  onChip: (s: string) => void
  onPregunta: (p: string) => void
}) {
  const ia = v.ia!
  const r = v.resultado
  const [nombre, color] = CONFIANZA[v.confianza ?? ia.confianza]
  return (
    <div className="space-y-3 rounded-xl border border-border bg-card p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] font-medium text-muted-foreground">ACM · v{v.version} · {ia.metodo}</p>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${color}`}>{nombre}</span>
      </div>
      {r.valor != null ? (
        <div>
          <p className="text-[11px] text-muted-foreground">Valor indicado</p>
          <p className="text-xl font-semibold">{usd(r.valor)}</p>
          <p className="text-xs text-muted-foreground">
            {r.rango && <>Rango {usd(r.rango.min)} – {usd(r.rango.max)} · </>}
            {r.usd_m2_final != null && <>{usd(r.usd_m2_final)}/m² · </>}
            {r.incluidos} {r.incluidos === 1 ? 'comparable' : 'comparables'}
          </p>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">Sin valor: faltan precios en USD o superficies.</p>
      )}
      {r.escenarios && (
        <div className="grid grid-cols-3 gap-1.5">
          {r.escenarios.map((e) => (
            <div key={e.clave} className={`rounded-lg border p-2 ${e.destacado ? 'border-foreground ring-1 ring-foreground' : 'border-border'}`}>
              <p className="text-[10px] text-muted-foreground">{e.nombre}</p>
              <p className="text-xs font-semibold">{usd(e.valor)}</p>
              <p className="text-[10px] text-muted-foreground">{e.plazo}</p>
            </div>
          ))}
        </div>
      )}
      {actual ? (
        <div className="flex flex-wrap gap-2">
          <button onClick={onVer} className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted">Ver en el informe</button>
          <button
            onClick={onPdf}
            disabled={v.en_pdf}
            className="flex items-center gap-1 rounded-md bg-foreground px-2.5 py-1 text-xs font-medium text-background disabled:bg-emerald-600 disabled:opacity-100"
          >
            {v.en_pdf ? <><Check className="size-3.5" /> En el PDF</> : <><FileDown className="size-3.5" /> Agregar al PDF</>}
          </button>
        </div>
      ) : (
        <p className="text-[11px] text-muted-foreground">Versión anterior · {fechaCorta(v.created_at)}</p>
      )}
      <p className="text-xs leading-relaxed">{ia.resumen}</p>
      {ia.preguntas.length > 0 && (
        <div className="space-y-1">
          <p className="text-[11px] font-medium text-muted-foreground">Para afinar</p>
          {ia.preguntas.map((p) => (
            <button key={p} onClick={() => onPregunta(p)} className="block text-left text-xs text-sky-700 hover:underline dark:text-sky-400">{p}</button>
          ))}
        </div>
      )}
      {actual && ia.sugerencias.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {ia.sugerencias.map((s) => (
            <button key={s} onClick={() => onChip(s)} className="rounded-full border border-border px-2.5 py-0.5 text-[11px] hover:bg-muted">{s}</button>
          ))}
        </div>
      )}
    </div>
  )
}
