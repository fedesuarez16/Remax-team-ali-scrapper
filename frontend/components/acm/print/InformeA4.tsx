/* eslint-disable @next/next/no-img-element -- el PDF lo imprime Chromium: <img> simple, sin optimizador */
'use client'
import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import QRCode from 'qrcode'
import {
  Bath, Building2, CalendarClock, Car, DoorOpen, MapPin, Ruler, Trees,
} from 'lucide-react'
import {
  CONSERVACION, OPERACIONES, TIPOS, direccionPartes, duracion, usd,
  type CampoFicha, type Impresion, type InformeComparable,
} from '@/lib/acm'
import { TIPOGRAFIAS, camposVisibles, colorDe, type EstiloInforme } from '@/lib/acmEstilo'
import { AGENTE, AGENTES } from '@/lib/ficha'

/**
 * El informe ACM en páginas A4. Es la ÚNICA fuente del documento: la vista
 * previa (iframe de /acm/[id]/print) y el PDF (Chromium del backend sobre la
 * misma ruta) muestran exactamente esto.
 */
export function InformeA4({
  datos, estilo, solo, ahora, onQrListos,
}: {
  datos: Impresion
  estilo: EstiloInforme
  /** Sólo la página de ese comparable (preview de la Ficha). */
  solo?: string | null
  ahora: number
  onQrListos?: () => void
}) {
  const { acm, informe, ajustes, fotos } = datos
  const comps = informe.comparables
  const qrs = useQrs(comps, onQrListos)
  const color = colorDe(estilo)
  const tipo = TIPOGRAFIAS[estilo.tipografia]
  const campos = camposVisibles(estilo)
  const marca = ajustes.portada.inmobiliaria || AGENTE.inmobiliaria

  const vars = {
    '--acm-color': color,
    '--acm-cuerpo': tipo.cuerpo,
    '--acm-titulos': tipo.titulos,
    fontFamily: tipo.cuerpo,
  } as CSSProperties
  const titulo = tipo.mayusculas ? 'uppercase tracking-[0.12em]' : ''

  const total = comps.length + 3
  const pie = { marca, agente: ajustes.portada.nombre || AGENTE.nombre, tel: ajustes.portada.telefono || AGENTE.telefono, total }

  if (solo) {
    const i = comps.findIndex((c) => c.property_id === solo)
    if (i < 0) return null
    return (
      <div style={vars} className="acm-doc">
        <PaginaComparable c={comps[i]} n={comps.length} pagina={i + 3} pie={pie} campos={campos} qr={qrs[comps[i].property_id]} ahora={ahora} titulo={titulo} acm={acm} />
      </div>
    )
  }

  return (
    <div style={vars} className="acm-doc">
      <Portada datos={datos} titulo={titulo} marca={marca} ahora={ahora} pie={pie} fotoPortada={(fotos.find((f) => f.es_portada) ?? fotos[0])?.url ?? null} />
      <Mercado datos={datos} titulo={titulo} pie={pie} ahora={ahora} />
      {comps.map((c, i) => (
        <PaginaComparable key={c.property_id} c={c} n={comps.length} pagina={i + 3} pie={pie} campos={campos} qr={qrs[c.property_id]} ahora={ahora} titulo={titulo} acm={acm} />
      ))}
      <Resumen datos={datos} titulo={titulo} pie={{ ...pie }} pagina={total} />
    </div>
  )
}

type Pie = { marca: string; agente: string; tel: string; total: number }

