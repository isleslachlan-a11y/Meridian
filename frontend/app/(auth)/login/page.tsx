'use client'

import { useState, useTransition } from 'react'
import { useRouter } from 'next/navigation'
import { createClient } from '@/lib/supabase/browser'

export default function LoginPage() {
  const router = useRouter()
  const supabase = createClient()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  // Single generic error string -- no account-existence disclosure.
  const [error, setError] = useState<string | null>(null)
  const [isPending, startTransition] = useTransition()

  // Pre-populate from ?error= set by /auth/confirm on a bad link.
  // Read once on mount rather than on every render.
  if (typeof window !== 'undefined') {
    const urlError = new URLSearchParams(window.location.search).get('error')
    if (urlError && !error) setError('The sign-in link is invalid or has expired.')
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)

    startTransition(async () => {
      const { error: authError } = await supabase.auth.signInWithPassword({
        email,
        password,
      })

      if (authError) {
        // Generic message -- never reveal whether the account exists.
        setError('Incorrect email or password.')
        return
      }

      router.push('/')
      router.refresh()
    })
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="font-display font-semibold text-2xl text-normative">
          § Meridian
        </h1>
        <p className="text-sm text-text-muted mt-1">Sign in to your account</p>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="email" className="text-sm font-medium text-text-primary">
            Email
          </label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="border border-border rounded-md px-3 py-2 text-sm bg-input-surface focus:outline-none focus:ring-2 focus:ring-normative"
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between">
            <label htmlFor="password" className="text-sm font-medium text-text-primary">
              Password
            </label>
            <a
              href="/forgot-password"
              className="text-xs text-normative hover:underline"
            >
              Forgot password?
            </a>
          </div>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="border border-border rounded-md px-3 py-2 text-sm bg-input-surface focus:outline-none focus:ring-2 focus:ring-normative"
          />
        </div>

        {error && (
          <p role="alert" className="text-sm text-error">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={isPending}
          className="mt-1 rounded-md bg-normative text-on-normative py-2 text-sm font-medium hover:opacity-90 disabled:opacity-50 transition-opacity"
        >
          {isPending ? 'Signing in…' : 'Sign in'}
        </button>
      </form>

      {/* No sign-up affordance -- invite-only */}
    </div>
  )
}
