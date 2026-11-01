"use client";

import { useEffect, useState } from "react";
import { listDecisionRecords, getDecisionRecord } from "@/lib/api";
import type { DecisionRecordDetail, DecisionRecordSummary } from "@/lib/types";
import StatusChip from "@/components/StatusChip";

// Sidebar list for decision_records (clause-anchored firm decisions) --
// deliberately a SEPARATE component from DecisionsList.tsx (the older,
// unrelated project-scoped decisions.json-backed feature, which keeps its
// own sidebar block untouched). See lib/types.ts's DecisionRecord* header
// comment for the full naming/feature history.
//
// list_decision_records() (GET /decision-records?project_id=) returns
// DecisionRecordSummary rows -- no anchors. Anchors (needed to show
// "standard edition visible" per this feature's own spec) are fetched
// lazily, per row, only once a row is expanded -- avoids an N+1 fetch for
// every row in the list just to show a badge nobody may look at yet.
export default function DecisionRecordsList({
  projectId,
  refreshKey,
}: {
  projectId: string;
  refreshKey: number;
}) {
  const [records, setRecords] = useState<DecisionRecordSummary[] | null>(null);
  const [error, setError] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<DecisionRecordDetail | null>(null);
  const [detailError, setDetailError] = useState("");

  useEffect(() => {
    listDecisionRecords({ project_id: projectId })
      .then(setRecords)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [projectId, refreshKey]);

  function toggle(id: string) {
    if (expandedId === id) {
      setExpandedId(null);
      setDetail(null);
      return;
    }
    setExpandedId(id);
    setDetail(null);
    setDetailError("");
    getDecisionRecord(id)
      .then(setDetail)
      .catch((err) => setDetailError(err instanceof Error ? err.message : String(err)));
  }

  return (
    <div className="flex flex-col gap-3">
      <h3 className="text-xs uppercase tracking-wide text-muted font-medium">Decisions</h3>
      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}
      {records === null && !error && <p className="text-sm text-muted">Loading…</p>}
      {records !== null && records.length === 0 && (
        <p className="text-sm text-muted">No decisions recorded yet for this project.</p>
      )}
      <ul className="flex flex-col gap-2">
        {(records ?? []).map((r) => (
          <li key={r.id} className="border border-border rounded-lg p-2.5 bg-cream text-sm">
            <button
              type="button"
              onClick={() => toggle(r.id)}
              className="flex w-full items-start justify-between gap-2 text-left"
              aria-expanded={expandedId === r.id}
            >
              <span className="font-medium text-ink">{r.question}</span>
              <StatusChip status={r.status} />
            </button>

            {expandedId === r.id && (
              <div className="mt-2 flex flex-col gap-2">
                {detailError && (
                  <p role="alert" className="text-error text-xs">
                    {detailError}
                  </p>
                )}
                {!detail && !detailError && <p className="text-xs text-muted">Loading…</p>}
                {detail && (
                  <>
                    <p className="text-muted text-xs whitespace-pre-wrap">
                      <span className="font-medium text-ink">Decision: </span>
                      {detail.decision}
                    </p>
                    <p className="text-muted text-xs whitespace-pre-wrap">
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
          </li>
        ))}
      </ul>
    </div>
  );
}
