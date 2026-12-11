'use client'
import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter, useSelectedLayoutSegment } from 'next/navigation'
import { Check, CircleQuestionMark, Copy, Ellipsis, Loader2, Pencil, Trash2, UserPlus, X } from 'lucide-react'
import { AcmProvider, useAcm } from '@/components/acm/AcmContext'
import { borrarAcm, duplicarAcm, OPERACIONES, type Vendedor } from '@/lib/acm'

const PESTANAS = [
  { segmento: 'propiedad', label: 'Propiedad' },
  { segmento: 'comparables', label: 'Comparables' },
  { segmento: 'informe', label: 'Informe' },
  { segmento: 'seguimiento', label: 'Seguimiento' },
] as const

const GUIAS: Record<string, string> = {
  propiedad:
    'Cargá la propiedad que vas a tasar: la dirección, la superficie cubierta y los dormitorios son obligatorios. La descripción la usa la IA para comparar. Todo se guarda solo.',
  comparables:
    'Buscá avisos parecidos cerca de tu propiedad y marcá los que van al informe. El radio se ajusta desde el mapa.',
  informe:
    'Revisá los comparables elegidos, pedile a la IA un precio sugerido y descargá el PDF con tu marca.',
  seguimiento:
    'Mirá cómo cambiaron los precios de los comparables que elegiste desde que armaste el informe.',
}

export function AcmShell({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <AcmProvider id={id}>
      <div className="flex h-full flex-col bg-background text-foreground">
        <Encabezado />
        <div className="flex-1 overflow-y-auto bg-muted/25">{children}</div>
      </div>
    </AcmProvider>
  )
}

function Encabezado() {
  const { acm, guardar, estado, error } = useAcm()
  const segmento = useSelectedLayoutSegment() ?? 'propiedad'
  const [guia, setGuia] = useState(false)
  const [vendedorAbierto, setVendedorAbierto] = useState(false)

  return (
    <header className="space-y-3 border-b border-border px-4 pt-4 sm:px-6">
      <nav className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <span>Mi Cuenta</span>
        <span>›</span>
        <Link href="/acm" className="hover:text-foreground">ACM</Link>
        <span>›</span>
        <span className="truncate text-foreground">{acm.titulo || 'Nuevo informe'}</span>
      </nav>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <TituloEditable valor={acm.titulo} onGuardar={(titulo) => guardar({ titulo })} />
          <p className="mt-0.5 text-xs text-muted-foreground">
            {OPERACIONES[acm.operacion]} ·{' '}
            <button onClick={() => setVendedorAbierto(true)} className="underline-offset-2 hover:text-foreground hover:underline">
              {acm.vendedor?.nombre ?? 'Vincular vendedor'}
            </button>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <IndicadorGuardado estado={estado} error={error} />
          <MenuAcciones onVincular={() => setVendedorAbierto(true)} />
        </div>
      </div>

      <div className="flex items-end justify-between gap-3">
        <nav className="-mb-px flex gap-4 overflow-x-auto text-sm">
          {PESTANAS.map((p) => {
            const activa = p.segmento === segmento
            return (
              <Link
                key={p.segmento}
                href={`/acm/${acm.id}/${p.segmento}`}
                className={`whitespace-nowrap border-b-2 pb-2 transition ${
                  activa
                    ? 'border-foreground font-medium text-foreground'
                    : 'border-transparent text-muted-foreground hover:text-foreground'
                }`}
              >
                {p.label}
                {p.segmento === 'comparables' && (
                  <span className="ml-1 text-xs text-muted-foreground">• {acm.elegidos} elegidos</span>
                )}
              </Link>
            )
          })}
        </nav>
        <button
          onClick={() => setGuia((v) => !v)}
          className="mb-2 flex shrink-0 items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <CircleQuestionMark className="size-3.5" />
          Cómo funciona
        </button>
      </div>
      {guia && (
        <p className="mb-3 rounded-lg border border-border bg-card px-3 py-2 text-xs text-muted-foreground">
          {GUIAS[segmento]}
        </p>
      )}

      {vendedorAbierto && (
        <VincularVendedor
          actual={acm.vendedor}
          onCerrar={() => setVendedorAbierto(false)}
          onVincular={(vendedor) => {
            guardar({ vendedor })
            setVendedorAbierto(false)
          }}
        />
      )}
    </header>
  )
}

export function IndicadorGuardado({ estado, error }: { estado: string; error: string | null }) {
  if (estado === 'guardando') {
    return (
      <span className="flex items-center gap-1 text-xs text-muted-foreground">
        <Loader2 className="size-3 animate-spin" /> Guardando…
      </span>
    )
  }
  if (estado === 'error') {
    return <span className="text-xs text-red-600 dark:text-red-400" title={error ?? ''}>● No se pudo guardar</span>
  }
  return <span className="text-xs text-emerald-600 dark:text-emerald-400">● Cambios guardados</span>
}

