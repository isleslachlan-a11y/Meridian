// Next.js 16: middleware.ts is deprecated; this file is proxy.ts.
// Runs on every non-static request. Responsibilities:
//   1. Refresh the Supabase session (mutates cookies on the response).
//   2. Bounce unauthenticated hits on protected app routes to /login.
//   3. Set Cache-Control: private, no-store on auth and API routes so a
//      shared CDN/proxy (Cloudflare) never serves one user's Set-Cookie to
//      another user.

import { createServerClient } from '@supabase/ssr'
import { NextResponse, type NextRequest } from 'next/server'

// Public paths that don't require a session. Everything else is protected.
const PUBLIC_PREFIXES = [
  '/login',
  '/forgot-password',
  '/set-password',
  '/auth/',      // /auth/confirm and any future auth callbacks
  '/demo',       // public marketing/landing page
  '/_next/',     // shouldn't reach here given matcher, but be explicit
]

// Paths that must never be cached by an intermediary proxy/CDN.
const NO_CACHE_PREFIXES = [
  '/login',
  '/forgot-password',
  '/set-password',
  '/auth/',
  '/api/',
]

function isPublic(pathname: string): boolean {
  return PUBLIC_PREFIXES.some((p) => pathname === p || pathname.startsWith(p))
}

function mustNotCache(pathname: string): boolean {
  return NO_CACHE_PREFIXES.some((p) => pathname === p || pathname.startsWith(p))
}

export async function proxy(request: NextRequest) {
  // Build a mutable response -- replaced in setAll() if Supabase needs to
  // write new session cookies (i.e. on token refresh).
  let response = NextResponse.next({ request })

  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
    {
      cookies: {
        getAll() {
          return request.cookies.getAll()
        },
        setAll(cookiesToSet) {
          // First apply to request so downstream server code sees the fresh
          // cookies; then rebuild response so Set-Cookie headers are included.
          cookiesToSet.forEach(({ name, value }) =>
            request.cookies.set(name, value),
          )
          response = NextResponse.next({ request })
          cookiesToSet.forEach(({ name, value, options }) =>
            response.cookies.set(name, value, options),
          )
        },
      },
    },
  )

  // getUser() validates the JWT against Supabase (network call) -- required
  // for secure auth checks. Do NOT use getSession() here: it only reads the
  // cookie and cannot detect a revoked or expired token.
  const {
    data: { user },
  } = await supabase.auth.getUser()

  const { pathname } = request.nextUrl

  if (!isPublic(pathname) && !user) {
    const loginUrl = request.nextUrl.clone()
    loginUrl.pathname = '/login'
    return NextResponse.redirect(loginUrl)
  }

  if (mustNotCache(pathname)) {
    response.headers.set('Cache-Control', 'private, no-store')
  }

  return response
}

export const config = {
  matcher: [
    // Run on every path except Next.js internals and static assets.
    '/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)',
  ],
}
