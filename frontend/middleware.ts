import { createServerClient } from '@supabase/ssr'
import { NextResponse, type NextRequest } from 'next/server'
import { ACCESS_COOKIE, hasValidAccess, isPublicPath } from '@/lib/access-gate'

const PRINT = /^\/acm\/([^/]+)\/print$/

/** El backend imprime /acm/[id]/print con Chromium y no tiene la contraseña de
 * la app: manda un token firmado de corta vida. Lo valida el mismo backend (la
 * clave no sale de ahí) y sólo abre ESA ruta para ESE ACM. */
async function impresionAutorizada(request: NextRequest): Promise<boolean> {
  const m = PRINT.exec(request.nextUrl.pathname)
  const t = request.nextUrl.searchParams.get('t')
  if (!m || !t) return false
  const api = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'
  try {
    const res = await fetch(`${api}/api/v1/acm/print-token?t=${encodeURIComponent(t)}`, { cache: 'no-store' })
    if (!res.ok) return false
    const { acm_id } = (await res.json()) as { acm_id?: string }
    return acm_id === decodeURIComponent(m[1])
  } catch {
    return false
  }
}

export async function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl
  if (
    !isPublicPath(pathname) &&
    !(await hasValidAccess(request.cookies.get(ACCESS_COOKIE)?.value)) &&
    !(await impresionAutorizada(request))
  ) {
    const unlockUrl = new URL('/unlock', request.url)
    unlockUrl.searchParams.set('next', pathname + search)
    return NextResponse.redirect(unlockUrl)
  }

  const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL
  const supabaseKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  if (!supabaseUrl || !supabaseKey) {
    return NextResponse.next({ request })
  }
  let response = NextResponse.next({ request })
  const supabase = createServerClient(
    supabaseUrl,
    supabaseKey,
    {
      cookies: {
        getAll() { return request.cookies.getAll() },
        setAll(toSet) {
          toSet.forEach(({ name, value }) => request.cookies.set(name, value))
          response = NextResponse.next({ request })
          toSet.forEach(({ name, value, options }) => response.cookies.set(name, value, options))
        },
      },
    },
  )
  await supabase.auth.getUser() // refreshes the session cookie
  return response
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico).*)'],
}
