'use client'

import { useState, useTransition } from 'react'
import { createClient } from '@/lib/supabase/browser'

export default function ForgotPasswordPage() {
  const supabase = createClient()

  const [email, setEmail] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [isPending, startTransition] = useTransition()

  // The redirectTo points at /auth/confirm, which handles the OTP exchange
  // and forwards to /set-password -- same path as the invite flow.
  const RESET_REDIRECT =
    (process.env.NEXT_PUBLIC_APP_URL ?? 'http://localhost:3000') +
    '/auth/confirm'

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)

    startTransition(async () => {
      const { error: resetError } = await supabase.auth.resetPasswordForEmail(email, {
        redirectTo: RESET_REDIRECT,
      })

      // Operational failures (rate limiting, network errors) are surfaced --
      // these don't reveal whether the address is registered (Supabase
      // returns them the same way regardless of account existence, since
      // they're tied to the request/IP, not the email lookup). Confirmed
      // live (2026-07-04) that resetPasswordForEmail() can 429 under rapid
      // repeated requests, and that silently swallowing this here left the
      // user believing an email was sent when it wasn't -- surfacing it is
      // the fix, not a cosmetic nicety.
      if (resetError) {
        setError(
          resetError.status === 429
            ? "Too many reset requests. Please wait a minute before trying again."
            : "Something went wrong sending the reset email. Please try again.",
        )
        return
      }

      // Only the success path (or a genuinely unregistered address, which
      // Supabase reports as success too) reaches here -- still never
      // reveals whether the address is registered.
      setSubmitted(true)
    })
  }

  if (submitted) {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="font-display font-semibold text-2xl text-normative">
          § Meridian
        </h1>
        <p className="text-sm text-text-primary">
          If that address is registered you&rsquo;ll receive a reset link
          shortly. Check your inbox.
        </p>
        <a href="/login" className="text-sm text-normative hover:underline">
          Back to sign in
        </a>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="font-display font-semibold text-2xl text-normative">
          § Meridian
        </h1>
        <p className="text-sm text-text-muted mt-1">Reset your password</p>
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
          {isPending ? 'Sending…' : 'Send reset link'}
        </button>

        <a
          href="/login"
          className="text-sm text-center text-normative hover:underline"
        >
          Back to sign in
        </a>
      </form>
    </div>
  )
}
