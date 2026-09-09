"use client";

import { useState } from "react";
import { updateProject } from "@/lib/api";
import type { ProjectRecord } from "@/lib/types";

const DISCIPLINES = ["hydraulic", "mechanical", "both"];
const JURISDICTIONS = ["QLD", "NSW", "VIC", "SA", "WA", "TAS", "NT", "ACT"];
const BUILDING_CLASSIFICATIONS = [
  "1a", "1b", "2", "3", "4", "5", "6", "7a", "7b", "8", "9a", "9b", "9c", "10a", "10b", "10c",
];

const fieldClasses =
  "border border-border rounded-lg px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40";

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3 text-sm">
      <dt className="text-muted">{label}</dt>
      <dd className="text-ink text-right">{value || "Not specified"}</dd>
    </div>
  );
}

// Engineering-context Edit/Save -- never auto-save, same UX discipline as
// calculator cards (hard constraint #4 is about calc cards specifically,
// but jurisdiction/class/location feed the same downstream calculators, so
// an accidental mid-edit save here would be just as costly).
export default function ProjectContextForm({ project }: { project: ProjectRecord }) {
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [current, setCurrent] = useState(project);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  function startEdit() {
    setValues({
      client: current.client,
      discipline: current.discipline,
      jurisdiction: current.jurisdiction,
      building_classification: current.building_classification,
      location: current.location,
      notes: current.notes,
    });
    setError("");
    setEditing(true);
  }

  function set(name: string, value: string) {
    setValues((v) => ({ ...v, [name]: value }));
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const updated = await updateProject(current.id, values);
      setCurrent(updated);
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  }

  if (!editing) {
    return (
      <div className="flex flex-col gap-3">
        <dl className="flex flex-col gap-1.5">
          <Row label="Client" value={current.client} />
          <Row label="Discipline" value={current.discipline} />
          <Row label="Jurisdiction" value={current.jurisdiction} />
          <Row
            label="Building class"
            value={current.building_classification ? `Class ${current.building_classification}` : ""}
          />
          <Row label="Location" value={current.location} />
        </dl>
        {current.notes && <p className="text-sm text-muted whitespace-pre-wrap">{current.notes}</p>}
        <button
          type="button"
          onClick={startEdit}
          className="self-start text-sm underline text-pine-800 hover:text-pine-700"
        >
          Edit context
        </button>
      </div>
    );
  }

  return (
    <form onSubmit={handleSave} className="flex flex-col gap-3" aria-busy={saving}>
      <div className="flex flex-col gap-1">
        <label htmlFor="ctx-client" className="text-xs font-medium text-muted">Client</label>
        <input
          id="ctx-client"
          value={values.client ?? ""}
          onChange={(e) => set("client", e.target.value)}
          className={fieldClasses}
        />
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="ctx-discipline" className="text-xs font-medium text-muted">Discipline</label>
          <select
            id="ctx-discipline"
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
          <label htmlFor="ctx-jurisdiction" className="text-xs font-medium text-muted">Jurisdiction</label>
          <select
            id="ctx-jurisdiction"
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

      <div className="grid grid-cols-2 gap-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="ctx-class" className="text-xs font-medium text-muted">Building class</label>
          <select
            id="ctx-class"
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
          <label htmlFor="ctx-location" className="text-xs font-medium text-muted">Location</label>
          <input
            id="ctx-location"
            value={values.location ?? ""}
            onChange={(e) => set("location", e.target.value)}
            className={fieldClasses}
          />
        </div>
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="ctx-notes" className="text-xs font-medium text-muted">Notes</label>
        <textarea
          id="ctx-notes"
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

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={saving}
          className="bg-pine-900 text-cream rounded-lg px-4 py-1.5 text-sm font-medium hover:bg-pine-800 transition-colors disabled:opacity-60"
        >
          {saving ? "Saving…" : "Save"}
        </button>
        <button
          type="button"
          onClick={() => setEditing(false)}
          className="text-sm text-muted hover:text-pine-800 transition-colors"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