function TituloEditable({ valor, onGuardar }: { valor: string | null; onGuardar: (v: string) => void }) {
  const [editando, setEditando] = useState(false)
  const [texto, setTexto] = useState(valor ?? '')

  const confirmar = () => {
    setEditando(false)
    if (texto.trim() !== (valor ?? '')) onGuardar(texto.trim())
  }

  if (editando) {
    return (
      <input
        autoFocus
        value={texto}
        onChange={(e) => setTexto(e.target.value)}
        onBlur={confirmar}
        onKeyDown={(e) => {
          if (e.key === 'Enter') confirmar()
          if (e.key === 'Escape') {
            setTexto(valor ?? '')
            setEditando(false)
          }
        }}
        placeholder="Barrio, Provincia"
        className="w-full max-w-md rounded-md border border-border bg-card px-2 py-1 text-lg font-semibold outline-none focus:ring-2 focus:ring-ring"
      />
    )
  }
  return (
    <button
      onClick={() => {
        setTexto(valor ?? '')
        setEditando(true)
      }}
      className="group flex items-center gap-2 text-left text-lg font-semibold"
    >
      <span className="truncate">{valor || 'Barrio, Provincia'}</span>
      <Pencil className="size-3.5 text-muted-foreground opacity-60 group-hover:opacity-100" />
    </button>
  )
}

function MenuAcciones({ onVincular }: { onVincular: () => void }) {
  const { acm } = useAcm()
  const router = useRouter()
  const [abierto, setAbierto] = useState(false)
  const [trabajando, setTrabajando] = useState(false)
  const [confirmarBorrado, setConfirmarBorrado] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!abierto) return
    const cerrar = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) {
        setAbierto(false)
        setConfirmarBorrado(false)
      }
    }
    document.addEventListener('mousedown', cerrar)
    return () => document.removeEventListener('mousedown', cerrar)
  }, [abierto])

  const duplicar = async () => {
    setTrabajando(true)
    try {
      const copia = await duplicarAcm(acm.id)
      router.push(`/acm/${copia.id}/propiedad`)
    } finally {
      setTrabajando(false)
    }
  }

  const borrar = async () => {
    setTrabajando(true)
    try {
      await borrarAcm(acm.id)
      router.push('/acm')
    } finally {
      setTrabajando(false)
    }
  }

  const item = 'flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted disabled:opacity-50'
  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setAbierto((v) => !v)}
        aria-label="Más acciones"
        className="rounded-lg border border-border bg-card p-1.5 text-muted-foreground hover:text-foreground"
      >
        <Ellipsis className="size-4" />
      </button>
      {abierto && (
        <div className="absolute right-0 z-20 mt-1 w-48 rounded-lg border border-border bg-card p-1 shadow-lg">
          <button className={item} onClick={() => { setAbierto(false); onVincular() }}>
            <UserPlus className="size-4" /> Vincular vendedor
          </button>
          <button className={item} onClick={duplicar} disabled={trabajando}>
            <Copy className="size-4" /> Duplicar
          </button>
          {confirmarBorrado ? (
            <button className={`${item} text-red-600 dark:text-red-400`} onClick={borrar} disabled={trabajando}>
              <Trash2 className="size-4" /> Tocá para confirmar
            </button>
          ) : (
            <button className={`${item} text-red-600 dark:text-red-400`} onClick={() => setConfirmarBorrado(true)}>
              <Trash2 className="size-4" /> Eliminar
            </button>
          )}
        </div>
      )}
    </div>
  )
}

/** Sin CRM de contactos en el repo: por ahora se anota nombre y cómo contactarlo. */
function VincularVendedor({
  actual,
  onCerrar,
  onVincular,
}: {
  actual: Vendedor | null
  onCerrar: () => void
  onVincular: (v: Vendedor | null) => void
}) {
  const [nombre, setNombre] = useState(actual?.nombre ?? '')
  const [contacto, setContacto] = useState(actual?.contacto ?? '')
  const input = 'w-full rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onCerrar}>
      <div className="w-full max-w-sm space-y-3 rounded-xl border border-border bg-card p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <h2 className="text-sm font-semibold">Vincular vendedor</h2>
            <p className="mt-0.5 text-xs text-muted-foreground">El informe aparecerá en la ficha de este contacto.</p>
          </div>
          <button onClick={onCerrar} aria-label="Cerrar" className="text-muted-foreground hover:text-foreground">
            <X className="size-4" />
          </button>
        </div>
        <input value={nombre} onChange={(e) => setNombre(e.target.value)} placeholder="Nombre del vendedor" className={input} />
        <input value={contacto} onChange={(e) => setContacto(e.target.value)} placeholder="Teléfono o email (opcional)" className={input} />
        <div className="flex justify-between gap-2">
          {actual ? (
            <button onClick={() => onVincular(null)} className="text-xs text-muted-foreground hover:text-foreground">
              Desvincular
            </button>
          ) : <span />}
          <button
            disabled={!nombre.trim()}
            onClick={() => onVincular({ nombre: nombre.trim(), contacto: contacto.trim() || null })}
            className="flex items-center gap-1.5 rounded-lg bg-foreground px-3 py-1.5 text-sm font-medium text-background disabled:opacity-40"
          >
            <Check className="size-4" /> Vincular contacto
          </button>
        </div>
      </div>
    </div>
  )
}
