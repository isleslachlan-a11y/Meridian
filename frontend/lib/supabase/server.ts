import { createServerClient } from '@supabase/ssr'
import { cookies } from 'next/headers'

// Use in Server Components and Route Handlers.
// cookies() is async in Next.js 16 -- await it before passing to createServerClient.
export async function createClient() {
  const cookieStore = await cookies()

  return createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
    {
      cookies: {
        getAll() {
          return cookieStore.getAll()
        },
        setAll(cookiesToSet) {
          try {
            cookiesToSet.forEach(({ name, value, options }) =>
              cookieStore.set(name, value, options),
            )
          } catch {
            // Ignored in Server Components -- session refresh is handled by
            // the proxy, so Set-Cookie not being writable here is fine.
          }
        },
      },
    },
  )
}
