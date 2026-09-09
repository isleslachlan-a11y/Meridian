"use client";

import { useEffect, useMemo, useState } from "react";
import { listPrecedents } from "@/lib/api";
import type { PrecedentRecord } from "@/lib/types";
import { ClauseRefChips, DemoBadge, SupersededBadge, SupersededNotice } from "@/components/precedents/PrecedentBadges";
import PrecedentForm from "@/components/precedents/PrecedentForm";

// Standalone Firm Precedent Register view (demo-tier). Deliberately built
// self-contained -- its own page, its own data fetching -- not inside any
// broader Next.js "knowledge base" shell, so it can fold into the migrated
// Knowledge Hub later without rework. See CLAUDE.md's "Firm Precedent
// Register" section.
export default function PrecedentsPage() {
  const [q, setQ] = useState("");
  const [buildingType, setBuildingType] = useState("");
  const [jurisdiction, setJurisdiction] = useState("");
  const [results, setResults] = useState<PrecedentRecord[] | null>(null);
  const [allForFilters, setAllForFilters] = useState<PrecedentRecord[] | null>(null);
  const [error, setError] = useState("");
  const [isSearching, setIsSearching] = useState(false);
  const [showForm, setShowForm] = useState(false);

  // Loaded once, unfiltered -- purely to populate the building_type/
  // jurisdiction dropdown options, so they don't shrink to nothing once a
  // filter narrows the visible result set.
  useEffect(() => {
    listPrecedents({ limit: 200 })
      .then(setAllForFilters)
      .catch(() => setAllForFilters([]));
  }, []);

  const buildingTypeOptions = useMemo(
    () => Array.from(new Set((allForFilters ?? []).map((p) => p.building_type))).sort(),
    [allForFilters],
  );
  const jurisdictionOptions = useMemo(
    () => Array.from(new Set((allForFilters ?? []).map((p) => p.jurisdiction))).sort(),
    [allForFilters],
  );

  useEffect(() => {
    const handle = setTimeout(() => {
      setError("");
      setIsSearching(true);
      listPrecedents({
        q: q.trim() || undefined,
        building_type: buildingType || undefined,
        jurisdiction: jurisdiction || undefined,
        limit: 100,
      })
        .then(setResults)
        .catch((err) => setError(err instanceof Error ? err.message : String(err)))
        .finally(() => setIsSearching(false));
    }, 250);
    return () => clearTimeout(handle);
  }, [q, buildingType, jurisdiction]);

  function handleCreated(record: PrecedentRecord) {
    setResults((prev) => (prev ? [record, ...prev] : [record]));
    setAllForFilters((prev) => (prev ? [record, ...prev] : [record]));
    setShowForm(false);
  }

  return (
    <div className="mx-auto max-w-4xl w-full px-4 sm:px-6 py-8 flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-semibold text-pine-900">Firm Precedent Register</h1>
          <p className="text-sm text-muted mt-1">
            Past engineering decisions the firm has made — demo-tier example data, informational only,
            never a substitute for a verified standards citation.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowForm((prev) => !prev)}
          className="text-sm bg-pine-900 text-cream rounded-md px-4 py-2 hover:bg-pine-800 transition-colors shrink-0"
        >
          {showForm ? "Close" : "+ New Decision"}
        </button>
      </div>

      {showForm && <PrecedentForm onCreated={handleCreated} onCancel={() => setShowForm(false)} />}

      <input
        type="text"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search by project, decision, or rationale…"
        className="border border-border rounded-lg px-4 py-2.5 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40"
      />

      <div className="flex flex-wrap gap-3">
        <select
          value={buildingType}
          onChange={(e) => setBuildingType(e.target.value)}
          className="border border-border rounded-md px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700"
        >
          <option value="">All building types</option>
          {buildingTypeOptions.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
        <select
          value={jurisdiction}
          onChange={(e) => setJurisdiction(e.target.value)}
          className="border border-border rounded-md px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700"
        >
          <option value="">All jurisdictions</option>
          {jurisdictionOptions.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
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
            {isSearching ? "Updating…" : `${results.length} result${results.length === 1 ? "" : "s"}`}
          </p>
          {results.length === 0 ? (
            <p className="text-sm text-muted">
              No decisions match this search. Try a different term or clear the filters.
            </p>
          ) : (
            <div className={`flex flex-col gap-3 transition-opacity ${isSearching ? "opacity-50" : "opacity-100"}`}>
              {results.map((p) => (
                <div
                  key={p.id}
                  className={`border rounded-lg p-4 flex flex-col gap-2 ${
                    p.superseded_by ? "border-rule bg-surface-recessed" : "border-dashed border-precedent bg-precedent-subtle/40"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-medium text-text-primary">
                        {p.project_name}
                        <span className="text-text-muted font-normal"> — {p.building_type}, {p.jurisdiction}</span>
                      </p>
                      <p className="text-xs text-text-muted mt-0.5">{p.decision_date} · {p.author}</p>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      {p.superseded_by ? <SupersededBadge /> : <DemoBadge />}
                    </div>
                  </div>

                  <SupersededNotice precedent={p} />

                  <p className="text-sm text-text-primary">{p.decision_statement}</p>
                  <p className="text-xs text-text-muted">{p.rationale}</p>
                  {p.equipment_spec && (
                    <p className="text-xs text-text-muted italic">{p.equipment_spec}</p>
                  )}
                  <ClauseRefChips clauseRefs={p.clause_refs} />
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
