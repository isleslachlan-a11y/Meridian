"use client";

import { useState } from "react";
import type { PrecedentRecord } from "@/lib/types";
import { ClauseRefChips, DemoBadge } from "./PrecedentBadges";

// Rendered below a Standards Specialist answer ONLY when a "precedent" SSE
// event arrived for that turn (see components/Chat.tsx) -- absent otherwise,
// never a placeholder/empty state. Distinct amber-accented styling + a demo
// watermark so it can never be mistaken for a verified standard citation
// (the "sources" panel above it uses pine/neutral tones throughout).
export default function PrecedentPanel({ precedents }: { precedents: PrecedentRecord[] }) {
  const [dismissed, setDismissed] = useState(false);
  if (dismissed || precedents.length === 0) return null;

  return (
    <div className="border border-dashed border-precedent bg-precedent-subtle/60 rounded-lg px-4 py-3 flex flex-col gap-3">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <span aria-hidden="true" className="text-precedent-ink">
            &#9201;
          </span>
          <h3 className="text-sm font-semibold text-precedent-ink">Firm Precedent</h3>
          <DemoBadge />
        </div>
        <button
          type="button"
          onClick={() => setDismissed(true)}
          aria-label="Dismiss firm precedent panel"
          className="text-precedent-ink hover:opacity-80 transition-opacity text-sm leading-none p-1 rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-precedent-ink focus-visible:outline-offset-1"
        >
          &#10005;
        </button>
      </div>

      <p className="text-xs text-precedent-ink -mt-1">
        Firm precedent, not a verified standards citation — informational only, always verify
        independently.
      </p>

      <div className="flex flex-col gap-3">
        {precedents.map((p) => (
          <div key={p.id} className="border-t border-precedent pt-3 first:border-t-0 first:pt-0">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-sm font-medium text-text-primary">
                {p.project_name}
                <span className="text-text-muted font-normal"> — {p.building_type}, {p.jurisdiction}</span>
              </p>
              <span className="text-xs text-text-muted">{p.decision_date}</span>
            </div>
            <p className="text-sm text-text-primary mt-1">{p.decision_statement}</p>
            <p className="text-xs text-text-muted mt-1">{p.rationale}</p>
            <div className="flex flex-wrap items-center justify-between gap-2 mt-2">
              <ClauseRefChips clauseRefs={p.clause_refs} />
              <span className="text-xs text-text-muted">{p.author}</span>
            </div>
          </div>
        ))}
      </div>

      <a
        href="/precedents"
        className="text-xs text-precedent-ink hover:opacity-80 underline underline-offset-2 self-start"
      >
        View full Precedent Register →
      </a>
    </div>
  );
}
