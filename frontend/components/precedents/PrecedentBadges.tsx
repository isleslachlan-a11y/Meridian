import type { PrecedentRecord } from "@/lib/types";

// Reuses the exact visual grammar already established for "unverified tenant
// precedent" by components/drawings/TrustBadge.tsx (dashed amber border,
// amber-50 fill, clock glyph) -- this feature is conceptually the same kind
// of thing (tenant precedent, never verified firm practice), so it should
// read as the same kind of thing visually, not a new pattern.

/** Every row from this register is demo-tier today (no verification
 *  workflow exists) -- this badge is unconditional, not tier-dependent like
 *  drawings' TrustBadge, since there is currently only one tier. */
export function DemoBadge() {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-precedent bg-precedent-subtle px-2.5 py-0.5 text-xs font-medium text-precedent-ink">
      <span aria-hidden="true">&#9201;</span>
      Demo / unverified
    </span>
  );
}

export function SupersededBadge() {
  // Deliberately neutral, not a fourth trust-tier colour -- "superseded" is
  // a lifecycle state (this row is no longer current), not a claim about
  // where the content came from. Maps directly onto the existing
  // surface/text tokens; no new axis needed.
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-rule bg-surface-recessed px-2.5 py-0.5 text-xs font-medium text-text-muted">
      <span aria-hidden="true">&#8635;</span>
      Superseded
    </span>
  );
}

/** Rendered on a row that HAS been superseded (superseded_by set) -- always
 *  visible, never buried behind a click, mirroring SupersededNotice in
 *  drawings/TrustBadge.tsx. */
export function SupersededNotice({ precedent }: { precedent: PrecedentRecord }) {
  if (!precedent.superseded_by) return null;
  return (
    <p className="flex items-start gap-1.5 text-xs text-precedent-ink bg-precedent-subtle border border-precedent rounded px-2 py-1">
      <span aria-hidden="true">&#9888;</span>
      <span>This precedent has been superseded by a newer decision.</span>
    </p>
  );
}

export function ClauseRefChips({ clauseRefs }: { clauseRefs: string[] }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {clauseRefs.map((ref) => (
        <span
          key={ref}
          className="font-mono text-xs bg-bone border border-border rounded px-1.5 py-0.5 text-ink"
        >
          {ref}
        </span>
      ))}
    </div>
  );
}
