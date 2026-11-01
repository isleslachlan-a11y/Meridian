"use client";

/**
 * CalcReviewForm — Review Capture. Verdict buttons (accept/request_changes/
 * comment) + an optional/required comment box, depending on verdict. Used
 * two ways from ChainReviewSheet.tsx: once at the chain level (no stepRef,
 * full-size) and once inline per step (stepRef set, compact) — the SAME
 * component, not two copies, since the submission shape is identical either
 * way (POST /calc-snapshots/{id}/reviews already accepts an optional
 * step_ref).
 *
 * Client-side comment-required-unless-accept check mirrors the DB's own
 * calc_reviews_comment_required_unless_accept CHECK — a courtesy for a
 * clean inline message, not the real authority (the backend re-checks this
 * regardless of what this form does).
 */

import { useState } from "react";
import { createCalcReview } from "@/lib/api";
import type { CalcReview, CalcReviewVerdict } from "@/lib/types";

const VERDICT_LABELS: Record<CalcReviewVerdict, string> = {
  accept: "Accept",
  request_changes: "Request changes",
  comment: "Comment",
};

const VERDICTS = Object.keys(VERDICT_LABELS) as CalcReviewVerdict[];

export default function CalcReviewForm({
  snapshotId,
  stepRef = null,
  compact = false,
  onSubmitted,
  onCancel,
}: {
  snapshotId: string;
  stepRef?: string | null;
  compact?: boolean;
  onSubmitted: (review: CalcReview) => void;
  onCancel?: () => void;
}) {
  const [verdict, setVerdict] = useState<CalcReviewVerdict | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const commentRequired = verdict === "request_changes" || verdict === "comment";

  function reset() {
    setVerdict(null);
    setComment("");
    setError("");
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!verdict) {
      setError("Choose Accept, Request changes, or Comment first.");
      return;
    }
    if (commentRequired && !comment.trim()) {
      setError("A comment is required for this verdict.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const review = await createCalcReview(snapshotId, {
        verdict,
        comment: comment.trim() ? comment.trim() : null,
        step_ref: stepRef,
      });
      reset();
      onSubmitted(review);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      aria-busy={busy}
      className={
        compact
          ? "flex flex-col gap-2 mt-2 border border-border rounded-lg bg-cream p-2.5"
          : "flex flex-col gap-3 border border-border rounded-lg bg-bone p-3"
      }
    >
      <div className="flex gap-1.5 flex-wrap">
        {VERDICTS.map((v) => (
          <button
            key={v}
            type="button"
            onClick={() => setVerdict(v)}
            aria-pressed={verdict === v}
            className={`text-xs font-medium rounded-full px-3 py-1 border transition-colors ${
              verdict === v
                ? "bg-pine-900 text-cream border-pine-900"
                : "bg-cream text-muted border-border hover:border-pine-700"
            }`}
          >
            {VERDICT_LABELS[v]}
          </button>
        ))}
      </div>

      {verdict && (
        <>
          <textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            rows={compact ? 2 : 3}
            placeholder={commentRequired ? "Comment (required)" : "Comment (optional)"}
            className="border border-border rounded-lg px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40"
          />

          {error && (
            <p role="alert" className="text-error text-xs">
              {error}
            </p>
          )}

          <div className="flex gap-3">
            <button
              type="submit"
              disabled={busy}
              className="bg-pine-900 text-cream rounded-lg px-4 py-1.5 text-sm font-medium hover:bg-pine-800 transition-colors disabled:opacity-60"
            >
              {busy ? "Saving…" : "Submit review"}
            </button>
            <button
              type="button"
              onClick={() => {
                reset();
                onCancel?.();
              }}
              className="text-sm text-muted hover:text-pine-800 transition-colors"
            >
              Cancel
            </button>
          </div>
        </>
      )}

      {!verdict && error && (
        <p role="alert" className="text-error text-xs">
          {error}
        </p>
      )}
    </form>
  );
}
