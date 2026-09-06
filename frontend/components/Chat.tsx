"use client";

import { useEffect, useRef, useState } from "react";
import { getConversation, postCitationClick, streamQuery } from "@/lib/api";
import { resolveCitation } from "@/lib/citations";
import { useStandardsLayout } from "@/lib/standardsLayoutContext";
import type {
  DoneEventData,
  MetaEventData,
  PrecedentEventData,
  PrecedentRecord,
  ResponseMode,
  SourceItem,
} from "@/lib/types";
import MessageContent from "./MessageContent";
import FeedbackButtons from "./FeedbackButtons";
import PrecedentPanel from "./precedents/PrecedentPanel";
import MeridianMark from "./MeridianMark";
import MeridianIdleCursor from "./MeridianIdleCursor";
import SourcesInScope from "./SourcesInScope";
import PdfViewerPanel, { type PdfViewerPanelProps } from "./workspace/PdfViewerPanel";

// Same derivation RightPanelTabs.tsx uses -- PdfViewerPanel's own props
// minus the onDismiss callback, which the panel host (this component)
// supplies itself rather than the caller.
type ViewerState = Omit<PdfViewerPanelProps, "onDismiss">;

interface DisplayMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
  route?: string;
  routeReason?: string;
  detectedStandards?: string[];
  queryId?: string;
  logId?: string;
  error?: string;
  // Firm Precedent Register (demo-tier) -- populated only if a "precedent"
  // SSE event arrives for this turn; absent (undefined) otherwise, never an
  // empty array standing in for "checked, found nothing" (PrecedentPanel
  // itself is simply never rendered in that case).
  precedents?: PrecedentRecord[];
  // Citation click-to-source-viewer (ported from WorkspaceConversation.tsx).
  // undefined = not yet known (still streaming), [] = generation completed
  // with no sources, non-empty = what MessageContent's onCitationClick
  // resolves against for THIS message specifically (per-message closure --
  // see the "sources" case below).
  sources?: SourceItem[];
}

const MODE_META: Record<ResponseMode, { label: string; speed: string }> = {
  concise: { label: "Concise", speed: "fast — ~2-5s" },
  standard: { label: "Standard", speed: "balanced — ~10-30s" },
  detailed: { label: "Detailed", speed: "thorough — ~30-60s" },
};

// Mirrors RESPONSE_DISCLAIMER in streamlit_app/pages/01_Standards_Specialist.py --
// rendered as a separate footer (not stored in message content) rather than
// appended to the response text, so it never gets sent back as conversation
// history on the next turn.
const RESPONSE_DISCLAIMER =
  "Preliminary reference only. All clause numbers, table references and calculated " +
  "values must be verified against the current adopted edition of the relevant standard " +
  "before use in design documentation. This output does not constitute professional " +
  "engineering advice.";

const SUGGESTED_QUESTIONS = [
  "What ventilation rate does AS 1668.2 require for an open plan office?",
  "Is a TMV required on all hot water outlets under NCC?",
  "What are the backflow prevention requirements for a commercial kitchen?",
  "Size a copper pipe for 12 private WCs and 12 basins",
];

function newId() {
  return crypto.randomUUID();
}

interface ChatProps {
  // Set only when navigated to via the Standards query-history panel
  // (Prompt 32 Phase 2) -- loads that conversation's prior messages and
  // attaches subsequent turns to it via QueryRequestBody.conversation_id.
  // Omitted (undefined) for a fresh chat, which is the "/" route's default.
  initialConversationId?: string;
}

