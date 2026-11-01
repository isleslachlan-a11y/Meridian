import type { CardStatus } from "@/lib/types";

// Promotion gate (card_gate.py) -- a card's status, rendered everywhere a
// decision record appears. Deliberately NEUTRAL styling for every status
// except 'rejected' (which reuses the existing --color-error token) --
// card status is a genuinely new axis, distinct from this codebase's four
// governed colour axes (corpus trust / citation resolution / field-
// provenance / corpus-binding-status), and none of those tokens correctly
// describes "where a firm knowledge card sits in its review lifecycle."
// Same posture SubmissionStateBadge.tsx (Tenant Document Intake Queue)
// already established for an analogous "workflow state, not one of the
// four governed axes" situation: reuse the one existing token that
// genuinely fits (--color-error for a rejected/negative-shaped state),
// stay neutral otherwise, and do NOT invent a fifth colour axis as a side
// effect of one status badge -- that's its own, separate, reviewable
// decision, not something to slip in here.
const STATUS_LABELS: Record<CardStatus, string> = {
  candidate: "Candidate",
  reviewed: "Reviewed",
  canonical: "Canonical",
  needs_review: "Needs review",
  superseded: "Superseded",
  rejected: "Rejected",
};

export default function StatusChip({ status }: { status: CardStatus }) {
  const isRejected = status === "rejected";
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium uppercase tracking-wide whitespace-nowrap ${
        isRejected ? "border-error text-error" : "border-border text-muted"
      }`}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}
