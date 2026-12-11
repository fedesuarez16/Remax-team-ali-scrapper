'use client'
import { useEffect, useState } from 'react'
import { InformeA4 } from '@/components/acm/print/InformeA4'
import { leerImpresion, type Impresion } from '@/lib/acm'
import type { EstiloInforme, MensajePreview } from '@/lib/acmEstilo'

const CSS = `
@page { size: A4; margin: 0; }
html, body { background: #e4e4e7 !important; }
.pagina-a4 { width: 210mm; height: 297mm; overflow: hidden; break-after: page; page-break-after: always; }
.pagina-a4:last-child { break-after: auto; page-break-after: auto; }
.acm-doc { display: flex; flex-direction: column; align-items: center; gap: 16px; padding: 16px 0; }
.acm-doc .pagina-a4 { box-shadow: 0 1px 4px rgba(0,0,0,.15); }
.acm-embebido, .acm-embebido body { background: transparent !important; }
.acm-embebido .acm-doc { padding: 0; gap: 12px; }
@media print {
  html, body { background: #fff !important; }
  .acm-doc { gap: 0; padding: 0; }
  .acm-doc .pagina-a4 { box-shadow: none; }
}
* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
`

/** Espera fotos (con tope) y fuentes; recién ahí el documento está "listo". */
async function esperarRecursos() {
  const imgs = Array.from(document.images).filter((i) => !i.complete)
  const cargas = Promise.all(imgs.map((i) => new Promise<void>((r) => {
    i.addEventListener('load', () => r(), { once: true })
    i.addEventListener('error', () => r(), { once: true })
  })))
  await Promise.race([cargas, new Promise((r) => setTimeout(r, 20_000))])
  await document.fonts?.ready
}

export function ImpresionCliente({ id, solo, embebido }: { id: string; solo: string | null; embebido: boolean }) {
  const [datos, setDatos] = useState<Impresion | null>(null)
  const [estilo, setEstilo] = useState<EstiloInforme | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [qrListos, setQrListos] = useState(false)
  const [ahora] = useState(() => Date.now())

  useEffect(() => {
    document.documentElement.classList.remove('dark')
    if (embebido) document.documentElement.classList.add('acm-embebido')
    const ctrl = new AbortController()
    leerImpresion(id, ctrl.signal)
      .then((d) => {
        setDatos(d)
        const { color, tipografia, info_ficha, campos_ficha } = d.ajustes
        setEstilo((e) => e ?? { color, tipografia, info_ficha, campos_ficha })
      })
      .catch((e) => {
        if (ctrl.signal.aborted) return
        const msg = e instanceof Error ? e.message : 'No se pudo cargar el informe.'
        setError(msg)
        document.body.dataset.error = msg
        document.body.dataset.listo = '1'
      })
    return () => ctrl.abort()
  }, [id, embebido])

  // Vista previa: la pantalla que contiene el iframe manda el estilo en vivo.
  useEffect(() => {
    const oir = (e: MessageEvent<MensajePreview>) => {
      if (e.origin !== window.location.origin || e.data?.tipo !== 'acm-estilo') return
      setEstilo(e.data.estilo)
    }
    window.addEventListener('message', oir)
    return () => window.removeEventListener('message', oir)
  }, [])

  useEffect(() => {
    if (!datos || !estilo || !qrListos) return
    let vivo = true
    void esperarRecursos().then(() => {
      if (!vivo) return
      document.body.dataset.listo = '1'
      const msg: MensajePreview = { tipo: 'acm-listo', alto: document.documentElement.scrollHeight }
      if (window.parent !== window) window.parent.postMessage(msg, window.location.origin)
    })
    return () => {
      vivo = false
    }
  }, [datos, estilo, qrListos])

  return (
    <>
      <style dangerouslySetInnerHTML={{ __html: CSS }} />
      {error && <p className="p-8 text-center text-sm text-red-700">{error}</p>}
      {!error && (!datos || !estilo) && <p className="p-8 text-center text-sm text-zinc-500">Preparando el informe…</p>}
      {datos && estilo && (
        <InformeA4 datos={datos} estilo={estilo} solo={solo} ahora={ahora} onQrListos={() => setQrListos(true)} />
      )}
    </>
  )
}
