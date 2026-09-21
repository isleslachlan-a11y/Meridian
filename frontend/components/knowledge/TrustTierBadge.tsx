import type { KnowledgeCardTrustTier } from "@/lib/types";

// Firm trust tier, Phase 3 -- "the citation component" for
// public.knowledge_cards.trust_tier. Deliberately NOT ClauseDetail.tsx/
// normativity.ts -- KnowledgeCard.tsx's own authority-separation boundary
// (see its header comment) means this badge must stay confined to the
// Knowledge Hub, never touch the normative citation path.
//
// 'precedent' reuses the SAME amber-dashed --color-precedent axis every
// other tenant-content feature (drawings, calc-chain, Firm Precedent
// Register) already uses for that exact meaning -- not a new treatment.
// 'firm_precedent' is the genuinely new value this prompt adds: solid bone
// fill + solid pine-700 border + ink text + a distinct "in-house" glyph --
// never dashed (precedent's signature) and never pine-900-solid
// (normative's signature). See globals.css's own token comments for the
// full reasoning and the confirmed Phase 0 proposal this implements.
//
// Hard requirement: this switch must THROW on an unrecognised tier value --
// no fallback styling. A trust tier this component doesn't know how to
// render is a genuine configuration/schema-drift bug, not something to
// paper over with a default badge that would misrepresent an unknown tier
// as a known, safe one.
export function TrustTierBadge({ tier }: { tier: KnowledgeCardTrustTier }) {
  switch (tier) {
    case "firm_precedent":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-firm-precedent bg-firm-precedent-subtle px-2.5 py-0.5 text-xs font-medium text-firm-precedent-ink">
          <span aria-hidden="true">&#8962;</span>
          Firm precedent
        </span>
      );
    case "precedent":
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-precedent bg-precedent-subtle px-2.5 py-0.5 text-xs font-medium text-precedent-ink">
          Precedent
        </span>
      );
    default: {
      // Exhaustiveness: if KnowledgeCardTrustTier ever gains a value this
      // switch doesn't handle, `tier` is not `never` here and this line
      // fails to compile -- a second, compile-time guard alongside the
      // runtime throw below.
      const _exhaustive: never = tier;
      throw new Error(`TrustTierBadge: unrecognised trust tier ${JSON.stringify(_exhaustive)}`);
    }
  }
}
