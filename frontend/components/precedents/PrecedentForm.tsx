"use client";

import { useState } from "react";
import { createPrecedent } from "@/lib/api";
import type { PrecedentRecord } from "@/lib/types";

// Manual entry ("New Decision") for the Firm Precedent Register. Create +
// read only -- no edit/delete UI in this prompt. Server always forces
// status='demo' regardless of what's submitted here (see
// backend/app/precedent_store.py) -- this form never offers a status field
// at all, so there's nothing client-side that could suggest otherwise.
const CLAUSE_REF_RE = /^[^:]+::[^:]+$/;

interface FormState {
  project_name: string;
  building_type: string;
  jurisdiction: string;
  decision_date: string;
  clause_refs: string; // free text, comma-separated -- split on submit
  decision_statement: string;
  rationale: string;
  equipment_spec: string;
  author: string;
}

const EMPTY: FormState = {
  project_name: "",
  building_type: "",
  jurisdiction: "",
  decision_date: "",
  clause_refs: "",
  decision_statement: "",
  rationale: "",
  equipment_spec: "",
  author: "",
};

const REQUIRED_FIELDS: (keyof FormState)[] = [
  "project_name", "building_type", "jurisdiction", "decision_date",
  "decision_statement", "rationale", "author",
];

export default function PrecedentForm({
  onCreated,
  onCancel,
}: {
  onCreated: (record: PrecedentRecord) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<FormState>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function set<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    const missing = REQUIRED_FIELDS.filter((f) => !form[f].trim());
    if (missing.length > 0) {
      setError(`Required: ${missing.join(", ")}`);
      return;
    }

    const clauseRefs = form.clause_refs
      .split(",")
      .map((r) => r.trim())
      .filter(Boolean);
    const badRef = clauseRefs.find((r) => !CLAUSE_REF_RE.test(r));
    if (badRef) {
      setError(`"${badRef}" must be in "document_id::clause_id" format, e.g. "AS 1668.2-2012::4.4.3"`);
      return;
    }

    setSubmitting(true);
    try {
      const record = await createPrecedent({
        project_name: form.project_name.trim(),
        building_type: form.building_type.trim(),
        jurisdiction: form.jurisdiction.trim(),
        decision_date: form.decision_date,
        clause_refs: clauseRefs,
        decision_statement: form.decision_statement.trim(),
        rationale: form.rationale.trim(),
        equipment_spec: form.equipment_spec.trim() || null,
        author: form.author.trim(),
      });
      onCreated(record);
      setForm(EMPTY);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass =
    "border border-border rounded-md px-3 py-2 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40 text-sm";

  return (
    <form
      onSubmit={handleSubmit}
      className="border border-border rounded-lg p-4 flex flex-col gap-3 bg-bone"
    >
      <h2 className="text-sm font-semibold text-pine-900">New Decision</h2>
      <p className="text-xs text-muted -mt-2">
        Manual entries are always recorded as demo/unverified — there is no verification workflow yet.
      </p>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label className="flex flex-col gap-1 text-xs text-muted">
          Project name *
          <input
            className={inputClass}
            value={form.project_name}
            onChange={(e) => set("project_name", e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Building type *
          <input
            className={inputClass}
            value={form.building_type}
            onChange={(e) => set("building_type", e.target.value)}
            placeholder="e.g. Health Care"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Jurisdiction *
          <input
            className={inputClass}
            value={form.jurisdiction}
            onChange={(e) => set("jurisdiction", e.target.value)}
            placeholder="e.g. NSW"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Decision date *
          <input
            type="date"
            className={inputClass}
            value={form.decision_date}
            onChange={(e) => set("decision_date", e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
          Clause refs (comma-separated, &quot;document_id::clause_id&quot;)
          <input
            className={`${inputClass} font-mono`}
            value={form.clause_refs}
            onChange={(e) => set("clause_refs", e.target.value)}
            placeholder="AS 1668.2-2012::4.4.3, AS/NZS 3500.4:2021::1.11.1"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
          Decision statement *
          <textarea
            className={inputClass}
            rows={2}
            value={form.decision_statement}
            onChange={(e) => set("decision_statement", e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
          Rationale *
          <textarea
            className={inputClass}
            rows={2}
            value={form.rationale}
            onChange={(e) => set("rationale", e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
          Equipment spec (optional)
          <input
            className={inputClass}
            value={form.equipment_spec}
            onChange={(e) => set("equipment_spec", e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Author *
          <input
            className={inputClass}
            value={form.author}
            onChange={(e) => set("author", e.target.value)}
          />
        </label>
      </div>

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      <div className="flex gap-2 justify-end mt-1">
        <button
          type="button"
          onClick={onCancel}
          className="text-sm text-muted hover:text-ink transition-colors px-3 py-1.5"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={submitting}
          className="text-sm bg-pine-900 text-cream rounded-md px-4 py-1.5 hover:bg-pine-800 disabled:opacity-50 transition-colors"
        >
          {submitting ? "Saving…" : "Save decision"}
        </button>
      </div>
    </form>
  );
}
