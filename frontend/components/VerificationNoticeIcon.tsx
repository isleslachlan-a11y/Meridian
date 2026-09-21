"use client";

import { useState } from "react";
import { RESPONSE_DISCLAIMER } from "@/lib/responseDisclaimer";

// Answer surface chrome (Phase 2), Signal B's persistent affordance --
// replaces the RESPONSE_DISCLAIMER prose block that used to run on every
// single answer. Per this prompt's explicit requirement: discoverable at a
// glance, but must not consume a line of text on every answer -- a small,
// quiet icon in the answer's top-right corner, revealing the obligation on
// hover OR click (click matters because hover doesn't exist on touch).
//
// This is Signal B ONLY -- the generic "verify every reference" T&C. It is
// NOT, and must never become, a stand-in for Signal A (corpus trust state).
// Signal A now lives on the answer itself, at full prominence, never
// hover-gated -- AnswerCorpusWatermark.tsx, rendered as a sibling of this
// icon, not merged into it. See CLAUDE.md's Answer Surface Chrome section
// for why the two must never share a visibility condition or collapse into
// one element -- this codebase already had that defect once, in
// SourcesInScope.tsx's old composer-line "Unverified" chip, since relocated.
//
// Same hand-rolled inline-SVG convention as every other icon in this
// codebase (PersonIcon in AccountFooterPopover.tsx, SendIcon in Chat.tsx) --
// no icon package dependency exists here to reuse.
//
// Open state is driven by hover (mouse enter/leave -- inert on touch, since
// touch never fires mouseenter) AND focus/blur (keyboard) AND a click
// toggle (the fallback for touch, where neither hover nor focus-by-tap
// reliably applies). All three converge on one boolean; there is no
// competing state to reconcile.
export default function VerificationNoticeIcon() {
  const [open, setOpen] = useState(false);

  return (
    <div className="absolute top-0 right-0 z-10">
      <button
        type="button"
        aria-label="Verification notice"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        className="flex items-center justify-center w-6 h-6 rounded-full text-text-muted hover:text-pine-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 transition-colors"
      >
        <InfoIcon />
      </button>
      {open && (
        <div
          role="status"
          className="absolute top-7 right-0 w-64 text-xs leading-relaxed text-text-primary bg-surface border border-border rounded-lg shadow-lg px-3 py-2.5"
        >
          {RESPONSE_DISCLAIMER}
        </div>
      )}
    </div>
  );
}

function InfoIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5.5" strokeLinecap="round" />
      <circle cx="12" cy="8" r="0.9" fill="currentColor" stroke="none" />
    </svg>
  );
}
