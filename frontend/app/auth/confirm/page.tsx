"use client";

// Unified client-side handler for invite-accept and password-reset email
// links. Supabase email links can arrive in any of three shapes -- which
// one you get depends on the flow type the requesting client is configured
// for, NOT on this app's own code, and it can differ between admin-issued
// links and real user-triggered ones:
//
//   1. PKCE authorization code query param -- CONFIRMED LIVE as what
//      resetPasswordForEmail() actually produces in this project: the token
//      in the Supabase verify URL is prefixed "pkce_", and it redirects here
//      as /auth/confirm?code=<code>. Requires exchangeCodeForSession(code),
//      which also needs the PKCE code_verifier that @supabase/ssr's browser
//      client stored in a cookie when resetPasswordForEmail() was called.
//   2. PKCE / token_hash query param: /auth/confirm?token_hash=<hash>&type=...
//   3. Implicit-flow hash fragment (what admin.generateLink() produces by
//      default): /auth/confirm#access_token=...&refresh_token=...&type=invite
//      Fragments are never sent to the server, so this can only be read
//      client-side.
//
// (createBrowserClient()'s detectSessionInUrl defaults to true, which looks
// like it should auto-handle all three shapes without any of this code --
// confirmed live that it does NOT actually fire for shape 3 in this setup,
// onAuthStateChange only ever emits INITIAL_SESSION with no session. So
// auto-detection is not reliable here and this page does the exchange
// explicitly.)
//
// CRITICAL, confirmed live (2026-07-04) via a real reset with DevTools
// Network open: the exchange can genuinely SUCCEED server-side (200 from
// /auth/v1/token?grant_type=pkce, a real session created) and the browser
// still lands on the error page. Real Chrome's link-click handling (most
// likely prerendering/speculative navigation, which doesn't happen in
// automated/headless testing) can fire this page's code twice for the same
// link -- the first exchange succeeds and consumes the single-use
// code/verifier, the second finds them already gone and fails, and it's
// that second failure the visible tab acts on. No purely client-side "only
// run once" guard can fix this if the two firings are genuinely separate
// page-load contexts (module state included) rather than two renders of one
// instance. So the fix is to make failure recoverable: before treating an
// exchange/verify/setSession error as fatal, check whether a session
// already exists -- cookies are shared across whichever context actually
// succeeded, so a concurrent success is still visible here.
import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import type { EmailOtpType } from "@supabase/supabase-js";
import { createClient } from "@/lib/supabase/browser";

// Module-scoped (not component state) set of link identifiers already
// submitted for exchange, so a same-instance remount (e.g. React Strict
// Mode's dev-only double-invoke) never attempts the same single-use
// code/token twice. Kept as a cheap first line of defense; the
// already-has-a-session fallback below is what actually closes the gap for
// firings that don't share this module instance.
const processedLinks = new Set<string>();

async function hasSessionAlready(
  supabase: ReturnType<typeof createClient>,
): Promise<boolean> {
  const { data } = await supabase.auth.getSession();
  return data.session !== null;
}

function AuthConfirmInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function run() {
      const supabase = createClient();

      async function failUnlessSessionExists(fallbackMessage: string) {
        if (await hasSessionAlready(supabase)) {
          router.replace("/set-password");
          return;
        }
        const url = new URL("/login", window.location.origin);
        url.searchParams.set("error", fallbackMessage);
        router.replace(url.pathname + url.search);
      }

      // Shape 1: PKCE authorization code.
      const code = searchParams.get("code");
      if (code) {
        if (processedLinks.has(`code:${code}`)) return;
        processedLinks.add(`code:${code}`);
        const { error: exchangeError } = await supabase.auth.exchangeCodeForSession(code);
        if (exchangeError) {
          await failUnlessSessionExists(exchangeError.message);
          return;
        }
        router.replace("/set-password");
        return;
      }

      // Shape 3: implicit-flow hash fragment. Checked here since it can
      // only be read client-side -- a server route never sees it.
      const hash = window.location.hash.startsWith("#")
        ? window.location.hash.slice(1)
        : "";
      const hashParams = new URLSearchParams(hash);
      const accessToken = hashParams.get("access_token");
      const refreshToken = hashParams.get("refresh_token");

      if (accessToken && refreshToken) {
        if (processedLinks.has(`hash:${accessToken}`)) return;
        processedLinks.add(`hash:${accessToken}`);
        const { error: sessionError } = await supabase.auth.setSession({
          access_token: accessToken,
          refresh_token: refreshToken,
        });
        if (sessionError) {
          await failUnlessSessionExists("invalid_link");
          return;
        }
        router.replace("/set-password");
        return;
      }

      // Shape 2: PKCE-style token_hash query param.
      const tokenHash = searchParams.get("token_hash");
      const type = searchParams.get("type") as EmailOtpType | null;

      if (tokenHash && type) {
        if (processedLinks.has(`token_hash:${tokenHash}`)) return;
        processedLinks.add(`token_hash:${tokenHash}`);
        const { error: otpError } = await supabase.auth.verifyOtp({
          token_hash: tokenHash,
          type,
        });
        if (otpError) {
          await failUnlessSessionExists(otpError.message);
          return;
        }
        router.replace("/set-password");
        return;
      }

      // Neither shape present in the URL at all -- last resort, check for
      // a session before giving up (covers the case where a concurrent
      // firing already completed and this one has nothing left to parse).
      await failUnlessSessionExists("invalid_link");
    }

    void run().catch(() => {
      setError("Something went wrong verifying your link.");
    });
  }, [router, searchParams]);

  return (
    <div className="flex flex-col gap-4">
      <h1 className="font-display font-semibold text-2xl text-pine-950">
        § Meridian
      </h1>
      <p className="text-sm text-muted">
        {error ?? "Signing you in…"}
      </p>
    </div>
  );
}

export default function AuthConfirmPage() {
  return (
    <Suspense
      fallback={
        <div className="flex flex-col gap-4">
          <h1 className="font-display font-semibold text-2xl text-pine-950">
            § Meridian
          </h1>
          <p className="text-sm text-muted">Signing you in…</p>
        </div>
      }
    >
      <AuthConfirmInner />
    </Suspense>
  );
}
