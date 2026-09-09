import type { DrawingRecord } from "@/lib/types";

// The two-tier trust grammar (Drawing Library Phase C spec) -- this is the
// SAME trust-tier axis as the Standards Specialist theming prompt's
// --color-normative/--color-precedent, tokenised together with every other
// call site of this grammar (recon named this file explicitly).
export function tierLabel(tier: DrawingRecord["tier"]): string {
  return tier === "standard_detail" ? "Standard detail" : "Project precedent";
}

export function TrustBadge({ tier }: { tier: DrawingRecord["tier"] }) {
  if (tier === "standard_detail") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-normative bg-normative px-2.5 py-0.5 text-xs font-medium text-on-normative">
        {tierLabel(tier)}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-precedent bg-precedent-subtle px-2.5 py-0.5 text-xs font-medium text-precedent-ink">
      {/* Clock glyph -- deliberately not an SVG import, keeps this component dependency-free */}
      <span aria-hidden="true">&#9201;</span>
      {tierLabel(tier)}
    </span>
  );
}

/** "Current · {date}" for standard_detail, "As-drawn {date} · verify edition"
 *  for project_precedent -- the vintage line is ALWAYS visible for precedent,
 *  never buried behind a click, per the Phase C spec. */
export function VintageLine({ drawing }: { drawing: DrawingRecord }) {
  if (drawing.tier === "standard_detail") {
    return <p className="text-xs text-muted">Current · {drawing.drawing_date}</p>;
  }
  return (
    <p className="text-xs font-medium text-precedent-ink">
      As-drawn {drawing.drawing_date} · verify edition
    </p>
  );
}

/** Attribution restraint (Phase C spec): the person is an inspectable
 *  title-block field, never a headline -- so this always renders as a small,
 *  muted line, never as a card title or heading. */
export function AttributionLine({ drawing }: { drawing: DrawingRecord }) {
  if (drawing.tier === "standard_detail") {
    return (
      <p className="text-xs text-muted">
        {drawing.checked_by ? `Validated by ${drawing.checked_by}` : "Validated"}
      </p>
    );
  }
  const parts: string[] = [];
  if (drawing.drawn_by) parts.push(`Drawn ${drawing.drawn_by}`);
  if (drawing.checked_by) parts.push(`Chk ${drawing.checked_by}`);
  return <p className="text-xs text-muted">{parts.length > 0 ? parts.join(" · ") : "Not yet checked"}</p>;
}

/** superseded_edition surfaces as an explicit warning line, never buried
 *  (Phase C spec) -- rendered by both DrawingCard and DrawingDetail. */
export function SupersededNotice({ drawing }: { drawing: DrawingRecord }) {
  if (!drawing.superseded_edition) return null;
  return (
    <p className="flex items-start gap-1.5 text-xs text-precedent-ink bg-precedent-subtle border border-precedent rounded px-2 py-1">
      <span aria-hidden="true">&#9888;</span>
      <span>{drawing.superseded_edition}</span>
    </p>
  );
}
