'use client'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { Ellipsis, ExternalLink, Home, Images, MessageSquare, Pencil, Plus, Trash2 } from 'lucide-react'
import { useAcm } from '@/components/acm/AcmContext'
import { IndicadorGuardado } from '@/components/acm/AcmShell'
import { EditarInformeModal, type PestanaEditar } from '@/components/acm/informe/EditarInformeModal'
import { AsistenteIA } from '@/components/acm/informe/AsistenteIA'
import { FichaModal, type PestanaFicha } from '@/components/acm/informe/FichaModal'
import { InformeListo } from '@/components/acm/informe/InformeListo'
import {
  OPERACIONES, direccionPartes, entradaCalculo, fechaCorta, guardarFicha, guardarValuacion, leerInforme, marcarComparable, usd,
  type Informe, type InformeComparable, type ParamsValuacion, type VersionValuacion,
} from '@/lib/acm'
import { calcular } from '@/lib/acmCalculo'

/**
 * Pestaña Informe. El cálculo corre en el navegador con la misma función que el
 * backend (lib/acmCalculo.ts): cada cambio recalcula al instante y se guarda
 * solo, como versión nueva en acm_valuations.
 */
export function InformeTab() {
  const { acm, guardar, setAcm } = useAcm()
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const [informe, setInforme] = useState<Informe | null>(null)
  const [valParams, setValParams] = useState<ParamsValuacion | null>(null)
  const [enPdf, setEnPdf] = useState(false)
  const [estado, setEstado] = useState<'guardado' | 'guardando' | 'error'>('guardado')
  const [error, setError] = useState<string | null>(null)
  const sucio = useRef(false)

  const setParams = useCallback((cambios: Record<string, string | null>) => {
    const sp = new URLSearchParams(window.location.search)
    for (const [k, v] of Object.entries(cambios)) {
      if (v === null) sp.delete(k)
      else sp.set(k, v)
    }
    const qs = sp.toString()
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
  }, [pathname, router])

  useEffect(() => {
    const ctrl = new AbortController()
    leerInforme(acm.id, ctrl.signal)
      .then((i) => {
        setInforme(i)
        setValParams(i.valuacion.params)
        setEnPdf(i.valuacion.en_pdf)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudo cargar el informe.')
      })
    return () => ctrl.abort()
  }, [acm.id])

  // Autosave de la valuación (con debounce). Ver guardar_valuacion en el back: la primera
  // edición después de una versión de la IA crea una versión nueva; las siguientes la actualizan.
  useEffect(() => {
    if (!valParams || !sucio.current) return
    setEstado('guardando')
    const t = setTimeout(() => {
      guardarValuacion(acm.id, valParams, enPdf)
        .then((v) => {
          // La edición manual puede haber creado una versión nueva (si la última era de la IA).
          setInforme((i) => (i ? { ...i, valuacion: { ...i.valuacion, version: v.version, created_at: v.created_at, ia: null, en_pdf: enPdf } } : i))
          setEstado('guardado')
          setError(null)
        })
        .catch((e) => {
          setEstado('error')
          setError(e instanceof Error ? e.message : 'No se pudo guardar el cálculo.')
        })
    }, 800)
    return () => clearTimeout(t)
  }, [acm.id, valParams, enPdf])

  const editarParams = (p: ParamsValuacion) => {
    sucio.current = true
    setValParams(p)
  }
  const editarEnPdf = (v: boolean) => {
    sucio.current = true
    setEnPdf(v)
  }

  // Llegó una versión de la IA: el informe pasa a usar sus coeficientes tal cual,
  // sin guardarlos como edición manual.
  const aplicarVersion = (v: VersionValuacion) => {
    sucio.current = false
    setValParams(v.params)
    setEnPdf(v.en_pdf)
    setEstado('guardado')
    setInforme((i) => (i ? { ...i, valuacion: { version: v.version, params: v.params, en_pdf: v.en_pdf, created_at: v.created_at, confianza: v.confianza, ia: v.ia } } : i))
  }
  const versionEnPdf = (version: number, valor: boolean) => {
    if (version !== informe?.valuacion.version) return
    setEnPdf(valor)
    setInforme((i) => (i ? { ...i, valuacion: { ...i.valuacion, en_pdf: valor } } : i))
  }
  const [pedidoInicial, setPedidoInicial] = useState<string | null>(null)
  // Recarga la vista previa del PDF cuando cambian datos que salen en él.
  const [versionPreview, setVersionPreview] = useState(0)
  const abrirChat = (pedido: string | null) => {
    setPedidoInicial(pedido)
    setParams({ chat: '1' })
  }

  // EN VIVO: mismo cálculo que el backend, con la propiedad tal como está en pantalla.
  const resultado = useMemo(
    () => (informe && valParams ? calcular(entradaCalculo(acm, informe.comparables, valParams, informe.parametros)) : null),
    [acm, informe, valParams],
  )

  const quitar = async (pid: string) => {
    if (!informe) return
    setInforme({ ...informe, comparables: informe.comparables.filter((c) => c.property_id !== pid) })
    try {
      const { elegidos } = await marcarComparable(acm.id, pid, { elegida: false })
      setAcm({ ...acm, elegidos })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo quitar.')
      setInforme(informe)
    }
  }

  const editar = params.get('editar') as PestanaEditar | null
  const fichaId = params.get('ficha')
  const fichaPestana = (params.get('fp') as PestanaFicha | null) ?? 'datos'
  const fichaComp = informe?.comparables.find((c) => c.property_id === fichaId)

  if (!informe || !valParams || !resultado) {
    return <p className="p-8 text-center text-sm text-muted-foreground">{error ?? 'Cargando el informe…'}</p>
  }

  const filas = Object.fromEntries(resultado.comparables.map((f) => [f.id, f]))

  const chat = params.get('chat') === '1'
  const v = informe.valuacion

  return (
    <div className="flex h-full min-h-0">
    <div className="min-w-0 flex-1 overflow-y-auto">
    <div className="mx-auto max-w-6xl space-y-5 p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Revisá el informe</h2>
          <p className="text-xs text-muted-foreground">Ajustá los comparables, prepará sus fichas y descargá el PDF. Todo se guarda solo.</p>
        </div>
        <IndicadorGuardado estado={estado} error={error} />
      </div>

      <Bloque n={1} titulo="Precio sugerido · opcional">
        {v.version === 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-xl text-sm text-muted-foreground">
              La IA ajusta cada comparable y te propone un valor con tres escenarios de publicación.
            </p>
            <div className="relative flex gap-2">
              <button onClick={() => setParams({ editar: 'calculo' })} className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-muted">
                Calcular a mano
              </button>
              <button
                onClick={() => abrirChat('Haceme el ACM')}
                disabled={informe.comparables.length === 0}
                className="rounded-lg bg-violet-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-violet-700 disabled:opacity-40"
              >
                ✦ Calcular con IA
              </button>
              {informe.comparables.length > 0 && <Coachmark onProbar={() => abrirChat('Haceme el ACM')} />}
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-sm">
              <p>
                {resultado.valor != null ? <strong>{usd(resultado.valor)}</strong> : <span className="text-muted-foreground">Sin valor</span>}
                {resultado.rango && <span className="text-muted-foreground"> · Rango {usd(resultado.rango.min)} – {usd(resultado.rango.max)}</span>}
              </p>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {enPdf ? 'Va en el PDF' : 'No va en el PDF'} · Versión {v.version}
                {v.ia ? ' (IA)' : ''}{v.created_at ? ` · ${fechaCorta(v.created_at)}` : ''}
              </p>
            </div>
            <div className="flex gap-2">
              <button onClick={() => setParams({ editar: 'calculo' })} className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-muted">
                Editar
              </button>
              <button onClick={() => abrirChat(null)} className="rounded-lg border border-violet-300 px-3 py-1.5 text-sm text-violet-700 hover:bg-violet-50 dark:border-violet-800 dark:text-violet-300 dark:hover:bg-violet-950">
                {v.ia ? 'Pedir cambios' : '✦ Calcular con IA'}
              </button>
            </div>
          </div>
        )}
      </Bloque>

      <Bloque
        n={2}
        titulo={`Comparables · ${informe.comparables.length}`}
        accion={
          <Link href={`/acm/${acm.id}/comparables`} className="flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs hover:bg-muted">
            <Plus className="size-3.5" /> Agregar
          </Link>
        }
      >
        <p className="mb-3 text-xs text-muted-foreground">Editá solo lo que hayas verificado. El precio publicado se conserva como referencia.</p>
        {informe.comparables.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            Todavía no elegiste comparables. <Link href={`/acm/${acm.id}/comparables`} className="underline">Elegilos acá</Link>.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] table-fixed text-sm">
              <colgroup>
                <col className="w-16" /><col className="w-[26%]" /><col className="w-28" /><col className="w-36" /><col /><col className="w-40" />
              </colgroup>
              <thead className="text-left text-[11px] text-muted-foreground">
                <tr>
                  <th className="pb-2 font-medium" />
                  <th className="pb-2 font-medium">Dirección</th>
                  <th className="pb-2 font-medium">Estado</th>
                  <th className="pb-2 font-medium">Precio</th>
                  <th className="pb-2 font-medium">Características</th>
                  <th className="pb-2 font-medium" />
                </tr>
              </thead>
              <tbody>
                {informe.comparables.map((c) => (
                  <Fila
                    key={c.property_id}
                    c={c}
                    acm={acm}
                    m2Pond={filas[c.property_id]?.m2_pond ?? null}
                    onFicha={(fp) => setParams({ ficha: c.property_id, fp })}
                    onQuitar={() => quitar(c.property_id)}
                    onNotas={(notas) => {
                      setInforme({ ...informe, comparables: informe.comparables.map((x) => (x.property_id === c.property_id ? { ...x, notas } : x)) })
                    }}
                    acmId={acm.id}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
        <button onClick={() => setParams({ editar: 'calculo' })} className="mt-3 text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          Ver el cálculo de homogeneización
        </button>
      </Bloque>

      <Bloque n={3} titulo="Informe listo">
        <InformeListo
          acmId={acm.id}
          n={informe.comparables.length}
          operacion={OPERACIONES[acm.operacion]}
          enPdf={enPdf}
          ocupado={estado === 'guardando'}
          versionPreview={versionPreview}
          onPreview={() => setVersionPreview((x) => x + 1)}
        />
      </Bloque>

      {editar && (
        <EditarInformeModal
          pestana={editar}
          onPestana={(p) => setParams({ editar: p })}
          onCerrar={() => {
            setParams({ editar: null })
            setVersionPreview((x) => x + 1)
          }}
          acm={acm}
          guardarAcm={guardar}
          comparables={informe.comparables}
          params={valParams}
          setParams={editarParams}
          enPdf={enPdf}
          setEnPdf={editarEnPdf}
          resultado={resultado}
          estado={estado}
          error={error}
        />
      )}
      {fichaComp && (
        <FichaModal
          key={fichaComp.property_id}
          acmId={acm.id}
          comp={fichaComp}
          pestana={fichaPestana}
          onPestana={(p) => setParams({ fp: p })}
          onCerrar={() => {
            setParams({ ficha: null, fp: null })
            setVersionPreview((x) => x + 1)
          }}
          onInforme={(i) => setInforme(i)}
        />
      )}
    </div>
    </div>
    {chat && (
      <div className="fixed inset-0 z-[1500] bg-background lg:sticky lg:top-0 lg:z-auto lg:h-[calc(100vh-4rem)] lg:w-[380px] lg:shrink-0 lg:self-start">
        <AsistenteIA
          acmId={acm.id}
          versionActual={v.version}
          pedidoInicial={pedidoInicial}
          onCerrar={() => {
            setPedidoInicial(null)
            setParams({ chat: null })
          }}
          onVersion={aplicarVersion}
          onPdf={versionEnPdf}
          onVerEnInforme={() => setParams({ chat: null })}
        />
      </div>
    )}
    </div>
  )
}

const COACHMARK = 'acm.coachmark.ia'

/** Aviso de la primera vez sobre "Calcular con IA". Se recuerda en este navegador. */
function Coachmark({ onProbar }: { onProbar: () => void }) {
  const [visible, setVisible] = useState(() => typeof window !== 'undefined' && !window.localStorage.getItem(COACHMARK))
  if (!visible) return null
  const cerrar = () => {
    window.localStorage.setItem(COACHMARK, '1')
    setVisible(false)
  }
  return (
    <div className="absolute right-0 top-full z-30 mt-2 w-72 rounded-xl border border-violet-200 bg-card p-3 text-left shadow-lg dark:border-violet-900">
      <p className="text-sm font-medium">Pedile el ACM a la IA</p>
      <p className="mt-0.5 text-xs text-muted-foreground">
        Ajusta descuentos, coeficientes y pesos de cada comparable, y te propone el valor con tres escenarios. Después lo podés editar a mano.
      </p>
      <div className="mt-2 flex justify-end gap-2">
        <button onClick={cerrar} className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:text-foreground">Más tarde</button>
        <button
          onClick={() => {
            cerrar()
            onProbar()
          }}
          className="rounded-md bg-violet-600 px-2 py-1 text-xs font-medium text-white"
        >
          Probar ahora
        </button>
      </div>
    </div>
  )
}

function Bloque({ n, titulo, accion, children }: { n: number; titulo: string; accion?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card p-4">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h3 className="flex items-center gap-2 text-sm font-semibold">
          <span className="flex size-5 items-center justify-center rounded-full bg-foreground text-[11px] text-background">{n}</span>
          {titulo}
        </h3>
        {accion}
      </div>
      {children}
    </section>
  )
}

/** "+1", "−20 m²", "=" contra la propiedad. */
function delta(comp: number | null | undefined, prop: number | null | undefined, sufijo = ''): string {
  if (comp == null || prop == null) return ''
  const d = Math.round(Number(comp) - Number(prop))
  if (d === 0) return '='
  return `${d > 0 ? '+' : '−'}${Math.abs(d)}${sufijo}`
}

function Caract({ valor, label, d }: { valor: string; label: string; d: string }) {
  return (
    <span className="whitespace-nowrap">
      {valor} {label}
      {d && <span className={`ml-0.5 text-[10px] ${d === '=' ? 'text-muted-foreground' : 'text-sky-600 dark:text-sky-400'}`}>{d}</span>}
    </span>
  )
}

function Fila({
  c, acm, acmId, m2Pond, onFicha, onQuitar, onNotas,
}: {
  c: InformeComparable
  acm: { m2_cubiertos: number | null; dormitorios: number | null; banos: number | null }
  acmId: string
  m2Pond: number | null
  onFicha: (fp: PestanaFicha) => void
  onQuitar: () => void
  onNotas: (notas: string | null) => void
}) {
  const [menu, setMenu] = useState(false)
  const [comentando, setComentando] = useState(false)
  const [notas, setNotas] = useState(c.notas ?? '')
  const d = c.datos
  const partes = direccionPartes(d.direccion).split(' · ')
  const foto = c.fotos_elegidas[0] ?? c.aviso.imagenes?.[0]

  const guardarNotas = async () => {
    setComentando(false)
    const limpio = notas.trim() || null
    onNotas(limpio)
    await guardarFicha(acmId, c.property_id, { notas: limpio }).catch(() => undefined)
  }

  return (
    <tr className="border-t border-border align-top">
      <td className="py-2 pr-2">
        <div className="relative size-12 overflow-hidden rounded-md bg-muted">
          {foto ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={foto} alt="" className="size-full object-cover" />
          ) : <div className="flex size-full items-center justify-center text-muted-foreground/50"><Home className="size-4" /></div>}
          <span className="absolute left-0.5 top-0.5 rounded bg-emerald-600 px-1 text-[10px] font-bold text-white">{c.numero}</span>
        </div>
      </td>
      <td className="py-2 pr-2">
        <p className="truncate font-medium">{partes[0] || d.titulo || 'Sin dirección'}</p>
        <p className="truncate text-xs text-muted-foreground">{d.barrio ?? partes[1] ?? '—'}</p>
        {c.notas && !comentando && <p className="mt-0.5 truncate text-[11px] italic text-muted-foreground">“{c.notas}”</p>}
        {comentando && (
          <div className="mt-1 space-y-1">
            <textarea autoFocus rows={2} value={notas} onChange={(e) => setNotas(e.target.value)} className="w-full rounded-md border border-border bg-background px-2 py-1 text-xs" />
            <button onClick={guardarNotas} className="rounded-md bg-foreground px-2 py-0.5 text-[11px] text-background">Guardar</button>
          </div>
        )}
      </td>
      <td className="py-2 pr-2 text-xs">
        {c.aviso.baja_at
          ? <span className="text-orange-600 dark:text-orange-400">● Dada de baja</span>
          : <span className="text-emerald-600 dark:text-emerald-400">● Activa</span>}
      </td>
      <td className="py-2 pr-2">
        <p className="font-medium tabular-nums">
          {d.precio != null ? usd(d.precio) : c.sin_precio_usd ? `${c.publicado.moneda} ${Number(c.publicado.precio).toLocaleString('es-AR')}` : 'Preguntar precio'}
        </p>
        <p className="text-[11px] text-muted-foreground tabular-nums">
          {d.precio != null && m2Pond ? `${usd(d.precio / m2Pond)} USD/m² pond.` : '—'}
        </p>
        {c.overrides.precio != null && <p className="text-[10px] text-muted-foreground">Publicado {usd(c.publicado.precio)}</p>}
      </td>
      <td className="py-2 pr-2 text-xs">
        <div className="flex flex-wrap gap-x-3 gap-y-0.5">
          <Caract valor={d.m2_cubiertos != null ? d.m2_cubiertos.toLocaleString('es-AR') : '—'} label="m²" d={delta(d.m2_cubiertos, acm.m2_cubiertos)} />
          <Caract valor={d.dormitorios != null ? String(d.dormitorios) : '—'} label="dorm." d={delta(d.dormitorios, acm.dormitorios)} />
          <Caract valor={d.banos != null ? String(d.banos) : '—'} label={d.banos === 1 ? 'baño' : 'baños'} d={delta(d.banos, acm.banos)} />
          {d.cocheras ? <Caract valor={String(d.cocheras)} label="coch." d="" /> : null}
        </div>
      </td>
      <td className="relative py-2 text-right">
        <div className="flex items-center justify-end gap-1">
          <button onClick={() => onFicha('ficha')} className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-muted">
            <Images className="size-3.5" /> Ficha
          </button>
          <button onClick={() => onFicha('datos')} aria-label="Editar datos" title="Editar datos" className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
            <Pencil className="size-3.5" />
          </button>
          <button onClick={() => setComentando((v) => !v)} aria-label="Comentar" title="Comentar" className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
            <MessageSquare className="size-3.5" />
          </button>
          <button onClick={() => setMenu((v) => !v)} aria-label="Más" className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
            <Ellipsis className="size-3.5" />
          </button>
        </div>
        {menu && (
          <div className="absolute right-0 z-20 mt-1 w-48 rounded-lg border border-border bg-card p-1 text-left shadow-lg" onMouseLeave={() => setMenu(false)}>
            {c.aviso.url_origen && (
              <a href={c.aviso.url_origen} target="_blank" rel="noreferrer" className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted">
                <ExternalLink className="size-4" /> Ver aviso original
              </a>
            )}
            <button onClick={() => { setMenu(false); onQuitar() }} className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm text-red-600 hover:bg-muted">
              <Trash2 className="size-4" /> Quitar del informe
            </button>
          </div>
        )}
      </td>
    </tr>
  )
}
