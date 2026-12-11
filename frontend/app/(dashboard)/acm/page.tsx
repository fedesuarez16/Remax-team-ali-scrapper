'use client'
import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { ArrowDown, ArrowUp, ArrowUpDown, Home, Loader2, Plus, Search, Settings } from 'lucide-react'
import { AjustesModal } from '@/components/acm/AjustesModal'
import { AlertasSeguimiento } from '@/components/acm/AlertasSeguimiento'
import {
  crearAcm, haceCuanto, listarAcms, OPERACIONES, TIPOS, type AcmListado, type AcmListItem,
} from '@/lib/acm'

type Orden = 'actualizado' | 'comparables'

export default function AcmListPage() {
  const router = useRouter()
  const [q, setQ] = useState('')
  const [orden, setOrden] = useState<Orden>('actualizado')
  const [desc, setDesc] = useState(true)
  const [pagina, setPagina] = useState(1)
  const [datos, setDatos] = useState<AcmListado | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [creando, setCreando] = useState(false)
  const [ajustes, setAjustes] = useState(false)

  useEffect(() => {
    const ctrl = new AbortController()
    const t = setTimeout(() => {
      listarAcms({ q, orden, desc, pagina }, ctrl.signal)
        .then((d) => {
          setDatos(d)
          setError(null)
        })
        .catch((e) => {
          if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'No se pudieron cargar los ACM.')
        })
    }, 250)
    return () => {
      clearTimeout(t)
      ctrl.abort()
    }
  }, [q, orden, desc, pagina])

  const nuevo = async () => {
    setCreando(true)
    try {
      const acm = await crearAcm()
      router.push(`/acm/${acm.id}/propiedad`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo crear el informe.')
      setCreando(false)
    }
  }

  const ordenarPor = (col: Orden) => {
    if (orden === col) setDesc((d) => !d)
    else {
      setOrden(col)
      setDesc(true)
    }
    setPagina(1)
  }

  const paginas = datos ? Math.max(1, Math.ceil(datos.total / datos.por_pagina)) : 1

  return (
    <div className="flex h-full flex-col bg-background text-foreground">
      <header className="space-y-3 border-b border-border px-4 py-4 sm:px-6">
        <AlertasSeguimiento />
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold">ACM</h1>
            <p className="text-xs text-muted-foreground">
              Análisis comparativo de mercado: prepará informes de venta o alquiler con comparables y tu marca.
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={() => setAjustes(true)}
              className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-sm hover:bg-muted"
            >
              <Settings className="size-4" /> Ajustes
            </button>
            <button
              onClick={nuevo}
              disabled={creando}
              className="flex items-center gap-1.5 rounded-lg bg-foreground px-3 py-1.5 text-sm font-medium text-background hover:bg-foreground/85 disabled:opacity-50"
            >
              {creando ? <Loader2 className="size-4 animate-spin" /> : <Plus className="size-4" />}
              Nuevo informe
            </button>
          </div>
        </div>
        <div className="relative max-w-md">
          <Search className="absolute left-3 top-2.5 size-4 text-muted-foreground" />
          <input
            value={q}
            onChange={(e) => {
              setQ(e.target.value)
              setPagina(1)
            }}
            placeholder="Buscar por dirección, título o vendedor"
            className="w-full rounded-lg border border-border bg-card py-2 pl-9 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring"
          />
        </div>
        {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
      </header>

      <div className="flex-1 overflow-auto p-4 sm:p-6">
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full min-w-[860px] table-fixed text-sm">
            <colgroup>
              <col className="w-[32%]" />
              <col className="w-[18%]" />
              <col className="w-[14%]" />
              <col className="w-[12%]" />
              <col className="w-[12%]" />
              <col className="w-[12%]" />
            </colgroup>
            <thead className="border-b border-border text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 font-medium">Propiedad</th>
                <th className="px-4 py-2.5 font-medium">Características</th>
                <th className="px-4 py-2.5 font-medium">Vendedor</th>
                <th className="px-4 py-2.5 font-medium">
                  <BotonOrden label="Comparables" activo={orden === 'comparables'} desc={desc} onClick={() => ordenarPor('comparables')} />
                </th>
                <th className="px-4 py-2.5 font-medium">Estado</th>
                <th className="px-4 py-2.5 font-medium">
                  <BotonOrden label="Actualizado" activo={orden === 'actualizado'} desc={desc} onClick={() => ordenarPor('actualizado')} />
                </th>
              </tr>
            </thead>
            <tbody>
              {datos?.items.map((a) => <Fila key={a.id} a={a} />)}
              {datos && datos.items.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-muted-foreground">
                    {q ? 'No hay informes que coincidan con la búsqueda.' : 'Todavía no hay informes. Tocá "Nuevo informe" para empezar.'}
                  </td>
                </tr>
              )}
              {!datos && !error && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-muted-foreground">Cargando…</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {datos && datos.total > datos.por_pagina && (
          <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
            <span>{datos.total} informes</span>
            <div className="flex items-center gap-2">
              <button disabled={pagina <= 1} onClick={() => setPagina((p) => p - 1)} className="rounded-md border border-border px-2 py-1 disabled:opacity-40">
                Anterior
              </button>
              <span>{pagina} de {paginas}</span>
              <button disabled={pagina >= paginas} onClick={() => setPagina((p) => p + 1)} className="rounded-md border border-border px-2 py-1 disabled:opacity-40">
                Siguiente
              </button>
            </div>
          </div>
        )}
      </div>

      {ajustes && <AjustesModal onCerrar={() => setAjustes(false)} />}
    </div>
  )
}

