import type { DocumentIntakeTrustTier } from "@/lib/types";

// Document intake source-type tagging -- the badge for a submission's
// RESOLVED trust tier (backend/app/document_intake_store.py's
// resolve_tier() -- there is no stored tier column, see that module's own
// docstring). Reuses the exact established visual signatures for each
// value rather than inventing new ones: 'normative' matches
// calcChains/CalcChainBadges.tsx's NormativeBadge (solid pine fill);
// 'firm_precedent' matches knowledge/TrustTierBadge.tsx's firm_precedent
// treatment (solid bone fill, pine-700 border, ink text, house glyph). A
// THIRD, separate component, not an import of either -- both of those are
// scoped to their own feature's props, matching this codebase's established
// "shared visual language, separate components per feature" convention
// (see CalcChainBadges.tsx's own header comment for the precedent this
// follows).
//
// Hard requirement, per this prompt's own Phase 3 spec: throws on an
// unrecognised tier, no fallback styling. 'client_requirement'
// (client_guideline's mapped tier) can never reach this component in
// practice -- the API rejects that source_type before a row is ever
// created -- but the switch still throws rather than silently rendering
// nothing for it, same "a value this component doesn't know how to render
// is a real bug, not something to paper over" reasoning TrustTierBadge.tsx
// already established.
export function SourceTypeTierBadge({ tier }: { tier: DocumentIntakeTrustTier }) {
  switch (tier) {
    case "normative":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-normative bg-normative px-2.5 py-0.5 text-xs font-medium text-on-normative">
          Normative
        </span>
      );
    case "firm_precedent":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-firm-precedent bg-firm-precedent-subtle px-2.5 py-0.5 text-xs font-medium text-firm-precedent-ink">
          <span aria-hidden="true">&#8962;</span>
          Firm precedent
        </span>
      );
    default: {
      // Exhaustiveness: if DocumentIntakeTrustTier ever gains a value this
      // switch doesn't handle, `tier` is not `never` here and this line
      // fails to compile -- a compile-time guard alongside the runtime throw.
      const _exhaustive: never = tier;
      throw new Error(`SourceTypeTierBadge: unrecognised trust tier ${JSON.stringify(_exhaustive)}`);
    }
  }
}
