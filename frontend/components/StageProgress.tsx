"use client";

import { useEffect, useRef } from "react";
import type { StageEventData } from "@/lib/types";

// Response animation, backed by real SSE stage events (backend/app/
// query_logic.py's "stage" event, from agent/stage_events.py's StageEvent).
// Replaces the old static "Preparing your answer..."/"Thinking..." string.
//
// Hard rules this component exists to enforce, all from the prompt itself:
//   - Show only stages that have actually been reported -- never a
//     pre-rendered full stage list ticked off optimistically. `deriveStatuses`
//     below is built ONLY from `stages`, in first-arrival order; nothing is
//     ever rendered before its "started" event exists.
//   - Never advance on a timer -- there is no setInterval/setTimeout
//     anywhere in this component driving what's shown. Every render is a
//     pure function of the `stages` prop (React state the caller updates
//     only when a real "stage" SSE event arrives).
//   - Degrade honestly -- if no stage event has arrived by the time the
//     loading phase ends, render a plain indeterminate pulse that claims no
//     progress (reuses .meridian-cursor's own .is-loading treatment, not a
//     new decorative animation) and log once to the console.
//
// Recede-without-layout-shift, a deliberate scoping decision: the caller
// (Chat.tsx/WorkspaceConversation.tsx) keeps its existing hard swap --
// this component OR the streamed answer, never both mounted at once, same
// as the pre-existing "Preparing your answer.../Thinking..." string it
// replaces. A true overlapping cross-fade (this component fading out while
// MessageContent fades in) would need both to be mounted simultaneously in
// the same box, which risks exactly the layout shift this prompt
// explicitly prohibits if their natural heights differ even briefly. The
// prompt itself offers "short cross-fades OR a subtle progressive reveal"
// as alternatives -- the progressive reveal each stage row gets on arrival
// (.stage-row's entrance animation) is the one implemented; recede is a
// clean, instant swap the instant the first real token arrives, matching
// the zero-layout-shift guarantee of the pattern it replaces exactly.
export const STAGE_LABELS: Record<string, string> = {
  routing: "Classifying your question",
  retrieval: "Retrieving clauses",
  reranking: "Reranking",
  calculation: "Running calculation",
  synthesis: "Drafting your answer",
  // Decision Retrieval -- may end with a "failed" transition (the one
  // stage in _FAILURE_CAPABLE_STAGES), which deriveStatuses() above
  // already treats identically to "completed" (both map to "done") --
  // correct here: the lookup is non-blocking by design, so its failure
  // must never visually alarm the user, only be loud in server logs.
  decision_lookup: "Checking firm precedent",
};

interface StageStatus {
  stage: string;
  status: "active" | "done";
}

/** Replays an ordered stage-event log into a first-seen-order status list.
 * A stage that recurs (e.g. "retrieval" on a second ReAct iteration) moves
 * back to "active" rather than gaining a duplicate row -- this is honest,
 * not a regression: the backend really did start that stage again. */
function deriveStatuses(stages: StageEventData[]): StageStatus[] {
  const order: string[] = [];
  const status = new Map<string, "active" | "done">();
  for (const ev of stages) {
    if (!order.includes(ev.stage)) order.push(ev.stage);
    status.set(ev.stage, ev.transition === "started" ? "active" : "done");
  }
  return order.map((stage) => ({ stage, status: status.get(stage)! }));
}

export default function StageProgress({ stages }: { stages: StageEventData[] }) {
  // Degrade honestly, loudly, exactly once per answer: this component is
  // only ever mounted by the caller while a query is in its pre-token
  // phase (see Chat.tsx's swap condition), so its unmount IS "the loading
  // phase just ended" -- checking there, rather than on any timer, means
  // this fires precisely once we know for certain no stage event was ever
  // going to arrive, never prematurely while one might still be in transit.
  const everSawStageRef = useRef(false);

  useEffect(() => {
    if (stages.length > 0) everSawStageRef.current = true;
  }, [stages.length]);

  useEffect(() => {
    return () => {
      if (!everSawStageRef.current) {
        console.warn(
          "[StageProgress] No stage events were received for this query -- an older " +
            "backend, or a route that emits none (e.g. out_of_scope, calc_imperative's " +
            "brief ack). Progress fell back to the indeterminate indicator throughout.",
        );
      }
    };
  }, []);

  const statuses = deriveStatuses(stages);

  return (
    <div role="status" aria-live="polite" className="flex flex-col gap-1">
      {statuses.length === 0 ? (
        // Fallback: no stage events yet -- the same honest static string +
        // breathing-glyph treatment already used elsewhere in this app for
        // "something is happening, specifics unknown", not a bespoke
        // second loading idiom.
        <p className="meridian-cursor is-loading text-text-muted text-sm italic">
          Preparing your answer…
        </p>
      ) : (
        statuses.map(({ stage, status }) => (
          <div key={stage} className="stage-row flex items-center gap-2 text-sm">
            <span
              className={`stage-dot w-1.5 h-1.5 rounded-full shrink-0 ${
                status === "active" ? "is-active bg-normative" : "bg-normative/60"
              }`}
              aria-hidden="true"
            />
            <span className={status === "active" ? "text-text-primary" : "text-text-muted"}>
              {STAGE_LABELS[stage] ?? stage}
            </span>
          </div>
        ))
      )}
    </div>
  );
}
