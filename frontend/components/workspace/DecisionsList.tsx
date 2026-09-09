"use client";

import { useEffect, useState } from "react";
import { listDecisions } from "@/lib/api";
import type { DecisionRecord } from "@/lib/types";

// Project-scoped decision log + search (Prompt 29 D4 -- capture AND
// retrieval, per Lachlan's explicit choice to build both now). Search is
// plain substring matching over title/rationale on the backend
// (decisions_store.py) -- not a RAG capability, so it stays fast and
// dependency-free even with no decisions yet.
export default function DecisionsList({ projectId, refreshKey }: { projectId: string; refreshKey: number }) {
  const [decisions, setDecisions] = useState<DecisionRecord[] | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    listDecisions(projectId, query)
      .then(setDecisions)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [projectId, query, refreshKey]);

  return (
    <div className="flex flex-col gap-3">
      <h3 className="text-xs uppercase tracking-wide text-muted font-medium">Decisions</h3>
      <input
        type="text"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Search decisions…"
        className="border border-border rounded-lg px-3 py-1.5 bg-cream text-sm focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40"
      />
      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}
      {decisions === null && !error && <p className="text-sm text-muted">Loading…</p>}
      {decisions !== null && decisions.length === 0 && (
        <p className="text-sm text-muted">
          {query ? "No decisions match that search." : "No decisions captured yet for this project."}
        </p>
      )}
      <ul className="flex flex-col gap-2">
        {(decisions ?? []).map((d) => (
          <li key={d.id} className="border border-border rounded-lg p-2.5 bg-cream text-sm">
            <p className="font-medium text-ink">{d.title}</p>
            <p className="text-muted text-xs mt-1 whitespace-pre-wrap">{d.rationale}</p>
            {d.citations.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mt-2">
                {d.citations.map((c) => (
                  <span key={c} className="clause-ref">
                    {c}
                  </span>
                ))}
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
