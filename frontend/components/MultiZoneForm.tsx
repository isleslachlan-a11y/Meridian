"use client";

import { useState } from "react";
import { postCalculator } from "@/lib/api";
import type { CalculatorMeta } from "@/lib/calculators";
import ResultDisplay from "./ResultDisplay";

interface ZoneRow {
  name: string;
  space_type: string;
  floor_area_m2: string;
  occupants: string;
}

function emptyZone(meta: CalculatorMeta | null): ZoneRow {
  return {
    name: "",
    space_type: meta?.ventilation_space_types[0] ?? "",
    floor_area_m2: "",
    occupants: "",
  };
}

export default function MultiZoneForm({ meta }: { meta: CalculatorMeta | null }) {
  const [zones, setZones] = useState<ZoneRow[]>([emptyZone(meta)]);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function updateZone(i: number, patch: Partial<ZoneRow>) {
    setZones((prev) => prev.map((z, idx) => (idx === i ? { ...z, ...patch } : z)));
  }

  async function calculate() {
    setBusy(true);
    setError(null);
    try {
      const payload = {
        zones: zones.map((z) => ({
          name: z.name || "Zone",
          space_type: z.space_type,
          floor_area_m2: Number(z.floor_area_m2) || 0,
          ...(z.occupants !== "" ? { occupants: Number(z.occupants) } : {}),
        })),
      };
      const res = await postCalculator("ventilation/multi-zone", payload);
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setResult(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid md:grid-cols-2 gap-8">
      <div className="flex flex-col gap-4">
        <div>
          <h2 className="font-display font-semibold text-xl text-pine-900">
            AS 1668.2 Ventilation — Multi-zone
          </h2>
          <p className="text-xs text-muted clause-ref inline-block mt-1">
            AS 1668.2-2012 Table 2, Cl. 4.3
          </p>
        </div>

        {zones.map((zone, i) => (
          <div key={i} className="border border-border rounded-lg p-3 flex flex-col gap-2 bg-bone">
            <div className="flex justify-between items-center">
              <span className="text-sm font-medium">Zone {i + 1}</span>
              {zones.length > 1 && (
                <button
                  type="button"
                  onClick={() => setZones((prev) => prev.filter((_, idx) => idx !== i))}
                  className="text-xs text-muted hover:text-error"
                >
                  Remove
                </button>
              )}
            </div>
            <input
              type="text"
              placeholder="Zone name"
              value={zone.name}
              onChange={(e) => updateZone(i, { name: e.target.value })}
              className="border border-border rounded px-3 py-1.5 bg-cream text-sm focus:outline-none focus:border-pine-700"
            />
            <select
              value={zone.space_type}
              onChange={(e) => updateZone(i, { space_type: e.target.value })}
              className="border border-border rounded px-3 py-1.5 bg-cream text-sm focus:outline-none focus:border-pine-700"
            >
              {(meta?.ventilation_space_types ?? []).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <input
              type="number"
              placeholder="Floor area (m²)"
              value={zone.floor_area_m2}
              onChange={(e) => updateZone(i, { floor_area_m2: e.target.value })}
              className="border border-border rounded px-3 py-1.5 bg-cream text-sm focus:outline-none focus:border-pine-700"
            />
            <input
              type="number"
              placeholder="Occupants (optional — estimated from Table 2 if blank)"
              value={zone.occupants}
              onChange={(e) => updateZone(i, { occupants: e.target.value })}
              className="border border-border rounded px-3 py-1.5 bg-cream text-sm focus:outline-none focus:border-pine-700"
            />
          </div>
        ))}

        <button
          type="button"
          onClick={() => setZones((prev) => [...prev, emptyZone(meta)])}
          className="text-sm text-pine-800 hover:text-pine-900 self-start"
        >
          + Add zone
        </button>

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
