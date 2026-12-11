'use client'
import { useState } from 'react'
import { Link2, Loader2 } from 'lucide-react'
import { useAcm } from '@/components/acm/AcmContext'
import {
  CONSERVACION, EVENTO_BUSCAR_DIRECCION, OPERACIONES, TIPOS, importarPublicacion,
  type ConflictoImport, type ResultadoImport,
} from '@/lib/acm'

const campo = 'w-full rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-ring'

function mostrar(c: ConflictoImport, v: unknown): string {
  if (v == null || v === '') return 'vacío'
  if (typeof v === 'boolean') return v ? 'Sí' : 'No'
  if (c.campo === 'tipo_propiedad') return TIPOS[v as keyof typeof TIPOS] ?? String(v)
  if (c.campo === 'operacion') return OPERACIONES[v as keyof typeof OPERACIONES] ?? String(v)
  if (c.campo === 'estado_conservacion') return CONSERVACION[v as keyof typeof CONSERVACION] ?? String(v)
  const s = typeof v === 'number' ? v.toLocaleString('es-AR') : String(v)
  return s.length > 60 ? `${s.slice(0, 60)}…` : s
}

function resumen(r: ResultadoImport): string {
  const partes: string[] = []
  if (r.aplicados.length) partes.push(`completamos ${r.aplicados.length} ${r.aplicados.length === 1 ? 'dato' : 'datos'}`)
  if (r.fotos.copiadas) partes.push(`sumamos ${r.fotos.copiadas} ${r.fotos.copiadas === 1 ? 'foto' : 'fotos'}`)
  if (!partes.length) return 'La publicación no trajo datos nuevos para completar.'
  return `Listo: ${partes.join(' y ')}.`
}

/** Primera sección de la propiedad: completa el formulario con el link de una publicación. */
export function ImportarEnlace() {
  const { acm, setAcm, guardar } = useAcm()
  const [url, setUrl] = useState(acm.url_origen ?? '')
  const [cargando, setCargando] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [resultado, setResultado] = useState<ResultadoImport | null>(null)
  const [pendientes, setPendientes] = useState<ConflictoImport[]>([])

  const importar = async () => {
    setCargando(true)
    setError(null)
    setResultado(null)
    try {
      const r = await importarPublicacion(acm.id, url.trim())
      setAcm(r.acm)
      setResultado(r)
      setPendientes(r.conflictos)
      if (r.direccion_sugerida) {
        window.dispatchEvent(new CustomEvent(EVENTO_BUSCAR_DIRECCION, { detail: r.direccion_sugerida }))
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No pudimos leer esa publicación. Probá con otro link o cargala a mano.')
    } finally {
      setCargando(false)
    }
  }

  const usar = (cs: ConflictoImport[]) => {
    guardar(Object.assign({}, ...cs.map((c) => c.patch)))
    setPendientes((p) => p.filter((c) => !cs.includes(c)))
  }

  return (
    <div className="space-y-3">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (url.trim() && !cargando) void importar()
        }}
        className="flex flex-col gap-2 sm:flex-row"
      >
        <div className="relative flex-1">
          <Link2 className="absolute left-3 top-2.5 size-4 text-muted-foreground" />
          <input
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="Pegá el link de la publicación"
            className={`${campo} pl-9`}
          />
        </div>
        <button
          type="submit"
          disabled={!url.trim() || cargando}
          className="flex items-center justify-center gap-1.5 rounded-lg bg-foreground px-4 py-2 text-sm font-medium text-background hover:bg-foreground/85 disabled:opacity-40"
        >
          {cargando && <Loader2 className="size-4 animate-spin" />}
          {cargando ? 'Importando…' : 'Importar'}
        </button>
      </form>
      <p className="text-xs text-muted-foreground">
        {cargando
          ? 'Leyendo la publicación y copiando las fotos. Puede tardar unos segundos.'
          : 'Zonaprop, Argenprop, MercadoLibre, RE/MAX o la web de la inmobiliaria. Lo que ya cargaste no se pisa.'}
      </p>

      {error && <p className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-700 dark:text-red-400">{error}</p>}
      {resultado && <p className="text-sm text-emerald-700 dark:text-emerald-400">{resumen(resultado)}</p>}
      {resultado?.direccion_sugerida && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          La publicación no trae una dirección que podamos ubicar en el mapa (dice “{resultado.direccion_sugerida}”).
          Buscala en Ubicación.
        </p>
      )}

      {pendientes.length > 0 && (
        <div className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 dark:border-amber-900 dark:bg-amber-950/30">
          <p className="text-sm font-medium">La publicación dice otra cosa en datos que ya cargaste. ¿Cuál dejamos?</p>
          <ul className="divide-y divide-amber-200 dark:divide-amber-900">
            {pendientes.map((c) => (
              <li key={c.campo} className="flex flex-wrap items-center justify-between gap-2 py-1.5 text-sm">
                <span>
                  <span className="font-medium">{c.etiqueta}:</span>{' '}
                  <span className="text-muted-foreground">tuyo {mostrar(c, c.actual)}</span> · publicación {mostrar(c, c.nuevo)}
                </span>
                <span className="flex gap-1.5">
                  <button onClick={() => setPendientes((p) => p.filter((x) => x !== c))} className="rounded border border-border bg-card px-2 py-0.5 text-xs hover:bg-muted">
                    Dejar el mío
                  </button>
                  <button onClick={() => usar([c])} className="rounded bg-foreground px-2 py-0.5 text-xs text-background hover:bg-foreground/85">
                    Usar el de la publicación
                  </button>
                </span>
              </li>
            ))}
          </ul>
          {pendientes.length > 1 && (
            <div className="flex justify-end gap-2">
              <button onClick={() => setPendientes([])} className="text-xs text-muted-foreground hover:text-foreground">Dejar todos los míos</button>
              <button onClick={() => usar(pendientes)} className="text-xs font-medium underline underline-offset-2">Usar todos los de la publicación</button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
