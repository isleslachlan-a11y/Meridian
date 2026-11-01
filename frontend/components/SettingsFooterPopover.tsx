"use client";

import { useEffect, useState } from "react";
import { getProfile, listTenantMembers, updateTenantMemberCapabilities } from "@/lib/api";
import type { TenantMember, TenantMemberCapabilityUpdate } from "@/lib/types";
import ThemeToggle from "./ThemeToggle";
import FooterPopoverButton from "./FooterPopoverButton";

// Sidebar footer's Settings control -- sibling to AccountFooterPopover,
// same open/close/button-not-link mechanics (FooterPopoverButton).
//
// App shell consolidation: the real, working ThemeToggle is back here,
// REPLACING the disabled placeholder Phase 5 of the Account & Settings
// Chrome Rework deliberately put in its place. That was a considered
// choice at the time ("dark mode will be specified separately") -- it's
// being reversed now not casually, but because this prompt deletes
// ContextBar.tsx outright, which was the only place the real control still
// lived. Leaving the placeholder disabled would have deleted the app's
// only working theme switcher as a side effect of a layout-only prompt
// that explicitly promises no behavioural changes -- confirmed as the
// right call before building it, not assumed. Nothing about lib/theme.ts
// or the light/dark token implementation changed; this is purely
// relocating the existing, already-functional control to its one
// remaining home.
//
// Promotion gate (card_gate.py), Phase 4: "Team capabilities" is the second
// sibling section this component was explicitly built to accept (see the
// comment above) -- confirming that design intent, not reworking it.
// Admin-only, gated the same way document-intake/page.tsx and
// AccountFooterPopover.tsx's own "Corpus Access" section already gate
// admin-only content: fetch getProfile() once, compare role === "admin",
// fail closed (hidden) on any fetch error, plain {isAdmin && (...)} guard.
// A "minimal settings panel," per this feature's own explicit spec, not a
// full admin portal -- inline checkboxes, no separate page, no bulk actions.
export default function SettingsFooterPopover({ expanded }: { expanded: boolean }) {
  return (
    <FooterPopoverButton
      expanded={expanded}
      label="Settings"
      panelAriaLabel="Settings"
      panelWidthClassName="w-72"
      icon={<SettingsIcon />}
      renderPanel={() => (
        <div className="flex flex-col gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-widest text-text-muted mb-2">
              Appearance
            </p>
            <ThemeToggle />
          </div>
          <TeamCapabilitiesSection />
        </div>
      )}
    />
  );
}

function TeamCapabilitiesSection() {
  const [isAdmin, setIsAdmin] = useState(false);
  const [checked, setChecked] = useState(false);
  const [members, setMembers] = useState<TenantMember[] | null>(null);
  const [error, setError] = useState("");
  const [savingUserId, setSavingUserId] = useState<string | null>(null);

  useEffect(() => {
    getProfile()
      .then((p) => setIsAdmin(p.role === "admin"))
      .catch(() => setIsAdmin(false))
      .finally(() => setChecked(true));
  }, []);

  useEffect(() => {
    if (!isAdmin) return;
    listTenantMembers()
      .then(setMembers)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [isAdmin]);

  // Nothing renders at all for a non-admin -- not a disabled/greyed section,
  // since a non-admin has no legitimate reason to know this control exists.
  if (!checked || !isAdmin) return null;

  async function toggle(member: TenantMember, field: "can_review" | "can_approve") {
    setSavingUserId(member.user_id);
    setError("");
    try {
      const body: TenantMemberCapabilityUpdate =
        field === "can_review"
          ? { can_review: !member.can_review }
          : { can_approve: !member.can_approve };
      const updated = await updateTenantMemberCapabilities(member.user_id, body);
      setMembers((prev) => (prev ?? []).map((m) => (m.user_id === updated.user_id ? updated : m)));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingUserId(null);
    }
  }

  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-widest text-text-muted mb-1.5">
        Team capabilities
      </p>
      {error && <p className="text-xs text-error mb-1.5">{error}</p>}
      {members === null && !error && <p className="text-xs text-text-muted">Loading…</p>}
      {members !== null && members.length === 0 && (
        <p className="text-xs text-text-muted">No other members yet.</p>
      )}
      {members !== null && members.length > 0 && (
        <div className="border border-rule rounded divide-y divide-rule">
          {members.map((m) => (
            <div key={m.user_id} className="px-2 py-1.5 flex items-center justify-between gap-2">
              <span
                className="text-xs text-text-primary truncate"
                title={m.display_name ?? "Unattributed"}
              >
                {m.display_name ?? m.initials ?? "Unattributed"}
              </span>
              <div className="flex items-center gap-2 shrink-0">
                <label className="flex items-center gap-1 text-xs text-text-muted">
                  <input
                    type="checkbox"
                    checked={m.can_review}
                    disabled={savingUserId === m.user_id}
                    onChange={() => void toggle(m, "can_review")}
                  />
                  Review
                </label>
                <label className="flex items-center gap-1 text-xs text-text-muted">
                  <input
                    type="checkbox"
                    checked={m.can_approve}
                    disabled={savingUserId === m.user_id}
                    onChange={() => void toggle(m, "can_approve")}
                  />
                  Approve
                </label>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function SettingsIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
    </svg>
  );
}