function useQrs(comps: InformeComparable[], onListos?: () => void) {
  const [qrs, setQrs] = useState<Record<string, string>>({})
  const clave = comps.map((c) => `${c.property_id}:${c.aviso.url_origen ?? ''}`).join('|')
  useEffect(() => {
    let vivo = true
    Promise.all(
      comps.map(async (c) => [c.property_id, c.aviso.url_origen ? await QRCode.toDataURL(c.aviso.url_origen, { margin: 0, width: 220 }) : ''] as const),
    )
      .then((pares) => {
        if (!vivo) return
        setQrs(Object.fromEntries(pares))
        onListos?.()
      })
      .catch(() => vivo && onListos?.())
    return () => {
      vivo = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clave])
  return qrs
}

// ── piezas ───────────────────────────────────────────────────────────────────

function Pagina({ children, pie, pagina, className = '' }: { children: ReactNode; pie: Pie; pagina: number; className?: string }) {
  return (
    <section className={`pagina-a4 relative flex flex-col bg-white text-zinc-900 ${className}`}>
      <div className="flex min-h-0 flex-1 flex-col px-[14mm] pt-[12mm]">{children}</div>
      <footer className="mx-[14mm] mb-[8mm] mt-3 flex items-center justify-between border-t border-zinc-200 pt-2 text-[8pt] text-zinc-500">
        <span><strong style={{ color: 'var(--acm-color)' }}>{pie.marca}</strong> · {pie.agente} · {pie.tel}</span>
        <span>{pagina} / {pie.total}</span>
      </footer>
    </section>
  )
}

function Logo({ marca }: { marca: string }) {
  return (
    <p className="text-[13pt] font-bold leading-none" style={{ color: 'var(--acm-color)', fontFamily: 'var(--acm-titulos)' }}>
      {marca}
    </p>
  )
}

function H({ children, titulo, className = '' }: { children: ReactNode; titulo: string; className?: string }) {
  return <h2 className={`font-semibold ${titulo} ${className}`} style={{ fontFamily: 'var(--acm-titulos)' }}>{children}</h2>
}

/** Foto que el portal ya no sirve: queda el recuadro gris, no el ícono roto. */
// Columnas según cuántas fotos tiene la ficha (0 = el aviso "sin fotos").
const GRILLA_FOTOS = ['grid-cols-1', 'grid-cols-1', 'grid-cols-2', 'grid-cols-3 grid-rows-2'] as const

const ocultar = (e: { currentTarget: HTMLImageElement }) => {
  e.currentTarget.style.visibility = 'hidden'
}

const fecha = (ms: number | string) =>
  new Date(ms).toLocaleDateString('es-AR', { day: 'numeric', month: 'long', year: 'numeric' })

const num = (n: number | null | undefined) => (n == null ? '—' : Number(n).toLocaleString('es-AR'))

function precioTexto(precio: number | null | undefined, moneda: string | null | undefined) {
  if (precio == null) return 'Consultar'
  return `${moneda === 'ARS' ? '$' : 'USD'} ${Number(precio).toLocaleString('es-AR')}`
}

/** Lo que se muestra de un comparable: overrides de la Ficha primero. */
function vista(c: InformeComparable, ahora: number) {
  const d = c.datos
  const partes = direccionPartes(c.publicado.direccion).split(' · ')
  const precio = d.precio ?? c.publicado.precio
  const moneda = d.precio != null ? d.moneda : c.publicado.moneda
  const desde = c.aviso.publicado_at ?? c.aviso.created_at
  const hasta = c.aviso.baja_at ? new Date(c.aviso.baja_at).getTime() : ahora
  return {
    titulo: d.titulo || c.publicado.titulo || partes[0] || 'Comparable',
    calle: partes[0] ?? '',
    barrio: d.barrio ?? partes[1] ?? null,
    // Si el barrio lo cargó el agente, lo que sigue a la calle en la dirección es la ciudad.
    ciudad: d.ciudad ?? (d.barrio ? partes[1] : partes[2]) ?? null,
    tipo: c.aviso.tipo_propiedad ? (TIPOS as Record<string, string>)[c.aviso.tipo_propiedad] ?? c.aviso.tipo_propiedad : null,
    precio, moneda,
    usdM2: precio != null && moneda === 'USD' && d.m2_cubiertos ? Number(precio) / Number(d.m2_cubiertos) : null,
    tiempo: d.tiempo_publicada ?? (desde ? duracion(hasta - new Date(desde).getTime()) : null),
    antiguedad: d.antiguedad ?? (d.anio ? new Date(ahora).getFullYear() - d.anio : null),
    fotos: (c.fotos_elegidas.length ? c.fotos_elegidas : c.aviso.imagenes ?? []).slice(0, 3),
  }
}

// ── portada ──────────────────────────────────────────────────────────────────

function Portada({ datos, titulo, marca, ahora, pie, fotoPortada }: {
  datos: Impresion; titulo: string; marca: string; ahora: number; pie: Pie; fotoPortada: string | null
}) {
  const { acm, ajustes } = datos
  const p = ajustes.portada
  const agente = AGENTES.find((a) => a.nombre === p.nombre) ?? (p.nombre ? null : AGENTES[0])
  return (
    <Pagina pie={pie} pagina={1}>
      <Logo marca={marca} />
      <div className="mt-[18mm]">
        <p className="text-[9pt] font-semibold uppercase tracking-[0.2em]" style={{ color: 'var(--acm-color)' }}>
          Análisis comparativo de mercado
        </p>
        <H titulo={titulo} className="mt-2 text-[26pt] leading-tight">{acm.titulo || direccionPartes(acm.direccion).split(' · ')[0] || 'Tu propiedad'}</H>
        <p className="mt-2 text-[11pt] text-zinc-600">
          {[TIPOS[acm.tipo_propiedad], OPERACIONES[acm.operacion], direccionPartes(acm.direccion)].filter(Boolean).join(' · ')}
        </p>
        {acm.vendedor?.nombre && <p className="mt-1 text-[10pt] text-zinc-500">Preparado para {acm.vendedor.nombre}</p>}
        <p className="mt-1 text-[10pt] text-zinc-500">{fecha(ahora)}</p>
      </div>
      <div className="mt-[10mm] flex-1 overflow-hidden rounded-lg bg-zinc-100">
        {fotoPortada ? <img src={fotoPortada} alt="" referrerPolicy="no-referrer" onError={ocultar} className="size-full object-cover" /> : (
          <div className="flex size-full items-center justify-center text-[10pt] text-zinc-400">Sin foto de portada</div>
        )}
      </div>
      <div className="mt-[8mm] flex items-center gap-4 rounded-lg border border-zinc-200 p-4">
        {agente?.foto && (
          <div className="relative size-[18mm] shrink-0 overflow-hidden rounded-full bg-zinc-100">
            <img src={agente.foto} alt="" className="absolute max-w-none" style={agente.encuadre ?? { width: '100%', left: 0, top: 0 }} />
          </div>
        )}
        <div className="text-[10pt]">
          <p className="text-[12pt] font-semibold">{p.nombre || AGENTE.nombre}</p>
          <p className="text-zinc-600">{agente?.cargo ?? ''}{agente?.cargo ? ' · ' : ''}{p.inmobiliaria || AGENTE.inmobiliaria}</p>
          <p className="text-zinc-600">{[p.telefono || AGENTE.telefono, p.email || AGENTE.email].filter(Boolean).join(' · ')}</p>
        </div>
      </div>
    </Pagina>
  )
}

// ── lectura de mercado + cuadro comparativo ──────────────────────────────────

function Mercado({ datos, titulo, pie, ahora }: { datos: Impresion; titulo: string; pie: Pie; ahora: number }) {
  const { acm, informe } = datos
  const vs = informe.comparables.map((c) => ({ c, v: vista(c, ahora) }))
  const m2 = vs.map(({ v }) => v.usdM2).filter((x): x is number => x != null)
  const precios = vs.filter(({ v }) => v.precio != null && v.moneda === 'USD').map(({ v }) => Number(v.precio))
  const bajas = vs.filter(({ c }) => c.aviso.baja_at).length
  const prom = m2.length ? m2.reduce((a, b) => a + b, 0) / m2.length : null

  return (
    <Pagina pie={pie} pagina={2}>
      <Logo marca={pie.marca} />
      <H titulo={titulo} className="mt-6 text-[18pt]">Lectura de mercado</H>
      <p className="mt-2 text-[10pt] leading-relaxed text-zinc-700">
        Relevamos {vs.length} {vs.length === 1 ? 'propiedad comparable' : 'propiedades comparables'} en la zona de tu propiedad.
        {precios.length > 0 && <> Los precios publicados van de {usd(Math.min(...precios))} a {usd(Math.max(...precios))}.</>}
        {prom != null && <> El precio por m² cubierto promedia {usd(prom)}{m2.length > 1 && <>, entre {usd(Math.min(...m2))} y {usd(Math.max(...m2))}</>}.</>}
        {bajas > 0 && <> {bajas === 1 ? 'Una publicación fue dada de baja' : `${bajas} publicaciones fueron dadas de baja`}: eso no confirma que se haya vendido.</>}
        {' '}Son precios de publicación, no de cierre.
      </p>

      <div className="mt-5 grid grid-cols-3 gap-3">
        <Dato etiqueta="Comparables" valor={String(vs.length)} />
        <Dato etiqueta="USD/m² promedio" valor={prom != null ? usd(prom) : '—'} />
        <Dato etiqueta="Tu propiedad" valor={acm.m2_cubiertos ? `${num(acm.m2_cubiertos)} m² cub.` : '—'} />
      </div>

      <H titulo={titulo} className="mt-7 text-[13pt]">Cuadro comparativo</H>
      <table className="mt-2 w-full border-collapse text-[8.5pt]">
        <thead>
          <tr className="text-left text-white" style={{ background: 'var(--acm-color)' }}>
            {['#', 'Dirección', 'Precio', 'm² cub.', 'USD/m²', 'Amb.', 'Dorm.', 'Baños', 'Antig.', 'Estado'].map((h) => (
              <th key={h} className="px-1.5 py-1.5 font-semibold">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr className="border-b border-zinc-200 bg-zinc-50 font-medium">
            <td className="px-1.5 py-1.5">★</td>
            <td className="px-1.5 py-1.5">Tu propiedad</td>
            <td className="px-1.5 py-1.5">—</td>
            <td className="px-1.5 py-1.5">{num(acm.m2_cubiertos)}</td>
            <td className="px-1.5 py-1.5">—</td>
            <td className="px-1.5 py-1.5">{num(acm.ambientes)}</td>
            <td className="px-1.5 py-1.5">{num(acm.dormitorios)}</td>
            <td className="px-1.5 py-1.5">{num(acm.banos)}</td>
            <td className="px-1.5 py-1.5">{acm.antiguedad != null ? `${acm.antiguedad} a.` : '—'}</td>
            <td className="px-1.5 py-1.5">{CONSERVACION[acm.estado_conservacion]}</td>
          </tr>
          {vs.map(({ c, v }) => (
            <tr key={c.property_id} className="border-b border-zinc-200">
              <td className="px-1.5 py-1.5 font-semibold" style={{ color: 'var(--acm-color)' }}>{c.numero}</td>
              <td className="px-1.5 py-1.5">{v.calle || v.titulo}{v.barrio ? <span className="text-zinc-500"> · {v.barrio}</span> : null}</td>
              <td className="whitespace-nowrap px-1.5 py-1.5">{precioTexto(v.precio, v.moneda)}</td>
              <td className="px-1.5 py-1.5">{num(c.datos.m2_cubiertos)}</td>
              <td className="whitespace-nowrap px-1.5 py-1.5">{v.usdM2 != null ? usd(v.usdM2) : '—'}</td>
              <td className="px-1.5 py-1.5">{num(c.aviso.ambientes)}</td>
              <td className="px-1.5 py-1.5">{num(c.datos.dormitorios)}</td>
              <td className="px-1.5 py-1.5">{num(c.datos.banos)}</td>
              <td className="px-1.5 py-1.5">{v.antiguedad != null ? `${v.antiguedad} a.` : '—'}</td>
              <td className="px-1.5 py-1.5">{c.aviso.baja_at ? 'Baja' : 'Publicada'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Pagina>
  )
}

function Dato({ etiqueta, valor }: { etiqueta: string; valor: string }) {
  return (
    <div className="rounded-lg border border-zinc-200 p-3">
      <p className="text-[8pt] uppercase tracking-wide text-zinc-500">{etiqueta}</p>
      <p className="mt-0.5 text-[14pt] font-semibold">{valor}</p>
    </div>
  )
}

// ── una página por comparable ────────────────────────────────────────────────

function PaginaComparable({ c, n, pagina, pie, campos, qr, ahora, titulo, acm }: {
  c: InformeComparable; n: number; pagina: number; pie: Pie; campos: Set<CampoFicha>
  qr: string | undefined; ahora: number; titulo: string; acm: Impresion['acm']
}) {
  const v = vista(c, ahora)
  const d = c.datos
  const ver = (k: CampoFicha) => campos.has(k)
  const grilla: { k: CampoFicha; icono: ReactNode; etiqueta: string; valor: string }[] = [
    { k: 'sup_cubierta', icono: <Ruler />, etiqueta: 'Sup. cubierta', valor: d.m2_cubiertos != null ? `${num(d.m2_cubiertos)} m²` : '—' },
    { k: 'terreno', icono: <Trees />, etiqueta: 'Terreno', valor: d.m2_terreno != null ? `${num(d.m2_terreno)} m²` : '—' },
    { k: 'ambientes', icono: <DoorOpen />, etiqueta: 'Ambientes', valor: num(c.aviso.ambientes) },
    { k: 'banos', icono: <Bath />, etiqueta: 'Baños', valor: num(d.banos) },
    { k: 'cocheras', icono: <Car />, etiqueta: 'Cocheras', valor: num(d.cocheras) },
    { k: 'piso', icono: <Building2 />, etiqueta: 'Piso', valor: d.piso != null && d.piso !== '' ? String(d.piso) : '—' },
    { k: 'antiguedad', icono: <CalendarClock />, etiqueta: 'Antigüedad', valor: v.antiguedad != null ? `${v.antiguedad} años` : '—' },
    { k: 'distancia', icono: <MapPin />, etiqueta: 'Distancia', valor: c.aviso.distancia_m != null ? (c.aviso.distancia_m >= 1000 ? `${(c.aviso.distancia_m / 1000).toLocaleString('es-AR', { maximumFractionDigits: 1 })} km` : `${c.aviso.distancia_m} m`) : '—' },
  ]
  const visibles = grilla.filter((g) => ver(g.k))
  const chips = [
    ...(c.aviso.amenities ?? []),
    ...(d.extras ?? []).filter((e) => e.clave || e.valor).map((e) => [e.clave, e.valor].filter(Boolean).join(': ')),
  ]
  const lugar = [v.tipo, v.barrio, v.ciudad].filter(Boolean).join(' · ')

  return (
    <Pagina pie={pie} pagina={pagina}>
      <div className="flex items-start justify-between">
        <Logo marca={pie.marca} />
        <div className="flex items-center gap-2">
          <span className="text-[9pt] text-zinc-500">Comparable {c.numero} de {n}</span>
          <span className="flex size-[9mm] items-center justify-center rounded-full text-[12pt] font-bold text-white" style={{ background: 'var(--acm-color)' }}>{c.numero}</span>
        </div>
      </div>

      <div className="mt-4 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <H titulo={titulo} className="text-[16pt] leading-snug">{v.titulo}</H>
          {lugar && <p className="mt-0.5 text-[10pt] text-zinc-600">{lugar}</p>}
        </div>
        <span className={`shrink-0 rounded-full px-2.5 py-1 text-[8.5pt] font-semibold ${c.aviso.baja_at ? 'bg-zinc-200 text-zinc-700' : 'bg-emerald-100 text-emerald-800'}`}>
          {c.aviso.baja_at ? 'Dada de baja' : 'Publicada'}
        </span>
      </div>

      {/* La grilla se arma con las fotos que hay: sin huecos vacíos. Si una igual
          no carga, queda el aviso detrás de la imagen oculta. */}
      <div className={`mt-4 grid h-[88mm] gap-1.5 overflow-hidden rounded-lg ${GRILLA_FOTOS[Math.min(v.fotos.length, 3)]}`}>
        {v.fotos.length === 0 ? (
          <div className="flex items-center justify-center bg-zinc-100 text-[10pt] text-zinc-500">Sin fotos disponibles</div>
        ) : v.fotos.map((f, i) => (
          <div key={f} className={`relative overflow-hidden bg-zinc-100 ${i === 0 && v.fotos.length === 3 ? 'col-span-2 row-span-2' : ''}`}>
            <span className="absolute inset-0 flex items-center justify-center text-[8.5pt] text-zinc-400">Foto no disponible</span>
            <img src={f} alt="" referrerPolicy="no-referrer" onError={ocultar} className="relative size-full object-cover" />
          </div>
        ))}
      </div>

      <div className="mt-4 grid grid-cols-2 gap-4">
        <div>
          <p className="text-[8pt] font-semibold uppercase tracking-wider text-zinc-500">Precio publicado</p>
          <p className="text-[24pt] font-bold leading-tight" style={{ color: 'var(--acm-color)' }}>{precioTexto(v.precio, v.moneda)}</p>
        </div>
        <div>
          <p className="text-[8pt] font-semibold uppercase tracking-wider text-zinc-500">Precio por m² cubierto</p>
          <p className="text-[18pt] font-semibold leading-tight">{v.usdM2 != null ? usd(v.usdM2) : '—'}</p>
          {d.m2_cubiertos != null && <p className="text-[8.5pt] text-zinc-500">Sobre {num(d.m2_cubiertos)} m² cubiertos</p>}
        </div>
      </div>

      {visibles.length > 0 && (
        <div className="mt-4 grid grid-cols-4 gap-2">
          {visibles.map((g) => (
            <div key={g.k} className="flex items-center gap-2 rounded-md border border-zinc-200 px-2 py-1.5">
              <span className="[&>svg]:size-[4.5mm]" style={{ color: 'var(--acm-color)' }}>{g.icono}</span>
              <div className="min-w-0">
                <p className="text-[7pt] uppercase tracking-wide text-zinc-500">{g.etiqueta}</p>
                <p className="truncate text-[10pt] font-semibold">{g.valor}</p>
              </div>
            </div>
          ))}
        </div>
      )}

      {ver('caracteristicas') && chips.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {chips.slice(0, 14).map((t) => (
            <span key={t} className="rounded-full border border-zinc-300 px-2 py-0.5 text-[8pt] text-zinc-700">{t}</span>
          ))}
        </div>
      )}

      <div className="mt-3 flex min-h-0 flex-1 gap-4">
        <div className="min-w-0 flex-1 space-y-1 text-[9pt] text-zinc-700">
          {c.aviso.baja_at && <p><span className="text-zinc-500">Fecha de baja:</span> {fecha(c.aviso.baja_at)}</p>}
          {ver('expensas') && d.expensas != null && (
            <p><span className="text-zinc-500">Expensas:</span> {d.expensas_moneda === 'USD' ? 'USD' : '$'} {num(d.expensas)}</p>
          )}
          {ver('tiempo') && v.tiempo && <p><span className="text-zinc-500">Tiempo en el mercado:</span> {v.tiempo}</p>}
          {ver('observaciones') && d.observaciones && (
            <p className="mt-2 border-l-2 pl-2 italic" style={{ borderColor: 'var(--acm-color)' }}>{d.observaciones}</p>
          )}
          {acm.m2_cubiertos && d.m2_cubiertos ? (
            <p className="pt-1 text-[8pt] text-zinc-500">
              Tu propiedad: {num(acm.m2_cubiertos)} m² cubiertos ({Number(d.m2_cubiertos) > Number(acm.m2_cubiertos) ? '+' : ''}{num(Number(d.m2_cubiertos) - Number(acm.m2_cubiertos))} m² en este comparable).
            </p>
          ) : null}
        </div>
        {ver('qr') && c.aviso.url_origen && (
          <a href={c.aviso.url_origen} className="flex shrink-0 flex-col items-center gap-1 self-end text-center no-underline">
            {qr ? <img src={qr} alt="QR al aviso" className="size-[24mm]" /> : <div className="size-[24mm] bg-zinc-100" />}
            <span className="text-[8pt] font-semibold" style={{ color: 'var(--acm-color)' }}>Abrir publicación</span>
            {c.aviso.fuente && <span className="text-[7pt] text-zinc-500">{c.aviso.fuente}</span>}
          </a>
        )}
      </div>
    </Pagina>
  )
}

// ── resumen del conjunto (+ precio sugerido sólo con el switch prendido) ─────

function Resumen({ datos, titulo, pie, pagina }: { datos: Impresion; titulo: string; pie: Pie; pagina: number }) {
  const { informe, acm } = datos
  const r = informe.resultado
  const filas = Object.fromEntries(r.comparables.map((f) => [f.id, f]))
  const enPdf = informe.valuacion.en_pdf
  return (
    <Pagina pie={pie} pagina={pagina}>
      <Logo marca={pie.marca} />
      <H titulo={titulo} className="mt-6 text-[18pt]">Resumen del conjunto</H>
      <p className="mt-2 text-[10pt] text-zinc-700">
        Cada comparable se homogeneizó a las condiciones de tu propiedad: se descuenta el margen de negociación y se ajusta por superficie, terreno, dormitorios y antigüedad.
      </p>
      <table className="mt-4 w-full border-collapse text-[9pt]">
        <thead>
          <tr className="text-left text-white" style={{ background: 'var(--acm-color)' }}>
            {['#', 'Comparable', 'USD/m² publicado', 'Descuento', 'USD/m² homogeneizado', 'Peso'].map((h) => (
              <th key={h} className="px-2 py-1.5 font-semibold">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {informe.comparables.map((c) => {
            const f = filas[c.property_id]
            return (
              <tr key={c.property_id} className={`border-b border-zinc-200 ${f?.incluido === false ? 'text-zinc-400' : ''}`}>
                <td className="px-2 py-1.5 font-semibold" style={{ color: 'var(--acm-color)' }}>{c.numero}</td>
                <td className="px-2 py-1.5">{direccionPartes(c.publicado.direccion).split(' · ')[0] || c.datos.titulo}</td>
                <td className="px-2 py-1.5">{f?.usd_m2 != null ? usd(f.usd_m2) : '—'}</td>
                <td className="px-2 py-1.5">{f?.descuento != null ? `${Math.round(f.descuento * 100)} %` : '—'}</td>
                <td className="px-2 py-1.5 font-medium">{f?.incluido === false ? 'No incluido' : f?.usd_m2_hom != null ? usd(f.usd_m2_hom) : '—'}</td>
                <td className="px-2 py-1.5">{f?.incluido === false ? '—' : f?.peso != null ? num(f.peso) : '—'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {r.usd_m2_final != null && (
        <p className="mt-3 text-[10pt]">
          Valor de referencia del m² para tu propiedad: <strong>{usd(r.usd_m2_final)}</strong>
          {acm.m2_cubiertos ? <> · sobre {num(acm.m2_cubiertos)} m² cubiertos</> : null}
        </p>
      )}

      {enPdf && r.valor != null && (
        <div className="mt-7 rounded-xl border-2 p-5" style={{ borderColor: 'var(--acm-color)' }}>
          <p className="text-[9pt] font-semibold uppercase tracking-wider" style={{ color: 'var(--acm-color)' }}>Precio sugerido</p>
          <p className="mt-1 text-[28pt] font-bold leading-none">{usd(r.valor)}</p>
          {r.rango && <p className="mt-1 text-[10pt] text-zinc-600">Rango {usd(r.rango.min)} – {usd(r.rango.max)}{r.confianza ? ` · Confianza ${r.confianza}` : ''}</p>}
          {r.escenarios && (
            <div className="mt-4 grid grid-cols-3 gap-3">
              {r.escenarios.map((e) => (
                <div key={e.clave} className={`rounded-lg border p-3 ${e.destacado ? 'text-white' : 'border-zinc-200'}`} style={e.destacado ? { background: 'var(--acm-color)', borderColor: 'var(--acm-color)' } : undefined}>
                  <p className="text-[8.5pt] font-semibold">{e.nombre}</p>
                  <p className="mt-0.5 text-[15pt] font-bold">{usd(e.valor)}</p>
                  <p className={`text-[8pt] ${e.destacado ? 'text-white/80' : 'text-zinc-500'}`}>Plazo estimado: {e.plazo}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <p className="mt-auto pt-6 text-[7.5pt] leading-relaxed text-zinc-500">
        Este análisis se basa en precios de publicación relevados en portales inmobiliarios y no constituye una tasación formal.
        Los valores de cierre pueden diferir de los publicados.
      </p>
    </Pagina>
  )
}
