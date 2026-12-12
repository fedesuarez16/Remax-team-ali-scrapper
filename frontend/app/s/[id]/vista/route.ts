import { cookies } from 'next/headers'
import { NextResponse } from 'next/server'
import { ACCESS_COOKIE, hasValidAccess } from '@/lib/access-gate'

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

/** La página pública avisa acá que el cliente abrió la selección (sin body)
 *  o el detalle de una propiedad (body `{ property_id }`). Pasa por
 *  Next y no directo al backend porque la cookie de acceso es httpOnly: sólo
 *  del lado server se puede saber si quien abre el link es el propio agente
 *  (que lo prueba antes de mandarlo) y descartar esa visita. */
export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  const cookieStore = await cookies()
  if (await hasValidAccess(cookieStore.get(ACCESS_COOKIE)?.value)) {
    return NextResponse.json({ registrada: false, motivo: 'agente' })
  }
  const body = (await req.json().catch(() => null)) as { property_id?: unknown } | null
  const pid = typeof body?.property_id === 'string' ? body.property_id : null
  const base = `${API}/api/v1/ficha-colecciones/${encodeURIComponent(id)}`
  const url = pid ? `${base}/items/${encodeURIComponent(pid)}/vista` : `${base}/vista`
  try {
    const res = await fetch(url, {
      method: 'POST',
      cache: 'no-store',
    })
    return NextResponse.json({ registrada: res.ok }, { status: res.ok ? 200 : res.status })
  } catch {
    return NextResponse.json({ registrada: false }, { status: 502 })
  }
}
