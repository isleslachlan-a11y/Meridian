// Answer Surface Chrome, Signal A -- the corpus status watermark. This is
// NOT chrome: it's the marker corpus_gate.bind_corpus() requires whenever a
// query is bound against a corpus that isn't status: production, so
// unverified output is never mistakable for verified output. Independent of
// Signal B (VerificationNoticeIcon.tsx, the generic "verify every
// reference" T&C notice) -- the two must never share a visibility condition
// or collapse into one element; see CLAUDE.md's "Answer Surface Chrome"
// section for why.
//
// Rendered only when the message's own corpus_watermark is true -- a real,
// per-answer value read from the "meta" SSE event's corpus_watermark field
// (query_logic.py relaying RequestContext.corpus_watermark, i.e. corpus_
// gate.bind_corpus()'s own decision for THIS query), or from a reloaded
// past conversation's persisted payload. Never hover-gated, never
// dismissible, never collapsed into an icon -- always-visible text, full
// prominence, deliberately more assertive than Signal B's quiet icon so the
// two are never confused for each other at a glance.
//
// Styling matches PdfViewerPanel.tsx's own corpus-watermark notice exactly
// (raw amber-50/amber-200/amber-800, not the --color-corpus-status-validated
// token) -- that token measures 3.0:1 as text against --color-surface and
// fails WCAG AA, a known, already-documented gap (see CLAUDE.md's Standards
// Specialist Theming section); amber-800 is the proven-passing value
// already used for this exact meaning elsewhere in this codebase.
export default function AnswerCorpusWatermark() {
  return (
    <p
      role="status"
      className="flex items-center gap-1.5 text-xs font-medium text-amber-800 bg-amber-50 border border-amber-200 rounded-md px-2.5 py-1.5 mb-2 w-fit"
    >
      <span aria-hidden="true">⚠</span>
      Unverified corpus — this answer was generated against a corpus that has not been validated for production use.
    </p>
  );
}
