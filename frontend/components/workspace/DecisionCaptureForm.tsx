"use client";

import { useState } from "react";
import { createDecision } from "@/lib/api";
import type { DecisionRecord } from "@/lib/types";

const fieldClasses =
  "border border-border rounded-lg px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40";

// Decision-capture form (Prompt 29 Phase 3, D4) -- tags a non-obvious
// engineering call with rationale, scoped to the project. Citations are
// offered from this answer's own sources panel so a captured decision can
// point back at the clauses that informed it, but they're optional --
// capturing a decision must not be blocked on a citation existing.
export default function DecisionCaptureForm({
  projectId,
  queryId,
  defaultTitle,
  availableCitations,
  onSaved,
  onCancel,
}: {
  projectId: string;
  queryId?: string;
  defaultTitle: string;
  availableCitations: string[];
  onSaved: (decision: DecisionRecord) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState(defaultTitle);
  const [rationale, setRationale] = useState("");
  const [selectedCitations, setSelectedCitations] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function toggleCitation(c: string) {
    setSelectedCitations((prev) => (prev.includes(c) ? prev.filter((x) => x !== c) : [...prev, c]));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !rationale.trim()) {
      setError("Title and rationale are both required.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const decision = await createDecision(projectId, {
        title: title.trim(),
        rationale: rationale.trim(),
        query_id: queryId,
        citations: selectedCitations,
      });
      onSaved(decision);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3 border border-border rounded-lg bg-bone p-3" aria-busy={busy}>
      <div className="flex flex-col gap-1">
        <label htmlFor="decision-title" className="text-xs font-medium text-muted">Title</label>
        <input
          id="decision-title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className={fieldClasses}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="decision-rationale" className="text-xs font-medium text-muted">
          Rationale <span aria-hidden="true">*</span>
        </label>
        <textarea
          id="decision-rationale"
          rows={3}
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          placeholder="Why this call, what was considered, what governs it..."
          className={fieldClasses}
        />
      </div>
      {availableCitations.length > 0 && (
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted">Citations from this answer</span>
          <div className="flex flex-wrap gap-2">
            {availableCitations.map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={selectedCitations.includes(c)}
                onClick={() => toggleCitation(c)}
                className={`clause-ref ${
                  selectedCitations.includes(c) ? "bg-pine-900 text-cream border-pine-900" : ""
                }`}
              >
                {c}
              </button>
            ))}
          </div>
        </div>
      )}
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
          {busy ? "Saving…" : "Save decision"}
        </button>
        <button type="button" onClick={onCancel} className="text-sm text-muted hover:text-pine-800 transition-colors">
          Cancel
        </button>
      </div>
    </form>
  );
}
