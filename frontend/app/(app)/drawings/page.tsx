"use client";

import { useEffect, useState } from "react";
import { searchDrawings } from "@/lib/api";
import type { DrawingDiscipline, DrawingRecord, DrawingTier } from "@/lib/types";
import DrawingCard from "@/components/drawings/DrawingCard";
import DrawingDetail from "@/components/drawings/DrawingDetail";

type TierFilter = DrawingTier | "all";
type DisciplineFilter = DrawingDiscipline | "all";

const TIER_OPTIONS: { value: TierFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "standard_detail", label: "Standard details" },
  { value: "project_precedent", label: "Project precedent" },
];

const DISCIPLINE_OPTIONS: { value: DisciplineFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "hydraulic", label: "Hydraulic" },
  { value: "mechanical", label: "Mechanical" },
];

// Standalone Drawing Library (Drawing Library Phase C) -- a searchable
// database view, separate from the chat/Workspace surfaces. Metadata search
// only (backend/app/drawings_store.py uses Postgres FTS, no embeddings).
export default function DrawingsPage() {
  const [q, setQ] = useState("");
  const [tier, setTier] = useState<TierFilter>("all");
  const [discipline, setDiscipline] = useState<DisciplineFilter>("all");
  const [results, setResults] = useState<DrawingRecord[] | null>(null);
  const [selected, setSelected] = useState<DrawingRecord | null>(null);
  const [error, setError] = useState("");
  // Separate from `results === null` (first load): true while a search is
  // in flight for an ALREADY-populated results set, so a refilter/retype
  // shows a visible "Updating…" state instead of silently leaving stale
  // cards on screen with no indication a new search is running (auth token
  // refresh + Postgres round-trip can take a few seconds, not just the
  // 250ms debounce -- confirmed while verifying this page live).
  const [isSearching, setIsSearching] = useState(false);

  useEffect(() => {
    const handle = setTimeout(() => {
      setError("");
      setIsSearching(true);
      searchDrawings({
        q: q.trim() || undefined,
        tier: tier === "all" ? undefined : tier,
        discipline: discipline === "all" ? undefined : discipline,
      })
        .then((rows) => {
          setResults(rows);
          // Drop the detail panel if its drawing fell out of the new result set.
          setSelected((prev) => (prev && rows.some((r) => r.id === prev.id) ? prev : null));
        })
        .catch((err) => setError(err instanceof Error ? err.message : String(err)))
        .finally(() => setIsSearching(false));
    }, 250);
    return () => clearTimeout(handle);
  }, [q, tier, discipline]);

  return (
    <div className="flex flex-col lg:flex-row flex-1 min-w-0">
      <div className="flex-1 mx-auto max-w-5xl w-full px-4 sm:px-6 py-8 flex flex-col gap-5 min-w-0">
        <div>
          <h1 className="font-display text-2xl font-semibold text-pine-900">Drawing Library</h1>
          <p className="text-sm text-muted mt-1">
            Search the firm&apos;s standard details and past-project drawings by title, drawing
            number, engineer, project, or referenced standard.
          </p>
        </div>

        <input
          type="text"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search by drawing no. / title / project / engineer / standard…"
          className="border border-border rounded-lg px-4 py-2.5 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40"
        />

        <div className="flex flex-wrap gap-4">
          <div className="flex gap-1 rounded-lg border border-border p-1 bg-bone">
            {TIER_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setTier(opt.value)}
                className={`px-3 py-1.5 rounded-md text-sm transition-colors ${
                  tier === opt.value ? "bg-pine-900 text-cream" : "text-ink hover:bg-cream"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap gap-2">
            {DISCIPLINE_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setDiscipline(opt.value)}
                className={`px-3 py-1.5 rounded-full text-sm border transition-colors ${
                  discipline === opt.value
                    ? "bg-pine-900 text-cream border-pine-900"
                    : "border-border text-ink hover:border-pine-700"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {error && (
          <p role="alert" className="text-error text-sm">
            {error}
          </p>
        )}

        {results === null && !error && <p className="text-sm text-muted">Loading…</p>}

        {results !== null && (
          <>
            <p className="text-xs uppercase tracking-wide text-muted">
              {isSearching
                ? "Updating…"
                : `${results.length} result${results.length === 1 ? "" : "s"}`}
            </p>
            {results.length === 0 ? (
              <p className="text-sm text-muted">
                No drawings match this search. Try a different term or clear the filters.
              </p>
            ) : (
              <div
                className={`grid grid-cols-1 sm:grid-cols-2 gap-4 transition-opacity ${
                  isSearching ? "opacity-50" : "opacity-100"
                }`}
              >
                {results.map((drawing) => (
                  <DrawingCard
                    key={drawing.id}
                    drawing={drawing}
                    selected={selected?.id === drawing.id}
                    onSelect={setSelected}
                  />
                ))}
              </div>
            )}
          </>
        )}
      </div>

      <aside className="w-full lg:w-96 lg:shrink-0 border-t lg:border-t-0 lg:border-l border-border p-4">
        {selected ? (
          <DrawingDetail drawing={selected} />
        ) : (
          <p className="text-sm text-muted">Select a drawing to see its title block and references.</p>
        )}
      </aside>
    </div>
  );
}
