// Decision Retrieval -- small notices for the two side-panel-only buckets
// that need an explicit warning (per the original prompt's own wording):
// "needs_review" -> "Under re-review"; a stale-edition anchor -> "earlier
// edition". Neither reuses StatusChip's neutral treatment alone -- a reader
// scanning the side panel needs to know WHY a decision is there rather than
// in the main answer, not just its raw lifecycle status.
//
// Deliberately reuse --color-decision-block (not a new colour) -- these are
// still "firm precedent" content, just a qualified/lower-confidence subset
// of it, not a fourth colour concern of their own.

export function NeedsReviewNotice() {
  return (
    <p className="flex items-start gap-1.5 text-xs text-decision-block-ink bg-decision-block-subtle border border-decision-block rounded px-2 py-1">
      <span aria-hidden="true">&#8635;</span>
      <span>Under re-review — not shown in the answer above until this cycles back to canonical.</span>
    </p>
  );
}

export function EarlierEditionNotice() {
  return (
    <p className="flex items-start gap-1.5 text-xs text-decision-block-ink bg-decision-block-subtle border border-decision-block rounded px-2 py-1">
      <span aria-hidden="true">&#9888;</span>
      <span>Anchored to an earlier edition of the standard — not shown in the answer above.</span>
    </p>
  );
}
