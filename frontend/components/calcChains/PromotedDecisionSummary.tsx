"use client";

/**
 * PromotedDecisionSummary — "the comment shows a link to its decision once
 * promoted" (Review Capture Phase 3). No dedicated /decision-records/[id]
 * route exists anywhere in this codebase yet, so this is an inline
 * expand/collapse, not a navigation link -- same lazy-fetch-on-expand
 * pattern DecisionRecordsList.tsx already established, reused here for a
 * single known decision id rather than a list row.
 */

import { useState } from "react";
import { getDecisionRecord } from "@/lib/api";
import type { DecisionRecordDetail } from "@/lib/types";
import StatusChip from "@/components/StatusChip";

export default function PromotedDecisionSummary({ decisionId }: { decisionId: string }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<DecisionRecordDetail | null>(null);
  const [error, setError] = useState("");

  function toggle() {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    if (!detail && !error) {
      getDecisionRecord(decisionId)
        .then(setDetail)
        .catch((err) => setError(err instanceof Error ? err.message : String(err)));
    }
  }

  return (
    <div>
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className="text-xs underline text-pine-800 hover:text-pine-700"
      >
        {open ? "Hide decision" : "View decision →"}
      </button>
      {open && (
        <div className="mt-1.5 border border-border rounded-lg bg-cream p-2.5 text-xs flex flex-col gap-1.5">
          {error && (
            <p role="alert" className="text-error">
              {error}
            </p>
          )}
          {!detail && !error && <p className="text-muted">Loading…</p>}
          {detail && (
            <>
              <div className="flex items-start justify-between gap-2">
                <span className="font-medium text-ink">{detail.question}</span>
                <StatusChip status={detail.status} />
              </div>
              <p className="text-muted whitespace-pre-wrap">
                <span className="font-medium text-ink">Decision: </span>
                {detail.decision}
              </p>
              <p className="text-muted whitespace-pre-wrap">
                <span className="font-medium text-ink">Rationale: </span>
                {detail.rationale}
              </p>
              {detail.anchors.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {detail.anchors.map((a) => (
                    <span key={a.id} className="clause-ref">
                      {a.document_id} Cl. {a.clause_ref} ({a.standard_version})
                    </span>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
