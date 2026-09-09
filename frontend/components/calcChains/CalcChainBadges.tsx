// Trust-tier badges for Calculation Chain steps. Reuses the exact visual
// grammar already established for this two-tier distinction elsewhere in
// the app (Drawing Library's TrustBadge.tsx, PrecedentBadges.tsx): solid
// pine = normative/verified, dashed amber = precedent/unverified. This is a
// NEW component, not an import of TrustBadge.tsx directly -- that
// component's props/labels are Drawing-specific (standard_detail/
// project_precedent); the underlying visual language is what's shared, and
// as of the Standards Specialist theming prompt that shared language is the
// --color-normative/--color-precedent trust-tier tokens, not raw Tailwind.

export function NormativeBadge() {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-normative bg-normative px-2.5 py-0.5 text-xs font-medium text-on-normative">
      Normative
    </span>
  );
}

export function PrecedentBadge() {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-precedent bg-precedent-subtle px-2.5 py-0.5 text-xs font-medium text-precedent-ink">
      <span aria-hidden="true">&#9201;</span>
      Precedent
    </span>
  );
}

/** Rendered only for input steps whose candidate clause reference could not
 *  be resolved (unverified_reference=true) -- distinct from a decision
 *  step's inherent precedent tier, so an author can tell "we tried and
 *  failed to verify this" apart from "this was always judgment." */
export function UnverifiedReferenceNotice() {
  return (
    <p className="flex items-start gap-1.5 text-xs text-precedent-ink bg-precedent-subtle border border-precedent rounded px-2 py-1">
      <span aria-hidden="true">&#9888;</span>
      <span>Unverified reference — this clause could not be resolved against the corpus.</span>
    </p>
  );
}
