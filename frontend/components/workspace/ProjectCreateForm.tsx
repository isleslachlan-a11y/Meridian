"use client";

import { useState } from "react";
import { createProject } from "@/lib/api";
import type { ProjectRecord } from "@/lib/types";

const DISCIPLINES = ["hydraulic", "mechanical", "both"];
const JURISDICTIONS = ["QLD", "NSW", "VIC", "SA", "WA", "TAS", "NT", "ACT"];
const BUILDING_CLASSIFICATIONS = [
  "1a", "1b", "2", "3", "4", "5", "6", "7a", "7b", "8", "9a", "9b", "9c", "10a", "10b", "10c",
];

const fieldClasses =
  "border border-border rounded-lg px-3 py-2.5 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40";

// Project creation, scoped to Workspace (Prompt 29 Phase 1). Every
// conversation/calc/decision downstream references project_id, so this is
// the entry point into project-scoped engineering context (D2).
export default function ProjectCreateForm({
  onCreated,
  onCancel,
}: {
  onCreated: (project: ProjectRecord) => void;
  onCancel?: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({ discipline: "both" });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!values.name?.trim()) {
      setError("Project name is required.");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const project = await createProject({
        name: values.name.trim(),
        client: values.client ?? "",
        discipline: values.discipline ?? "both",
        jurisdiction: values.jurisdiction ?? "",
        building_classification: values.building_classification ?? "",
        location: values.location ?? "",
        notes: values.notes ?? "",
      });
      onCreated(project);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setSubmitting(false);
    }
  }

  function set(name: string, value: string) {
    setValues((v) => ({ ...v, [name]: value }));
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-4" aria-busy={submitting}>
      <div className="flex flex-col gap-1">
        <label htmlFor="name" className="text-sm font-medium text-ink">
          Project name <span className="text-muted" aria-hidden="true">*</span>
        </label>
        <input
          id="name"
          required
          value={values.name ?? ""}
          onChange={(e) => set("name", e.target.value)}
          className={fieldClasses}
        />
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="client" className="text-sm font-medium text-ink">Client</label>
        <input
          id="client"
          value={values.client ?? ""}
          onChange={(e) => set("client", e.target.value)}
          className={fieldClasses}
        />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1">
          <label htmlFor="discipline" className="text-sm font-medium text-ink">Discipline</label>
          <select
            id="discipline"
            value={values.discipline ?? "both"}
            onChange={(e) => set("discipline", e.target.value)}
            className={fieldClasses}
          >
            {DISCIPLINES.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="jurisdiction" className="text-sm font-medium text-ink">Jurisdiction</label>
          <select
            id="jurisdiction"
            value={values.jurisdiction ?? ""}
            onChange={(e) => set("jurisdiction", e.target.value)}
            className={fieldClasses}
          >
            <option value="">Not specified</option>
            {JURISDICTIONS.map((j) => (
              <option key={j} value={j}>{j}</option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1">
          <label htmlFor="building_classification" className="text-sm font-medium text-ink">
            Building class
          </label>
          <select
            id="building_classification"
            value={values.building_classification ?? ""}
            onChange={(e) => set("building_classification", e.target.value)}
            className={fieldClasses}
          >
            <option value="">Not specified</option>
            {BUILDING_CLASSIFICATIONS.map((c) => (
              <option key={c} value={c}>Class {c}</option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="location" className="text-sm font-medium text-ink">Location</label>
          <input
            id="location"
            placeholder="e.g. Brisbane, QLD"
            value={values.location ?? ""}
            onChange={(e) => set("location", e.target.value)}
            className={fieldClasses}
          />
        </div>
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="notes" className="text-sm font-medium text-ink">Notes</label>
        <textarea
          id="notes"
          rows={3}
          value={values.notes ?? ""}
          onChange={(e) => set("notes", e.target.value)}
          className={fieldClasses}
        />
      </div>

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      <div className="flex gap-3 mt-1">
        <button
          type="submit"
          disabled={submitting}
          className="bg-pine-900 text-cream rounded-lg px-5 py-2.5 font-medium hover:bg-pine-800 transition-colors disabled:opacity-60"
        >
          {submitting ? "Creating…" : "Create project"}
        </button>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="text-sm text-muted hover:text-pine-800 transition-colors"
          >
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
