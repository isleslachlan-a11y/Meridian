"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  getMe,
  getMeCorpora,
  getProfile,
  getProfileOptions,
  updateDiscipline,
  type CorpusInfo,
  type DisciplineOption,
  type MeInfo,
  type ProfileInfo,
} from "@/lib/api";
import { createClient } from "@/lib/supabase/browser";
import { corpusLabel } from "@/lib/corpusLabels";
import FooterPopoverButton from "./FooterPopoverButton";

// Sidebar footer's Account control. A button, not a link -- opens a
// popover, never navigates.
//
// Phase 4: this popover is now the sole account surface. The dedicated
// /settings route and ContextBar.tsx's top-right account link (both kept
// alongside this popover since Phase 3, per that phase's explicit
// "coexist until Phase 4 lands" instruction) are removed as of this
// change -- see AppRail.tsx/ContextBar.tsx and the settings/ route
// deletion in this same commit.
//
// Avatar is initials-only, server-derived (Phase 1's ProfileInfo.initials)
// -- no image upload, no storage bucket, no avatar URL field. When there's
// no display name (true for every real user today, per Phase 1's own live
// check against the database), the bubble shows a neutral placeholder
// glyph rather than fabricating letters from something else (e.g. email),
// and the label beside it falls back to email, then "Account" -- the same
// fallback chain ContextBar.tsx's (now-removed) top-right link used.
//
// Email is retained deliberately, per this phase's explicit instruction:
// it's the answer to "which account am I signed into" and there is no
// other identity handle under the current auth model. It now lives inside
// this popover rather than as page furniture on a dedicated route.
//
// Corpus access display is REMOVED from this surface as a general element
// -- Phase 0 found a real role model (public.app_users.role,
// 'tester' | 'admin'), so per this phase's explicit instruction entitlement
// detail is not dropped outright, it's gated to admin roles only.
// StatusBadge/corpusLabel below are relocated verbatim from the now-deleted
// /settings page -- this popover's admin-only section is their only
// remaining call site.
//
// App shell consolidation: also the "single consistent home" for the
// binding_mode indicator that used to live in ContextBar.tsx's tenant ·
// binding chip (deleted along with the rest of the top bar). Rather than
// invent a new standalone icon+popover elsewhere in the sidebar, this
// popover already showed organisation_name (the same underlying tenant
// identity) -- adding binding_mode alongside it consolidates into an
// existing home instead of scattering. Fetches GET /me (unchanged,
// pre-existing endpoint) purely for this one field; no backend change.
export default function AccountFooterPopover({ expanded }: { expanded: boolean }) {
  const router = useRouter();
  const [profile, setProfile] = useState<ProfileInfo | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [me, setMe] = useState<MeInfo | null>(null);

  const [disciplineOptions, setDisciplineOptions] = useState<DisciplineOption[] | null>(null);
  const [discipline, setDiscipline] = useState<string | null>(null);
  const [disciplineError, setDisciplineError] = useState<string | null>(null);
  const [disciplineSaving, setDisciplineSaving] = useState(false);

  // Admin-only entitlement detail. Fetched only once profile.role is known
  // to actually be "admin" -- never speculatively, never for a tester
  // account. Every real account today is role="tester" (confirmed live in
  // Phase 1), so this section renders for nobody in practice yet --
  // expected, not a bug. The admin view exists because Phase 0 found a
  // real role model to gate on, not because an admin account currently
  // exists to see it (building one is explicitly out of scope).
  const [corpora, setCorpora] = useState<CorpusInfo[] | null>(null);
  const [corporaError, setCorporaError] = useState<string | null>(null);

  useEffect(() => {
    getProfile()
      .then((p) => {
        setProfile(p);
        setDiscipline(p.discipline);
      })
      .catch((err: Error) => setProfileError(err.message));
    getProfileOptions()
      .then(setDisciplineOptions)
      .catch((err: Error) => setDisciplineError(err.message));
    // Silent on failure -- binding_mode is a supplementary display detail
    // here, not the primary identity content; ContextBar.tsx's old
    // meFailed alert had no equivalent replacement elsewhere, and adding
    // one here for a field this secondary isn't warranted.
    getMe()
      .then(setMe)
      .catch(() => setMe(null));
  }, []);

  useEffect(() => {
    if (profile?.role !== "admin") return;
    getMeCorpora()
      .then(setCorpora)
      .catch((err: Error) => setCorporaError(err.message));
  }, [profile?.role]);

  async function handleDisciplineChange(next: string) {
    // The <select>'s own empty-option value ("") means "unset" -- translate
    // to null before it reaches updateDiscipline()/the backend, which only
    // understands a real registry value or null, never an empty string.
    const value = next === "" ? null : next;
    const previous = discipline;
    setDisciplineSaving(true);
    setDisciplineError(null);
    setDiscipline(value); // optimistic
    try {
      await updateDiscipline(value);
    } catch (err) {
      setDiscipline(previous); // revert -- never leave the UI showing a
                                // value that didn't actually save
      setDisciplineError(err instanceof Error ? err.message : String(err));
    } finally {
      setDisciplineSaving(false);
    }
  }

  async function handleSignOut() {
    await createClient().auth.signOut();
    router.push("/login");
  }

  const label = profile?.display_name ?? profile?.email ?? "Account";

  return (
    <FooterPopoverButton
      expanded={expanded}
      label={label}
      panelAriaLabel="Account"
      panelWidthClassName="w-72"
      icon={
        <span className="w-6 h-6 rounded-full bg-normative text-on-normative flex items-center justify-center text-[11px] font-semibold">
          {profile?.initials ?? <PersonIcon />}
        </span>
      }
      renderPanel={() => (
        <>
          {profileError && <p className="text-error text-xs">{profileError}</p>}
          {!profile && !profileError && <p className="text-text-muted text-xs">Loading…</p>}
          {profile && (
            <>
              <div className="flex items-center gap-3 mb-3">
                <span className="shrink-0 flex items-center justify-center w-9 h-9 rounded-full bg-normative text-on-normative text-sm font-semibold">
                  {profile.initials ?? <PersonIcon size={18} />}
                </span>
                <div className="min-w-0">
                  <p className="font-medium text-text-primary truncate">{label}</p>
                  <p className="text-xs text-text-muted truncate">
                    {profile.organisation_name}
                    {me && (
                      <>
                        {" · "}
                        {/* Same corpus-status axis as StatusBadge below, not
                            trust-tier -- mirrors ContextBar.tsx's old chip
                            exactly (text-amber-700 for "validation", not
                            retokenised -- see that chip's own contrast
                            finding, unchanged here). */}
                        <span className={me.binding_mode === "validation" ? "text-amber-700" : undefined}>
                          {me.binding_mode === "validation" ? "Validation" : "Production"}
                        </span>
                      </>
                    )}
                  </p>
                </div>
              </div>

              <div className="flex justify-between gap-2 text-xs text-text-muted mb-3">
                <span>Email</span>
                <span className="font-mono text-text-primary truncate">{profile.email}</span>
              </div>

              {/* Discipline selector (Phase 2) -- inert: profile display
                  and future UI-defaulting only, never read by retrieval,
                  prompting, or corpus_gate. Options come from the
                  canonical registry (getProfileOptions()), never
                  hardcoded here. */}
              <div className="mb-3">
                <label className="text-xs font-semibold uppercase tracking-widest text-text-muted mb-1.5 block">
                  Discipline
                </label>
                {disciplineOptions === null ? (
                  <p className="text-xs text-text-muted">Loading…</p>
                ) : (
                  <select
                    value={discipline ?? ""}
                    disabled={disciplineSaving}
                    onChange={(e) => handleDisciplineChange(e.target.value)}
                    className="w-full text-sm border border-rule rounded px-2 py-1.5 bg-surface disabled:opacity-60"
                  >
                    <option value="">Not set</option>
                    {disciplineOptions.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                )}
                {disciplineError && <p className="text-xs text-error mt-1">{disciplineError}</p>}
              </div>

              {profile.role === "admin" && (
                <div className="mb-3">
                  <label className="text-xs font-semibold uppercase tracking-widest text-text-muted mb-1.5 block">
                    Corpus Access
                  </label>
                  {corporaError && <p className="text-xs text-error">{corporaError}</p>}
                  {!corpora && !corporaError && <p className="text-xs text-text-muted">Loading…</p>}
                  {corpora && corpora.length === 0 && (
                    <p className="text-xs text-text-muted">No corpora assigned to this account.</p>
                  )}
                  {corpora && corpora.length > 0 && (
                    <div className="border border-rule rounded divide-y divide-rule">
                      {corpora.map((c) => (
                        <div key={c.corpus_id} className="px-2 py-1.5 flex items-center justify-between gap-2">
                          <p className="text-xs font-medium text-text-primary truncate min-w-0">
                            {corpusLabel(c.corpus_id)}
                          </p>
                          <div className="flex items-center gap-1 shrink-0">
                            <StatusBadge status={c.status} />
                            {c.watermark && (
                              <span className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5">
                                Unverified
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div className="border-t border-rule pt-3">
                <button
                  type="button"
                  onClick={handleSignOut}
                  className="text-xs text-error hover:opacity-80 transition-opacity"
                >
                  Sign out
                </button>
              </div>
            </>
          )}
        </>
      )}
    />
  );
}

function PersonIcon({ size = 12 }: { size?: number }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      aria-hidden="true"
    >
      <circle cx="12" cy="8" r="3.2" />
      <path d="M5 20c1.2-4 4-6 7-6s5.8 2 7 6" strokeLinecap="round" />
    </svg>
  );
}

// Corpus/binding-status axis (--corpus-status-*) -- relocated verbatim from
// the now-deleted /settings page. Same opacity-modifier-derived fill/border
// pattern as the field-provenance axis (see ExtractionCard.tsx's
// SourceBadge).
function StatusBadge({ status }: { status: string }) {
  const map: Record<string, { cls: string; label: string }> = {
    production: {
      cls: "text-corpus-status-production bg-corpus-status-production/10 border-corpus-status-production/40",
      label: "Active",
    },
    // NOT retokenised -- --color-corpus-status-validated (amber-600)
    // measures 3.0:1 as text against --color-surface, the same
    // under-the-floor value --color-precedent had before its amber-600 ->
    // 700 fix. The original amber-700 text here already cleared 4.5:1;
    // adopting the token as-is would be a real regression, not a rename.
    // Reported, not silently patched -- see the theming follow-on's Phase 3
    // report.
    validated: { cls: "text-amber-700 bg-amber-50 border-amber-200", label: "Validated" },
    draft: {
      cls: "text-corpus-status-draft bg-corpus-status-draft/10 border-corpus-status-draft/40",
      label: "Draft",
    },
    unknown: {
      cls: "text-corpus-status-unknown bg-corpus-status-unknown/10 border-corpus-status-unknown/40",
      label: "Unknown",
    },
  };
  const { cls, label } = map[status] ?? map.unknown;
  return <span className={`text-xs border rounded px-1.5 py-0.5 font-medium ${cls}`}>{label}</span>;
}
