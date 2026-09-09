"use client";

/**
 * ComputeStepForm — manual per-field entry for a compute step, styled after
 * ExtractionCard.tsx's stated/default/missing confirmation-quiz language
 * (Calculation Chain Phase 4 explicitly asks to "reuse the existing
 * per-field confirmation-quiz UX"). NOT a reuse of ExtractionCard.tsx
 * itself, and NOT the extraction path -- there is no natural-language
 * input and no LLM call anywhere in this component. Field metadata comes
 * from GET /chains/calculator-specs (plain schema + Python-introspected
 * defaults, see backend/app/routers/calc_chains.py) -- "default" here means
 * the calculator function's own Python default, not an extraction guess.
 *
 * Provenance mapping, adapted for manual entry (no "stated from user's
 * words" to detect):
 *   stated  (green) — the author typed a value into this field
 *   default (amber) — pre-filled from the calculator's own Python default;
 *                      must be acknowledged (or overridden) before Run
 *   missing (red)   — required, no default, not yet filled; blocks Run
 *
 * On submit -> POST /chains/{id}/steps (step_type=compute) -> the backend
 * calls the SAME functions POST /calculators/execute uses (see
 * calc_chain_store.py) -- no model arithmetic here, this component only
 * builds the inputs payload.
 */

import { useEffect, useState } from "react";
import { addChainStep, getCalculatorSpecs } from "@/lib/api";
import type { CalcParamSpec, CalcStep, CalculatorSpecMeta } from "@/lib/types";

type FieldValue =
  | { kind: "dimensional"; value: string; unit: string }
  | { kind: "scalar"; value: string }
  | { kind: "bool"; value: boolean }
  | { kind: "enum"; value: string }
  | { kind: "complex" };

function fieldKind(p: CalcParamSpec): FieldValue["kind"] {
  if (p.python_type === "bool") return "bool";
  if (p.python_type === "dict" || p.python_type === "list") return "complex";
  if (p.allowed_values) return "enum";
  if (p.unit) return "dimensional";
  return "scalar";
}

function initValue(p: CalcParamSpec): FieldValue {
  const kind = fieldKind(p);
  if (kind === "bool") return { kind: "bool", value: Boolean(p.default_value) };
  if (kind === "complex") return { kind: "complex" };
  if (kind === "enum") return { kind: "enum", value: p.has_default ? String(p.default_value ?? "") : "" };
  if (kind === "dimensional") {
    return {
      kind: "dimensional",
      value: p.has_default && p.default_value !== null ? String(p.default_value) : "",
      unit: p.unit ?? "",
    };
  }
  return { kind: "scalar", value: p.has_default && p.default_value !== null ? String(p.default_value) : "" };
}