export default function Chat({ initialConversationId }: ChatProps = {}) {
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  // Mode Control, Phase 6: mode is a per-conversation control, not a
  // stored account preference -- it lives only in this component's state
  // (always defaults to "standard" here) and is sent per-request in
  // submit() below, never persisted to a profile or carried forward by
  // this component itself. Per-conversation scoping is enforced by the
  // PARENT, not here: chat/[conversationId]/page.tsx renders this
  // component with key={conversationId}, so switching conversations always
  // remounts a fresh instance (mirroring workspace/[projectId]/page.tsx's
  // identical key={project.id} pattern) -- there is no reset logic in this
  // file because none is needed once the parent keys correctly.
  const [mode, setMode] = useState<ResponseMode>("standard");
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [conversationId, setConversationId] = useState<string | undefined>(initialConversationId);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(!!initialConversationId);
  const sessionId = useRef(newId());
  const abortRef = useRef<AbortController | null>(null);

  // PDF source viewer panel state (ported from WorkspaceConversation.tsx) --
  // null when the panel is closed. Single instance, never a stack: opening a
  // second citation while one is already open replaces this value in place.
  const [activeViewer, setActiveViewer] = useState<ViewerState | null>(null);
  // "not_in_sources" notice -- auto-dismissed after 4s, same convention as
  // WorkspaceConversation.tsx.
  const [notInSourcesNotice, setNotInSourcesNotice] = useState<string | null>(null);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const { setHistoryCollapsed } = useStandardsLayout();

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    };
  }, []);

  // Recover QueryHistoryPanel's desktop column width while the viewer panel
  // is open (Phase 0 width audit) -- mirrors, not shares, activeViewer's
  // open/closed state.
  useEffect(() => {
    setHistoryCollapsed(activeViewer !== null);
  }, [activeViewer, setHistoryCollapsed]);

  // Never leave QueryHistoryPanel collapsed after this component unmounts
  // (e.g. navigating to Calculators) -- the collapse is this component's to
  // own for its lifetime, not a state the layout should be left holding.
  useEffect(() => {
    return () => setHistoryCollapsed(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function handleCitationClick(citationText: string, sources: SourceItem[], queryId?: string) {
    const result = resolveCitation(citationText, sources);
    if (result.ok) {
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
      // not_in_sources -- clause was cited but not retrieved; no panel.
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

  useEffect(() => {
    if (!initialConversationId) return;
    let cancelled = false;
    getConversation(initialConversationId)
      .then((conv) => {
        if (cancelled) return;
        const loaded: DisplayMessage[] = conv.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          route: m.payload.route,
          detectedStandards: m.payload.detected_standards,
          queryId: m.payload.query_id,
          // dual_logging.py persists "sources" in the same payload jsonb --
          // rehydrating it here is what makes citations in a reloaded past
          // conversation clickable, not just same-session live messages.
          sources: m.payload.sources,
        }));
        setMessages(loaded);
        setHistoryLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setHistoryError(err instanceof Error ? err.message : String(err));
        setHistoryLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [initialConversationId]);

  function updateMessage(id: string, patch: Partial<DisplayMessage>) {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  }

  async function submit(question: string) {
    const q = question.trim();
    if (!q || streaming) return; // client-side concurrent-submit guard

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
    // A fresh answer starts with the viewer panel closed by default -- an
    // open panel from a previous answer's citation shouldn't linger over a
    // new, unrelated question.
    setActiveViewer(null);
    setNotInSourcesNotice(null);
    if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      for await (const evt of streamQuery(
        {
          query: q,
          mode,
          history: historyForRequest,
          session_id: sessionId.current,
          conversation_id: conversationId,
        },
        controller.signal,
      )) {
        switch (evt.event) {
          case "query_id":
            updateMessage(assistantId, { queryId: evt.data.query_id as string });
            break;
          case "meta": {
            const meta = evt.data as unknown as MetaEventData;
            updateMessage(assistantId, {
              route: meta.route,
              routeReason: meta.route_reason ?? undefined,
              detectedStandards: meta.detected_standards,
            });
            break;
          }
          case "token":
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: m.content + (evt.data.text as string) } : m,
              ),
            );
            break;
          case "correction":
            updateMessage(assistantId, { content: evt.data.text as string });
            break;
          case "sources":
            updateMessage(assistantId, { sources: (evt.data.sources as SourceItem[]) ?? [] });
            break;
          case "precedent": {
            const precedentData = evt.data as unknown as PrecedentEventData;
            updateMessage(assistantId, { precedents: precedentData.precedents });
            break;
          }
          case "done": {
            const done = evt.data as unknown as DoneEventData;
            updateMessage(assistantId, {
              streaming: false,
              route: done.route,
              logId: done.log_id,
              error: done.error ?? undefined,
            });
            // First turn of a fresh chat has no conversationId yet -- the
            // server creates the row and returns its id here so every
            // subsequent turn in this session attaches to the same
            // conversation instead of creating a new one each time.
            if (!conversationId && done.conversation_id) {
              setConversationId(done.conversation_id);
              // No navigation happens here (URL stays "/"), so
              // QueryHistoryPanel.tsx (a route-group sibling, not an
              // ancestor/descendant of this component) wouldn't otherwise
              // learn a new conversation now exists until its own next
              // pathname-triggered refetch.
              window.dispatchEvent(new Event("meridian:conversation-updated"));
            }
            break;
          }
          case "error":
            updateMessage(assistantId, {
              streaming: false,
              error: evt.data.message as string,
            });
            break;
        }
      }
    } catch (err) {
      updateMessage(assistantId, {
        streaming: false,
        error: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    void submit(input);
  }

  if (historyLoading) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-12 text-center text-muted text-sm">
        Loading conversation…
      </div>
    );
  }

  if (historyError) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-12 text-center">
        <p role="alert" className="text-error text-sm">
          Couldn&rsquo;t load this conversation: {historyError}
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col lg:flex-row min-w-0">
      <div className="flex-1 min-w-0 mx-auto max-w-3xl px-6 py-8 flex flex-col gap-6">
      {/* "not_in_sources" notice -- citation clicked but clause not
          retrieved (Meridian's hallucination signal). Identical treatment
          to WorkspaceConversation.tsx's own notice -- see CLAUDE.md's
          "Standards Specialist Theming" -> citation-resolution axis for why
          this is deliberately red/dotted, never amber, and role="status"
          not "alert" (a persistent content state, not a stream failure). */}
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
          <h1 className="font-display font-semibold text-3xl text-pine-900 mb-2">
            <MeridianMark /> Standards Specialist
          </h1>
          <p className="text-muted mb-8">
            Ask a compliance question. Every answer cites the exact clause.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 max-w-2xl mx-auto">
            {SUGGESTED_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => void submit(q)}
                className="text-left text-sm border border-border rounded-lg px-4 py-3 bg-bone hover:border-pine-700 transition-colors"
              >
                {q}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-col gap-5">
        {messages.map((m) => (
          <div key={m.id} className={m.role === "user" ? "self-end max-w-[85%]" : "max-w-[85%]"}>
            {m.role === "user" ? (
              <div className="bg-pine-900 text-cream rounded-lg px-4 py-2.5">
                <p className="whitespace-pre-wrap">{m.content}</p>
              </div>
            ) : (
              // Surface unification (theming prompt, Phase 3): no background,
              // no border, no box-shadow -- sits directly on --surface, same
              // as the page body. Boundary comes from typographic rhythm
              // (the mb-2/mt-2/mt-3 spacing already present below) and at
              // most one hairline rule (the <hr>, retokenised to --rule) --
              // reaching for a second visual device would mean the spacing
              // is wrong. PrecedentPanel is explicitly exempted: it keeps its
              // own cordoned border/fill, never flush on this plane.
              <div>
                {m.detectedStandards && m.detectedStandards.length > 0 && (
                  <p className="text-xs text-text-muted mb-2">
                    Detected: {m.detectedStandards.join(", ")}
                    {m.route && ` · route: ${m.route}`}
                  </p>
                )}
                {m.streaming && m.content === "" ? (
                  // One honest static string -- not a timer cycling through
                  // plausible-sounding stages. Recon (Phase 0) confirmed the
                  // SSE stream emits no in-progress stage events (meta fires
                  // once, after routing already resolved; nothing marks
                  // retrieval/clause-resolution/drafting as "happening now"),
                  // so a per-stage status line would be fabricated. Known,
                  // named gap this leaves open: on agent/detailed routes the
                  // silent window between meta and first token is 30-120s,
                  // and one static string is thin cover for that -- the
                  // honest fix is a backend prompt that emits real stage
                  // events (meta already carries route, so even a coarse
                  // route-derived line would be truthful and free). Not
                  // solved here.
                  <p
                    role="status"
                    aria-live="polite"
                    className="meridian-cursor is-loading text-text-muted text-sm italic"
                  >
                    Preparing your answer…
                  </p>
                ) : (
                  <MessageContent
                    text={m.content}
                    cursorState={m.streaming ? "streaming" : null}
                    onCitationClick={
                      m.sources?.length
                        ? (txt) => handleCitationClick(txt, m.sources!, m.queryId)
                        : undefined
                    }
                  />
                )}
                {m.error && (
                  <p role="alert" className="text-error text-sm mt-2">⚠ {m.error}</p>
                )}
                {!m.streaming && !m.error && m.content && (
                  <>
                    <hr className="border-rule my-3" />
                    <p className="text-xs text-text-muted italic">⚠ {RESPONSE_DISCLAIMER}</p>
                  </>
                )}
                {!m.streaming && !m.error && m.queryId && m.logId && (
                  <div className="mt-3">
                    <FeedbackButtons
                      queryId={m.queryId}
                      logId={m.logId}
                      query={messages[messages.findIndex((x) => x.id === m.id) - 1]?.content ?? ""}
                      response={m.content}
                    />
                  </div>
                )}
                {!m.streaming && m.precedents && m.precedents.length > 0 && (
                  <div className="mt-3">
                    <PrecedentPanel precedents={m.precedents} />
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      <form onSubmit={handleSubmit} className="sticky bottom-6 flex flex-col gap-2">
        {/* Sources In Scope (Phase 7) -- above the mode-selector row so it's
            visible on every screen state (not just the empty-state header),
            right where the user is about to ask a question. Confirmed
            anchor via explicit sign-off before this was built. */}
        <SourcesInScope />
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
          <span className="text-muted self-center">{MODE_META[mode].speed}</span>
        </div>
        <div className="flex gap-2 items-center">
          {/* Idle Meridian cursor -- only while no query is in flight; the
              in-flight representation is the ::after cursor on the answer
              itself (see globals.css), not this element blinking alongside it. */}
          {!streaming && <MeridianIdleCursor />}
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={streaming}
            placeholder="Ask a compliance question or request a calculation..."
            className="flex-1 border border-border rounded-lg px-4 py-2.5 bg-cream focus:outline-none focus:border-pine-700 disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={streaming || !input.trim()}
            className="px-5 py-2.5 rounded-lg bg-pine-900 text-cream disabled:opacity-50 hover:bg-pine-800 transition-colors"
          >
            {streaming ? "..." : "Send"}
          </button>
        </div>
      </form>
      </div>

      {activeViewer && (
        <aside className="w-full lg:w-[440px] lg:shrink-0 border-t lg:border-t-0 lg:border-l border-border bg-surface-recessed flex flex-col min-h-0">
          <PdfViewerPanel {...activeViewer} onDismiss={() => setActiveViewer(null)} />
        </aside>
      )}
    </div>
  );
}
