"use client";

import { useEffect, useState } from "react";
import { acceptTerms, getProfile, type ProfileInfo } from "@/lib/api";
import { RESPONSE_DISCLAIMER } from "@/lib/responseDisclaimer";

// Answer surface chrome, Phase 2, Signal B's sign-off gate. Presents the
// generic verification obligation ONCE, at account sign-off/first sign-in,
// blocking use until explicitly accepted -- per this prompt's explicit
// requirement. Mounted once in (app)/layout.tsx, wrapping every
// authenticated page.
//
// Deliberately renders `children` immediately and unconditionally, with the
// blocking overlay as an ADDITIONAL layer on top -- not "don't render
// children until we know". The common case (an already-accepted returning
// user) must never see a blank-screen flash while GET /me/profile resolves;
// the overlay only appears once the fetch actually confirms acceptance is
// due. A silent profile-fetch failure does NOT block -- see the catch
// block below for why that's the deliberately correct failure mode here.
//
// This is Signal B ONLY. Signal A (corpus trust) has its own, completely
// separate, unconditional treatment (SourcesInScope.tsx's "Unverified"
// chip) -- this component neither reads nor renders anything about
// binding_mode/corpus_watermark, and must never be extended to.
export default function TermsGate({ children }: { children: React.ReactNode }) {
  const [profile, setProfile] = useState<ProfileInfo | null>(null);
  const [accepting, setAccepting] = useState(false);
  const [acceptError, setAcceptError] = useState<string | null>(null);

  useEffect(() => {
    getProfile()
      .then(setProfile)
      .catch(() => {
        // A failed profile fetch must not block the whole app on a
        // transient network/auth hiccup -- every other consumer of
        // GET /me/profile in this codebase (AccountFooterPopover.tsx) is
        // already silent-on-failure for the same reason. The next
        // successful fetch (next page load) will still catch a genuine
        // outstanding acceptance -- this isn't a bypass, just not a new
        // single point of failure for the entire app shell.
        setProfile(null);
      });
  }, []);

  const needsAcceptance =
    profile !== null && profile.terms_accepted_version !== profile.terms_current_version;

  async function handleAccept() {
    setAccepting(true);
    setAcceptError(null);
    try {
      await acceptTerms();
      setProfile((p) => (p ? { ...p, terms_accepted_version: p.terms_current_version } : p));
    } catch (err) {
      setAcceptError(err instanceof Error ? err.message : String(err));
    } finally {
      setAccepting(false);
    }
  }

  return (
    <>
      {children}
      {needsAcceptance && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="terms-gate-heading"
          className="fixed inset-0 z-50 flex items-center justify-center bg-scrim px-4"
        >
          <div className="w-full max-w-md bg-surface border border-border rounded-xl shadow-lg p-6">
            <h2 id="terms-gate-heading" className="font-display font-semibold text-lg text-pine-900 mb-3">
              Before you continue
            </h2>
            <p className="text-sm text-text-primary leading-relaxed mb-5">{RESPONSE_DISCLAIMER}</p>
            {acceptError && (
              <p role="alert" className="text-error text-xs mb-3">
                {acceptError}
              </p>
            )}
            <button
              type="button"
              autoFocus
              disabled={accepting}
              onClick={handleAccept}
              className="w-full bg-pine-900 text-cream rounded-lg py-2.5 font-medium disabled:opacity-50 hover:bg-pine-800 transition-colors"
            >
              {accepting ? "Recording…" : "I understand and accept"}
            </button>
          </div>
        </div>
      )}
    </>
  );
}
