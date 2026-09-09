"use client";

import { useState } from "react";
import { addChainStep } from "@/lib/api";
import type { CalcStep } from "@/lib/types";

// Decision step authoring row -- narrative only, always precedent-tier
// (enforced server-side, both in the store function and by a DB CHECK
// constraint -- this form has no way to claim otherwise even if it tried).
export default function DecisionStepForm({
  chainId,
  ordinal,
  onAdded,
}: {
  chainId: string;
  ordinal: number;
  onAdded: (step: CalcStep) => void;
}) {
  const [narrative, setNarrative] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!narrative.trim()) {
      setError("Narrative is required");
      return;
    }
    setSubmitting(true);
    try {
      const step = await addChainStep(chainId, {
        ordinal,
        step_type: "decision",
        narrative: narrative.trim(),
      });
      onAdded(step as CalcStep);
      setNarrative("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <label className="flex flex-col gap-1 text-xs text-muted">
        Judgment / rationale *
        <textarea
          className="border border-border rounded-md px-3 py-2 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40 text-sm"
          rows={3}
          value={narrative}
          onChange={(e) => setNarrative(e.target.value)}
          placeholder="e.g. Adopted the simple-method result since all eligibility criteria were met."
        />
      </label>
      {error && <p className="text-error text-sm">{error}</p>}
      <button
        type="submit"
        disabled={submitting}
        className="self-start text-sm bg-pine-900 text-cream rounded-md px-4 py-1.5 hover:bg-pine-800 disabled:opacity-50 transition-colors"
      >
        {submitting ? "Adding…" : "Add decision step"}
      </button>
    </form>
  );
}
