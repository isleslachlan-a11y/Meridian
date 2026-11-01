"use client";

import { useEffect, useRef, useState } from "react";
import { API_BASE, createMessage, listMessages, postCitationClick, streamQuery } from "@/lib/api";
import { resolveCitation, resolveDecisionCitation } from "@/lib/citations";
import { buildFollowUps } from "@/lib/followups";
import type { CalculatorMeta } from "@/lib/calculators";
import type {
  CalcExtractionResult,
  CalcOfferEventData,
  CalculationItem,
  DecisionsEventData,
  DoneEventData,
  DrawingRecord,
  MessageRecord,
  MetaEventData,
  ProjectRecord,
  ResponseMode,
  SourceItem,
  StageEventData,
} from "@/lib/types";
import AnswerCorpusWatermark from "../AnswerCorpusWatermark";
import MessageContent, { isDecisionCitation } from "../MessageContent";
import DecisionPrecedentPanel from "../decisionRetrieval/DecisionPrecedentPanel";
import DecisionRecordDetailModal from "../decisionRetrieval/DecisionRecordDetailModal";
import FeedbackButtons from "../FeedbackButtons";
import StageProgress from "../StageProgress";
import VerificationNoticeIcon from "../VerificationNoticeIcon";
import CalculatorCard from "./CalculatorCard";
import ExtractionCard from "./ExtractionCard";
import DecisionCaptureButton from "./DecisionCaptureButton";
import DecisionRecordCaptureButton from "./DecisionRecordCaptureButton";
import RightPanelTabs, { type ViewerState } from "./RightPanelTabs";

// Answer surface chrome (Phase 1): see Chat.tsx's identical constant for the
// full reasoning -- routing telemetry stays in logs/query_log.jsonl
// regardless of this flag; this only gates the client-side render.
const DEBUG_ROUTING = process.env.NEXT_PUBLIC_DEBUG_ROUTING === "1";

interface DisplayMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
  route?: string;
  detectedStandards?: string[];
  isCalculationRequest?: boolean;
  queryId?: string;
  logId?: string;
  error?: string;
  sources?: SourceItem[] | null; // undefined = not yet known, null = empty result, [] = none
  calculations?: CalculationItem[];
  // Decision Retrieval -- see Chat.tsx's identical field for the full
  // reasoning. Session-only, not persisted to project-scoped history --
  // same accepted limitation the Firm Precedent Register already has (that
  // register was never wired into this surface at all; this feature is,
  // per its own explicit scope).
  decisions?: DecisionsEventData["decisions"];
  // Answer Surface Chrome, Signal A -- see Chat.tsx's identical field for
  // the full reasoning. AnswerCorpusWatermark.tsx.
  corpusWatermark?: boolean;
  // Response animation (backed by real SSE stage events) -- see Chat.tsx's
  // identical field for the full reasoning.
  stages?: StageEventData[];
  // calc_imperative: extraction quiz card (session-only, not persisted to history)
  extraction?: CalcExtractionResult;
  // calc_advisory: offer banner (session-only, not persisted to history)
  calcOffer?: CalcOfferEventData;
  // Silent failure audit: set when persist()'s POST /projects/{id}/messages
  // fails. This is the write-path that actually matters for Workspace --
  // NOT DoneEventData.conversation_id, which is pg_store's separate,
  // tenant-scoped store with no frontend consumer here (see CLAUDE.md's
  // "Conversation Persistence" section). Previously this failure was
  // silently swallowed by persist()'s own .catch(); still swallowed (must
  // not break the live conversation) but no longer invisible.
  historyNotSaved?: boolean;
}

// Slim banner rendered on calc_advisory turns — invites the user to follow up
// with a proper calculation query. Never auto-submits (prohibition: DO NOT
// silently fire a calculation on advisory phrasing).
function CalcOfferBanner({
  turnText,
  onSubmit,
}: {
  turnText: string;
  onSubmit: (q: string) => void;
}) {
  const [dismissed, setDismissed] = useState(false);
  if (dismissed) return null;
  return (
    <div className="mt-3 flex items-start gap-3 rounded-md border border-border bg-bone px-3 py-2.5 text-sm">
      <span className="shrink-0 text-pine-700 mt-px">🧮</span>
      <div className="flex-1 min-w-0">
        <span className="text-muted">
          A calculator could give you a precise answer — provide the specific
          inputs (area, occupants, etc.) and ask again.
        </span>
        <button
          type="button"
          onClick={() => onSubmit(`Calculate: ${turnText}`)}
          className="ml-2 text-pine-700 underline underline-offset-2 hover:text-pine-900 transition-colors"
        >
          Try it
        </button>
      </div>
      <button
        type="button"
        onClick={() => setDismissed(true)}
        aria-label="Dismiss offer"
        className="text-muted hover:text-pine-700 shrink-0 leading-none transition-colors"
      >
        ✕
      </button>
    </div>
  );
}

