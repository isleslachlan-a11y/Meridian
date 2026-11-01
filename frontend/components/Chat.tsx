"use client";

import { useEffect, useRef, useState } from "react";
import { getConversation, postCitationClick, setConversationVisibility, streamQuery } from "@/lib/api";
import { categorizeError, CATEGORY_LABEL, type ApiErrorCategory } from "@/lib/apiErrors";
import { resolveCitation, resolveDecisionCitation } from "@/lib/citations";
import { useRotatingPlaceholder } from "@/lib/useRotatingPlaceholder";
import type {
  ConversationVisibility,
  DecisionsEventData,
  DoneEventData,
  MetaEventData,
  PrecedentEventData,
  PrecedentRecord,
  ResponseMode,
  SourceItem,
  StageEventData,
} from "@/lib/types";
import AnswerCorpusWatermark from "./AnswerCorpusWatermark";
import MessageContent, { isDecisionCitation } from "./MessageContent";
import DecisionPrecedentPanel from "./decisionRetrieval/DecisionPrecedentPanel";
import DecisionRecordDetailModal from "./decisionRetrieval/DecisionRecordDetailModal";
import FeedbackButtons from "./FeedbackButtons";
import PrecedentPanel from "./precedents/PrecedentPanel";
import MeridianMark from "./MeridianMark";
import SourcesInScope from "./SourcesInScope";
import StageProgress from "./StageProgress";
import VerificationNoticeIcon from "./VerificationNoticeIcon";
import PdfViewerPanel, { type PdfViewerPanelProps } from "./workspace/PdfViewerPanel";
import ResizablePdfPane from "./workspace/ResizablePdfPane";

// Answer surface chrome (Phase 1): routing telemetry is developer
// instrumentation, not user-facing content -- gated behind this build-time
// flag rather than deleted or always-shown. Same NEXT_PUBLIC_* convention
// as API_BASE (frontend/lib/api.ts); read once at module scope since it
// never changes at runtime.
const DEBUG_ROUTING = process.env.NEXT_PUBLIC_DEBUG_ROUTING === "1";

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
  // Silent failure audit: true only when the "done" event's own
  // conversation_id came back explicitly null -- the backend's write-path
  // persist (pg_store.persist_query()) failed after this answer already
  // streamed successfully. Never inferred from logId/queryId; those two
  // fail independently (see dual_logging.py's log_completed_query()).
  notSaved?: boolean;
  // Answer Surface Chrome, Signal A -- the real per-answer corpus_gate
  // decision for THIS turn (meta.corpus_watermark), or the persisted value
  // when reloading a past conversation. Never inferred from anything
  // session-level. See AnswerCorpusWatermark.tsx.
  corpusWatermark?: boolean;
  // Response animation (backed by real SSE stage events) -- every "stage"
  // SSE event received for this turn, in arrival order. Absent/[] both mean
  // "none yet" to StageProgress.tsx, which itself distinguishes "still
  // loading, nothing arrived yet" from "never will" via its own unmount
  // check -- never rehydrated from a reloaded past conversation (a
  // finished answer has no in-progress state to show).
  stages?: StageEventData[];
  // Firm Precedent Register (demo-tier) -- populated only if a "precedent"
  // SSE event arrives for this turn; absent (undefined) otherwise, never an
  // empty array standing in for "checked, found nothing" (PrecedentPanel
  // itself is simply never rendered in that case).
  precedents?: PrecedentRecord[];
  // Decision Retrieval -- populated only if a "decisions" SSE event arrives
  // for this turn (four buckets: synthesis/additional/earlier_edition/
  // needs_review); absent (undefined) otherwise, same "never a synthetic
  // empty-buckets object standing in for absence" convention as
  // `precedents` above -- DecisionPrecedentPanel itself is simply never
  // rendered in that case.
  decisions?: DecisionsEventData["decisions"];
  // Citation click-to-source-viewer (ported from WorkspaceConversation.tsx).
  // undefined = not yet known (still streaming), [] = generation completed
  // with no sources, non-empty = what MessageContent's onCitationClick
  // resolves against for THIS message specifically (per-message closure --
  // see the "sources" case below).
  sources?: SourceItem[];
}

