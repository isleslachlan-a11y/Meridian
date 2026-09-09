"use client";

/**
 * ExtractionCard — confirmation quiz for the calc_imperative route.
 *
 * Renders a form of all extracted calculator inputs, grouped by source:
 *   stated    (green)  — confirmed from user's words, no action needed
 *   default   (amber)  — from the function signature; user must acknowledge
 *   missing   (red)    — required but not stated; user must provide a value
 *   ambiguous (orange) — extraction failed; user must rephrase
 *
 * The Run button is disabled until:
 *   - every missing REQUIRED field has a non-empty value
 *   - every needs_confirmation field has been acknowledged
 *   - there are no ambiguous fields
 *
 * On Run → POST /calculators/execute (server normalises, never client-side).
 * On success → result replaces the form view.
 *
 * Hard constraints (never violate):
 *   - DO NOT compute, convert units, or fabricate values in the client.
 *   - DO NOT enable Run until all gates pass.
 *   - DO NOT auto-run execute.
 */

import { useState } from "react";
import { executeCalculator } from "@/lib/api";
import type { CalcExtractionResult, CalcFieldResult } from "@/lib/types";
import ResultDisplay from "../ResultDisplay";

// ── Field value types ──────────────────────────────────────────────────────────

type DimensionalValue = { value: string; unit: string };
type FieldFormValue =
  | { kind: "dimensional"; value: string; unit: string }
  | { kind: "scalar"; value: string }
  | { kind: "bool"; value: boolean }
  | { kind: "enum"; value: string }
  | { kind: "complex"; value: unknown }; // zones / fixture_counts — read-only

