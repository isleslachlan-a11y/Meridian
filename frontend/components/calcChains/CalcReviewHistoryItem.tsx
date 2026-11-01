"use client";

/**
 * CalcReviewHistoryItem — one row in CalcReviewPanel.tsx's history list.
 * Shows the verdict, comment (if any), reviewer, timestamp, and step
 * reference (if any). A comment-bearing, not-yet-promoted review gets the
 * "This is a firm position" trigger; a promoted one gets
 * PromotedDecisionSummary instead -- the two are mutually exclusive by
 * construction (promoted_decision_id is null until promotion, and
 * calc_reviews_promotion_requires_comment means only a comment-bearing
 * review can ever be promoted in the first place).
 */

import { useState } from "react";
import type { CalcChainWithSteps, CalcReview, CalcReviewPromoteResult, CalcReviewVerdict } from "@/lib/types";
import PromotedDecisionSummary from "./PromotedDecisionSummary";
import PromoteReviewForm from "./PromoteReviewForm";

const VERDICT_LABELS: Record<CalcReviewVerdict, string> = {
  accept: "Accepted",
  request_changes: "Requested changes",
  comment: "Comment",
};

export default function CalcReviewHistoryItem({
  review,
  chain,
  onPromoted,
}: {
  review: CalcReview;
  chain: CalcChainWithSteps;
  onPromoted: (result: CalcReviewPromoteResult) => void;
}) {
  const [promoting, setPromoting] = useState(false);

  const step = review.step_ref ? chain.steps.find((s) => s.id === review.step_ref) ?? null : null;
  const reviewerLabel = review.reviewer_display_name ?? review.reviewer_initials ?? "Unattributed";

  return (
    <li className="border border-border rounded-lg bg-cream px-3 py-2.5 text-sm flex flex-col gap-1.5">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span className="text-xs font-medium uppercase tracking-wide text-muted">
          {VERDICT_LABELS[review.verdict] ?? review.verdict}
          {step && ` · step ${step.ordinal}`}
        </span>
        <span className="text-xs text-muted">
          {reviewerLabel} · {new Date(review.created_at).toLocaleString()}
        </span>
      </div>

      {review.comment && <p className="whitespace-pre-wrap">{review.comment}</p>}

      {review.comment && !review.promoted_decision_id && !promoting && (
        <button
          type="button"
          onClick={() => setPromoting(true)}
          className="self-start text-xs underline text-pine-800 hover:text-pine-700"
        >
          This is a firm position
        </button>
      )}

      {promoting && !review.promoted_decision_id && (
        <PromoteReviewForm
          review={review}
          chain={chain}
          onCancel={() => setPromoting(false)}
          onPromoted={(result) => {
            setPromoting(false);
            onPromoted(result);
          }}
        />
      )}

      {review.promoted_decision_id && <PromotedDecisionSummary decisionId={review.promoted_decision_id} />}
    </li>
  );
}
