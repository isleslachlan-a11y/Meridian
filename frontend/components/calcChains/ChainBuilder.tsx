"use client";

/**
 * ChainBuilder — Calculation Chain Phase 4 orchestrator. Ties together
 * chain creation, the step-type picker (input/compute/decision), the step
 * list (trust-tier badges + clause click-through), and finalize.
 *
 * Fork-on-write note: add*Step() on an already-finalized chain forks to a
 * brand-new chain id server-side (see calc_chain_store.py) rather than
 * mutating the finalized record. addChainStep() only returns the new STEP,
 * not the chain, so when the returned step's chain_id differs from the
 * chain currently on screen, this component re-fetches the full chain by
 * that new id instead of appending in place.
 */

import { useState } from "react";
import Link from "next/link";
import { createChain, finalizeChain, getChain } from "@/lib/api";
import type { CalcChainWithSteps, CalcStep, CalcStepType } from "@/lib/types";
import { NormativeBadge, PrecedentBadge, UnverifiedReferenceNotice } from "./CalcChainBadges";
import CalcStepClauseViewer from "./CalcStepClauseViewer";
import InputStepForm from "./InputStepForm";
import ComputeStepForm from "./ComputeStepForm";
import DecisionStepForm from "./DecisionStepForm";

const STEP_TYPES: { key: CalcStepType; label: string }[] = [
  { key: "input", label: "Input" },
  { key: "compute", label: "Compute" },
  { key: "decision", label: "Decision" },
];

function StepSummary({ step }: { step: CalcStep }) {
  if (step.step_type === "input") {
    const ref = step.document_id && step.clause_id ? `${step.document_id} :: ${step.clause_id}` : null;
    return (
      <div className="flex flex-col gap-0.5">
        <span className="text-sm">
          {step.value}
          {step.unit ? ` ${step.unit}` : ""}
        </span>
        {ref && <span className="text-xs text-muted font-mono">{ref}</span>}
      </div>
    );
  }
  if (step.step_type === "compute") {
    const result = step.execution_result?.result ?? {};
    const entries = Object.entries(result).slice(0, 3);
    return (
      <div className="flex flex-col gap-0.5">
        <span className="text-sm font-medium">{step.calculator_id}</span>
        <span className="text-xs text-muted font-mono">
          {entries.map(([k, v]) => `${k}=${typeof v === "number" ? v : JSON.stringify(v)}`).join("  ")}
        </span>
      </div>
    );
  }
  return <span className="text-sm">{step.narrative}</span>;
}

function StepRow({ step, onViewClause }: { step: CalcStep; onViewClause: (step: CalcStep) => void }) {
  const canView = step.document_id && step.clause_id && step.page !== null;
  return (
    <div className="flex items-start justify-between gap-3 border border-border rounded-lg bg-bone px-3 py-2">
      <div className="flex items-start gap-3 min-w-0">
        <span className="text-xs text-muted font-mono w-6 shrink-0 pt-0.5">{step.ordinal}</span>
        <div className="flex flex-col gap-1 min-w-0">
          <span className="text-[10px] uppercase tracking-wide text-muted">{step.step_type}</span>
          <StepSummary step={step} />
          {step.unverified_reference && <UnverifiedReferenceNotice />}
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        {canView && (
          <button
            type="button"
            onClick={() => onViewClause(step)}
            className="text-xs text-pine-700 hover:text-pine-900 underline"
          >
            View clause
          </button>
        )}
        {step.trust_tier === "normative" ? <NormativeBadge /> : <PrecedentBadge />}
      </div>
    </div>
  );
}