function formatLabel(name: string): string {
  return name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

// Field-provenance axis (--field-*) -- same single-token-per-state pattern
// as ExtractionCard.tsx's SourceBadge; fill/border derived via opacity
// modifiers rather than separate subtle/ink tokens.
function StatusBadge({ status }: { status: "stated" | "default" | "missing" }) {
  const styles: Record<string, string> = {
    stated: "bg-field-stated/10 text-field-stated border-field-stated/40",
    default: "bg-field-default/10 text-field-default border-field-default/40",
    missing: "bg-field-missing/10 text-field-missing border-field-missing/40",
  };
  return (
    <span className={`text-[10px] font-medium uppercase tracking-wide border rounded px-1.5 py-0.5 ${styles[status]}`}>
      {status === "missing" ? "required" : status}
    </span>
  );
}

export default function ComputeStepForm({
  chainId,
  ordinal,
  onAdded,
}: {
  chainId: string;
  ordinal: number;
  onAdded: (step: CalcStep) => void;
}) {
  const [specs, setSpecs] = useState<CalculatorSpecMeta[] | null>(null);
  const [specsError, setSpecsError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [values, setValues] = useState<Record<string, FieldValue>>({});
  const [touched, setTouched] = useState<Set<string>>(new Set());
  const [acknowledged, setAcknowledged] = useState<Set<string>>(new Set());
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getCalculatorSpecs()
      .then(setSpecs)
      .catch((err) => setSpecsError(err instanceof Error ? err.message : String(err)));
  }, []);

  const spec = specs?.find((s) => s.calculator_id === selectedId) ?? null;

  function selectCalculator(id: string) {
    setSelectedId(id);
    const next = specs?.find((s) => s.calculator_id === id);
    if (next) {
      setValues(Object.fromEntries(next.params.map((p) => [p.name, initValue(p)])));
      setTouched(new Set());
      setAcknowledged(new Set());
    }
  }

  function handleChange(name: string, next: FieldValue) {
    setValues((prev) => ({ ...prev, [name]: next }));
    setTouched((prev) => new Set(prev).add(name));
  }

  function toggleAck(name: string) {
    setAcknowledged((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  function statusOf(p: CalcParamSpec): "stated" | "default" | "missing" {
    if (touched.has(p.name)) return "stated";
    if (p.has_default) return "default";
    return "missing";
  }

  function isReady(): boolean {
    if (!spec) return false;
    for (const p of spec.params) {
      const status = statusOf(p);
      const fv = values[p.name];
      if (status === "missing") {
        if (!fv) return false;
        if (fv.kind === "scalar" || fv.kind === "dimensional") if (!fv.value) return false;
        if (fv.kind === "enum" && !fv.value) return false;
      }
      if (status === "default" && !acknowledged.has(p.name)) return false;
    }
    return true;
  }

  function buildInputs(): Record<string, unknown> {
    if (!spec) return {};
    const inputs: Record<string, unknown> = {};
    for (const p of spec.params) {
      const fv = values[p.name];
      if (!fv) continue;
      switch (fv.kind) {
        case "bool":
          inputs[p.name] = fv.value;
          break;
        case "enum":
          if (fv.value) inputs[p.name] = fv.value;
          break;
        case "scalar": {
          if (!fv.value) break;
          const n = parseFloat(fv.value);
          inputs[p.name] = isNaN(n) ? fv.value : p.python_type === "int" ? Math.round(n) : n;
          break;
        }
        case "dimensional": {
          if (!fv.value || !fv.unit) break;
          const n = parseFloat(fv.value);
          if (!isNaN(n)) inputs[p.name] = { value: n, unit: fv.unit };
          break;
        }
        case "complex":
          break;
      }
    }
    return inputs;
  }

  async function handleSubmit() {
    if (!spec) return;
    setSubmitting(true);
    setError(null);
    try {
      const step = await addChainStep(chainId, {
        ordinal,
        step_type: "compute",
        calculator_id: spec.calculator_id,
        inputs: buildInputs(),
      });
      onAdded(step as CalcStep);
      setSelectedId("");
      setValues({});
      setTouched(new Set());
      setAcknowledged(new Set());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass =
    "border border-border rounded px-2 py-1 text-sm bg-cream focus:outline-none focus:border-pine-700 focus:ring-1 focus:ring-pine-700/40 font-mono";

  return (
    <div className="flex flex-col gap-3">
      {specsError && <p className="text-error text-sm">{specsError}</p>}
      {!specsError && specs === null && <p className="text-sm text-muted">Loading calculators…</p>}

      {specs && (
        <label className="flex flex-col gap-1 text-xs text-muted">
          Calculator
          <select
            value={selectedId}
            onChange={(e) => selectCalculator(e.target.value)}
            className="border border-border rounded-md px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700"
          >
            <option value="">— select a calculator —</option>
            {specs.map((s) => (
              <option key={s.calculator_id} value={s.calculator_id}>
                {s.display_name} ({s.standard})
              </option>
            ))}
          </select>
        </label>
      )}

      {spec && (
        <div className="flex flex-col gap-2 border border-border rounded-lg bg-bone p-3">
          {spec.params.map((p) => {
            const fv = values[p.name];
            const status = statusOf(p);
            if (!fv) return null;
            return (
              <div key={p.name} className="flex items-center gap-3">
                <span className="w-44 shrink-0 text-sm text-ink">{formatLabel(p.name)}</span>

                {fv.kind === "bool" && (
                  <input
                    type="checkbox"
                    checked={fv.value}
                    onChange={(e) => handleChange(p.name, { kind: "bool", value: e.target.checked })}
                    className="h-4 w-4 rounded border-border text-pine-700"
                  />
                )}
                {fv.kind === "enum" && (
                  <select
                    value={fv.value}
                    onChange={(e) => handleChange(p.name, { kind: "enum", value: e.target.value })}
                    className={inputClass}
                  >
                    <option value="">— select —</option>
                    {p.allowed_values?.map((v) => (
                      <option key={v} value={v}>{v}</option>
                    ))}
                  </select>
                )}
                {fv.kind === "dimensional" && (
                  <div className="flex gap-1.5 items-center">
                    <input
                      type="number"
                      value={fv.value}
                      step="any"
                      min={p.min_value ?? undefined}
                      max={p.max_value ?? undefined}
                      onChange={(e) => handleChange(p.name, { ...fv, value: e.target.value })}
                      className={`${inputClass} w-28`}
                    />
                    <span className="text-sm text-muted">{fv.unit}</span>
                  </div>
                )}
                {fv.kind === "scalar" && (
                  <input
                    type={p.python_type === "int" || p.python_type === "float" ? "number" : "text"}
                    value={fv.value}
                    step={p.python_type === "int" ? "1" : "any"}
                    min={p.min_value ?? undefined}
                    max={p.max_value ?? undefined}
                    onChange={(e) => handleChange(p.name, { kind: "scalar", value: e.target.value })}
                    className={`${inputClass} w-32`}
                  />
                )}

                <StatusBadge status={status} />

                {status === "default" && (
                  <label className="flex items-center gap-1 text-xs text-muted cursor-pointer">
                    <input
                      type="checkbox"
                      checked={acknowledged.has(p.name)}
                      onChange={() => toggleAck(p.name)}
                      className="h-3.5 w-3.5 rounded border-border text-pine-700"
                    />
                    confirm
                  </label>
                )}
              </div>
            );
          })}

          {error && <p className="text-error text-sm">{error}</p>}
          <button
            type="button"
            onClick={() => void handleSubmit()}
            disabled={!isReady() || submitting}
            className="self-start text-sm bg-pine-900 text-cream rounded-md px-4 py-1.5 hover:bg-pine-800 disabled:opacity-50 transition-colors mt-1"
          >
            {submitting ? "Running…" : "Run + add compute step"}
          </button>
        </div>
      )}
    </div>
  );
}
