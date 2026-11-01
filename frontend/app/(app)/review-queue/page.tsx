"use client";

import { useEffect, useState } from "react";
import { getReviewQueue, listProjects } from "@/lib/api";
import type { ProjectRecord, ReviewQueueItem } from "@/lib/types";
import StatusChip from "@/components/StatusChip";
import CardTransitionControls from "@/components/CardTransitionControls";

// Promotion gate (card_gate.py), Phase 4 -- the review queue. Self-contained
// page (its own route, its own data fetching), same "no shared admin portal
// shell" precedent document-intake/page.tsx already established for this
// codebase's other admin-adjacent surfaces.
//
// GET /review-queue itself is the authorization boundary -- it already
// returns only what the caller's own can_review/can_approve capabilities
// entitle them to see (server-side, see decision_record_store.
// list_review_queue()'s own docstring), so this page needs no client-side
// role/capability gate of its own; an empty list for a member with neither
// capability is a normal, honest state, not an error.
export default function ReviewQueuePage() {
  const [items, setItems] = useState<ReviewQueueItem[] | null>(null);
  const [projects, setProjects] = useState<ProjectRecord[] | null>(null);
  const [error, setError] = useState("");

  function refetch() {
    getReviewQueue()
      .then(setItems)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(() => {
    refetch();
    // Non-critical -- a failed fetch just leaves project names unresolved
    // (falls back to "Unknown project"), same degrade-gracefully posture
    // AppRail.tsx's own listProjects() call already established for
    // HistorySection.tsx's project grouping.
    listProjects()
      .then(setProjects)
      .catch(() => setProjects([]));
  }, []);

  const projectNameById = new Map((projects ?? []).map((p) => [p.id, p.name]));

  function handleTransitioned() {
    refetch();
  }

  return (
    <div className="mx-auto max-w-4xl w-full px-4 sm:px-6 py-8 flex flex-col gap-5">
      <div>
        <h1 className="font-display text-2xl font-semibold text-pine-900">Review Queue</h1>
        <p className="text-sm text-muted mt-1">Decisions awaiting your review or approval.</p>
      </div>

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      {items === null && !error && <p className="text-sm text-muted">Loading…</p>}

      {items !== null && items.length === 0 && (
        <p className="text-sm text-muted">Nothing needs your attention right now.</p>
      )}

      <div className="flex flex-col gap-3">
        {(items ?? []).map((item) => (
          <div
            key={item.id}
            className="border border-border rounded-lg bg-cream p-4 flex flex-col gap-2.5"
          >
            <div className="flex items-start justify-between gap-3">
              <p className="font-medium text-ink">{item.question}</p>
              <StatusChip status={item.status} />
            </div>

            <p className="text-sm text-ink whitespace-pre-wrap">{item.decision}</p>
            <p className="text-sm text-muted whitespace-pre-wrap">{item.rationale}</p>

            {/* Clause anchors -- .clause-ref (this codebase's established
                monospace convention), edition shown via standard_version,
                the real, server-pinned value (not a guess). */}
            {item.anchors.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {item.anchors.map((a) => (
                  <span key={a.id} className="clause-ref">
                    {a.document_id} Cl. {a.clause_ref} ({a.standard_version})
                  </span>
                ))}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
              {item.project_id && (
                <span>Project: {projectNameById.get(item.project_id) ?? "Unknown project"}</span>
              )}
              {/* Never a fabricated name -- unattributed is a real, honest
                  state (no full_name/name set for this author), same
                  convention pg_store's author attribution already established. */}
              <span>Author: {item.author_display_name ?? item.author_initials ?? "Unattributed"}</span>
              <span>Source: {item.source_kind.replace(/_/g, " ")}</span>
            </div>

            <div className="mt-1">
              <CardTransitionControls
                cardId={item.id}
                status={item.status}
                onTransitioned={handleTransitioned}
              />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
