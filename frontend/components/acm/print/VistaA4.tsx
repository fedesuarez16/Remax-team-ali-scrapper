'use client'
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react'
import type { EstiloInforme, MensajePreview } from '@/lib/acmEstilo'

/** Ancho de una página A4 a 96 dpi (210 mm). */
const A4_PX = 794

export type VistaA4Handle = {
  /** La primera página A4 dentro del iframe (para "Copiar imagen"). */
  pagina: () => HTMLElement | null
}

/**
 * Vista previa = la MISMA ruta /acm/[id]/print que imprime el backend, en un
 * iframe escalado al ancho disponible. El estilo se manda en vivo por
 * postMessage, sin recargar; `version` fuerza recarga cuando cambian los datos.
 */
export const VistaA4 = forwardRef<VistaA4Handle, {
  acmId: string
  estilo: EstiloInforme | null
  solo?: string
  version?: number
  className?: string
}>(function VistaA4({ acmId, estilo, solo, version = 0, className = '' }, ref) {
  const caja = useRef<HTMLDivElement>(null)
  const marco = useRef<HTMLIFrameElement>(null)
  const [escala, setEscala] = useState(0.5)
  const [alto, setAlto] = useState(1123)
  const [listo, setListo] = useState(false)

  useImperativeHandle(ref, () => ({
    pagina: () => marco.current?.contentDocument?.querySelector<HTMLElement>('.pagina-a4') ?? null,
  }))

  useEffect(() => {
    const el = caja.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setEscala(Math.min(1, e.contentRect.width / A4_PX)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => {
    const oir = (e: MessageEvent<MensajePreview>) => {
      if (e.origin !== window.location.origin || e.source !== marco.current?.contentWindow) return
      if (e.data?.tipo === 'acm-listo') {
        setAlto(e.data.alto)
        setListo(true)
      }
    }
    window.addEventListener('message', oir)
    return () => window.removeEventListener('message', oir)
  }, [])

  const enviarEstilo = () => {
    if (!estilo) return
    const msg: MensajePreview = { tipo: 'acm-estilo', estilo }
    marco.current?.contentWindow?.postMessage(msg, window.location.origin)
  }
  useEffect(enviarEstilo, [estilo])

  const src = `/acm/${encodeURIComponent(acmId)}/print?embebido=1${solo ? `&solo=${encodeURIComponent(solo)}` : ''}&v=${version}`

  return (
    <div ref={caja} className={`relative w-full overflow-hidden ${className}`} style={{ height: alto * escala }}>
      {!listo && <p className="absolute inset-x-0 top-6 z-10 text-center text-xs text-muted-foreground">Armando la vista previa…</p>}
      <iframe
        ref={marco}
        key={src}
        src={src}
        title="Vista previa del PDF"
        onLoad={() => {
          setListo(false)
          enviarEstilo()
        }}
        className="absolute left-0 top-0 origin-top-left border-0"
        style={{ width: A4_PX, height: alto, transform: `scale(${escala})` }}
      />
    </div>
  )
})
