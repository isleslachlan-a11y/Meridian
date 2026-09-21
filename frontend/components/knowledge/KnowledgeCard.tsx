import type { KnowledgeCard as KnowledgeCardType } from "@/lib/types";
import { TrustTierBadge } from "./TrustTierBadge";

// AUTHORITY-SEPARATION BOUNDARY (hard invariant, Knowledge Hub Phase 4) --
// this component must NEVER import components/workspace/ClauseDetail.tsx or
// lib/normativity.ts, must never apply the .clause-ref CSS treatment, and
// must never render a normative/guidance/uncertain badge. A card's
// `source`/`source_page` is a SELF-ENTERED reference the firm typed into a
// form (utils/knowledge_cards.py's add_card()) -- it is not backend-verified
// against retrieval `context_nodes` the way a Standards Specialist citation
// is. Rendering it through the normative citation component, even by
// accident, would misrepresent a firm's own note-to-self as a verified
// standards citation. It renders here as plain, unstyled text.
//
// TrustTierBadge (Firm trust tier, Phase 3) does not cross this boundary --
// it renders public.knowledge_cards.trust_tier (precedent/firm_precedent
// only, never normative -- see its own file), a genuinely separate
// component from ClauseDetail.tsx/normativity.ts, never imported by either.
export default function KnowledgeCard({ card }: { card: KnowledgeCardType }) {
  return (
    <div
      className="break-inside-avoid mb-4 rounded-lg border border-border bg-cream p-4 flex flex-col gap-2"
      style={card.colour ? { borderTopWidth: "3px", borderTopColor: card.colour } : undefined}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          {card.icon && (
            <span aria-hidden="true" className="text-lg shrink-0">
              {card.icon}
            </span>
          )}
          <h3 className="font-display text-lg font-semibold text-pine-900 leading-snug truncate">
            {card.title}
          </h3>
        </div>
        {card.pinned && (
          <span aria-label="Pinned" title="Pinned" className="text-amber-600 shrink-0">
            📌
          </span>
        )}
      </div>

      <div className="flex flex-wrap gap-1.5 text-xs items-center">
        <TrustTierBadge tier={card.trust_tier} />
        <span
          className="rounded-full px-2 py-0.5 text-white"
          style={{ backgroundColor: card.colour ?? "#6B7280" }}
        >
          {card.discipline}
        </span>
        {card.topic && (
          <span className="rounded-full border border-border px-2 py-0.5 text-muted">
            {card.topic}
          </span>
        )}
        {card.ai_generated && (
          <span className="rounded-full border border-dashed border-border px-2 py-0.5 text-muted">
            AI-generated
          </span>
        )}
      </div>

      <p className="text-sm text-ink leading-relaxed">{card.summary}</p>

      {card.tags.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {card.tags.map((tag) => (
            <span key={tag} className="text-xs text-muted">
              #{tag}
            </span>
          ))}
        </div>
      )}

      {/* Self-entered reference -- plain text, deliberately not styled like
          a clause citation. See the boundary comment at the top of this file. */}
      {(card.source || card.source_page) && (
        <p className="text-xs text-muted mt-1">
          {card.source}
          {card.source && card.source_page ? " · " : ""}
          {card.source_page}
        </p>
      )}
    </div>
  );
}
