"use client";

import { useState } from "react";
import { postFeedback } from "@/lib/api";

interface Props {
  queryId: string;
  logId: string;
  query: string;
  response: string;
}

// Answer surface chrome, Phase 3: emoji thumbs replaced with hand-rolled
// inline SVG icons (same convention as SendIcon/PersonIcon elsewhere in
// this codebase -- no icon package exists here to reuse). Pine green for
// active/rated, muted for rest, per this prompt's explicit instruction.
//
// Reveal-on-interaction: the unrated controls are invisible (opacity-0)
// until the surrounding answer block is hovered or a control inside it
// receives keyboard focus -- driven by Tailwind's `group`/`group-hover`
// plus `group-focus-within`, not local state, so the reveal works for
// mouse AND keyboard without this component needing to know anything
// about its parent's hover/focus state directly. The parent (Chat.tsx /
// WorkspaceConversation.tsx message wrapper) must carry the `group`
// class for this to work -- see this prompt's Phase 3 verification notes.
//
// Coarse-pointer exception: `pointer-coarse:opacity-100` (Tailwind v4's
// built-in pointer-media variant, no config needed -- same "no custom
// media query" convention CLAUDE.md already documents for
// `motion-reduce:`) forces the controls permanently visible on touch,
// where hover never fires at all.
//
// Once-rated exception: `sent` short-circuits to a dedicated rendering
// branch below that is NEVER opacity-gated -- a user must be able to see
// what they already rated without hovering, per this prompt's explicit
// requirement. Only the UNRATED controls hide/reveal; the rated state is
// always visible.
export default function FeedbackButtons({ queryId, logId, query, response }: Props) {
  const [sent, setSent] = useState<"positive" | "negative" | null>(null);
  const [showNotes, setShowNotes] = useState(false);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(rating: "positive" | "negative", noteText = "") {
    setBusy(true);
    try {
      await postFeedback({ query_id: queryId, log_id: logId, rating, query, response, notes: noteText });
      setSent(rating);
      setShowNotes(false);
    } catch {
      // Feedback logging failures must never block the chat UI -- same
      // principle as the backend's own swallow-and-log-to-stderr behaviour.
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <div className="flex items-center gap-1.5 text-xs text-text-muted">
        <span className="text-pine-700">
          {sent === "positive" ? <ThumbUpIcon filled /> : <ThumbDownIcon filled />}
        </span>
        <span>{sent === "positive" ? "Thanks for the feedback." : "Feedback recorded."}</span>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex gap-3 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 pointer-coarse:opacity-100 transition-opacity">
        <button
          type="button"
          disabled={busy}
          onClick={() => send("positive")}
          aria-label="Good response"
          aria-pressed={false}
          className="text-text-muted hover:text-pine-700 focus-visible:opacity-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 rounded transition-colors disabled:opacity-50"
        >
          <ThumbUpIcon />
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => setShowNotes((v) => !v)}
          aria-label="Poor response"
          aria-pressed={showNotes}
          className="text-text-muted hover:text-pine-700 focus-visible:opacity-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 rounded transition-colors disabled:opacity-50"
        >
          <ThumbDownIcon />
        </button>
      </div>
      {showNotes && (
        <div className="flex gap-2">
          <input
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="What was wrong? (optional)"
            className="flex-1 text-sm border border-border rounded px-2 py-1 bg-cream focus:outline-none focus:border-pine-700"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => send("negative", notes)}
            className="text-sm text-pine-800 hover:text-pine-900"
          >
            Submit
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => send("negative", "")}
            className="text-sm text-muted hover:text-ink"
          >
            Dismiss
          </button>
        </div>
      )}
    </div>
  );
}

function ThumbUpIcon({ filled = false }: { filled?: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill={filled ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.8"
      aria-hidden="true"
    >
      <path
        d="M7 11v9H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h3Zm0 0 4.5-7.5a1.5 1.5 0 0 1 2.7.9l-.5 4.6H18a2 2 0 0 1 1.95 2.45l-1.4 6A2 2 0 0 1 16.6 20H7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function ThumbDownIcon({ filled = false }: { filled?: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill={filled ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.8"
      aria-hidden="true"
    >
      <path
        d="M17 13V4h3a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-3Zm0 0-4.5 7.5a1.5 1.5 0 0 1-2.7-.9l.5-4.6H6a2 2 0 0 1-1.95-2.45l1.4-6A2 2 0 0 1 7.4 4H17"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
