import { createBrowserClient } from '@supabase/ssr'

// Call this inside client components -- returns a fresh client each time but
// @supabase/ssr deduplicates the underlying GoTrue instance per origin.
export function createClient() {
  return createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
  )
}