const MODE_META: Record<ResponseMode, { label: string }> = {
  concise: { label: "Concise" },
  standard: { label: "Standard" },
  detailed: { label: "Detailed" },
};

function newId() {
  return crypto.randomUUID();
}

function projectInfoFor(project: ProjectRecord) {
  const disciplines =
    project.discipline === "both" ? ["hydraulic", "mechanical"] : [project.discipline];
  return {
    project_name: project.name,
    building_class: project.building_classification || "Not specified",
    disciplines,
    location: project.location,
    jurisdiction: project.jurisdiction,
  };
}

function fromRecord(r: MessageRecord): DisplayMessage {
  return {
    id: r.id,
    role: r.role,
    content: r.content,
    route: r.route || undefined,
    detectedStandards: r.detected_standards,
    isCalculationRequest: r.is_calculation_request,
    queryId: r.query_id || undefined,
    logId: r.log_id || undefined,
    sources: r.sources,
    calculations: r.calculations,
    corpusWatermark: r.corpus_watermark,
  };
}

// Project-scoped conversation pane. Evolved across Phases 2-4: the
// "sources"/"calculation" SSE events populate the right-hand SourcesPanel
// and inline CalculatorCards, "meta"'s is_calculation_request/
// detected_standards drive deterministic follow-up suggestions, and (Phase
// 4) every settled message is persisted via POST /projects/{id}/messages
// and rehydrated on mount -- history now survives a reload or project
// switch. The parent page mounts this with key={project.id}, so a project
// switch is a full remount (fresh hydration fetch, fresh sessionId) rather
// than trying to reconcile state in place.
export default function WorkspaceConversation({
  project,
  onDecisionSaved,
  onDecisionRecordSaved,
}: {
  project: ProjectRecord;
  onDecisionSaved?: () => void;
  // Decision records (clause-anchored firm decisions) -- deliberately a
  // SEPARATE callback from onDecisionSaved above, never reused: that one
  // refreshes DecisionsList (the older, unrelated project-scoped
  // decisions.json-backed feature); this one refreshes DecisionRecordsList.
  onDecisionRecordSaved?: () => void;
}) {
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [mode, setMode] = useState<ResponseMode>("standard");
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [calculatorMeta, setCalculatorMeta] = useState<CalculatorMeta | null>(null);
  const [historyError, setHistoryError] = useState("");
  const sessionId = useRef(newId());

  // PDF viewer panel state — null when panel is closed (Clause tab hidden).
  const [activeViewer, setActiveViewer] = useState<ViewerState | null>(null);
  // Manually-attached drawing (Drawing Library Phase D) — null when Drawing
  // tab hidden. Populated only via DrawingPicker's user-initiated search,
  // never automatically from the chat/SSE pipeline (out of scope here).
  const [selectedDrawing, setSelectedDrawing] = useState<DrawingRecord | null>(null);

  // Decision Retrieval -- see Chat.tsx's identical state for the full
  // reasoning.
  const [decisionModalId, setDecisionModalId] = useState<string | null>(null);

  // "not_in_sources" notice — auto-dismissed after 4 s. Distinct from the
  // panel's own "no_position" sub-state (which opens the panel without marker).
  const [notInSourcesNotice, setNotInSourcesNotice] = useState<string | null>(null);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Clean up the auto-dismiss timer on unmount.
  useEffect(() => {
    return () => {
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    };
  }, []);

  useEffect(() => {
    fetch(`${API_BASE}/calculators/meta`)
      .then((r) => r.json())
      .then(setCalculatorMeta)
      .catch(() => setCalculatorMeta(null));
  }, []);

  useEffect(() => {
    listMessages(project.id)
      .then((records) => {
        // Guard against a real race: if the user already submitted a
        // question before this history fetch resolved (slow network, or
        // just a fast typist), messages already holds their in-progress
        // exchange -- applying server history unconditionally here would
        // silently wipe it. Only hydrate onto a still-empty conversation;
        // read the latest state via the functional updater form rather
        // than the `messages` closure, which could be stale by the time
        // this async callback runs.
        setMessages((prev) => (prev.length === 0 ? records.map(fromRecord) : prev));
      })
      .catch((err) => setHistoryError(err instanceof Error ? err.message : String(err)));
    // project.id is constant for the lifetime of this component instance
    // (the parent remounts via key={project.id} on switch), so this only
    // ever runs once per mount -- not a missing-dependency bug.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function updateMessage(id: string, patch: Partial<DisplayMessage>) {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  }

  function persist(m: DisplayMessage) {
    void createMessage(project.id, {
      role: m.role,
      content: m.content,
      query_id: m.queryId,
      log_id: m.logId,
      route: m.route,
      detected_standards: m.detectedStandards,
      is_calculation_request: m.isCalculationRequest,
      sources: m.sources ?? [],
      calculations: m.calculations,
      corpus_watermark: m.corpusWatermark,
    }).catch(() => {
      // History persistence must never break the live conversation -- same
      // swallow-and-continue principle as the backend's own logging failure
      // handling -- but per the silent failure audit, silent and invisible
      // are different things. Mark this turn so the render below can tell
      // the user their answer streamed correctly but this turn's project
      // history save failed.
      updateMessage(m.id, { historyNotSaved: true });
    });
  }

  function handleCitationClick(
    citationText: string,
    sources: SourceItem[],
    queryId?: string,
    decisionsSynthesis?: DecisionsEventData["decisions"]["synthesis"],
  ) {
    // Decision Retrieval: see Chat.tsx's identical branch for the full
    // reasoning -- must run before resolveCitation() to keep a
    // [decision:<id>] span off the clause-resolution path entirely.
    if (isDecisionCitation(citationText)) {
      const result = resolveDecisionCitation(citationText, decisionsSynthesis ?? []);
      if (result.ok) setDecisionModalId(result.decision.id);
      return;
    }
    const result = resolveCitation(citationText, sources);
    if (result.ok) {
      // Success — open panel with header-line bbox marker.
      setActiveViewer({
        documentId: result.highlight.document_id,
        standard: result.highlight.standard,
        clauseId: result.highlight.clause_id,
        page: result.highlight.regions[0].page,
        bbox: result.highlight.regions[0].bbox,
      });
      setNotInSourcesNotice(null);
      if (queryId) {
        postCitationClick({
          query_id: queryId,
          document_id: result.highlight.document_id,
          clause_id: result.highlight.clause_id,
          outcome: "ok",
        });
      }
    } else if (result.reason === "no_position") {
      // Source found but no bbox — open panel to the page without marker.
      // The panel itself shows the "position not available" notice strip.
      setActiveViewer({
        documentId: result.source.document_id,
        standard: result.standard,
        clauseId: result.clause_id,
        page: result.source.page_number,
        bbox: null,
      });
      setNotInSourcesNotice(null);
      if (queryId) {
        postCitationClick({
          query_id: queryId,
          document_id: result.document_id,
          clause_id: result.clause_id,
          outcome: "no_position",
        });
      }
    } else {
      // not_in_sources — clause was cited but not retrieved; no panel.
      // Show a distinct notice strip in the conversation area instead.
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
      setNotInSourcesNotice(
        `${citationText} isn't backed by anything Meridian retrieved for this answer — unconfirmed, so verify it independently.`,
      );
      noticeTimerRef.current = setTimeout(() => setNotInSourcesNotice(null), 4000);
      if (queryId) {
        postCitationClick({
          query_id: queryId,
          document_id: result.standard,
          clause_id: result.clause_id,
          outcome: "not_in_sources",
        });
      }
    }
  }

  async function submit(question: string) {
    const q = question.trim();
    if (!q || streaming) return;

    const userMsg: DisplayMessage = { id: newId(), role: "user", content: q };
    const assistantId = newId();
    const assistantMsg: DisplayMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      streaming: true,
    };

    const historyForRequest = [...messages, userMsg].map((m) => ({
      role: m.role,
      content: m.content,
    }));

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setInput("");
    setStreaming(true);
    persist(userMsg);

    // Tracked alongside (not read back from) React state, since state
    // updates are async -- this is what gets persisted once the message
    // settles, a plain snapshot of whatever the switch below has applied.
    const snapshot: DisplayMessage = { ...assistantMsg };

    try {
      for await (const evt of streamQuery({
        query: q,
        mode,
        history: historyForRequest,
        session_id: sessionId.current,
        project_info: projectInfoFor(project),
      })) {
        switch (evt.event) {
          case "query_id":
            snapshot.queryId = evt.data.query_id as string;
            updateMessage(assistantId, { queryId: snapshot.queryId });
            break;
          case "meta": {
            const meta = evt.data as unknown as MetaEventData;
            snapshot.route = meta.route;
            snapshot.detectedStandards = meta.detected_standards;
            snapshot.isCalculationRequest = meta.is_calculation_request;
            snapshot.corpusWatermark = meta.corpus_watermark;
            updateMessage(assistantId, {
              route: snapshot.route,
              detectedStandards: snapshot.detectedStandards,
              isCalculationRequest: snapshot.isCalculationRequest,
              corpusWatermark: snapshot.corpusWatermark,
            });
            break;
          }
          case "stage": {
            // Response animation -- session-only, like extraction/calcOffer
            // below: deliberately NOT written to `snapshot`, so it's never
            // part of what persist() saves. In-progress stage state has no
            // meaning once the answer is done or reloaded from history.
            const stage = evt.data as unknown as StageEventData;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, stages: [...(m.stages ?? []), stage] } : m,
              ),
            );
            break;
          }
          case "token":
            snapshot.content += evt.data.text as string;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: m.content + (evt.data.text as string) } : m,
              ),
            );
            break;
          case "correction":
            snapshot.content = evt.data.text as string;
            updateMessage(assistantId, { content: snapshot.content });
            break;
          case "sources":
            snapshot.sources = (evt.data.sources as SourceItem[]) ?? [];
            updateMessage(assistantId, { sources: snapshot.sources });
            break;
          case "calculation":
            snapshot.calculations = (evt.data.calculations as CalculationItem[]) ?? [];
            updateMessage(assistantId, { calculations: snapshot.calculations });
            break;
          case "decisions": {
            // Session-only, like stage above -- deliberately NOT written to
            // `snapshot` (persist()'s POST /projects/{id}/messages body has
            // no decisions field; see DisplayMessage.decisions' own comment
            // for why this matches the Firm Precedent Register's existing,
            // accepted limitation).
            const decisionsData = evt.data as unknown as DecisionsEventData;
            updateMessage(assistantId, { decisions: decisionsData.decisions });
            break;
          }
          case "calc_extraction": {
            // calc_imperative route: show the confirmation quiz card
            const extData = evt.data as { extraction: CalcExtractionResult };
            snapshot.extraction = extData.extraction;
            updateMessage(assistantId, { extraction: snapshot.extraction });
            break;
          }
          case "calc_offer": {
            // calc_advisory route: show the calculation offer banner
            const offerData = evt.data as unknown as CalcOfferEventData;
            snapshot.calcOffer = offerData;
            updateMessage(assistantId, { calcOffer: snapshot.calcOffer });
            break;
          }
          case "done": {
            const done = evt.data as unknown as DoneEventData;
            snapshot.route = done.route;
            snapshot.logId = done.log_id ?? undefined;
            snapshot.error = done.error ?? undefined;
            updateMessage(assistantId, {
              streaming: false,
              route: snapshot.route,
              logId: snapshot.logId,
              error: snapshot.error,
            });
            break;
          }
          case "error":
            snapshot.error = evt.data.message as string;
            updateMessage(assistantId, { streaming: false, error: snapshot.error });
            break;
        }
      }
    } catch (err) {
      snapshot.error = err instanceof Error ? err.message : String(err);
      updateMessage(assistantId, { streaming: false, error: snapshot.error });
    } finally {
      setStreaming(false);
      if (!snapshot.error) {
        persist(snapshot);
      }
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    void submit(input);
  }

  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
  const focusedSources = lastAssistant?.sources ?? null;
  const focusedSourcesLoading = !!lastAssistant?.streaming;

  return (
    // lg:min-h-screen -- the same viewport-tied-floor fix applied at each
    // block boundary up the Workspace tree (see workspace/layout.tsx and
    // [projectId]/page.tsx). This is the row that actually contains the
    // reported bug: RightPanelTabs' bg-surface-recessed panel stretches to
    // match this row via flex, so without a real floor here the row (and
    // the panel) stopped short of the viewport whenever the conversation +
    // panel content was shorter than the page -- visible as a dead band
    // below a distinctly-colored panel, where the same shortfall on a
    // flat-background page is invisible.
    <div className="flex flex-col lg:flex-row flex-1 min-w-0 lg:min-h-screen">
      <div className="flex-1 mx-auto max-w-3xl w-full px-4 sm:px-6 py-8 flex flex-col gap-6 min-w-0">
        {historyError && (
          <p role="alert" className="text-error text-sm">
            Could not load conversation history: {historyError}
          </p>
        )}

        {/* "not_in_sources" notice — citation clicked but clause not retrieved.
            This is Meridian's hallucination signal (the model cited something
            retrieval never returned) -- citation-resolution axis,
            --color-citation-unresolved, deliberately red and dotted-bordered
            so it is never confusable with --color-precedent's amber/dashed
            treatment at a glance (see globals.css and CLAUDE.md's "Standards
            Specialist Theming" -> "The hallucination signal" for the
            structural reasoning). role="status", not "alert" -- this is a
            persistent state of a piece of content, not a stream failure;
            role="alert" is reserved for those (Chat.tsx's m.error line).
            Distinct from the panel's internal "no_position" strip (sky,
            citation-resolved-but-position-unknown -- a different state on
            the same axis, not this one). */}
        {notInSourcesNotice && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-start gap-2 text-sm text-citation-unresolved-ink bg-citation-unresolved-subtle border border-dotted border-citation-unresolved rounded-lg px-4 py-2.5 shrink-0"
          >
            <span className="shrink-0 mt-px">🔍</span>
            <span className="flex-1">{notInSourcesNotice}</span>
            <button
              type="button"
              onClick={() => setNotInSourcesNotice(null)}
              aria-label="Dismiss notice"
              className="text-citation-unresolved hover:text-citation-unresolved-ink shrink-0 ml-2 leading-none"
            >
              ✕
            </button>
          </div>
        )}
        {messages.length === 0 && (
          <div className="text-center py-12">
            <p className="text-muted">
              Ask a standards or calculation question for {project.name}.
            </p>
          </div>
        )}

        <div className="flex flex-col gap-5">
          {messages.map((m) => {
            const isLastAssistant = m.id === lastAssistant?.id;
            const followUps =
              isLastAssistant && !m.streaming && !m.error && m.detectedStandards
                ? buildFollowUps(m.detectedStandards, project.jurisdiction, !!m.isCalculationRequest)
                : [];
            return (
              <div key={m.id} className={m.role === "user" ? "self-end max-w-[85%]" : "max-w-[85%]"}>
                {m.role === "user" ? (
                  <div className="bg-pine-900 text-cream rounded-lg px-4 py-2.5">
                    <p className="whitespace-pre-wrap">{m.content}</p>
                  </div>
                ) : (
                  <div className="relative group bg-bone border border-border rounded-lg px-4 py-3">
                    {m.corpusWatermark && <AnswerCorpusWatermark />}
                    {DEBUG_ROUTING && m.detectedStandards && m.detectedStandards.length > 0 && (
                      <p className="text-xs text-muted mb-2">
                        Detected: {m.detectedStandards.join(", ")}
                        {m.route && ` · route: ${m.route}`}
                      </p>
                    )}
                    <VerificationNoticeIcon />
                    {m.streaming && m.content === "" ? (
                      // Response animation (backed by real SSE stage
                      // events) -- see Chat.tsx's identical swap for the
                      // full reasoning; StageProgress.tsx itself degrades
                      // to an equivalent honest indeterminate treatment.
                      <StageProgress stages={m.stages ?? []} />
                    ) : (
                      <MessageContent
                        text={m.content}
                        onCitationClick={
                          m.sources?.length || m.decisions?.synthesis.length
                            ? (txt) =>
                                handleCitationClick(txt, m.sources ?? [], m.queryId, m.decisions?.synthesis)
                            : undefined
                        }
                      />
                    )}
                    {m.calculations?.map((c, i) => (
                      <CalculatorCard key={i} calculation={c} meta={calculatorMeta} />
                    ))}
                    {/* calc_imperative: confirmation quiz card */}
                    {m.extraction && !m.streaming && (
                      <ExtractionCard extraction={m.extraction} />
                    )}
                    {/* calc_advisory: calculation offer banner */}
                    {m.calcOffer && !m.streaming && (
                      <CalcOfferBanner turnText={m.calcOffer.turn_text} onSubmit={submit} />
                    )}
                    {m.error && <p className="text-error text-sm mt-2">⚠ {m.error}</p>}
                    {!m.streaming && !m.error && m.historyNotSaved && (
                      // role="status", not error -- the answer above is
                      // correct and complete; only this turn's save to
                      // project history failed. See Chat.tsx's identical
                      // pattern for the reasoning.
                      <p role="status" className="text-text-muted text-sm mt-2">
                        Not saved to project history — this answer is still complete and correct.
                      </p>
                    )}
                    {followUps.length > 0 && (
                      <div className="flex flex-wrap gap-2 mt-3">
                        {followUps.map((f) => (
                          <button
                            key={f}
                            type="button"
                            onClick={() => void submit(f)}
                            disabled={streaming}
                            className="text-xs border border-border rounded-full px-3 py-1.5 bg-cream hover:border-pine-700 transition-colors disabled:opacity-50"
                          >
                            {f}
                          </button>
                        ))}
                      </div>
                    )}
                    {!m.streaming && !m.error && m.queryId && m.logId && (
                      <div className="mt-3 flex items-center justify-between gap-3">
                        <FeedbackButtons
                          queryId={m.queryId}
                          logId={m.logId}
                          query={messages[messages.findIndex((x) => x.id === m.id) - 1]?.content ?? ""}
                          response={m.content}
                        />
                        <div className="flex items-center gap-3">
                          <DecisionCaptureButton
                            projectId={project.id}
                            queryId={m.queryId}
                            defaultTitle={messages[messages.findIndex((x) => x.id === m.id) - 1]?.content ?? ""}
                            availableCitations={(m.sources ?? []).map((s) =>
                              s.clause_id ? `${s.document_id} ${s.clause_id}` : s.document_id,
                            )}
                            onSaved={onDecisionSaved}
                          />
                          <DecisionRecordCaptureButton
                            project={project}
                            userQuestion={messages[messages.findIndex((x) => x.id === m.id) - 1]?.content ?? ""}
                            answerText={m.content}
                            sources={m.sources ?? []}
                            queryId={m.queryId}
                            onSaved={onDecisionRecordSaved}
                          />
                        </div>
                      </div>
                    )}
                    {!m.streaming && m.decisions && (
                      <div className="mt-3">
                        <DecisionPrecedentPanel decisions={m.decisions} />
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {decisionModalId && (
          <DecisionRecordDetailModal decisionId={decisionModalId} onClose={() => setDecisionModalId(null)} />
        )}

        <form onSubmit={handleSubmit} className="sticky bottom-6 flex flex-col gap-2">
          <div className="flex gap-2 text-xs">
            {(Object.keys(MODE_META) as ResponseMode[]).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`px-2.5 py-1 rounded-full border transition-colors ${
                  mode === m
                    ? "border-pine-800 bg-pine-900 text-cream"
                    : "border-border text-muted hover:border-pine-700"
                }`}
              >
                {MODE_META[m].label}
              </button>
            ))}
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={streaming}
              placeholder="Ask a standards or calculation question…"
              className="flex-1 border border-border rounded-lg px-4 py-2.5 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40 disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={streaming || !input.trim()}
              className="px-5 py-2.5 rounded-lg bg-pine-900 text-cream disabled:opacity-50 hover:bg-pine-800 transition-colors"
            >
              {streaming ? "…" : "Send"}
            </button>
          </div>
        </form>
      </div>

      <RightPanelTabs
        sources={focusedSources}
        sourcesLoading={focusedSourcesLoading}
        viewerState={activeViewer}
        onDismissViewer={() => setActiveViewer(null)}
        selectedDrawing={selectedDrawing}
        onSelectDrawing={setSelectedDrawing}
      />
    </div>
  );
}
