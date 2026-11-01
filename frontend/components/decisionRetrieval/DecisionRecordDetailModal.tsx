"use client";

import { useEffect, useRef, useState } from "react";
import { getCardTransitionHistory, getDecisionRecord } from "@/lib/api";
import type { DecisionRecordDetail, TransitionHistoryItem } from "@/lib/types";
import StatusChip from "../StatusChip";

// Decision Retrieval's "click a decision to open its full record and
// transition history" requirement. getDecisionRecord()/getCardTransitionHistory()
// (card_gate.py / routers/decision_records.py, routers/cards.py) both
// already existed from the earlier Decision Records / Promotion Gate work
// in this codebase -- this is their first real frontend consumer (confirmed
// via grep before writing this file). CardKind for this feature is the
// literal string "decision" (see lib/types.ts's CardKind union) -- NOT
// "decision_record", despite the table/module names elsewhere.
//
// Self-contained dialog, matching this codebase's established "no shared
// generic Modal component -- every dialog is purpose-built inline"
// convention (TermsGate.tsx, PdfViewerPanel.tsx's expand overlay). Simpler
// than PdfViewerPanel's own trap: this dialog is read-only (no form), with
// exactly one meaningful interactive target (the close button) plus
// incidental links, so a full Tab-cycling focus trap was judged more
// machinery than this content needs -- Escape-to-close + focus-on-open +
// focus-return-on-close cover the real accessibility floor here.
export default function DecisionRecordDetailModal({
  decisionId,
  onClose,
}: {
  decisionId: string;
  onClose: () => void;
}) {
  const [record, setRecord] = useState<DecisionRecordDetail | null>(null);
  const [history, setHistory] = useState<TransitionHistoryItem[] | null>(null);
  const [error, setError] = useState("");
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const triggerElementRef = useRef<Element | null>(null);

  useEffect(() => {
    triggerElementRef.current = document.activeElement;
    closeButtonRef.current?.focus();

    Promise.all([getDecisionRecord(decisionId), getCardTransitionHistory("decision", decisionId)])
      .then(([r, h]) => {
        setRecord(r);
        setHistory(h);
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      if (triggerElementRef.current instanceof HTMLElement) triggerElementRef.current.focus();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [decisionId]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim px-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Firm decision record"
        onClick={(e) => e.stopPropagation()}
        className="bg-surface border border-rule rounded-lg shadow-lg max-w-lg w-full max-h-[85vh] overflow-y-auto p-5 flex flex-col gap-4"
      >
        <div className="flex items-start justify-between gap-3">
          <h2 className="font-display text-lg font-semibold text-text-primary">Firm decision record</h2>
          <button
            ref={closeButtonRef}
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="text-text-muted hover:opacity-80 transition-opacity text-sm leading-none p-1 rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-decision-block focus-visible:outline-offset-1"
          >
            &#10005;
          </button>
        </div>

        {error && (
          <p role="alert" className="text-error text-sm">
            {error}
          </p>
        )}

        {!record && !error && <p className="text-sm text-text-muted">Loading…</p>}

        {record && (
          <div className="flex flex-col gap-3">
            <div className="flex items-start justify-between gap-3">
              <p className="font-medium text-text-primary">{record.question}</p>
              <StatusChip status={record.status} />
            </div>
            <p className="text-sm text-text-primary whitespace-pre-wrap">{record.decision}</p>
            <p className="text-sm text-text-muted whitespace-pre-wrap">{record.rationale}</p>

            {record.anchors.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {record.anchors.map((a) => (
                  <span key={a.id} className="clause-ref">
                    {a.document_id} Cl. {a.clause_ref} ({a.standard_version})
                  </span>
                ))}
              </div>
            )}

            <p className="text-xs text-text-muted">
              Source: {record.source_kind.replace(/_/g, " ")}
              {record.drafted_by_model && " · drafted by model"}
            </p>
          </div>
        )}

        {history && (
          <div className="flex flex-col gap-2 pt-3 border-t border-rule">
            <h3 className="text-sm font-semibold text-text-primary">Transition history</h3>
            {history.length === 0 ? (
              <p className="text-xs text-text-muted">No transitions recorded yet.</p>
            ) : (
              <ul className="flex flex-col gap-1.5">
                {history.map((h) => (
                  <li key={h.id} className="text-xs text-text-muted border border-rule rounded px-2 py-1.5">
                    <span className="text-text-primary">
                      {h.from_status} → {h.to_status}
                    </span>
                    {" · "}
                    {h.actor_kind === "system" ? "system" : h.actor_id ?? "unknown user"}
                    {" · "}
                    {new Date(h.created_at).toLocaleString()}
                    {h.note && <p className="mt-1 whitespace-pre-wrap">{h.note}</p>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
