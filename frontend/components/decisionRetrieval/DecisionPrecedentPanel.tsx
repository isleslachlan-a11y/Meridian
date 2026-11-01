"use client";

import { useState } from "react";
import type { DecisionRetrievalItem, DecisionsEventData } from "@/lib/types";
import DecisionRecordDetailModal from "./DecisionRecordDetailModal";
import { EarlierEditionNotice, NeedsReviewNotice } from "./DecisionRetrievalBadges";

// Decision Retrieval -- rendered below a Standards Specialist answer ONLY
// when a "decisions" SSE event arrived for that turn with at least one
// decision in ANY bucket (see components/Chat.tsx / WorkspaceConversation.tsx)
// -- absent otherwise, never a placeholder/empty state, same convention
// PrecedentPanel.tsx already established for the (separate, unrelated)
// Firm Precedent Register.
//
// Uses --color-decision-block throughout -- NOT --color-precedent (amber)
// and NOT --color-normative (pine). See globals.css's header note: a
// decision_records row isn't a corpus-trust value, it's a firm POSITION
// about a corpus source, so this block gets its own, fifth, non-axis token
// rather than borrowing one of the four governed axis values. Solid border
// (not dashed like --precedent, not dotted like --citation-unresolved) --
// border style is itself a meaningful channel in this grammar, and solid
// here reads as "a real, separate kind of content block," not a citation
// tier or a warning state.
//
// The `synthesis` bucket is the ONLY one the model could actually cite
// inline via [decision:<id>] -- it's rendered as the main "Firm precedent"
// section. The other three buckets (additional/earlier_edition/needs_review)
// were NEVER shown to the model and are side-panel-only, each explicitly
// labelled so a reader knows why a given decision isn't reflected in the
// answer above.
function DecisionItem({
  decision,
  onOpen,
}: {
  decision: DecisionRetrievalItem;
  onOpen: (id: string) => void;
}) {
  const authorLabel = decision.author_display_name ?? decision.author_initials ?? "Unattributed";
  const approverLabel =
    decision.approver_display_name ?? decision.approver_initials ?? null;

  return (
    <div className="border-t border-decision-block pt-3 first:border-t-0 first:pt-0">
      <button
        type="button"
        onClick={() => onOpen(decision.id)}
        className="text-left w-full group/decision"
      >
        <p className="text-sm font-medium text-text-primary group-hover/decision:underline">
          {decision.question}
        </p>
      </button>
      <p className="text-sm text-text-primary mt-1">{decision.decision}</p>
      <p className="text-xs text-text-muted mt-1">{decision.rationale}</p>

      {decision.anchors.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mt-2">
          {decision.anchors.map((a) => (
            <span key={`${a.document_id}::${a.clause_ref}`} className="clause-ref">
              {a.document_id} Cl. {a.clause_ref} ({a.standard_version})
            </span>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-2 text-xs text-decision-block-ink">
        <span>{authorLabel}</span>
        {approverLabel && <span>Approved by {approverLabel}</span>}
      </div>
    </div>
  );
}

export default function DecisionPrecedentPanel({
  decisions,
}: {
  decisions: DecisionsEventData["decisions"];
}) {
  const [openId, setOpenId] = useState<string | null>(null);
  const [showOthers, setShowOthers] = useState(false);

  const { synthesis, additional, earlier_edition: earlierEdition, needs_review: needsReview } = decisions;
  const otherCount = additional.length + earlierEdition.length + needsReview.length;

  if (synthesis.length === 0 && otherCount === 0) return null;

  return (
    <>
      <div className="border border-decision-block bg-decision-block-subtle rounded-lg px-4 py-3 flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <span aria-hidden="true" className="text-decision-block-ink">
            &#9670;
          </span>
          <h3 className="text-sm font-semibold text-decision-block-ink">Firm precedent</h3>
        </div>

        <p className="text-xs text-decision-block-ink -mt-1">
          The firm&apos;s own position on this clause — informs, does not bind. Always verify against the
          standard above.
        </p>

        {synthesis.length > 0 && (
          <div className="flex flex-col gap-3">
            {synthesis.map((d) => (
              <DecisionItem key={d.id} decision={d} onOpen={setOpenId} />
            ))}
          </div>
        )}

        {otherCount > 0 && (
          <div className="pt-1">
            <button
              type="button"
              onClick={() => setShowOthers((v) => !v)}
              className="text-xs text-decision-block-ink underline underline-offset-2 hover:opacity-80"
              aria-expanded={showOthers}
            >
              {showOthers ? "Hide" : "Show"} {otherCount} other firm {otherCount === 1 ? "position" : "positions"}
            </button>

            {showOthers && (
              <div className="mt-3 flex flex-col gap-3 border-t border-decision-block pt-3">
                {additional.map((d) => (
                  <div key={d.id} className="flex flex-col gap-1.5">
                    <DecisionItem decision={d} onOpen={setOpenId} />
                  </div>
                ))}
                {earlierEdition.map((d) => (
                  <div key={d.id} className="flex flex-col gap-1.5">
                    <EarlierEditionNotice />
                    <DecisionItem decision={d} onOpen={setOpenId} />
                  </div>
                ))}
                {needsReview.map((d) => (
                  <div key={d.id} className="flex flex-col gap-1.5">
                    <NeedsReviewNotice />
                    <DecisionItem decision={d} onOpen={setOpenId} />
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {openId && <DecisionRecordDetailModal decisionId={openId} onClose={() => setOpenId(null)} />}
    </>
  );
}
