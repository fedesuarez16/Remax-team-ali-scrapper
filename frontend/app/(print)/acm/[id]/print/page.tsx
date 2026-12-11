import type { Metadata } from 'next'
import { ImpresionCliente } from '@/components/acm/print/ImpresionCliente'

export const metadata: Metadata = { title: 'Informe ACM' }

/**
 * Ruta A4 del informe. Es la ÚNICA fuente del documento: la vista previa la
 * muestra en un iframe y el backend la imprime con Chromium para el PDF.
 * Fuera del grupo (dashboard): sin sidebar ni chrome de la app.
 */
export default async function PrintPage({
  params, searchParams,
}: {
  params: Promise<{ id: string }>
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const { id } = await params
  const q = await searchParams
  const uno = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? null
  return <ImpresionCliente id={id} solo={uno(q.solo)} embebido={uno(q.embebido) === '1'} />
}