// Composer redesign: `description` is the one-line "what this actually
// costs/changes" text, surfaced both as each <option>'s native `title`
// (hover) and as always-visible text for the currently-selected mode
// below the dropdown -- relying on hover alone excludes touch/keyboard
// users from ever seeing it. Values here describe REAL differences
// (retrieval depth, iteration budget, synthesis instruction -- see
// agent/orchestrator.py's _MODE_CONFIGS / agent/prompts.py's
// RESPONSE_MODES), not just speed. Model mapping and depth are unchanged
// by this prompt -- see CLAUDE.md's mode contract for the source of truth.
const MODE_META: Record<ResponseMode, { label: string; speed: string; description: string }> = {
  concise: {
    label: "Concise",
    speed: "~2-5s",
    description: "One paragraph, the key clause only. Fastest, least thorough.",
  },
  standard: {
    label: "Standard",
    speed: "~10-30s",
    description: "Proportionate detail for most questions. The default.",
  },
  detailed: {
    label: "Detailed",
    speed: "~30-60s",
    description: "Full working, every exception, a Key Actions list. Slowest, most thorough.",
  },
};

// Composer redesign: three placeholder strings describing the SHAPE of
// what can be asked, not curated queries known to succeed -- replaces the
// deleted SUGGESTED_QUESTIONS chips, which this prompt's own reasoning
// (and Phase 0's confirmation that they're referenced nowhere else --
// no tests, no onboarding) explicitly rejected as biasing feedback toward
// known-good paths.
const ROTATING_PLACEHOLDERS = [
  "Ask about a clause, its scope, and what it actually requires…",
  "Describe a system and ask whether it complies…",
  "Give inputs and ask for a calculation with its basis…",
] as const;

const COMPOSER_MAX_HEIGHT_PX = 240;

function newId() {
  return crypto.randomUUID();
}

// Send icon -- an arrow, replacing the old "Send" text button. Same
// hand-rolled inline-SVG convention as every other icon in this codebase
// (AppRail.tsx, HistorySection.tsx, etc.) -- there is no icon package
// dependency anywhere in this project to reuse, so "the existing icon
// library" means this established pattern, not an npm package.
function SendIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M12 19V5M12 5l-6 6M12 5l6 6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

// Loading state for the send button while a response streams -- a plain
// spinning ring (Tailwind's animate-spin, no new dependency). Neither
// existing loading idiom in this codebase fits a small round icon button:
// .meridian-cursor's breathing pulse is reserved for the answer/composer-
// glyph context, and the skeleton animate-pulse shapes are for
// content-shaped placeholders, not a single small control.
function SendLoadingIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" className="animate-spin" aria-hidden="true">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.3" strokeWidth="2.5" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
    </svg>
  );
}

