'use client'
import { useEffect, useRef, useState } from 'react'
import { ArrowUpDown, Check, ChevronRight, SlidersHorizontal, Sparkles } from 'lucide-react'

/** Cambios a la URL: null borra el parámetro. */
export type SetParams = (cambios: Record<string, string | null>) => void

/** Parámetros de la URL que son filtros (y viajan al backend). */
export const CLAVES_FILTRO = ['bajo', 'estado', 'pmin', 'pmax', 'moneda', 'banos', 'cub', 'tot', 'ant', 'com', 'pub', 'tipo'] as const

const COMODIDADES: [string, string][] = [
  ['jardin', 'Jardín'], ['piscina', 'Pileta'], ['cochera', 'Cochera'], ['parrilla', 'Parrilla'],
  ['quincho', 'Quincho'], ['balcon', 'Balcón'], ['terraza', 'Terraza'],
]
const ANTIGUEDAD: [string, string][] = [
  ['', 'Cualquiera'], ['estrenar', 'A estrenar'], ['hasta10', 'Hasta 10 años'],
  ['10a30', 'De 10 a 30 años'], ['mas30', 'Más de 30 años'],
]
const PARECIDA: [string, string][] = [['', 'Cualquiera'], ['10', '±10%'], ['20', '±20%'], ['30', '±30%']]

export const ORDENES: { grupo: string; items: [string, string][] }[] = [
  { grupo: 'Por parecido', items: [
    ['coincidencia', 'Mayor coincidencia'], ['parecidas', 'Más parecidas'],
    ['cercanas', 'Más cercanas'], ['recientes', 'Más recientes'],
  ] },
  { grupo: 'Por precio', items: [
    ['precio_asc', 'Precio: menor a mayor'], ['precio_desc', 'Precio: mayor a menor'],
    ['m2_asc', 'Precio por m²: menor a mayor'], ['m2_desc', 'Precio por m²: mayor a menor'],
  ] },
]

function useFueraCierra(abierto: boolean, cerrar: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!abierto) return
    const h = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) cerrar()
    }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [abierto, cerrar])
  return ref
}

const boton = (activo: boolean) =>
  `flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs ${
    activo ? 'border-foreground bg-foreground text-background' : 'border-border bg-card text-muted-foreground hover:text-foreground'
  }`

function Segmentos({ valor, opciones, onCambio }: { valor: string; opciones: [string, string][]; onCambio: (v: string) => void }) {
  return (
    <div className="flex flex-wrap gap-1">
      {opciones.map(([v, l]) => (
        <button
          key={v || 'cualquiera'}
          onClick={() => onCambio(v)}
          className={`rounded-md border px-2 py-1 text-xs ${
            valor === v ? 'border-foreground bg-foreground text-background' : 'border-border text-muted-foreground hover:text-foreground'
          }`}
        >
          {l}
        </button>
      ))}
    </div>
  )
}

function Grupo({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5 border-b border-border px-3 py-2.5 last:border-0">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{titulo}</p>
      {children}
    </div>
  )
}

/** Submenú plegable dentro del dropdown (Antigüedad, Comodidades). */
function Submenu({ titulo, resumen, children }: { titulo: string; resumen: string; children: React.ReactNode }) {
  const [abierto, setAbierto] = useState(false)
  return (
    <div className="border-b border-border px-3 py-2.5">
      <button onClick={() => setAbierto((v) => !v)} className="flex w-full items-center justify-between text-xs">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{titulo}</span>
        <span className="flex items-center gap-1 text-muted-foreground">
          {resumen} <ChevronRight className={`size-3.5 transition ${abierto ? 'rotate-90' : ''}`} />
        </span>
      </button>
      {abierto && <div className="mt-2">{children}</div>}
    </div>
  )
}

