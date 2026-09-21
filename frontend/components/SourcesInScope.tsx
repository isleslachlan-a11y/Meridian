"use client";

import { useEffect, useState } from "react";
import { getMe, type MeInfo } from "@/lib/api";
import { corpusLabel } from "@/lib/corpusLabels";
import MeridianMark from "./MeridianMark";

// Chat surface's sources-in-scope indicator (originally Phase 7, relocated
// by the "relocate the composer line" prompt). This used to be a permanent
// line above the composer combining two unrelated signals in one element --
// corpus SCOPE ("Sources in scope: Building Services Engineering") and
// corpus STATUS ("Unverified"). That combination was the defect: scope is
// informational chrome, freely relocatable, but status is the watermark
// corpus_gate.bind_corpus() requires whenever a query is bound against a
// non-production corpus, and it must live on the ANSWER -- the artifact
// that actually leaves the building -- not a badge above an empty input box
// before a question has even been asked. See AnswerCorpusWatermark.tsx for
// status's own, now-independent, never-hover-gated treatment; this
// component carries scope ONLY, and is deliberately quiet -- an icon with
// an on-demand popover, not a permanent line of text, per this prompt's
// explicit instruction.
//
// Reads ONLY GET /me -- the resolved RequestContext's own corpus_id, i.e.
// exactly what corpus_gate.bind_corpus() actually decided for the corpus
// this chat surface queries by default (Chat.tsx never sends
// X-Meridian-Corpus-Id, so this is genuinely the corpus a real /query call
// from here would bind to, not a hypothetical). Deliberately NOT
// GET /me/corpora (the full entitlement list) -- showing that here would
// make this a second, chat-surface-local view of entitlement.
//
// Silent on fetch failure (no alert, no retry UI) -- this is a summary
// convenience, not a critical-path control; ContextBar.tsx's own "Tenant
// context unavailable" notice already covers a genuinely failed /me call
// elsewhere on screen.
export default function SourcesInScope() {
  const [me, setMe] = useState<MeInfo | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    getMe()
      .then(setMe)
      .catch(() => setMe(null));
  }, []);

  if (!me) return null;

  return (
    <div className="relative shrink-0">
      <button
        type="button"
        aria-label="Sources in scope"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        className="flex items-center justify-center w-6 h-6 rounded-full text-normative hover:bg-surface transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1"
      >
        <MeridianMark />
      </button>
      {open && (
        <div
          role="status"
          className="absolute bottom-8 right-0 w-56 text-xs leading-relaxed text-text-primary bg-surface border border-border rounded-lg shadow-lg px-3 py-2.5"
        >
          Sources in scope: <span className="font-medium">{corpusLabel(me.corpus_id)}</span>
        </div>
      )}
    </div>
  );
}