// Conversation ownership and visibility (Phase 4) -- same hand-rolled
// inline-SVG convention as every other icon in this file/HistorySection.tsx.
function LockIcon() {
  return (
    <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className="inline-block shrink-0">
      <rect x="5" y="11" width="14" height="9" rx="1.5" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  );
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
  const [composerFocused, setComposerFocused] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [conversationId, setConversationId] = useState<string | undefined>(initialConversationId);
  const [historyError, setHistoryError] = useState<{ category: ApiErrorCategory; message: string } | null>(null);
  const [historyLoading, setHistoryLoading] = useState(!!initialConversationId);
  // Conversation ownership and visibility (Phase 4). null until a
  // conversation actually exists in Postgres -- a brand-new, not-yet-saved
  // chat has no visibility/ownership to represent yet (isOwner below
  // defaults to true for that case, since project_id is never sent from
  // this component -- see submit()'s streamQuery() call -- so every
  // conversation created here is always this caller's own private thread
  // by construction; wiring a real project selector into this composer is
  // a separate, still-needed prompt, not this one).
  const [conversationMeta, setConversationMeta] = useState<{
    visibility: ConversationVisibility;
    isOwner: boolean;
    authorDisplayName: string | null;
    authorInitials: string | null;
  } | null>(null);
  const [visibilityUpdating, setVisibilityUpdating] = useState(false);
  const isOwner = conversationMeta ? conversationMeta.isOwner : true;
  const sessionId = useRef(newId());
  const abortRef = useRef<AbortController | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  // Tracks the previous streaming value so the autofocus-after-response
  // effect can detect the true→false transition specifically, not just
  // "streaming is currently false" (which is also true before the very
  // first message and would otherwise fight the mount-time autofocus).
  const wasStreamingRef = useRef(false);

  // Rotating placeholder animates only while the composer is both empty
  // AND unfocused -- pauses/clears the instant either condition changes,
  // per the explicit requirement. `input` (not a separate "has typed"
  // flag) is the single source of truth for emptiness, matching what the
  // textarea itself already tracks.
  const placeholderActive = !composerFocused && input === "";
  const rotatingPlaceholder = useRotatingPlaceholder(ROTATING_PLACEHOLDERS, placeholderActive);
  // Guards a manually-triggered Retry against a stale in-flight response --
  // subsumes the effect's own cancelled-on-unmount check below, since
  // loadConversation() is now called from both the effect and the retry
  // button, not just the effect.
  const loadIdRef = useRef(0);

  // PDF source viewer panel state (ported from WorkspaceConversation.tsx) --
  // null when the panel is closed. Single instance, never a stack: opening a
  // second citation while one is already open replaces this value in place.
  const [activeViewer, setActiveViewer] = useState<ViewerState | null>(null);
  // Decision Retrieval -- opened by clicking an inline [decision:<id>]
  // citation (resolved against THIS turn's own `decisions.synthesis`, per
  // resolveDecisionCitation()'s own rule). Independent of
  // DecisionPrecedentPanel's own internal modal state, which handles clicks
  // originating from inside the panel itself -- two separate trigger
  // points, same underlying modal component.
  const [decisionModalId, setDecisionModalId] = useState<string | null>(null);
  // "not_in_sources" notice -- auto-dismissed after 4s, same convention as
  // WorkspaceConversation.tsx.
  const [notInSourcesNotice, setNotInSourcesNotice] = useState<string | null>(null);
  const noticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current);
    };
  }, []);

  // Composer redesign: autofocus on mount, so the caret is visibly
  // blinking and the user can type immediately -- but only if nothing else
  // already has deliberate focus (document.activeElement defaults to
  // <body> when nothing has been focused yet; a genuinely different
  // focused element means don't steal it).
  useEffect(() => {
    if (document.activeElement === document.body || document.activeElement === null) {
      textareaRef.current?.focus();
    }
    // Mount-only -- this is specifically about page load, not every
    // historyLoading/historyError re-render. No exhaustive-deps suppression
    // needed: document is a global and textareaRef is a ref, neither is
    // something this rule ever asks to be listed.
  }, []);

  // Refocus after a response completes -- same "don't steal focus" rule,
  // checked at the moment streaming actually transitions true -> false
  // (wasStreamingRef), not just "streaming is currently false" (true
  // before the first message is ever sent too, which would refire this on
  // an unrelated re-render).
  useEffect(() => {
    if (wasStreamingRef.current && !streaming) {
      if (document.activeElement === document.body || document.activeElement === null) {
        textareaRef.current?.focus();
      }
    }
    wasStreamingRef.current = streaming;
  }, [streaming]);

  // Auto-grow the textarea to fit its content, capped at
  // COMPOSER_MAX_HEIGHT_PX with internal scroll beyond that -- re-measured
  // on every input change, including the reset to "" after submit (which
  // must shrink the box back down, not leave it tall).
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, COMPOSER_MAX_HEIGHT_PX)}px`;
  }, [input]);

  // App shell consolidation: the old "collapse QueryHistoryPanel's desktop
  // column to recover width for the PDF viewer" mechanism (StandardsLayoutContext,
  // setHistoryCollapsed) is REMOVED, not preserved. It existed because
  // QueryHistoryPanel was a separate ~256px column competing with this
  // component's own content area for the same horizontal budget the PDF
  // viewer also needed. History now lives inside AppRail.tsx's own fixed
  // 60-210px sidebar footprint (a vertical sub-region, not extra
  // horizontal width) -- this component's available width is
  // [viewport - rail width] regardless of the sidebar's history scroll
  // state, so there is nothing left to recover. See AppRail.tsx's own
  // header comment for the fuller reasoning.

  function handleCitationClick(
    citationText: string,
    sources: SourceItem[],
    queryId?: string,
    decisionsSynthesis?: DecisionsEventData["decisions"]["synthesis"],
  ) {
    // Decision Retrieval: branch BEFORE resolveCitation() -- a
    // [decision:<id>] span must never fall into the clause-citation
    // resolution path (which would correctly, but misleadingly, report
    // not_in_sources and render Meridian's hallucination notice for a
    // legitimate firm precedent citation). Resolved only against this
    // turn's own synthesis bucket, per resolveDecisionCitation()'s own rule
    // -- never against `sources`, which is a different candidate set
    // entirely (SourceItem, not DecisionRetrievalItem).
    if (isDecisionCitation(citationText)) {
      const result = resolveDecisionCitation(citationText, decisionsSynthesis ?? []);
      if (result.ok) setDecisionModalId(result.decision.id);
      return;
    }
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

  // Extracted from the effect so a Retry button can re-issue the exact same
  // request without reloading the page. loadIdRef guards both the
  // effect-driven load and a manual retry against a stale response landing
  // after something newer has already superseded it (unmount, or a second
  // retry click before the first one resolved).
  function loadConversation(id: string) {
    const loadId = ++loadIdRef.current;
    setHistoryLoading(true);
    setHistoryError(null);
    getConversation(id)
      .then((conv) => {
        if (loadIdRef.current !== loadId) return;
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
          corpusWatermark: m.payload.corpus_watermark,
        }));
        setMessages(loaded);
        setConversationMeta({
          visibility: conv.visibility,
          isOwner: conv.is_owner,
          authorDisplayName: conv.author_display_name,
          authorInitials: conv.author_initials,
        });
        setHistoryLoading(false);
      })
      .catch((err) => {
        if (loadIdRef.current !== loadId) return;
        setHistoryError(categorizeError(err));
        setHistoryLoading(false);
      });
  }

  useEffect(() => {
    if (!initialConversationId) return;
    // Deferred to a microtask rather than called synchronously in the
    // effect body -- avoids react-hooks/set-state-in-effect's cascading-
    // render warning (same pattern used in QueryHistoryPanel.tsx and
    // workspace/[projectId]/page.tsx). Resolves before the next paint, so
    // this is not a visible delay.
    Promise.resolve().then(() => loadConversation(initialConversationId));
  }, [initialConversationId]);

  function updateMessage(id: string, patch: Partial<DisplayMessage>) {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  }

  // Conversation ownership and visibility (Phase 4) -- owner-only, per the
  // control's own render guard below. Best-effort: on failure (e.g. a race
  // where ownership changed server-side), leaves conversationMeta
  // unchanged rather than optimistically flipping it -- never claim a
  // visibility change succeeded when the server didn't confirm it.
  async function handleToggleVisibility() {
    if (!conversationId || !conversationMeta || visibilityUpdating) return;
    const next: ConversationVisibility = conversationMeta.visibility === "private" ? "tenant" : "private";
    setVisibilityUpdating(true);
    try {
      const updated = await setConversationVisibility(conversationId, next);
      setConversationMeta((prev) => (prev ? { ...prev, visibility: updated.visibility } : prev));
    } catch {
      // Swallowed deliberately -- a failed visibility change must not crash
      // the conversation the user is otherwise successfully using; the
      // control simply stays at its prior state, which is still accurate.
    } finally {
      setVisibilityUpdating(false);
    }
  }

  async function submit(question: string) {
    const q = question.trim();
    // isOwner guard is defense-in-depth -- the composer form isn't rendered
    // at all for a non-owner (see the read-only branch below), so this
    // should be unreachable in practice; the real enforcement is server-side
    // (assert_conversation_owner() before /query starts streaming).
    if (!q || streaming || !isOwner) return; // client-side concurrent-submit guard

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
              corpusWatermark: meta.corpus_watermark,
            });
            break;
          }
          case "stage": {
            const stage = evt.data as unknown as StageEventData;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, stages: [...(m.stages ?? []), stage] } : m,
              ),
            );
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
          case "decisions": {
            const decisionsData = evt.data as unknown as DecisionsEventData;
            updateMessage(assistantId, { decisions: decisionsData.decisions });
            break;
          }
          case "done": {
            const done = evt.data as unknown as DoneEventData;
            updateMessage(assistantId, {
              streaming: false,
              route: done.route,
              logId: done.log_id ?? undefined,
              error: done.error ?? undefined,
              notSaved: done.conversation_id === null,
            });
            // First turn of a fresh chat has no conversationId yet -- the
            // server creates the row and returns its id here so every
            // subsequent turn in this session attaches to the same
            // conversation instead of creating a new one each time.
            if (!conversationId && done.conversation_id) {
              setConversationId(done.conversation_id);
              // Matches persist_query()'s own create-path rule exactly:
              // this component never sends project_id, so a conversation
              // created here is always visibility='private', created_by =
              // the current caller -- set explicitly (rather than left
              // null) so the visibility indicator/toggle below has a real
              // value to render the instant the thread exists.
              setConversationMeta({
                visibility: "private",
                isOwner: true,
                authorDisplayName: null,
                authorInitials: null,
              });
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

  // A <textarea> never submits its form on Enter by default (unlike the
  // old <input type="text">, which did) -- Enter must be handled
  // explicitly here to keep keyboard-only submission working: Enter alone
  // sends, Shift+Enter inserts a real newline (preventDefault only in the
  // former case, so the latter falls through to the textarea's own native
  // behaviour untouched).
  function handleComposerKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submit(input);
    }
  }

  if (historyLoading) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-12 text-center">
        {/* Reuses the exact same .meridian-cursor.is-loading treatment
            (breathing pulse) applied to the streaming-answer placeholder
            below in this same file, rather than inventing a second loading
            style for what is, to the user, the same kind of wait. */}
        <p role="status" aria-live="polite" className="meridian-cursor is-loading text-text-muted text-sm italic">
          Loading conversation…
        </p>
      </div>
    );
  }

  if (historyError) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-12 text-center">
        <p role="alert" className="text-error text-sm font-medium">
          Couldn&rsquo;t load this conversation — {CATEGORY_LABEL[historyError.category]}
        </p>
        <p className="text-text-muted text-sm mt-1">
          {historyError.category === "network" &&
            "Meridian couldn't reach the server. Check your connection and try again."}
          {historyError.category === "auth" && "Your session may have expired. Try signing in again."}
          {historyError.category === "server" && "The server had a problem loading this. Try again in a moment."}
          {historyError.category === "unknown" && "Something went wrong loading this conversation."}
        </p>
        {initialConversationId && (
          <button
            type="button"
            onClick={() => loadConversation(initialConversationId)}
            className="mt-4 text-sm font-medium text-normative hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 rounded"
          >
            Retry
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col lg:flex-row min-w-0">
      {/* lg:self-start -- opts this column out of the row's default
          align-items:stretch so it keeps its own natural content height
          (this page's existing document-scroll behaviour, unchanged) even
          though ResizablePdfPane's <aside> next to it is lg:h-screen when
          a citation is open. Without this, the row's own height would be
          driven by the (now-100vh) pane and this column would stretch to
          match it -- a real behaviour change to this page's scroll model
          that PDF viewer resize/zoom/expand doesn't need and shouldn't
          cause as a side effect. */}
      <div className="flex-1 min-w-0 mx-auto max-w-3xl px-6 py-8 flex flex-col gap-6 lg:self-start">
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
      {/* Conversation ownership and visibility (Phase 4). Only rendered
          once a conversation actually exists (conversationId set) -- a
          brand-new, not-yet-saved chat has nothing to show a lock/toggle
          for yet. The toggle itself is owner-only; a non-owner sees the
          same indicator but no control, matching "only the owner changes
          visibility". */}
      {conversationId && conversationMeta && (
        <div className="flex items-center gap-1.5 text-xs text-text-muted shrink-0 -mb-2">
          {conversationMeta.visibility === "private" ? <LockIcon /> : null}
          <span>
            {conversationMeta.visibility === "private" ? "Only visible to you" : "Visible to your firm"}
          </span>
          {!conversationMeta.isOwner && (
            <span>
              · Started by {conversationMeta.authorDisplayName ?? conversationMeta.authorInitials ?? "unattributed"}
            </span>
          )}
          {conversationMeta.isOwner && (
            <button
              type="button"
              onClick={handleToggleVisibility}
              disabled={visibilityUpdating}
              className="text-normative hover:underline disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 rounded"
            >
              {conversationMeta.visibility === "private" ? "Make visible to firm" : "Make private"}
            </button>
          )}
        </div>
      )}
      {/* Composer redesign: the example-question chip grid is deleted, not
          hidden -- a curated question set both misrepresents capability
          and biases feedback toward known-good paths (this prompt's own
          stated reasoning; confirmed in Phase 0 that SUGGESTED_QUESTIONS
          was referenced nowhere else -- no tests, no onboarding). The
          rotating placeholder in the composer below now carries the
          "what can I ask" job instead. */}
      {messages.length === 0 && (
        <div className="text-center py-12">
          <h1 className="font-display font-semibold text-3xl text-pine-900 mb-2">
            <MeridianMark /> Standards Specialist
          </h1>
          <p className="text-muted">
            Ask a compliance question. Every answer cites the exact clause.
          </p>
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
              <div className="relative group">
                {/* `group` here is what FeedbackButtons.tsx's
                    group-hover/group-focus-within reveal is scoped to --
                    the whole answer block, not just the button row itself,
                    so hovering anywhere over the answer (not just hunting
                    for the tiny controls) reveals them. */}
                {/* Answer surface chrome: routing telemetry (detected
                    standards + route) is no longer shown to the user by
                    default -- it's internal instrumentation, not something
                    an engineer reading a compliance answer needs to see.
                    The underlying write to logs/query_log.jsonl is
                    unaffected: query_logic.py/dual_logging.py populate that
                    file from outcome.route/.detected_standards regardless
                    of what this component renders, and scripts/
                    routing_report.py reads only that file -- confirmed via
                    Phase 0 recon, not assumed. Gated behind
                    NEXT_PUBLIC_DEBUG_ROUTING (build-time env var, same
                    NEXT_PUBLIC_* convention as API_BASE) rather than
                    deleted outright or always-on, per this prompt's
                    explicit instruction -- a developer debugging routing
                    still has a minimal way to see it. */}
                {m.corpusWatermark && <AnswerCorpusWatermark />}
                {DEBUG_ROUTING && m.detectedStandards && m.detectedStandards.length > 0 && (
                  <p className="text-xs text-text-muted mb-2">
                    Detected: {m.detectedStandards.join(", ")}
                    {m.route && ` · route: ${m.route}`}
                  </p>
                )}
                <VerificationNoticeIcon />
                {m.streaming && m.content === "" ? (
                  // Response animation (backed by real SSE stage events):
                  // replaces the old static "Preparing your answer..."
                  // string this comment used to explain the absence of.
                  // StageProgress.tsx renders ONLY stages the backend has
                  // actually reported (routing/retrieval/reranking/
                  // calculation/synthesis, each a real transition in
                  // query_logic.py/agent/orchestrator.py) and degrades to
                  // the same honest indeterminate treatment on a route
                  // that emits none. See CLAUDE.md's "Response Animation"
                  // section for the full stage enumeration and contract.
                  <StageProgress stages={m.stages ?? []} />
                ) : (
                  <MessageContent
                    text={m.content}
                    cursorState={m.streaming ? "streaming" : null}
                    onCitationClick={
                      m.sources?.length || m.decisions?.synthesis.length
                        ? (txt) => handleCitationClick(txt, m.sources ?? [], m.queryId, m.decisions?.synthesis)
                        : undefined
                    }
                  />
                )}
                {m.error && (
                  <p role="alert" className="text-error text-sm mt-2">⚠ {m.error}</p>
                )}
                {!m.streaming && !m.error && m.notSaved && (
                  // role="status", not "alert" -- the answer above is
                  // correct and complete; only this turn's save to
                  // conversation history failed. Never dismissible: the
                  // user should keep seeing this for as long as it's true
                  // of this specific turn (CLAUDE.md's "role=alert is
                  // reserved for stream failures" convention).
                  <p role="status" className="text-text-muted text-sm mt-2">
                    Not saved to conversation history — this answer is still complete and correct.
                  </p>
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
                {!m.streaming && m.decisions && (
                  <div className="mt-3">
                    <DecisionPrecedentPanel decisions={m.decisions} />
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      {decisionModalId && (
        <DecisionRecordDetailModal decisionId={decisionModalId} onClose={() => setDecisionModalId(null)} />
      )}

      {!isOwner ? (
        // Conversation ownership and visibility (Phase 4): a tenant-visible
        // thread is read-only to non-owners -- no composer at all, rather
        // than a disabled one (a disabled form invites "why can't I type
        // here" in a way a plain status notice doesn't). role="status", not
        // "alert" -- this is a persistent content state, not a stream
        // failure (CLAUDE.md's own established convention for this
        // distinction).
        <div role="status" className="sticky bottom-6 text-sm text-text-muted bg-surface border border-rule rounded-2xl px-4 py-3.5">
          You can read this conversation, but only{" "}
          {conversationMeta?.authorDisplayName ?? conversationMeta?.authorInitials ?? "its owner"} can add to it.
        </div>
      ) : (
      <form onSubmit={handleSubmit} className="sticky bottom-6 flex flex-col gap-2.5">
        {/* Mode selector -- a compact native <select>, not the old button
            group. Per-conversation only: lives in this component's own
            state (declared above), reset on every fresh conversation
            because chat/[conversationId]/page.tsx remounts this whole
            component per key={conversationId} -- see that state's own
            comment for the fuller reasoning (Mode Control, Phase 6,
            unchanged by this redesign). The description line is always
            visible for whichever mode is currently selected, not
            hover-only -- a native `title` tooltip on each <option> is
            hover/keyboard-accessible too, but relying on that alone would
            leave touch users guessing.

            SourcesInScope sits at the end of this row now, not its own
            permanent line above it -- see that component's own docstring
            for why: "sources in scope" is informational chrome (freely
            relocatable), unlike corpus STATUS, which never got a quiet home
            and lives on the answer itself (AnswerCorpusWatermark.tsx). */}
        <div className="flex items-center gap-2 text-xs">
          <label htmlFor="mode-select" className="text-muted font-medium shrink-0">
            Mode
          </label>
          <select
            id="mode-select"
            value={mode}
            onChange={(e) => setMode(e.target.value as ResponseMode)}
            className="border border-border rounded-md pl-2 pr-6 py-1 bg-cream text-text-primary focus:outline-none focus:border-pine-700"
          >
            {(Object.keys(MODE_META) as ResponseMode[]).map((m) => (
              <option key={m} value={m} title={MODE_META[m].description}>
                {MODE_META[m].label} ({MODE_META[m].speed})
              </option>
            ))}
          </select>
          <span className="text-muted truncate">{MODE_META[mode].description}</span>
          <span className="flex-1" />
          <SourcesInScope />
        </div>

        <div className="flex gap-2 items-end">
          {/* Enlarged, auto-growing composer -- reads as the primary
              surface, not a footer strip. rows=3 sets a taller default
              than the old single-line input; the height-effect above caps
              growth at COMPOSER_MAX_HEIGHT_PX and switches to internal
              scroll beyond that (overflow-y-auto), never pushing the send
              button or page layout around. No caret-color/overlay
              anywhere in this codebase suppresses the native caret
              (confirmed by grep) -- nothing to fix there. */}
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onFocus={() => setComposerFocused(true)}
            onBlur={() => setComposerFocused(false)}
            onKeyDown={handleComposerKeyDown}
            disabled={streaming}
            placeholder={rotatingPlaceholder}
            rows={3}
            className="flex-1 resize-none border border-border rounded-2xl px-4 py-3.5 text-base leading-relaxed bg-cream focus:outline-none focus:border-pine-700 disabled:opacity-60 overflow-y-auto"
            style={{ maxHeight: COMPOSER_MAX_HEIGHT_PX }}
          />
          <button
            type="submit"
            disabled={streaming || !input.trim()}
            aria-label={streaming ? "Sending…" : "Send message"}
            className="shrink-0 flex items-center justify-center w-11 h-11 rounded-full bg-pine-900 text-cream disabled:opacity-50 hover:bg-pine-800 transition-colors"
          >
            {streaming ? <SendLoadingIcon /> : <SendIcon />}
          </button>
        </div>
      </form>
      )}
      </div>

      {activeViewer && (
        <ResizablePdfPane>
          <PdfViewerPanel {...activeViewer} onDismiss={() => setActiveViewer(null)} />
        </ResizablePdfPane>
      )}
    </div>
  );
}
