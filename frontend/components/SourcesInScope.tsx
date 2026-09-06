"use client";

import { useEffect, useState } from "react";
import { getMe, type MeInfo } from "@/lib/api";
import { corpusLabel } from "@/lib/corpusLabels";
import MeridianMark from "./MeridianMark";

// Chat surface's sources-in-scope summary (Phase 7) -- replaces the
// corpus-access display removed from the account surface (deleted with
// /settings, Phase 4) with a lightweight, chat-adjacent indicator: which
// authorities can answer, without reading an entitlement list.
//
// Reads ONLY GET /me -- the resolved RequestContext's own corpus_id +
// binding_mode, i.e. exactly what corpus_gate.bind_corpus() actually
// decided for the corpus this chat surface queries by default (Chat.tsx
// never sends X-Meridian-Corpus-Id, so this is genuinely the corpus a real
// /query call from here would bind to, not a hypothetical). Deliberately
// NOT GET /me/corpora (the full entitlement list) -- showing that here
// would make this a second, chat-surface-local view of entitlement, which
// this phase explicitly prohibits. binding_mode === "validation" is the
// exact condition corpus_gate.bind_corpus() itself uses to set
// watermark=True, so the "Unverified" chip below relays the gate's own
// flag rather than computing anything independently.
//
// Silent on fetch failure (no alert, no retry UI) -- this is a summary
// convenience, not a critical-path control; ContextBar.tsx's own "Tenant
// context unavailable" notice already covers a genuinely failed /me call
// elsewhere on screen.
export default function SourcesInScope() {
  const [me, setMe] = useState<MeInfo | null>(null);

  useEffect(() => {
    getMe()
      .then(setMe)
      .catch(() => setMe(null));
  }, []);

  if (!me) return null;

  return (
    <p className="text-xs text-text-muted flex items-center gap-1.5 flex-wrap">
      <span className="text-normative shrink-0">
        <MeridianMark />
      </span>
      <span>
        Sources in scope: <span className="text-text-primary">{corpusLabel(me.corpus_id)}</span>
      </span>
      {me.binding_mode === "validation" && (
        <span className="text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5">
          Unverified
        </span>
      )}
    </p>
  );
}
