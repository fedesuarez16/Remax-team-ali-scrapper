'use client'
import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, Copy, Home, Plus, Trash2, X } from 'lucide-react'
import { IndicadorGuardado } from '@/components/acm/AcmShell'
import { NumInput } from '@/components/acm/informe/NumInput'
import { PestanaEstilo } from '@/components/acm/informe/PestanaEstilo'
import { VistaA4, type VistaA4Handle } from '@/components/acm/print/VistaA4'
import { useEstiloInforme } from '@/components/acm/informe/EstiloFichas'
import {
  direccionPartes, duracion, guardarFicha, usd,
  type Informe, type InformeComparable, type Overrides,
} from '@/lib/acm'

export type PestanaFicha = 'datos' | 'ficha' | 'estilo'
const MAX_FOTOS = 6

const input = 'w-full rounded-md border border-border bg-background px-2 py-1 text-sm outline-none focus:ring-2 focus:ring-ring'

/** Ficha de un comparable: lo que el agente verificó pisa lo publicado (overrides). */
export function FichaModal({
  acmId, comp, pestana, onPestana, onCerrar, onInforme,
}: {
  acmId: string
  comp: InformeComparable
  pestana: PestanaFicha
  onPestana: (p: PestanaFicha) => void
  onCerrar: () => void
  onInforme: (i: Informe) => void
}) {
  const [ov, setOv] = useState<Overrides>(comp.overrides)
  const [fotos, setFotos] = useState<string[]>(comp.fotos_elegidas)
  const [estado, setEstado] = useState<'guardado' | 'guardando' | 'error'>('guardado')
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [ahora] = useState(() => Date.now())
  const [versionPreview, setVersionPreview] = useState(0)

  const guardar = (cambios: { overrides?: Overrides; fotos_elegidas?: string[] }, demora = 700) => {
    setEstado('guardando')
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => {
      guardarFicha(acmId, comp.property_id, cambios)
        .then((i) => {
          onInforme(i)
          setVersionPreview((x) => x + 1)
          setEstado('guardado')
          setError(null)
        })
        .catch((e) => {
          setEstado('error')
          setError(e instanceof Error ? e.message : 'No se pudo guardar.')
        })
    }, demora)
  }
  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current)
  }, [])

  const cambiar = (patch: Partial<Overrides>) => {
    const nuevo: Overrides = { ...ov, ...patch }
    for (const k of Object.keys(nuevo) as (keyof Overrides)[]) {
      const v = nuevo[k]
      if (v == null || v === '') delete nuevo[k]
    }
    setOv(nuevo)
    guardar({ overrides: nuevo })
  }

  const pub = comp.publicado
  const desde = comp.aviso.publicado_at ?? comp.aviso.created_at
  const tiempoPub = desde ? duracion((comp.aviso.baja_at ? new Date(comp.aviso.baja_at).getTime() : ahora) - new Date(desde).getTime()) : null
  const imagenes = comp.aviso.imagenes ?? []
  const fotosFicha = fotos.length ? fotos : imagenes.slice(0, MAX_FOTOS)
  // Vista previa con lo mismo que va a salir: lo editado o, si no, lo publicado.
  const v = { ...pub, ...ov }

  const campoNum = (k: keyof Overrides, label: string, sufijo?: string) => (
    <label className="space-y-1">
      <span className="text-[11px] text-muted-foreground">{label}</span>
      <NumInput
        valor={ov[k] as number | undefined}
        placeholder={pub[k] != null ? String(pub[k]) : ''}
        sufijo={sufijo}
        onCambio={(n) => cambiar({ [k]: n ?? undefined })}
        className="text-left"
      />
    </label>
  )
  const campoTexto = (k: keyof Overrides, label: string, placeholder?: string) => (
    <label className="space-y-1">
      <span className="text-[11px] text-muted-foreground">{label}</span>
      <input
        value={(ov[k] as string | undefined) ?? ''}
        placeholder={placeholder ?? ((pub[k] as string | null | undefined) ?? '')}
        onChange={(e) => cambiar({ [k]: e.target.value })}
        className={input}
      />
    </label>
  )

  const elegirFoto = (url: string) => {
    const nuevo = fotos.includes(url) ? fotos.filter((f) => f !== url) : fotos.length < MAX_FOTOS ? [...fotos, url] : fotos
    setFotos(nuevo)
    guardar({ fotos_elegidas: nuevo }, 0)
  }
  const mover = (i: number, d: -1 | 1) => {
    const nuevo = [...fotos]
    ;[nuevo[i], nuevo[i + d]] = [nuevo[i + d], nuevo[i]]
    setFotos(nuevo)
    guardar({ fotos_elegidas: nuevo }, 0)
  }

  const extras = ov.extras ?? []

  return (
    <div className="fixed inset-0 z-[2000] flex items-center justify-center bg-black/40 p-3" onClick={onCerrar}>
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <div className="flex min-w-0 items-center gap-5">
            <h2 className="truncate text-sm font-semibold">Ficha {comp.numero} · {direccionPartes(pub.direccion).split(' · ')[0] || pub.titulo}</h2>
            <nav className="flex gap-3 text-sm">
              {([['datos', 'Datos'], ['ficha', 'Ficha'], ['estilo', 'Estilo']] as const).map(([k, l]) => (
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
          {pestana === 'estilo' && <PestanaEstilo acmId={acmId} solo={comp.property_id} />}

          {pestana === 'ficha' && (
            <div className="space-y-3">
              <p className="text-xs text-muted-foreground">
                Elegí hasta {MAX_FOTOS} fotos para la ficha y su orden. {fotos.length}/{MAX_FOTOS} elegidas
                {!fotos.length && ' (si no elegís, van las primeras del aviso)'}.
              </p>
              {fotos.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {fotos.map((url, i) => (
                    <div key={url} className="relative w-28">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={url} alt="" className="aspect-[4/3] w-full rounded-md object-cover" />
                      <span className="absolute left-1 top-1 rounded bg-black/70 px-1.5 text-[11px] font-bold text-white">{i + 1}</span>
                      <div className="mt-1 flex justify-between">
                        <button disabled={i === 0} onClick={() => mover(i, -1)} aria-label="Antes" className="rounded p-0.5 disabled:opacity-30"><ArrowLeft className="size-3.5" /></button>
                        <button onClick={() => elegirFoto(url)} aria-label="Sacar" className="rounded p-0.5 text-red-600"><Trash2 className="size-3.5" /></button>
                        <button disabled={i === fotos.length - 1} onClick={() => mover(i, 1)} aria-label="Después" className="rounded p-0.5 disabled:opacity-30"><ArrowRight className="size-3.5" /></button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <div className="grid grid-cols-3 gap-2 sm:grid-cols-5">
                {imagenes.map((url) => {
                  const n = fotos.indexOf(url)
                  return (
                    <button
                      key={url}
                      onClick={() => elegirFoto(url)}
                      disabled={n < 0 && fotos.length >= MAX_FOTOS}
                      className={`relative overflow-hidden rounded-md border-2 disabled:opacity-40 ${n >= 0 ? 'border-emerald-600' : 'border-transparent'}`}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={url} alt="" className="aspect-[4/3] w-full object-cover" />
                      {n >= 0 && <span className="absolute right-1 top-1 rounded-full bg-emerald-600 p-0.5 text-white"><Check className="size-3" /></span>}
                    </button>
                  )
                })}
                {!imagenes.length && <p className="col-span-full text-sm text-muted-foreground">El aviso no tiene fotos.</p>}
              </div>
              <PaginaA4 acmId={acmId} pid={comp.property_id} version={versionPreview} />
            </div>
          )}

          {pestana === 'datos' && (
            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
              <div className="space-y-5">
                <div className="space-y-1">
                  <div className="grid grid-cols-[1fr_90px] gap-2">
                    {campoNum('precio', 'Precio para el informe')}
                    <label className="space-y-1">
                      <span className="text-[11px] text-muted-foreground">Moneda</span>
                      <select value={ov.moneda ?? 'USD'} onChange={(e) => cambiar({ moneda: e.target.value as 'USD' | 'ARS' })} className={input}>
                        <option value="USD">USD</option>
                        <option value="ARS">ARS</option>
                      </select>
                    </label>
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    En la publicación: {pub.precio != null ? `${pub.moneda ?? ''} ${Number(pub.precio).toLocaleString('es-AR')}` : 'sin precio'}
                  </p>
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {campoNum('m2_cubiertos', 'Cubierta', 'm²')}
                  {campoNum('m2_semicubiertos', 'Semicubierta', 'm²')}
                  {campoNum('m2_descubiertos', 'Descubierta', 'm²')}
                  {campoNum('m2_terreno', 'Terreno', 'm²')}
                  {campoNum('dormitorios', 'Dormitorios')}
                  {campoNum('banos', 'Baños')}
                  {campoNum('cocheras', 'Cocheras')}
                  {campoTexto('piso', 'Piso')}
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div className="col-span-2 grid grid-cols-[1fr_80px] gap-2">
                    {campoNum('expensas', 'Expensas')}
                    <label className="space-y-1">
                      <span className="text-[11px] text-muted-foreground">Moneda</span>
                      <select value={ov.expensas_moneda ?? 'ARS'} onChange={(e) => cambiar({ expensas_moneda: e.target.value as 'USD' | 'ARS' })} className={input}>
                        <option value="ARS">ARS</option>
                        <option value="USD">USD</option>
                      </select>
                    </label>
                  </div>
                  {campoNum('anio', 'Año de construcción')}
                  {campoTexto('tiempo_publicada', 'Tiempo publicada', tiempoPub ?? '')}
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  {campoTexto('titulo', 'Título')}
                  {campoTexto('barrio', 'Barrio', direccionPartes(pub.direccion).split(' · ')[1] ?? '')}
                  {campoTexto('ciudad', 'Ciudad', direccionPartes(pub.direccion).split(' · ')[2] ?? '')}
                </div>
                <div className="space-y-1.5">
                  <p className="text-[11px] text-muted-foreground">Otros datos</p>
                  {extras.map((e, i) => (
                    <div key={i} className="grid grid-cols-[1fr_1fr_28px] gap-2">
                      <input value={e.clave} placeholder="Dato" onChange={(ev) => cambiar({ extras: extras.map((x, j) => (j === i ? { ...x, clave: ev.target.value } : x)) })} className={input} />
                      <input value={e.valor} placeholder="Valor" onChange={(ev) => cambiar({ extras: extras.map((x, j) => (j === i ? { ...x, valor: ev.target.value } : x)) })} className={input} />
                      <button onClick={() => cambiar({ extras: extras.filter((_, j) => j !== i) })} aria-label="Sacar" className="text-muted-foreground hover:text-red-600"><Trash2 className="size-4" /></button>
                    </div>
                  ))}
                  {extras.length < 12 && (
                    <button onClick={() => cambiar({ extras: [...extras, { clave: '', valor: '' }] })} className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
                      <Plus className="size-3.5" /> Agregar dato
                    </button>
                  )}
                </div>
                <label className="block space-y-1">
                  <span className="text-[11px] text-muted-foreground">Observaciones</span>
                  <textarea rows={3} value={ov.observaciones ?? ''} onChange={(e) => cambiar({ observaciones: e.target.value })} className={input} />
                </label>
              </div>

              <aside className="space-y-2 lg:sticky lg:top-0 lg:self-start">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Así sale en el PDF</p>
                <div className="overflow-hidden rounded-lg border border-border bg-background text-xs shadow-sm">
                  <div className="grid grid-cols-3 gap-0.5">
                    {fotosFicha.slice(0, 3).map((url, i) => (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img key={url} src={url} alt="" className={`w-full object-cover ${i === 0 ? 'col-span-3 aspect-[16/9]' : 'aspect-[4/3]'}`} />
                    ))}
                    {!fotosFicha.length && <div className="col-span-3 flex aspect-[16/9] items-center justify-center bg-muted text-muted-foreground/50"><Home className="size-6" /></div>}
                  </div>
                  <div className="space-y-1 p-3">
                    <p className="text-sm font-semibold">{v.precio != null ? `${v.moneda ?? 'USD'} ${Number(v.precio).toLocaleString('es-AR')}` : 'Consultar precio'}</p>
                    <p className="font-medium">{v.titulo}</p>
                    <p className="text-muted-foreground">
                      {[direccionPartes(pub.direccion).split(' · ')[0], ov.barrio ?? direccionPartes(pub.direccion).split(' · ')[1], ov.ciudad].filter(Boolean).join(' · ')}
                    </p>
                    <p>
                      {[v.m2_cubiertos != null && `${v.m2_cubiertos.toLocaleString('es-AR')} m² cub.`, v.dormitorios != null && `${v.dormitorios} dorm.`,
                        v.banos != null && `${v.banos} ${v.banos === 1 ? 'baño' : 'baños'}`, v.cocheras ? `${v.cocheras} coch.` : null].filter(Boolean).join(' · ')}
                    </p>
                    {v.expensas != null && <p>Expensas {ov.expensas_moneda ?? 'ARS'} {Number(v.expensas).toLocaleString('es-AR')}</p>}
                    {(ov.tiempo_publicada || tiempoPub) && <p className="text-muted-foreground">Publicada hace {ov.tiempo_publicada ?? tiempoPub}</p>}
                    {extras.filter((e) => e.clave || e.valor).map((e, i) => <p key={i}><span className="text-muted-foreground">{e.clave}:</span> {e.valor}</p>)}
                    {ov.observaciones && <p className="border-t border-border pt-1 italic">{ov.observaciones}</p>}
                    {v.precio != null && v.m2_cubiertos ? (
                      <p className="text-muted-foreground">{usd(Number(v.precio) / Number(v.m2_cubiertos))}/m²</p>
                    ) : null}
                  </div>
                </div>
              </aside>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

/** Vista previa A4 de la página de este comparable (la misma que sale en el PDF) + "Copiar imagen". */
function PaginaA4({ acmId, pid, version }: { acmId: string; pid: string; version: number }) {
  const { estilo } = useEstiloInforme()
  const vista = useRef<VistaA4Handle>(null)
  const [copia, setCopia] = useState<'idle' | 'copiando' | 'ok' | 'error'>('idle')

  const copiar = async () => {
    const nodo = vista.current?.pagina()
    if (!nodo) return
    setCopia('copiando')
    try {
      const { toBlob } = await import('html-to-image')
      // ClipboardItem acepta la promesa: así el navegador no pierde el "gesto" del clic.
      const blob = toBlob(nodo, { pixelRatio: 2, cacheBust: true, backgroundColor: '#ffffff' })
        .then((b) => {
          if (!b) throw new Error('vacío')
          return b
        })
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })])
      setCopia('ok')
      setTimeout(() => setCopia('idle'), 2000)
    } catch {
      setCopia('error')
    }
  }

  return (
    <div className="space-y-2 border-t border-border pt-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Así sale esta página en el PDF</p>
        <button onClick={copiar} disabled={copia === 'copiando'} className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs hover:bg-muted disabled:opacity-50">
          {copia === 'ok' ? <Check className="size-3.5 text-emerald-600" /> : <Copy className="size-3.5" />}
          {copia === 'ok' ? 'Copiada' : copia === 'copiando' ? 'Copiando…' : 'Copiar imagen'}
        </button>
      </div>
      {copia === 'error' && (
        <p className="text-xs text-red-600 dark:text-red-400">No se pudo copiar: algunas fotos del portal no permiten exportarse como imagen. Probá con otras fotos o descargá el PDF.</p>
      )}
      <div className="mx-auto max-w-md rounded-lg bg-muted/60 p-3">
        <VistaA4 ref={vista} acmId={acmId} estilo={estilo} solo={pid} version={version} />
      </div>
    </div>
  )
}
