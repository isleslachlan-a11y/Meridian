"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";
import { CALCULATORS, type CalculatorMeta } from "@/lib/calculators";
import CalculatorForm from "./CalculatorForm";
import MultiZoneForm from "./MultiZoneForm";
import ChainBuilder from "./calcChains/ChainBuilder";
import MeridianMark from "./MeridianMark";

type LibraryMode = "single" | "chain";

export default function CalculatorsTabs() {
  const [mode, setMode] = useState<LibraryMode>("single");
  const [active, setActive] = useState(CALCULATORS[0].key);
  const [meta, setMeta] = useState<CalculatorMeta | null>(null);

  useEffect(() => {
    fetch(`${API_BASE}/calculators/meta`)
      .then((r) => r.json())
      .then(setMeta)
      .catch(() => setMeta(null));
  }, []);

  const schema = CALCULATORS.find((c) => c.key === active)!;

  return (
    <div className="mx-auto max-w-5xl px-6 py-8">
      <h1 className="font-display font-semibold text-3xl text-pine-900 mb-1">
        <MeridianMark /> Calculator Library
      </h1>
      <p className="text-muted mb-6">
        AS/NZS Standards · AIRAH · structured calculation, always-editable inputs.
      </p>

      <div className="flex gap-2 mb-6">
        <button
          type="button"
          onClick={() => setMode("single")}
          className={`text-sm px-3 py-1.5 rounded-full border transition-colors ${
            mode === "single"
              ? "border-pine-800 bg-pine-900 text-cream"
              : "border-border text-muted hover:border-pine-700"
          }`}
        >
          Single Calculator
        </button>
        <button
          type="button"
          onClick={() => setMode("chain")}
          className={`text-sm px-3 py-1.5 rounded-full border transition-colors ${
            mode === "chain"
              ? "border-pine-800 bg-pine-900 text-cream"
              : "border-border text-muted hover:border-pine-700"
          }`}
        >
          Calculation Chain
        </button>
      </div>

      {mode === "single" ? (
        <>
          <div className="flex flex-wrap gap-2 mb-8 border-b border-border pb-4">
            {CALCULATORS.map((c) => (
              <button
                key={c.key}
                type="button"
                onClick={() => setActive(c.key)}
                className={`text-sm px-3 py-1.5 rounded-full border transition-colors ${
                  active === c.key
                    ? "border-pine-800 bg-pine-900 text-cream"
                    : "border-border text-muted hover:border-pine-700"
                }`}
              >
                {c.title}
              </button>
            ))}
          </div>

          {schema.isMultiZone ? (
            <MultiZoneForm key={schema.key} meta={meta} />
          ) : (
            <CalculatorForm key={schema.key} schema={schema} meta={meta} />
          )}
        </>
      ) : (
        <ChainBuilder />
      )}
    </div>
  );
}
