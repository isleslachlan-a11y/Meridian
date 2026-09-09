"use client";

import { useState } from "react";
import { addChainStep } from "@/lib/api";
import type { CalcStep } from "@/lib/types";

// Input step authoring row. The clause reference is a CANDIDATE -- the
// server resolves it via rag.indexer.resolve_clause() and decides the
// trust tier; this form never asserts normative itself (hard constraint:
// no client-side trust decisions).
export default function InputStepForm({
  chainId,
  ordinal,
  onAdded,
}: {
  chainId: string;
  ordinal: number;
  onAdded: (step: CalcStep) => void;
}) {
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [clauseId, setClauseId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!value.trim()) {
      setError("Value is required");
      return;
    }
    setSubmitting(true);
    try {
      const step = await addChainStep(chainId, {
        ordinal,
        step_type: "input",
        value: value.trim(),
        unit: unit.trim() || null,
        document_id: documentId.trim() || null,
        clause_id: clauseId.trim() || null,
      });
      onAdded(step as CalcStep);
      setValue("");
      setUnit("");
      setDocumentId("");
      setClauseId("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass =
    "border border-border rounded-md px-3 py-2 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40 text-sm";

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1 text-xs text-muted">
          Value *
          <input className={inputClass} value={value} onChange={(e) => setValue(e.target.value)} placeholder="e.g. 40" />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Unit
          <input className={inputClass} value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="e.g. spaces" />
        </label>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1 text-xs text-muted">
          Document (optional — candidate clause reference)
          <input
            className={`${inputClass} font-mono`}
            value={documentId}
            onChange={(e) => setDocumentId(e.target.value)}
            placeholder="e.g. AS 1668.2-2012"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Clause
          <input
            className={`${inputClass} font-mono`}
            value={clauseId}
            onChange={(e) => setClauseId(e.target.value)}
            placeholder="e.g. 4.4.3"
          />
        </label>
      </div>
      <p className="text-xs text-muted">
        The clause reference above is a candidate — it will be resolved against the corpus on save.
        An unresolved reference is still saved, marked as unverified, never rejected.
      </p>
      {error && <p className="text-error text-sm">{error}</p>}
      <button
        type="submit"
        disabled={submitting}
        className="self-start text-sm bg-pine-900 text-cream rounded-md px-4 py-1.5 hover:bg-pine-800 disabled:opacity-50 transition-colors"
      >
        {submitting ? "Adding…" : "Add input step"}
      </button>
    </form>
  );
}
