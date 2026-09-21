import type { DocumentSubmission } from "@/lib/types";

// Two distinct state universes, rendered distinctly on purpose:
//   - resolved_via === "corpus_gate": this submission is linked, and the
//     badge shows the LIVE corpus status -- same --color-corpus-status-*
//     tokens AccountFooterPopover.tsx's own StatusBadge already uses for
//     this exact axis (reused for its intended meaning, not a new one).
//   - resolved_via === "submission_record": a plain pre-corpus workflow
//     state (submitted/received/rejected). This is NOT one of this
//     codebase's four governed colour axes (corpus-trust/citation-
//     resolution/field-provenance/corpus-status) and adding a fifth
//     requires review (see CLAUDE.md's Hard Constraints) -- so these stay
//     neutral/muted, differentiated by glyph and label, with the one
//     exception of "rejected", which reuses the pre-existing, generic
//     --color-error token (already used for plain form/network errors
//     throughout this codebase, e.g. precedents/page.tsx) rather than
//     inventing a new semantic colour.
const CORPUS_STATUS_MAP: Record<string, { cls: string; label: string }> = {
  production: {
    cls: "text-corpus-status-production bg-corpus-status-production/10 border-corpus-status-production/40",
    label: "Production",
  },
  // NOT retokenised -- see AccountFooterPopover.tsx's own StatusBadge for
  // why --color-corpus-status-validated stays on raw amber-700 (a known,
  // already-reported contrast gap, not an oversight here).
  validated: { cls: "text-amber-700 bg-amber-50 border-amber-200", label: "Validated" },
  draft: {
    cls: "text-corpus-status-draft bg-corpus-status-draft/10 border-corpus-status-draft/40",
    label: "Draft",
  },
  unknown: {
    cls: "text-corpus-status-unknown bg-corpus-status-unknown/10 border-corpus-status-unknown/40",
    label: "Unknown",
  },
};

const PRE_CORPUS_MAP: Record<string, { icon: string; label: string; cls: string }> = {
  submitted: { icon: "⏳", label: "Submitted", cls: "text-muted bg-surface-recessed border-rule" },
  received: { icon: "✓", label: "Received", cls: "text-muted bg-surface-recessed border-rule" },
  rejected: { icon: "✕", label: "Rejected", cls: "text-error bg-error/10 border-error/40" },
};

export function SubmissionStateBadge({ submission }: { submission: DocumentSubmission }) {
  if (submission.resolved_via === "corpus_gate") {
    const entry = CORPUS_STATUS_MAP[submission.resolved_state] ?? CORPUS_STATUS_MAP.unknown;
    return (
      <span className={`inline-flex items-center gap-1 text-xs border rounded px-1.5 py-0.5 font-medium ${entry.cls}`}>
        Indexed — {entry.label}
      </span>
    );
  }
  const entry = PRE_CORPUS_MAP[submission.resolved_state] ?? PRE_CORPUS_MAP.submitted;
  return (
    <span className={`inline-flex items-center gap-1 text-xs border rounded px-1.5 py-0.5 font-medium ${entry.cls}`}>
      <span aria-hidden="true">{entry.icon}</span>
      {entry.label}
    </span>
  );
}
