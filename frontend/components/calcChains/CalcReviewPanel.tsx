"use client";

/**
 * CalcReviewPanel — Review Capture Phase 3. The chain-level review form
 * (no step_ref) plus the full review history list, mounted below
 * ChainReviewSheet.tsx's step list. Per-step comments are triggered inline
 * from ChainReviewSheet's own step rows (a separate CalcReviewForm
 * instance per step, stepRef set) -- refreshKey is how this panel learns
 * one of those was submitted, without owning the step rows itself.
 *
 * Only rendered for a FINALIZED chain (ChainReviewSheet gates this) --
 * reviewing a draft is rejected server-side (SnapshotNotFinalizedError,
 * 422) since any further edit to a draft silently forks a new chain id.
 */

import { useEffect, useState } from "react";
import { listCalcReviews } from "@/lib/api";
import type { CalcChainWithSteps, CalcReview } from "@/lib/types";
import CalcReviewForm from "./CalcReviewForm";
import CalcReviewHistoryItem from "./CalcReviewHistoryItem";

export default function CalcReviewPanel({
  chain,
  refreshKey = 0,
}: {
  chain: CalcChainWithSteps;
  refreshKey?: number;
}) {
  const [reviews, setReviews] = useState<CalcReview[] | null>(null);
  const [error, setError] = useState("");

  function refetch() {
    listCalcReviews(chain.id)
      .then(setReviews)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(refetch, [chain.id, refreshKey]);

  return (
    <div className="mt-8 flex flex-col gap-4">
      <h2 className="font-display font-semibold text-lg text-pine-900">Review</h2>

      <CalcReviewForm snapshotId={chain.id} onSubmitted={refetch} />

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}
      {reviews === null && !error && <p className="text-sm text-muted">Loading review history…</p>}
      {reviews !== null && reviews.length === 0 && <p className="text-sm text-muted">No reviews yet.</p>}
      {reviews !== null && reviews.length > 0 && (
        <ul className="flex flex-col gap-2">
          {reviews.map((r) => (
            <CalcReviewHistoryItem key={r.id} review={r} chain={chain} onPromoted={refetch} />
          ))}
        </ul>
      )}
    </div>
  );
}
