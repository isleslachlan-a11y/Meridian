"use client";

/**
 * PromoteReviewForm — "This is a firm position" (Review Capture Phase 3).
 * Opens on a review comment, auto-drafts via POST /calc-reviews/{id}/
 * draft-decision (Haiku, text-only, nothing persisted by that call), and
 * lets the reviewer confirm/edit before POST /calc-reviews/{id}/promote
 * actually creates the candidate decision_records row.
 *
 * Styling is deliberately NEUTRAL (border-border/bg-bone, mirroring
 * DecisionRecordCaptureForm.tsx's own container exactly) -- this is a
 * workflow-state surface (drafting/editable), not a corpus-trust,
 * citation-resolution, field-provenance, or corpus-binding-status signal,
 * so none of this codebase's four governed colour axes apply. Reaching for
 * --color-precedent here (a tempting fit at a glance, "amber = draft/
 * unverified") would be exactly the category error CLAUDE.md's Hard
 * Constraints warn against -- that token means "firm precedent trust tier",
 * a completely different question from "this form hasn't been saved yet".
 *
 * Anchor chips reuse .clause-ref (this codebase's general citation-chip
 * convention, not one of the four trust-axis tokens) as toggleable buttons
 * -- selected chips are un-dimmed, deselected chips render at reduced
 * opacity. Pre-ticked: every one of the snapshot's own resolved
 * (trust_tier='normative') input-step citations starts selected, per this
 * feature's own spec ("anchors as tickable chips... pre-ticked").
 *
 * Number cross-check (this feature's own Phase 4 requirement: "draft
 * response containing numbers not present in the snapshot is flagged in
 * the UI") is deliberately CLIENT-SIDE only, not a backend guarantee -- the
 * backend has no reliable way to diff arbitrary drafted prose against
 * structured chain data without a brittle NLP heuristic, and this codebase
 * already has every number the chain actually contains sitting right here
 * in `chain`. A plain numeric-token diff, recomputed live off
 * decision/rationale (via useMemo, not just once at draft time) so it also
 * catches a number the reviewer themselves later types in by hand — never
 * blocking submission, since the reviewer's own judgement is still the
 * real check; this is a nudge, not a gate.
 */

import { useEffect, useMemo, useState } from "react";
import { draftCalcReviewDecision, getProject, promoteCalcReview } from "@/lib/api";
import type {
  CalcChainWithSteps,
  CalcReview,
  CalcReviewPromoteResult,
  ProjectRecord,
} from "@/lib/types";

const fieldClasses =
  "border border-border rounded-lg px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40";

function anchorKey(documentId: string, clauseId: string) {
  return `${documentId}::${clauseId}`;
}

function extractNumbers(text: string): string[] {
  return text.match(/\d+(?:\.\d+)?/g) ?? [];
}

// Every number the reviewed chain actually contains -- step values and
// every numeric leaf of a compute step's execution_result (inputs AND
// result, since either could legitimately be cited in a decision's
// rationale). Deliberately NOT chain.id/step ordinals/uuids -- only the
// engineering-content fields a drafted decision could plausibly reference.
function collectSnapshotNumbers(chain: CalcChainWithSteps): Set<string> {
  const nums = new Set<string>();
  for (const step of chain.steps) {
    if (step.value) extractNumbers(step.value).forEach((n) => nums.add(n));
    if (step.execution_result) {
      extractNumbers(JSON.stringify(step.execution_result)).forEach((n) => nums.add(n));
    }
  }
  return nums;
}

