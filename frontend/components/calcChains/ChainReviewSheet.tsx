"use client";

/**
 * ChainReviewSheet — Calculation Chain Phase 5. Read-only render of a chain
 * for a peer reviewer to interrogate the reasoning: every step shown in
 * FULL detail (unlike ChainBuilder.tsx's StepRow, which truncates compute
 * results to 3 entries for the authoring view), no add-step affordances, no
 * finalize button. Clause references are still clickable -- reuses the
 * SAME CalcStepClauseViewer built in Phase 4, not a new viewer.
 */

import { Fragment, useEffect, useState } from "react";
import Link from "next/link";
import { getChain } from "@/lib/api";
import type { CalcChainWithSteps, CalcStep } from "@/lib/types";
import MeridianMark from "@/components/MeridianMark";
import CalcReviewForm from "./CalcReviewForm";
import CalcReviewPanel from "./CalcReviewPanel";
import { NormativeBadge, PrecedentBadge, UnverifiedReferenceNotice } from "./CalcChainBadges";
import CalcStepClauseViewer from "./CalcStepClauseViewer";

function ReviewStepDetail({ step }: { step: CalcStep }) {
  if (step.step_type === "input") {
    const ref = step.document_id && step.clause_id ? `${step.document_id} :: ${step.clause_id}` : null;
    return (
      <div className="flex flex-col gap-1">
        <span className="text-base">
          {step.value}
          {step.unit ? ` ${step.unit}` : ""}
        </span>
        {ref && <span className="text-sm text-muted font-mono">{ref}</span>}
        {step.unverified_reference && <UnverifiedReferenceNotice />}
      </div>
    );
  }

  if (step.step_type === "compute") {
    const inputs = step.execution_result?.inputs ?? {};
    const result = step.execution_result?.result ?? {};
    return (
      <div className="flex flex-col gap-2">
        <span className="text-base font-medium">{step.calculator_id}</span>
        <div className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <span className="text-muted font-medium col-span-2 mt-1">Inputs</span>
          {Object.entries(inputs).map(([k, v]) => (
            <Fragment key={`in-${k}`}>
              <span className="text-muted font-mono">{k}</span>
              <span className="font-mono">
                {typeof v === "object" && v !== null ? JSON.stringify(v) : String(v)}
              </span>
            </Fragment>
          ))}
          <span className="text-muted font-medium col-span-2 mt-2">Result</span>
          {Object.entries(result).map(([k, v]) => (
            <Fragment key={`out-${k}`}>
              <span className="text-muted font-mono">{k}</span>
              <span className="font-mono">
                {typeof v === "object" && v !== null ? JSON.stringify(v) : String(v)}
              </span>
            </Fragment>
          ))}
        </div>
      </div>
    );
  }

  return <p className="text-base">{step.narrative}</p>;
}

export default function ChainReviewSheet({ chainId }: { chainId: string }) {
  const [chain, setChain] = useState<CalcChainWithSteps | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [viewerStep, setViewerStep] = useState<CalcStep | null>(null);
  // Review Capture -- per-step comment toggle (which step's inline form is
  // open, if any) and a shared refresh signal CalcReviewPanel's history
  // list listens to, so a per-step submission (owned here, not by the
  // panel) still shows up in the one shared review history below.
  const [commentingStepId, setCommentingStepId] = useState<string | null>(null);
  const [reviewsRefreshKey, setReviewsRefreshKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    getChain(chainId)
      .then((c) => {
        if (!cancelled) setChain(c);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [chainId]);

  if (error) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-20">
        <p role="alert" className="text-error text-sm">Could not load this chain: {error}</p>
      </div>
    );
  }

  if (!chain) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-20">
        <p className="text-muted text-sm">Loading chain…</p>
      </div>
    );
  }

  const isFinalized = chain.status === "finalized";

  return (
    <div className="mx-auto max-w-3xl px-6 py-8">
      <p className="text-xs text-muted mb-1">
        <Link href="/calculators" className="hover:text-pine-900 underline"><MeridianMark /> Calculators</Link>
        {" / "}Calculation Chain Review
      </p>

      <div className="flex items-start justify-between gap-3 flex-wrap mb-6">
        <div className="flex flex-col gap-0.5">
          <h1 className="font-display font-semibold text-2xl text-pine-900">{chain.title}</h1>
          <span className="text-xs text-muted font-mono">
            {chain.id} · v{chain.version}
          </span>
        </div>
        <span
          className={`text-xs font-medium uppercase tracking-wide rounded-full px-2.5 py-0.5 border shrink-0 ${
            isFinalized
              ? "bg-pine-900 text-cream border-pine-900"
              : "bg-cream text-muted border-border"
          }`}
        >
          {chain.status}
        </span>
      </div>

      {chain.superseded_by && (
        <p className="text-xs text-precedent-ink bg-precedent-subtle border border-precedent rounded px-3 py-2 mb-6">
          This version has been superseded.{" "}
          <Link href={`/calculators/chains/${chain.superseded_by}`} className="underline font-medium">
            View the current version →
          </Link>
        </p>
      )}

      {!isFinalized && (
        <p className="text-xs text-muted bg-bone border border-border rounded px-3 py-2 mb-6">
          This chain is still in draft — it has not been finalized.
        </p>
      )}

      <div className="flex flex-col gap-3">
        {chain.steps
          .slice()
          .sort((a, b) => a.ordinal - b.ordinal)
          .map((step) => {
            const canView = step.document_id && step.clause_id && step.page !== null;
            return (
              <div key={step.id} className="border border-border rounded-lg bg-bone px-4 py-3">
                <div className="flex items-start justify-between gap-3 mb-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-muted font-mono">{step.ordinal}</span>
                    <span className="text-[10px] uppercase tracking-wide text-muted border border-border rounded px-1.5 py-0.5">
                      {step.step_type}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    {canView && (
                      <button
                        type="button"
                        onClick={() => setViewerStep(step)}
                        className="text-xs text-pine-700 hover:text-pine-900 underline"
                      >
                        View clause
                      </button>
                    )}
                    {isFinalized && (
                      <button
                        type="button"
                        onClick={() =>
                          setCommentingStepId(commentingStepId === step.id ? null : step.id)
                        }
                        className="text-xs text-pine-700 hover:text-pine-900 underline"
                      >
                        Comment on this step
                      </button>
                    )}
                    {step.trust_tier === "normative" ? <NormativeBadge /> : <PrecedentBadge />}
                  </div>
                </div>
                <ReviewStepDetail step={step} />
                {commentingStepId === step.id && (
                  <CalcReviewForm
                    snapshotId={chain.id}
                    stepRef={step.id}
                    compact
                    onCancel={() => setCommentingStepId(null)}
                    onSubmitted={() => {
                      setCommentingStepId(null);
                      setReviewsRefreshKey((k) => k + 1);
                    }}
                  />
                )}
              </div>
            );
          })}
      </div>

      {isFinalized && <CalcReviewPanel chain={chain} refreshKey={reviewsRefreshKey} />}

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