export default function ChainBuilder() {
  const [chain, setChain] = useState<CalcChainWithSteps | null>(null);
  const [title, setTitle] = useState("");
  const [loadId, setLoadId] = useState("");
  const [picker, setPicker] = useState<CalcStepType | null>(null);
  const [viewerStep, setViewerStep] = useState<CalcStep | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleCreate() {
    if (!title.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const created = await createChain(title.trim());
      const full = await getChain(created.id);
      setChain(full);
      setTitle("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleLoad() {
    if (!loadId.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const full = await getChain(loadId.trim());
      setChain(full);
      setLoadId("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleStepAdded(step: CalcStep) {
    setPicker(null);
    if (!chain || step.chain_id !== chain.id) {
      setBusy(true);
      try {
        const full = await getChain(step.chain_id);
        setChain(full);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(false);
      }
      return;
    }
    setChain({ ...chain, steps: [...chain.steps, step] });
  }

  async function handleFinalize() {
    if (!chain) return;
    setBusy(true);
    setError(null);
    try {
      const finalized = await finalizeChain(chain.id);
      setChain(finalized);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const nextOrdinal = (chain?.steps.length ?? 0) + 1;
  const isFinalized = chain?.status === "finalized";

  return (
    <div className="flex flex-col gap-5">
      {!chain && (
        <div className="flex flex-col gap-4 border border-border rounded-lg bg-bone p-4">
          <div className="flex flex-col gap-2">
            <label className="flex flex-col gap-1 text-xs text-muted">
              New chain title
              <div className="flex gap-2">
                <input
                  className="flex-1 border border-border rounded-md px-3 py-2 bg-cream text-sm focus:outline-none focus:border-pine-700"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g. Basement carpark ventilation — Level B1"
                />
                <button
                  type="button"
                  onClick={() => void handleCreate()}
                  disabled={busy || !title.trim()}
                  className="text-sm bg-pine-900 text-cream rounded-md px-4 py-1.5 hover:bg-pine-800 disabled:opacity-50 transition-colors"
                >
                  Create
                </button>
              </div>
            </label>
          </div>
          <div className="flex flex-col gap-1 text-xs text-muted border-t border-border pt-3">
            Or load an existing chain by id
            <div className="flex gap-2">
              <input
                className="flex-1 border border-border rounded-md px-3 py-2 bg-cream text-sm font-mono focus:outline-none focus:border-pine-700"
                value={loadId}
                onChange={(e) => setLoadId(e.target.value)}
                placeholder="chain id"
              />
              <button
                type="button"
                onClick={() => void handleLoad()}
                disabled={busy || !loadId.trim()}
                className="text-sm border border-border rounded-md px-4 py-1.5 hover:border-pine-700 disabled:opacity-50 transition-colors"
              >
                Load
              </button>
            </div>
          </div>
        </div>
      )}

      {error && <p className="text-error text-sm">{error}</p>}

      {chain && (
        <div className="flex flex-col gap-4">
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div className="flex flex-col gap-0.5">
              <h2 className="font-display font-semibold text-xl text-pine-900">{chain.title}</h2>
              <span className="text-xs text-muted font-mono">
                {chain.id} · v{chain.version} · {chain.status}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span
                className={`text-xs font-medium uppercase tracking-wide rounded-full px-2.5 py-0.5 border ${
                  isFinalized
                    ? "bg-pine-900 text-cream border-pine-900"
                    : "bg-cream text-muted border-border"
                }`}
              >
                {chain.status}
              </span>
              <Link
                href={`/calculators/chains/${chain.id}`}
                target="_blank"
                rel="noopener noreferrer"
                className="text-xs text-pine-700 hover:text-pine-900 underline"
              >
                View review sheet
              </Link>
              <button
                type="button"
                onClick={() => setChain(null)}
                className="text-xs text-muted hover:text-pine-900 underline"
              >
                New / load another
              </button>
            </div>
          </div>

          <div className="flex flex-col gap-2">
            {chain.steps.length === 0 && (
              <p className="text-sm text-muted italic">No steps yet — add the first one below.</p>
            )}
            {chain.steps
              .slice()
              .sort((a, b) => a.ordinal - b.ordinal)
              .map((step) => (
                <StepRow key={step.id} step={step} onViewClause={setViewerStep} />
              ))}
          </div>

          <div className="flex flex-col gap-3 border-t border-border pt-4">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs text-muted">Add step {nextOrdinal}:</span>
              {STEP_TYPES.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => setPicker(picker === t.key ? null : t.key)}
                  className={`text-sm px-3 py-1 rounded-full border transition-colors ${
                    picker === t.key
                      ? "border-pine-800 bg-pine-900 text-cream"
                      : "border-border text-muted hover:border-pine-700"
                  }`}
                >
                  {t.label}
                </button>
              ))}
              <button
                type="button"
                onClick={() => void handleFinalize()}
                disabled={busy || isFinalized || chain.steps.length === 0}
                title={isFinalized ? "Already finalized — add a step to fork a new draft version" : undefined}
                className="ml-auto text-sm border border-pine-800 text-pine-900 rounded-md px-4 py-1.5 hover:bg-pine-900 hover:text-cream disabled:opacity-50 transition-colors"
              >
                {isFinalized ? "Finalized" : "Finalize"}
              </button>
            </div>

            {picker === "input" && (
              <InputStepForm chainId={chain.id} ordinal={nextOrdinal} onAdded={handleStepAdded} />
            )}
            {picker === "compute" && (
              <ComputeStepForm chainId={chain.id} ordinal={nextOrdinal} onAdded={handleStepAdded} />
            )}
            {picker === "decision" && (
              <DecisionStepForm chainId={chain.id} ordinal={nextOrdinal} onAdded={handleStepAdded} />
            )}
          </div>
        </div>
      )}

      {viewerStep && viewerStep.document_id && viewerStep.clause_id && viewerStep.page !== null && (
        <CalcStepClauseViewer
          documentId={viewerStep.document_id}
          clauseId={viewerStep.clause_id}
          page={viewerStep.page}
          bbox={viewerStep.bbox}
          onClose={() => setViewerStep(null)}
        />
      )}
    </div>
  );
}
