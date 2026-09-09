"use client";

import { useEffect, useState } from "react";
import { searchDrawings } from "@/lib/api";
import type { DrawingRecord } from "@/lib/types";
import DrawingCard from "../drawings/DrawingCard";

// Manual, user-initiated way to populate the Workspace tab shell's Drawing
// tab (Drawing Library Phase D) -- reuses the Phase C search endpoint and
// DrawingCard component. Deliberately NOT wired into the chat/SSE pipeline:
// no LLM involvement, no automatic suggestion, no precedent[] envelope
// field -- that's the separate, explicitly out-of-scope "chat integration"
// prompt. This is just a manual "attach a drawing from the library"
// affordance, same trust/user-action model as DecisionCaptureButton.
export default function DrawingPicker({
  onSelect,
}: {
  onSelect: (drawing: DrawingRecord) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [results, setResults] = useState<DrawingRecord[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    const handle = setTimeout(() => {
      setError("");
      searchDrawings({ q: q.trim() || undefined, limit: 8 })
        .then(setResults)
        .catch((err) => setError(err instanceof Error ? err.message : String(err)));
    }, 250);
    return () => clearTimeout(handle);
  }, [open, q]);

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-sm text-pine-800 hover:text-pine-700 font-medium text-left"
      >
        + Attach a drawing from the library
      </button>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <h3 className="text-xs uppercase tracking-wide text-muted font-medium">
          Attach a drawing
        </h3>
        <button
          type="button"
          onClick={() => setOpen(false)}
          aria-label="Close drawing search"
          className="text-muted hover:text-pine-800 leading-none"
        >
          ✕
        </button>
      </div>
      <input
        type="text"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search drawing no. / title / project…"
        className="border border-border rounded-lg px-3 py-1.5 text-sm bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40"
      />
      {error && <p className="text-error text-xs">{error}</p>}
      {results === null && !error && <p className="text-xs text-muted">Loading…</p>}
      {results !== null && results.length === 0 && (
        <p className="text-xs text-muted">No drawings match.</p>
      )}
      <div className="flex flex-col gap-2 max-h-80 overflow-y-auto">
        {(results ?? []).map((drawing) => (
          <DrawingCard
            key={drawing.id}
            drawing={drawing}
            onSelect={(d) => {
              onSelect(d);
              setOpen(false);
              setQ("");
            }}
          />
        ))}
      </div>
    </div>
  );
}