export default function PromoteReviewForm({
  review,
  chain,
  onCancel,
  onPromoted,
}: {
  review: CalcReview;
  chain: CalcChainWithSteps;
  onCancel: () => void;
  onPromoted: (result: CalcReviewPromoteResult) => void;
}) {
  // Only the snapshot's own RESOLVED input-step citations are ever offered
  // -- matches promote_review()'s own server-side validation exactly (an
  // unresolved/precedent-tier input step, or any compute/decision step, is
  // never a legal anchor candidate).
  const candidateAnchors = chain.steps.filter(
    (s) => s.step_type === "input" && s.trust_tier === "normative" && s.document_id && s.clause_id,
  );

  const [question, setQuestion] = useState("");
  const [decision, setDecision] = useState("");
  const [rationale, setRationale] = useState("");
  const [draftedByModel, setDraftedByModel] = useState(false);
  const [selectedAnchors, setSelectedAnchors] = useState<Set<string>>(
    () =>
      new Set(
        candidateAnchors.map((s) => anchorKey(s.document_id as string, s.clause_id as string)),
      ),
  );
  const [drafting, setDrafting] = useState(true);
  const [draftError, setDraftError] = useState("");
  const [project, setProject] = useState<ProjectRecord | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const snapshotNumbers = useMemo(() => collectSnapshotNumbers(chain), [chain]);
  const unmatchedNumbers = useMemo(() => {
    const drafted = extractNumbers(`${decision} ${rationale}`);
    const seen = new Set<string>();
    const result: string[] = [];
    for (const n of drafted) {
      if (!snapshotNumbers.has(n) && !seen.has(n)) {
        seen.add(n);
        result.push(n);
      }
    }
    return result;
  }, [decision, rationale, snapshotNumbers]);

  useEffect(() => {
    let cancelled = false;
    draftCalcReviewDecision(review.id)
      .then((draft) => {
        if (cancelled) return;
        setQuestion(draft.question);
        setDecision(draft.decision);
        setRationale(draft.rationale);
        setDraftedByModel(true);
      })
      .catch((err) => {
        if (!cancelled) setDraftError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setDrafting(false);
      });
    return () => {
      cancelled = true;
    };
  }, [review.id]);

  useEffect(() => {
    if (!chain.project_id) return;
    let cancelled = false;
    getProject(chain.project_id)
      .then((p) => {
        if (!cancelled) setProject(p);
      })
      .catch(() => {
        // Non-critical -- promote() still resolves project_id server-side
        // regardless of whether the name could be shown here.
      });
    return () => {
      cancelled = true;
    };
  }, [chain.project_id]);

  function toggleAnchor(key: string) {
    setSelectedAnchors((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!decision.trim() || !rationale.trim()) {
      setError("Decision and rationale are both required.");
      return;
    }
    if (!chain.project_id && selectedAnchors.size === 0) {
      setError("Select at least one clause anchor — this chain has no project to fall back on.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await promoteCalcReview(review.id, {
        question: question.trim(),
        decision: decision.trim(),
        rationale: rationale.trim(),
        anchors: candidateAnchors
          .filter((s) => selectedAnchors.has(anchorKey(s.document_id as string, s.clause_id as string)))
          .map((s) => ({ document_id: s.document_id as string, clause_id: s.clause_id as string })),
        drafted_by_model: draftedByModel,
      });
      onPromoted(result);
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
      className="flex flex-col gap-3 border border-border rounded-lg bg-bone p-3 mt-2"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">
          This is a firm position
        </span>
        {drafting && <span className="text-xs text-muted">Drafting…</span>}
      </div>

      {draftError && (
        <p className="text-xs text-error">
          Could not draft automatically ({draftError}) — fill in the fields below by hand.
        </p>
      )}
      {draftedByModel && !drafting && (
        <p className="text-xs font-medium text-ink">
          Draft — check before saving. Edit anything below before submitting.
        </p>
      )}

      {!drafting && unmatchedNumbers.length > 0 && (
        <p
          role="status"
          className="text-xs font-medium text-ink border border-border rounded px-2 py-1.5 bg-cream"
        >
          <span aria-hidden="true">⚠ </span>
          Mentions number{unmatchedNumbers.length > 1 ? "s" : ""} not found anywhere in this
          calculation chain: {unmatchedNumbers.join(", ")} — verify before saving.
        </p>
      )}

      <div className="flex flex-col gap-1">
        <label htmlFor="pr-question" className="text-xs font-medium text-muted">
          Question
        </label>
        <textarea
          id="pr-question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          rows={2}
          className={fieldClasses}
        />
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="pr-decision" className="text-xs font-medium text-muted">
          Decision <span aria-hidden="true">*</span>
        </label>
        <textarea
          id="pr-decision"
          value={decision}
          onChange={(e) => setDecision(e.target.value)}
          rows={2}
          required
          className={fieldClasses}
        />
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="pr-rationale" className="text-xs font-medium text-muted">
          Rationale <span aria-hidden="true">*</span>
        </label>
        <textarea
          id="pr-rationale"
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          rows={3}
          required
          className={fieldClasses}
        />
      </div>

      <div className="flex flex-col gap-1">
        <span className="text-xs font-medium text-muted">
          Clause anchors{" "}
          {candidateAnchors.length > 0 && `(${selectedAnchors.size}/${candidateAnchors.length} selected)`}
        </span>
        {candidateAnchors.length === 0 ? (
          <p className="text-xs text-muted">
            This chain has no resolved clause citations
            {chain.project_id
              ? " — it will only be admissible via its project."
              : " and no project — admissibility will fail unless you cancel and attach this chain to a project."}
          </p>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {candidateAnchors.map((s) => {
              const key = anchorKey(s.document_id as string, s.clause_id as string);
              const selected = selectedAnchors.has(key);
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => toggleAnchor(key)}
                  aria-pressed={selected}
                  className={`clause-ref transition-opacity ${selected ? "" : "opacity-40"}`}
                >
                  {selected ? "✓ " : ""}
                  {s.document_id} Cl. {s.clause_id}
                </button>
              );
            })}
          </div>
        )}
      </div>

      <p className="text-xs text-muted">
        Project: {chain.project_id ? (project ? project.name : "…") : "None"}
      </p>

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={busy || drafting}
          className="bg-pine-900 text-cream rounded-lg px-4 py-1.5 text-sm font-medium hover:bg-pine-800 transition-colors disabled:opacity-60"
        >
          {busy ? "Saving…" : "Save as candidate decision"}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="text-sm text-muted hover:text-pine-800 transition-colors"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