export function FiltrosMenu({ params, set }: { params: URLSearchParams; set: SetParams }) {
  const [abierto, setAbierto] = useState(false)
  const ref = useFueraCierra(abierto, () => setAbierto(false))
  const p = (k: string) => params.get(k) ?? ''
  const activos = CLAVES_FILTRO.filter((k) => k !== 'moneda' && params.get(k)).length
  const com = p('com').split(',').filter(Boolean)
  const [pmin, setPmin] = useState(p('pmin'))
  const [pmax, setPmax] = useState(p('pmax'))

  // El precio se tipea: se manda a la URL con debounce para no buscar por cada tecla.
  useEffect(() => {
    const t = setTimeout(() => {
      if (pmin !== (params.get('pmin') ?? '') || pmax !== (params.get('pmax') ?? '')) {
        set({ pmin: pmin || null, pmax: pmax || null, moneda: pmin || pmax ? p('moneda') || 'USD' : null })
      }
    }, 500)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pmin, pmax])

  const toggleCom = (k: string) => {
    const nuevo = com.includes(k) ? com.filter((c) => c !== k) : [...com, k]
    set({ com: nuevo.length ? nuevo.join(',') : null })
  }

  return (
    <div ref={ref} className="relative">
      <button onClick={() => setAbierto((v) => !v)} className={boton(activos > 0)}>
        <SlidersHorizontal className="size-3.5" /> Filtros{activos > 0 && ` · ${activos}`}
      </button>
      {abierto && (
        <div className="absolute right-0 z-[1000] mt-1 max-h-[70vh] w-80 overflow-y-auto rounded-xl border border-border bg-card shadow-xl">
          <div className="flex items-center justify-between border-b border-border px-3 py-2.5">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={p('bajo') === '1'} onChange={(e) => set({ bajo: e.target.checked ? '1' : null })} />
              Bajaron de precio
            </label>
            {activos > 0 && (
              <button
                onClick={() => {
                  setPmin('')
                  setPmax('')
                  set(Object.fromEntries(CLAVES_FILTRO.map((k) => [k, null])))
                }}
                className="text-xs text-muted-foreground underline-offset-2 hover:underline"
              >
                Limpiar
              </button>
            )}
          </div>
          <Grupo titulo="Tipo de propiedad">
            <Segmentos
              valor={p('tipo')}
              opciones={[['', 'Mismo o similar'], ['mismo', 'Solo el mismo'], ['todos', 'Todos']]}
              onCambio={(v) => set({ tipo: v || null })}
            />
          </Grupo>
          <Grupo titulo="Estado">
            <Segmentos
              valor={p('estado')}
              opciones={[['', 'Todas'], ['activas', 'Solo activas'], ['bajas', 'Solo dadas de baja']]}
              onCambio={(v) => set({ estado: v || null })}
            />
          </Grupo>
          <Grupo titulo="Precio">
            <div className="flex items-center gap-1.5">
              <select
                value={p('moneda') || 'USD'}
                onChange={(e) => set({ moneda: pmin || pmax ? e.target.value : null })}
                className="rounded-md border border-border bg-background px-1.5 py-1 text-xs"
              >
                <option value="USD">USD</option>
                <option value="ARS">ARS</option>
              </select>
              <input inputMode="numeric" value={pmin} onChange={(e) => setPmin(e.target.value.replace(/\D/g, ''))} placeholder="Desde" className="w-full rounded-md border border-border bg-background px-2 py-1 text-xs" />
              <input inputMode="numeric" value={pmax} onChange={(e) => setPmax(e.target.value.replace(/\D/g, ''))} placeholder="Hasta" className="w-full rounded-md border border-border bg-background px-2 py-1 text-xs" />
            </div>
          </Grupo>
          <Grupo titulo="Baños">
            <Segmentos
              valor={p('banos')}
              opciones={[['', 'Cualquier cantidad'], ['1', '1+'], ['2', '2+'], ['3', '3+']]}
              onCambio={(v) => set({ banos: v || null })}
            />
          </Grupo>
          <Grupo titulo="Sup. cubierta parecida">
            <Segmentos valor={p('cub')} opciones={PARECIDA} onCambio={(v) => set({ cub: v || null })} />
          </Grupo>
          <Grupo titulo="Sup. total parecida">
            <Segmentos valor={p('tot')} opciones={PARECIDA} onCambio={(v) => set({ tot: v || null })} />
          </Grupo>
          <Submenu titulo="Antigüedad" resumen={ANTIGUEDAD.find(([v]) => v === p('ant'))?.[1] ?? 'Cualquiera'}>
            <Segmentos valor={p('ant')} opciones={ANTIGUEDAD} onCambio={(v) => set({ ant: v || null })} />
          </Submenu>
          <Submenu titulo="Comodidades" resumen={com.length ? `${com.length} elegidas` : 'Cualquiera'}>
            <div className="grid grid-cols-2 gap-1.5">
              {COMODIDADES.map(([k, l]) => (
                <label key={k} className="flex items-center gap-2 text-xs">
                  <input type="checkbox" checked={com.includes(k)} onChange={() => toggleCom(k)} /> {l}
                </label>
              ))}
            </div>
          </Submenu>
          <Grupo titulo="Publicada">
            <Segmentos
              valor={p('pub')}
              opciones={[['', 'Cualquier fecha'], ['30', 'Último mes'], ['90', 'Últimos 3 meses'], ['365', 'Último año']]}
              onCambio={(v) => set({ pub: v || null })}
            />
          </Grupo>
        </div>
      )}
    </div>
  )
}

export function OrdenMenu({ params, set }: { params: URLSearchParams; set: SetParams }) {
  const [abierto, setAbierto] = useState(false)
  const ref = useFueraCierra(abierto, () => setAbierto(false))
  const orden = params.get('orden') || 'coincidencia'
  const ia = params.get('ia') === '1'
  const label = ORDENES.flatMap((g) => g.items).find(([v]) => v === orden)?.[1] ?? 'Mayor coincidencia'

  return (
    <div ref={ref} className="relative">
      <button onClick={() => setAbierto((v) => !v)} className={boton(false)}>
        <ArrowUpDown className="size-3.5" /> {label}
      </button>
      {abierto && (
        <div className="absolute right-0 z-[1000] mt-1 w-64 rounded-xl border border-border bg-card p-1 shadow-xl">
          {ORDENES.map((g) => (
            <div key={g.grupo} className="py-1">
              <p className="px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">{g.grupo}</p>
              {g.items.map(([v, l]) => (
                <button
                  key={v}
                  onClick={() => {
                    set({ orden: v === 'coincidencia' ? null : v, ia: v === 'coincidencia' && ia ? '1' : null })
                    setAbierto(false)
                  }}
                  className="flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted"
                >
                  {l} {orden === v && <Check className="size-3.5" />}
                </button>
              ))}
            </div>
          ))}
          <div className="border-t border-border p-1">
            <button
              onClick={() => {
                set({ ia: ia ? null : '1', orden: null })
                setAbierto(false)
              }}
              className="flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted"
            >
              <span className="flex items-center gap-1.5"><Sparkles className="size-3.5" /> Ordenar con IA</span>
              {ia && <Check className="size-3.5" />}
            </button>
            <p className="px-2 pb-1 text-[11px] text-muted-foreground">Lee las descripciones de las 30 más parecidas.</p>
          </div>
        </div>
      )}
    </div>
  )
}