function formatLabel(name: string): string {
  return name
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

// Determine field kind from ParamSpec guidance
function fieldKind(f: CalcFieldResult): FieldFormValue["kind"] {
  if (f.python_type === "bool") return "bool";
  if (f.python_type === "list" || f.python_type === "dict") return "complex";
  if (f.allowed_values !== null && f.allowed_values !== undefined) return "enum";
  if (f.unit_options.length > 0 && f.target_unit) return "dimensional";
  return "scalar";
}

// Initialise per-field form value from extraction provenance
function initFieldValue(f: CalcFieldResult): FieldFormValue {
  const kind = fieldKind(f);
  if (kind === "bool") {
    return { kind: "bool", value: Boolean(f.value) };
  }
  if (kind === "complex") {
    return { kind: "complex", value: f.value };
  }
  if (kind === "enum") {
    return { kind: "enum", value: typeof f.value === "string" ? f.value : "" };
  }
  if (kind === "dimensional") {
    // Stated dimensional: f.value is {value, unit} object
    if (f.source === "stated" && typeof f.value === "object" && f.value !== null) {
      const v = f.value as { value?: unknown; unit?: string };
      return {
        kind: "dimensional",
        value: v.value !== undefined && v.value !== null ? String(v.value) : "",
        unit: v.unit ?? f.target_unit ?? "",
      };
    }
    // Default: f.value is the scalar already in target unit; f.unit is target unit
    return {
      kind: "dimensional",
      value: f.value !== null && f.value !== undefined ? String(f.value) : "",
      unit: f.unit ?? f.target_unit ?? "",
    };
  }
  // Scalar
  return {
    kind: "scalar",
    value: f.value !== null && f.value !== undefined ? String(f.value) : "",
  };
}

// Build the inputs dict for POST /calculators/execute
function buildExecuteInputs(
  fields: CalcFieldResult[],
  formValues: Record<string, FieldFormValue>,
): Record<string, unknown> {
  const inputs: Record<string, unknown> = {};
  for (const f of fields) {
    const fv = formValues[f.name];
    if (!fv) {
      // Fall back to extraction value when no form override
      if (f.value !== null && f.value !== undefined) inputs[f.name] = f.value;
      continue;
    }
    switch (fv.kind) {
      case "bool":
        inputs[f.name] = fv.value;
        break;
      case "complex":
        if (fv.value !== null && fv.value !== undefined) inputs[f.name] = fv.value;
        break;
      case "enum":
        if (fv.value) inputs[f.name] = fv.value;
        break;
      case "scalar": {
        const n = parseFloat(fv.value);
        if (fv.value && !isNaN(n)) {
          inputs[f.name] = f.python_type === "int" ? Math.round(n) : n;
        }
        break;
      }
      case "dimensional": {
        const n = parseFloat(fv.value);
        if (fv.value && fv.unit && !isNaN(n)) {
          inputs[f.name] = { value: n, unit: fv.unit };
        }
        break;
      }
    }
  }
  return inputs;
}

// Readiness gate — Run is only enabled when all conditions are met
function isReady(
  extraction: CalcExtractionResult,
  formValues: Record<string, FieldFormValue>,
  acknowledged: ReadonlySet<string>,
): boolean {
  if (extraction.ambiguous.length > 0) return false;

  for (const f of extraction.fields) {
    const fv = formValues[f.name];
    if (!fv) continue;

    // Required missing fields must be filled
    if (f.required && f.source === "missing") {
      if (fv.kind === "bool") continue; // bool always has a value
      if (fv.kind === "complex") continue; // complex can't be filled in the card
      if (fv.kind === "dimensional" && !fv.value) return false;
      if (fv.kind === "scalar" && !fv.value) return false;
      if (fv.kind === "enum" && !fv.value) return false;
    }

    // needs_confirmation (default / non-stated) fields must be acknowledged
    if (f.needs_confirmation && f.source !== "missing" && !acknowledged.has(f.name)) {
      return false;
    }
  }
  return true;
}

// ── Sub-components ─────────────────────────────────────────────────────────────

// Field-provenance axis (--field-*) -- a single token per state, not a
// base/subtle/ink triple like the trust-tier or citation-resolution axes.
// Fill/border are derived from that one token via Tailwind opacity
// modifiers (same pattern already used for --color-precedent-subtle/60
// elsewhere) rather than inventing extra tokens.
function SourceBadge({ source }: { source: CalcFieldResult["source"] }) {
  const styles: Record<string, string> = {
    stated: "bg-field-stated/10 text-field-stated border-field-stated/40",
    default: "bg-field-default/10 text-field-default border-field-default/40",
    missing: "bg-field-missing/10 text-field-missing border-field-missing/40",
  };
  const labels: Record<string, string> = {
    stated: "stated",
    default: "default",
    missing: "required",
  };
  return (
    <span
      className={`text-[10px] font-medium uppercase tracking-wide border rounded px-1.5 py-0.5 ${styles[source] ?? ""}`}
    >
      {labels[source] ?? source}
    </span>
  );
}

function FieldInput({
  field,
  formValue,
  onChange,
}: {
  field: CalcFieldResult;
  formValue: FieldFormValue;
  onChange: (name: string, next: FieldFormValue) => void;
}) {
  const disabled = field.source === "stated" || formValue.kind === "complex";
  const cls =
    "border border-border rounded px-2 py-1 text-sm bg-cream focus:outline-none focus:border-pine-700 focus:ring-1 focus:ring-pine-700/40 disabled:opacity-60 font-mono";

  if (formValue.kind === "bool") {
    return (
      <input
        type="checkbox"
        checked={formValue.value}
        disabled={disabled}
        onChange={(e) => onChange(field.name, { kind: "bool", value: e.target.checked })}
        className="h-4 w-4 rounded border-border text-pine-700 focus:ring-pine-700/40"
      />
    );
  }

  if (formValue.kind === "complex") {
    // zones / fixture_counts — read-only summary
    const label = Array.isArray(formValue.value)
      ? `${(formValue.value as unknown[]).length} zone(s) — defined above`
      : typeof formValue.value === "object" && formValue.value !== null
        ? `${Object.keys(formValue.value as object).length} fixture type(s)`
        : "—";
    return <span className="text-sm text-muted italic">{label}</span>;
  }

  if (formValue.kind === "enum" && field.allowed_values) {
    return (
      <select
        value={formValue.value}
        disabled={disabled}
        onChange={(e) => onChange(field.name, { kind: "enum", value: e.target.value })}
        className={`${cls} pr-6`}
      >
        {!formValue.value && <option value="">— select —</option>}
        {field.allowed_values.map((v) => (
          <option key={v} value={v}>{v}</option>
        ))}
      </select>
    );
  }

  if (formValue.kind === "dimensional") {
    return (
      <div className="flex gap-1.5 items-center">
        <input
          type="number"
          value={formValue.value}
          disabled={disabled}
          step="any"
          min={field.min_value ?? undefined}
          max={field.max_value ?? undefined}
          onChange={(e) =>
            onChange(field.name, { ...formValue, value: e.target.value } as FieldFormValue)
          }
          className={`${cls} w-28`}
          placeholder="value"
        />
        {field.unit_options.length > 1 && !disabled ? (
          <select
            value={(formValue as DimensionalValue).unit}
            onChange={(e) =>
              onChange(field.name, { ...formValue, unit: e.target.value } as FieldFormValue)
            }
            className={`${cls} pr-5`}
          >
            {field.unit_options.map((u) => (
              <option key={u} value={u}>{u}</option>
            ))}
          </select>
        ) : (
          <span className="text-sm text-muted">{(formValue as DimensionalValue).unit}</span>
        )}
      </div>
    );
  }

  // Scalar
  return (
    <input
      type={field.python_type === "int" || field.python_type === "float" ? "number" : "text"}
      value={(formValue as { value: string }).value}
      disabled={disabled}
      step={field.python_type === "int" ? "1" : "any"}
      min={field.min_value ?? undefined}
      max={field.max_value ?? undefined}
      onChange={(e) => onChange(field.name, { kind: "scalar", value: e.target.value })}
      className={`${cls} w-40`}
      placeholder="value"
    />
  );
}

// ── Main component ─────────────────────────────────────────────────────────────

export default function ExtractionCard({
  extraction,
}: {
  extraction: CalcExtractionResult;
}) {
  const [formValues, setFormValues] = useState<Record<string, FieldFormValue>>(
    () => Object.fromEntries(extraction.fields.map((f) => [f.name, initFieldValue(f)])),
  );
  const [acknowledged, setAcknowledged] = useState<Set<string>>(new Set());
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);

  function handleFieldChange(name: string, next: FieldFormValue) {
    setFormValues((prev) => ({ ...prev, [name]: next }));
  }

  function toggleAck(name: string) {
    setAcknowledged((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  async function handleRun() {
    if (!extraction.calculator_id) return;
    setRunning(true);
    setRunError(null);
    try {
      const inputs = buildExecuteInputs(extraction.fields, formValues);
      const res = await executeCalculator(extraction.calculator_id, inputs);
      setResult(res);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  }

  const ready = isReady(extraction, formValues, acknowledged);
  const name = extraction.display_name ?? extraction.calculator_id ?? "Calculator";

  // ── Result view ──────────────────────────────────────────────────────────────
  if (result) {
    return (
      <div className="border border-border rounded-lg bg-cream p-4 mt-3">
        <div className="flex items-center justify-between mb-3">
          <p className="text-xs uppercase tracking-wide text-pine-700 font-medium">
            {name} — result
          </p>
          <button
            type="button"
            onClick={() => { setResult(null); setRunError(null); }}
            className="text-xs text-muted hover:text-pine-700 transition-colors"
          >
            Edit inputs
          </button>
        </div>
        <ResultDisplay result={result} />
      </div>
    );
  }

  // ── Confirmation form ────────────────────────────────────────────────────────
  const statedFields = extraction.fields.filter((f) => f.source === "stated");
  const defaultFields = extraction.fields.filter((f) => f.source === "default");
  const missingFields = extraction.fields.filter((f) => f.source === "missing");

  return (
    <div className="border border-border rounded-lg bg-cream p-4 mt-3 space-y-4">
      <p className="text-xs uppercase tracking-wide text-pine-700 font-medium">
        {name} — confirm inputs
      </p>

      {/* Ambiguous fields — must rephrase, can't proceed */}
      {extraction.ambiguous.length > 0 && (
        <div className="rounded-md border border-field-ambiguous/40 bg-field-ambiguous/10 px-3 py-2 space-y-1">
          <p className="text-xs font-medium text-field-ambiguous">
            Ambiguous inputs — please rephrase your question with clearer values:
          </p>
          {extraction.ambiguous.map((a) => (
            <p key={a.field} className="text-xs text-field-ambiguous">
              <span className="font-medium">{formatLabel(a.field)}:</span> {a.reason}
            </p>
          ))}
        </div>
      )}

      {/* Stated fields — confirmed, compact display */}
      {statedFields.length > 0 && (
        <div className="space-y-2">
          {statedFields.map((f) => {
            const fv = formValues[f.name];
            return (
              <div key={f.name} className="flex items-center gap-3 text-sm">
                <span className="w-40 shrink-0 text-muted">{formatLabel(f.name)}</span>
                {fv && <FieldInput field={f} formValue={fv} onChange={handleFieldChange} />}
                <SourceBadge source="stated" />
              </div>
            );
          })}
        </div>
      )}

      {/* Default fields — require acknowledgment */}
      {defaultFields.length > 0 && (
        <div className="space-y-3">
          {defaultFields.length > 0 && (
            <p className="text-xs text-muted">
              The following values use defaults — acknowledge each to enable Run:
            </p>
          )}
          {defaultFields.map((f) => {
            const fv = formValues[f.name];
            const acked = acknowledged.has(f.name);
            return (
              <div
                key={f.name}
                className={`rounded-md border px-3 py-2 transition-colors ${
                  acked ? "border-border bg-bone" : "border-field-default/40 bg-field-default/10"
                }`}
              >
                <div className="flex items-start gap-3">
                  <div className="flex-1 space-y-1.5">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-ink">{formatLabel(f.name)}</span>
                      <SourceBadge source="default" />
                    </div>
                    {f.description && (
                      <p className="text-xs text-muted">{f.description}</p>
                    )}
                    {fv && (
                      <FieldInput field={f} formValue={fv} onChange={handleFieldChange} />
                    )}
                    {f.min_value !== null && f.max_value !== null && (
                      <p className="text-xs text-muted">
                        Range: {f.min_value}–{f.max_value}
                        {f.target_unit ? ` ${f.target_unit}` : ""}
                      </p>
                    )}
                  </div>
                  <label className="flex items-center gap-1.5 cursor-pointer shrink-0 mt-1">
                    <input
                      type="checkbox"
                      checked={acked}
                      onChange={() => toggleAck(f.name)}
                      className="h-4 w-4 rounded border-border text-pine-700 focus:ring-pine-700/40"
                    />
                    <span className="text-xs text-muted">Confirm</span>
                  </label>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Missing required fields — must be filled */}
      {missingFields.length > 0 && (
        <div className="space-y-3">
          <p className="text-xs text-muted">
            The following required inputs were not stated — please provide them:
          </p>
          {missingFields.map((f) => {
            const fv = formValues[f.name];
            return (
              <div
                key={f.name}
                className="rounded-md border border-field-missing/40 bg-field-missing/10 px-3 py-2 space-y-1.5"
              >
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-ink">{formatLabel(f.name)}</span>
                  {f.required && <SourceBadge source="missing" />}
                </div>
                {f.description && (
                  <p className="text-xs text-field-missing/80">{f.description}</p>
                )}
                {fv && (
                  <FieldInput field={f} formValue={fv} onChange={handleFieldChange} />
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Run button + error */}
      {runError && (
        <p className="text-sm text-error">
          ⚠ {runError}
        </p>
      )}
      <div className="flex items-center gap-3 pt-1">
        <button
          type="button"
          onClick={() => void handleRun()}
          disabled={!ready || running}
          className="px-4 py-2 rounded-lg bg-pine-900 text-cream text-sm font-medium disabled:opacity-50 hover:bg-pine-800 transition-colors"
        >
          {running ? "Running…" : "Run Calculation"}
        </button>
        {!ready && !running && extraction.ambiguous.length === 0 && (
          <p className="text-xs text-muted">
            {missingFields.some((f) => f.required)
              ? "Provide required inputs above to enable."
              : "Acknowledge all defaults above to enable."}
          </p>
        )}
      </div>
    </div>
  );
}
