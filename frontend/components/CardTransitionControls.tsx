"use client";

import { useState } from "react";
import { transitionCard } from "@/lib/api";
import type { CardStatus, CardTransitionResult } from "@/lib/types";

// Promotion gate (card_gate.py) -- the action set for a decision_records
// card, keyed by its CURRENT status. Only the three statuses the review
// queue can ever show (candidate/reviewed/needs_review) have entries --
// canonical/superseded/rejected are terminal from this control's point of
// view (nothing in this queue acts on them further).
//
// note_required here is a CLIENT-SIDE UX MIRROR of card_gate.py's own
// _STATUS_MACHINE rule, not the authority -- the server re-validates and is
// what actually enforces it (same "app-layer courtesy, DB/server is the
// real authority" convention as this feature's other courtesy checks). If
// the two ever drift, the server's rejection is still correct; only the
// client's up-front note prompt would be wrong.
interface ActionDef {
  label: string;
  toStatus: CardStatus;
  noteRequired: boolean;
  destructive?: boolean;
}

const ACTIONS_BY_STATUS: Partial<Record<CardStatus, ActionDef[]>> = {
  candidate: [
    { label: "Review", toStatus: "reviewed", noteRequired: false },
    { label: "Reject", toStatus: "rejected", noteRequired: true, destructive: true },
  ],
  reviewed: [
    // reviewed -> canonical also has same-card separation on the server
    // (the reviewer of a card cannot also approve it) -- not replicated
    // client-side; a rejection here just surfaces the server's own message.
    { label: "Approve", toStatus: "canonical", noteRequired: false },
    { label: "Reject", toStatus: "rejected", noteRequired: true, destructive: true },
  ],
  needs_review: [{ label: "Approve", toStatus: "canonical", noteRequired: true }],
};

export default function CardTransitionControls({
  cardId,
  status,
  onTransitioned,
}: {
  cardId: string;
  status: CardStatus;
  onTransitioned: (result: CardTransitionResult) => void;
}) {
  const [pendingAction, setPendingAction] = useState<ActionDef | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const actions = ACTIONS_BY_STATUS[status] ?? [];
  if (actions.length === 0) return null;

  async function run(action: ActionDef, noteValue: string | null) {
    setBusy(true);
    setError("");
    try {
      const result = await transitionCard("decision", cardId, {
        to_status: action.toStatus,
        note: noteValue,
      });
      setPendingAction(null);
      setNote("");
      onTransitioned(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  if (pendingAction) {
    return (
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (pendingAction.noteRequired && !note.trim()) {
            setError("A note is required for this action.");
            return;
          }
          void run(pendingAction, note.trim() || null);
        }}
        className="flex flex-col gap-2 border border-border rounded-lg bg-bone p-2.5"
      >
        <label className="text-xs font-medium text-muted">
          Note {pendingAction.noteRequired && <span aria-hidden="true">*</span>}
        </label>
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          rows={2}
          required={pendingAction.noteRequired}
          className="border border-border rounded-lg px-2.5 py-1.5 bg-cream text-sm focus:outline-none focus:border-pine-700"
        />
        {error && (
          <p role="alert" className="text-error text-xs">
            {error}
          </p>
        )}
        <div className="flex gap-2">
          <button
            type="submit"
            disabled={busy}
            className={`text-xs rounded-lg px-3 py-1.5 font-medium transition-colors disabled:opacity-60 ${
              pendingAction.destructive
                ? "bg-error text-cream hover:opacity-90"
                : "bg-pine-900 text-cream hover:bg-pine-800"
            }`}
          >
            {busy ? "Saving…" : `Confirm ${pendingAction.label}`}
          </button>
          <button
            type="button"
            onClick={() => {
              setPendingAction(null);
              setNote("");
              setError("");
            }}
            className="text-xs text-muted hover:text-pine-800 transition-colors"
          >
            Cancel
          </button>
        </div>
      </form>
    );
  }

  return (
    <div className="flex flex-col gap-1.5">
      {error && (
        <p role="alert" className="text-error text-xs">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        {actions.map((action) => (
          <button
            key={action.label}
            type="button"
            disabled={busy}
            onClick={() => {
              if (action.noteRequired) {
                setPendingAction(action);
                setError("");
              } else {
                void run(action, null);
              }
            }}
            className={`text-xs rounded-lg px-3 py-1.5 font-medium transition-colors disabled:opacity-60 ${
              action.destructive
                ? "border border-error text-error hover:bg-error/10"
                : "bg-pine-900 text-cream hover:bg-pine-800"
            }`}
          >
            {busy ? "…" : action.label}
          </button>
        ))}
      </div>
    </div>
  );
}
