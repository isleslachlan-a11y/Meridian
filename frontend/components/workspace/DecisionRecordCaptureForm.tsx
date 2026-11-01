"use client";

import { useMemo, useState } from "react";
import { createDecisionRecord } from "@/lib/api";
import { extractResolvedAnchors } from "@/lib/citations";
import type { DecisionRecordDetail, ProjectRecord, SourceItem } from "@/lib/types";

// Styling conventions mirrored from DecisionCaptureForm.tsx (the OLDER,
// unrelated project-scoped decision-capture feature) for visual consistency
// -- not a shared component; see lib/types.ts's DecisionRecord* header
// comment for why these are deliberately separate features.
const fieldClasses =
  "border border-border rounded-lg px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40";

export default function DecisionRecordCaptureForm({
  project,
  userQuestion,
  answerText,
  sources,
  queryId,
  onCancel,
  onSaved,
}: {
  project: ProjectRecord;
  userQuestion: string;
  answerText: string;
  sources: SourceItem[];
  queryId: string;
  onCancel: () => void;
  onSaved: (record: DecisionRecordDetail) => void;
}) {
  const [question, setQuestion] = useState(userQuestion);
  const [decision, setDecision] = useState("");
  const [rationale, setRationale] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Computed once from the answer's own text/sources -- pre-filled, not a
  // picker. See extractResolvedAnchors()'s own docstring for exactly which
  // citations count as "resolved" here (ok OR no_position, never
  // not_in_sources).
  const anchors = useMemo(
    () => extractResolvedAnchors(answerText, sources),
    [answerText, sources],
  );

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!decision.trim() || !rationale.trim()) {
      setError("Decision and rationale are both required.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const record = await createDecisionRecord({
        project_id: project.id,
        question: question.trim(),
        decision: decision.trim(),
        rationale: rationale.trim(),
        source_kind: "chat_answer",
        source_ref: queryId,
        anchors,
      });
      onSaved(record);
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
      className="flex flex-col gap-3 border border-border rounded-lg bg-bone p-3"
    >
      <div className="flex flex-col gap-1">
        <label htmlFor="dr-question" className="text-xs font-medium text-muted">
          Question <span aria-hidden="true">*</span>
        </label>
        <textarea
          id="dr-question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          rows={2}
          required
          className={fieldClasses}
        />
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="dr-decision" className="text-xs font-medium text-muted">
          Decision <span aria-hidden="true">*</span>
        </label>
        <textarea
          id="dr-decision"
          value={decision}
          onChange={(e) => setDecision(e.target.value)}
          rows={2}
          placeholder="What was decided?"
          required
          className={fieldClasses}
        />
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="dr-rationale" className="text-xs font-medium text-muted">
          Rationale <span aria-hidden="true">*</span>
        </label>
        <textarea
          id="dr-rationale"
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          rows={3}
          placeholder="Why?"
          required
          className={fieldClasses}
        />
      </div>

      {/* Read-only -- these are pre-filled from the answer's own resolved
          citations, not user-toggleable, per this feature's own spec.
          Rendered via .clause-ref (this codebase's established monospace
          convention, JetBrains Mono -- IBM Plex Mono isn't part of this
          project's font stack, see app/layout.tsx's font imports), same
          bare usage DecisionsList.tsx already establishes for the older
          feature's own citation chips. No edition/standard_version shown
          here -- it isn't resolved yet at this point; the server pins it
          server-side on submit. DecisionRecordsList.tsx shows the real,
          pinned edition once this record exists. */}
      <div className="flex flex-col gap-1">
        <span className="text-xs font-medium text-muted">
          Clause anchors {anchors.length > 0 && `(${anchors.length})`}
        </span>
        {anchors.length === 0 ? (
          <p className="text-xs text-muted">
            No resolved citations in this answer -- this decision will only be admissible
            because it&rsquo;s attached to {project.name}.
          </p>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {anchors.map((a) => (
              <span key={`${a.document_id}::${a.clause_ref}`} className="clause-ref">
                {a.document_id} Cl. {a.clause_ref}
              </span>
            ))}
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={busy}
          className="bg-pine-900 text-cream rounded-lg px-4 py-1.5 text-sm font-medium hover:bg-pine-800 transition-colors disabled:opacity-60"
        >
          {busy ? "Saving…" : "Save as decision"}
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
