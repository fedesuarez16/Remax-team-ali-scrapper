'use client'
import { useRef, useState } from 'react'
import { ImagePlus, Loader2, Star, Trash2 } from 'lucide-react'
import { useAcm } from '@/components/acm/AcmContext'
import { borrarFoto, elegirPortada, leerAcm, ordenarFotos, subirFoto, type AcmFoto } from '@/lib/acm'

const MAX = 12

/** Fotos de la propiedad: hasta 12, portada, borrar y reordenar arrastrando. */
export function FotosGrid() {
  const { acm, setAcm } = useAcm()
  const [subiendo, setSubiendo] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [arrastrada, setArrastrada] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const fotos = acm.fotos

  const conFotos = (nuevas: AcmFoto[]) => setAcm({ ...acm, fotos: nuevas })

  const subir = async (files: FileList | null) => {
    if (!files?.length) return
    setError(null)
    const lote = Array.from(files).slice(0, MAX - fotos.length)
    if (lote.length < files.length) setError(`Entran hasta ${MAX} fotos: subimos las primeras ${lote.length}.`)
    setSubiendo(lote.length)
    for (const file of lote) {
      try {
        await subirFoto(acm.id, file)
      } catch (e) {
        setError(e instanceof Error ? e.message : 'No se pudo subir una foto.')
      } finally {
        setSubiendo((n) => n - 1)
      }
    }
    setAcm(await leerAcm(acm.id))
  }

  const accion = async (fn: () => Promise<{ fotos: AcmFoto[] }>) => {
    setError(null)
    try {
      conFotos((await fn()).fotos)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo guardar el cambio.')
    }
  }

  const soltar = (destino: string) => {
    if (!arrastrada || arrastrada === destino) return
    // La foto arrastrada ocupa el lugar de la de destino.
    const ids = fotos.map((f) => f.id)
    const hasta = ids.indexOf(destino)
    ids.splice(ids.indexOf(arrastrada), 1)
    ids.splice(hasta, 0, arrastrada)
    conFotos(ids.map((id, posicion) => ({ ...fotos.find((f) => f.id === id)!, posicion })))
    void accion(() => ordenarFotos(acm.id, ids))
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <span>Arrastrá para ordenar. La portada encabeza el informe.</span>
        <span>{fotos.length}/{MAX}</span>
      </div>
      <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
        {fotos.map((f) => (
          <div
            key={f.id}
            draggable
            onDragStart={() => setArrastrada(f.id)}
            onDragEnd={() => setArrastrada(null)}
            onDragOver={(e) => e.preventDefault()}
            onDrop={() => soltar(f.id)}
            className={`group relative aspect-[4/3] cursor-grab overflow-hidden rounded-lg border border-border bg-muted ${
              arrastrada === f.id ? 'opacity-40' : ''
            }`}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={f.url} alt="" className="size-full object-cover" />
            {f.es_portada && (
              <span className="absolute left-1.5 top-1.5 rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-white">
                Portada
              </span>
            )}
            <div className="absolute inset-x-0 bottom-0 flex justify-between gap-1 bg-gradient-to-t from-black/70 to-transparent p-1.5 opacity-0 transition group-hover:opacity-100">
              {!f.es_portada ? (
                <button
                  onClick={() => accion(() => elegirPortada(acm.id, f.id))}
                  className="flex items-center gap-1 rounded bg-white/90 px-1.5 py-0.5 text-[10px] font-medium text-black"
                >
                  <Star className="size-3" /> Portada
                </button>
              ) : <span />}
              <button
                onClick={() => accion(() => borrarFoto(acm.id, f.id))}
                aria-label="Borrar foto"
                className="rounded bg-white/90 p-1 text-red-600"
              >
                <Trash2 className="size-3" />
              </button>
            </div>
          </div>
        ))}
        {Array.from({ length: subiendo }).map((_, i) => (
          <div key={`s${i}`} className="flex aspect-[4/3] items-center justify-center rounded-lg border border-border bg-muted">
            <Loader2 className="size-4 animate-spin text-muted-foreground" />
          </div>
        ))}
        {fotos.length + subiendo < MAX && (
          <button
            onClick={() => input.current?.click()}
            className="flex aspect-[4/3] flex-col items-center justify-center gap-1 rounded-lg border border-dashed border-border text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <ImagePlus className="size-5" />
            {fotos.length ? '+ Más fotos' : 'Subir fotos'}
          </button>
        )}
      </div>
      <input
        ref={input}
        type="file"
        accept="image/jpeg,image/png,image/webp,image/gif"
        multiple
        hidden
        onChange={(e) => {
          void subir(e.target.files)
          e.target.value = ''
        }}
      />
      {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
    </div>
  )
}