function BotonOrden({ label, activo, desc, onClick }: { label: string; activo: boolean; desc: boolean; onClick: () => void }) {
  const Icono = !activo ? ArrowUpDown : desc ? ArrowDown : ArrowUp
  return (
    <button onClick={onClick} className={`flex items-center gap-1 ${activo ? 'text-foreground' : ''}`}>
      {label} <Icono className="size-3" />
    </button>
  )
}

function Fila({ a }: { a: AcmListItem }) {
  const href = `/acm/${a.id}/propiedad`
  const carac = [
    a.m2_cubiertos != null && `${a.m2_cubiertos} m²`,
    a.dormitorios != null && `${a.dormitorios} dorm.`,
    a.banos != null && `${a.banos} ${a.banos === 1 ? 'baño' : 'baños'}`,
  ].filter(Boolean)

  return (
    <tr className="border-b border-border last:border-0 hover:bg-muted/40">
      <td className="px-4 py-3">
        <Link href={href} className="flex min-w-0 items-center gap-3">
          <div className="size-12 shrink-0 overflow-hidden rounded-lg bg-muted">
            {a.portada_url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={a.portada_url} alt="" className="size-full object-cover" />
            ) : (
              <div className="flex size-full items-center justify-center text-muted-foreground/50">
                <Home className="size-5" />
              </div>
            )}
          </div>
          <div className="min-w-0">
            <p className="truncate font-medium">{a.titulo || a.direccion || 'Nuevo informe'}</p>
            {a.titulo && a.direccion && <p className="truncate text-xs text-muted-foreground">{a.direccion}</p>}
            <p className="text-xs text-muted-foreground">{OPERACIONES[a.operacion]} · {TIPOS[a.tipo_propiedad]}</p>
          </div>
        </Link>
      </td>
      <td className="truncate px-4 py-3 text-xs text-muted-foreground">{carac.length ? carac.join(' · ') : '—'}</td>
      <td className="truncate px-4 py-3 text-xs">
        {a.vendedor?.nombre ?? (
          <Link href={href} className="text-muted-foreground underline-offset-2 hover:underline">Vincular vendedor</Link>
        )}
      </td>
      <td className="px-4 py-3 text-xs">
        {a.elegidos > 0 ? `${a.elegidos} ${a.elegidos === 1 ? 'elegido' : 'elegidos'}` : <span className="text-muted-foreground">Sin comparables</span>}
      </td>
      <td className="px-4 py-3 text-xs">
        <Estado estado={a.estado_informe} />
      </td>
      <td className="px-4 py-3 text-xs text-muted-foreground">{haceCuanto(a.updated_at)}</td>
    </tr>
  )
}

function Estado({ estado }: { estado: AcmListItem['estado_informe'] }) {
  const [texto, color] = {
    listo: ['Informe listo', 'text-emerald-600 dark:text-emerald-400'],
    faltan_comparables: ['Faltan comparables', 'text-amber-600 dark:text-amber-400'],
    falta_propiedad: ['Falta la propiedad', 'text-orange-600 dark:text-orange-400'],
  }[estado]
  return <span className={`font-medium ${color}`}>● {texto}</span>
}
