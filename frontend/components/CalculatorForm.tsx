"use client";

import { useState } from "react";
import { postCalculator } from "@/lib/api";
import type { CalculatorMeta, CalculatorSchema, FieldSchema } from "@/lib/calculators";
import ResultDisplay from "./ResultDisplay";

type FieldValue = string | boolean;

function initialValues(schema: CalculatorSchema): Record<string, FieldValue> {
  const init: Record<string, FieldValue> = {};
  for (const f of schema.fields) {
    init[f.name] = f.type === "checkbox" ? !!f.defaultValue : f.defaultValue !== undefined ? String(f.defaultValue) : "";
  }
  return init;
}

function optionsFor(f: FieldSchema, meta: CalculatorMeta | null): { value: string; label: string }[] {
  if (!f.optionsKey || !meta) return [];
  const raw = (meta as unknown as Record<string, unknown>)[f.optionsKey];
  if (Array.isArray(raw)) return (raw as string[]).map((v) => ({ value: v, label: v }));
  if (raw && typeof raw === "object") {
    return Object.entries(raw as Record<string, string>).map(([k, v]) => ({ value: k, label: v }));
  }
  return [];
}

// A select field's effective value: whatever the user picked, or -- once
// meta loads -- the first option, for a non-optional field left untouched.
// Resolved at render/submit time instead of written into state via an
// effect, so the option list populating asynchronously never triggers a
// setState-in-effect render cascade.
function resolvedSelectValue(f: FieldSchema, raw: FieldValue, meta: CalculatorMeta | null): string {
  const current = raw as string;
  if (current) return current;
  if (f.optional) return "";
  return optionsFor(f, meta)[0]?.value ?? "";
}

export interface CalculatorPrefill {
  values?: Record<string, FieldValue>;
  fixtureCounts?: Record<string, number>;
}

export default function CalculatorForm({
  schema,
  meta,
  prefill,
  prefillResult,
  compact,
}: {
  schema: CalculatorSchema;
  meta: CalculatorMeta | null;
  // Optional inline-calculator-card support (Prompt 29 Phase 3) -- prefills
  // from a real agent tool call's inputs/result. Backward compatible: the
  // Calculator Library page (CalculatorsTabs.tsx) passes neither, so its
  // behaviour is byte-for-byte unchanged from before this prop existed.
  prefill?: CalculatorPrefill;
  prefillResult?: Record<string, unknown> | null;
  compact?: boolean;
}) {
  const [values, setValues] = useState<Record<string, FieldValue>>(() => ({
    ...initialValues(schema),
    ...(prefill?.values ?? {}),
  }));
  // Fixture-count fields (e.g. pipe sizing's fixture schedule) submit as a
  // nested {fixture_key: count} dict, which doesn't fit the flat FieldValue
  // map above -- kept in its own state, keyed by the field name.
  const [fixtureCounts, setFixtureCounts] = useState<Record<string, Record<string, number>>>(() => {
    if (!prefill?.fixtureCounts) return {};
    const fcField = schema.fields.find((f) => f.type === "fixture_counts");
    return fcField ? { [fcField.name]: prefill.fixtureCounts } : {};
  });
  const [result, setResult] = useState<Record<string, unknown> | null>(prefillResult ?? null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function setField(name: string, value: FieldValue) {
    setValues((v) => ({ ...v, [name]: value }));
  }

  function setFixtureCount(fieldName: string, fixtureKey: string, count: number) {
    setFixtureCounts((prev) => ({
      ...prev,
      [fieldName]: { ...prev[fieldName], [fixtureKey]: count },
    }));
  }

  async function calculate() {
    setBusy(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {};
      for (const f of schema.fields) {
        const raw = values[f.name];
        if (f.type === "checkbox") {
          payload[f.name] = !!raw;
          continue;
        }
        if (f.type === "select") {
          const resolved = resolvedSelectValue(f, raw, meta);
          if (resolved === "") continue; // optional field left unset -- let the engine's own default apply
          payload[f.name] = resolved;
          continue;
        }
        if (f.type === "fixture_counts") {
          payload[f.name] = fixtureCounts[f.name] ?? {};
          continue;
        }
        if (raw === "" || raw === undefined) continue; // let the engine's own default apply
        payload[f.name] = f.type === "number" ? Number(raw) : raw;
      }
      const res = await postCalculator(schema.endpoint, payload);
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setResult(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={compact ? "grid gap-6" : "grid md:grid-cols-2 gap-8"}>
      <div className="flex flex-col gap-4 min-w-0">
        <div>
          <h2 className={`font-display font-semibold text-pine-900 ${compact ? "text-base" : "text-xl"}`}>
            {schema.title}
          </h2>
          {/* .clause-ref defaults to white-space: nowrap for short inline
              citations -- overridden inline here since clauseRef holds a
              longer descriptive phrase that must wrap on narrow screens. */}
          <p className="text-xs text-muted clause-ref inline-block mt-1" style={{ whiteSpace: "normal" }}>
            {schema.clauseRef}
          </p>
        </div>
        {schema.fields.map((f) => (
          <div key={f.name} className="flex flex-col gap-1">
            <label className="text-sm text-ink">
              {f.label}
              {f.optional && <span className="text-muted"> (optional)</span>}
            </label>
            {f.type === "fixture_counts" ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 border border-border rounded-lg p-3 bg-bone min-w-0">
                {optionsFor(f, meta).map((o) => (
                  <div key={o.value} className="flex flex-col gap-1">
                    <span className="text-xs text-ink">{o.label}</span>
                    <input
                      type="number"
                      min={0}
                      step={1}
                      value={fixtureCounts[f.name]?.[o.value] ?? 0}
                      onChange={(e) => setFixtureCount(f.name, o.value, Number(e.target.value) || 0)}
                      className="border border-border rounded px-2 py-1 bg-cream text-sm focus:outline-none focus:border-pine-700"
                    />
                  </div>
                ))}
              </div>
            ) : f.type === "select" ? (
              <select
                value={resolvedSelectValue(f, values[f.name], meta)}
                onChange={(e) => setField(f.name, e.target.value)}
                className="border border-border rounded px-3 py-2 bg-cream focus:outline-none focus:border-pine-700"
              >
                {f.optional && <option value="">—</option>}
                {optionsFor(f, meta).map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            ) : f.type === "checkbox" ? (
              <input
                type="checkbox"
                checked={!!values[f.name]}
                onChange={(e) => setField(f.name, e.target.checked)}
                className="w-4 h-4 accent-pine-800 self-start"
              />
            ) : (
              <input
                type={f.type === "number" ? "number" : "text"}
                step={f.step ?? "any"}
                value={values[f.name] as string}
                onChange={(e) => setField(f.name, e.target.value)}
                className="border border-border rounded px-3 py-2 bg-cream focus:outline-none focus:border-pine-700"
              />
            )}
            {f.help && <p className="text-xs text-muted">{f.help}</p>}
          </div>
        ))}
        <button
          type="button"
          onClick={calculate}
          disabled={busy}
          className="mt-2 px-5 py-2.5 rounded-lg bg-pine-900 text-cream hover:bg-pine-800 disabled:opacity-50 self-start"
        >
          {busy ? "Calculating..." : "Calculate"}
        </button>
      </div>
      <div>
        {error && <p className="text-error text-sm">⚠ {error}</p>}
        {result && <ResultDisplay result={result} />}
      </div>
    </div>
  );
}
