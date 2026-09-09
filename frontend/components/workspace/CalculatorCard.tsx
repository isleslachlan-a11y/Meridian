import { CALCULATORS, type CalculatorMeta } from "@/lib/calculators";
import type { CalculationItem } from "@/lib/types";
import CalculatorForm, { type CalculatorPrefill } from "../CalculatorForm";

// Maps an agent tool name (agent/tools.py) to the matching Calculator
// Library schema key (lib/calculators.ts) so the inline card can reuse the
// exact same form/endpoint the standalone Calculators page uses -- Save
// always round-trips through the real POST /calculators/* endpoint, never
// computes client-side (hard constraint: calculators must match the engine
// exactly). as1668_multi_zone_ventilation (repeating-zone-row form, no
// prefill support) and as1668_natural_ventilation (stub, no real result
// dict) are intentionally unmapped -- no card renders for those tool calls,
// the answer's prose is the only output, same as before this card existed.
const TOOL_TO_CALCULATOR_KEY: Record<string, string> = {
  as3500_pipe_sizing_ht: "pipe-sizing",
  as1668_carpark_ventilation: "ventilation-carpark",
  as3500_hot_water_storage: "hot-water-storage",
  as3500_tmv_requirement: "hot-water-tmv",
  as3500_stormwater_flow: "stormwater-flow",
  as3500_stormwater_pipe_sizing: "stormwater-pipe-sizing",
  as5149_refrigerant_charge: "refrigerant-charge",
  heat_load_calculator: "heat-load",
};

function toFieldValue(raw: unknown): string | boolean | undefined {
  if (raw === null || raw === undefined) return undefined;
  if (typeof raw === "boolean") return raw;
  return String(raw);
}

export default function CalculatorCard({
  calculation,
  meta,
}: {
  calculation: CalculationItem;
  meta: CalculatorMeta | null;
}) {
  const key = TOOL_TO_CALCULATOR_KEY[calculation.tool_name];
  const schema = CALCULATORS.find((c) => c.key === key);
  if (!schema) return null;

  const prefill: CalculatorPrefill = { values: {} };
  for (const f of schema.fields) {
    if (f.type === "fixture_counts") {
      const raw = calculation.inputs[f.name];
      if (raw && typeof raw === "object") {
        prefill.fixtureCounts = raw as Record<string, number>;
      }
      continue;
    }
    const v = toFieldValue(calculation.inputs[f.name]);
    if (v !== undefined) prefill.values![f.name] = v;
  }

  return (
    <div className="border border-border rounded-lg bg-cream p-4 mt-3">
      <p className="text-xs uppercase tracking-wide text-pine-700 font-medium mb-3">
        Calculation -- edit and save to recompute
      </p>
      <CalculatorForm schema={schema} meta={meta} prefill={prefill} prefillResult={calculation.result} compact />
    </div>
  );
}
