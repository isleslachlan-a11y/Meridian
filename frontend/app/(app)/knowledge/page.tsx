"use client";

import { useEffect, useState } from "react";
import { getKnowledgeFacets, KNOWLEDGE_HUB_URL, listKnowledgeCards } from "@/lib/api";
import type { KnowledgeCard as KnowledgeCardType, KnowledgeFacets } from "@/lib/types";
import KnowledgeCard from "@/components/knowledge/KnowledgeCard";
import KnowledgeFacetRail from "@/components/knowledge/KnowledgeFacetRail";

// Knowledge Hub (Next.js read path, Phase 4) -- search-first browse tab.
// Single page.tsx with no dedicated layout.tsx, mirroring /precedents'
// structure exactly (Phase 1 finding): inherits (app)/layout.tsx's rail +
// context bar directly, client component, useEffect-driven fetch. Read-only
// -- Streamlit's Manage mode remains the sole write-path (see the "Manage
// cards in Streamlit" links below and CLAUDE.md's "Knowledge Hub" section).
//
// Masonry grid is plain CSS multi-column (`columns-* + break-inside-avoid`
// on each card, see KnowledgeCard.tsx) -- no masonry library exists in this
// project (checked package.json) and this scope doesn't warrant adding one.
export default function KnowledgePage() {
  const [q, setQ] = useState("");
  const [discipline, setDiscipline] = useState("");
  const [topic, setTopic] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [pinnedOnly, setPinnedOnly] = useState(false);
  const [cards, setCards] = useState<KnowledgeCardType[] | null>(null);
  const [facets, setFacets] = useState<KnowledgeFacets | null>(null);
  const [error, setError] = useState("");
  const [isSearching, setIsSearching] = useState(false);

  function toggleTag(tag: string) {
    setTags((prev) => (prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]));
  }

  // Facets refetch on q/pinnedOnly only -- never on discipline/topic/tags,
  // which would make the facet counts self-filter (see
  // KnowledgeFacetRail.tsx and backend/app/knowledge_hub_store.py's
  // get_facets() docstring for why that's the standard faceted-search pitfall).
  useEffect(() => {
    getKnowledgeFacets({ q: q.trim() || undefined, pinned: pinnedOnly || undefined })
      .then(setFacets)
      .catch(() => setFacets(null));
  }, [q, pinnedOnly]);

  useEffect(() => {
    const handle = setTimeout(() => {
      setError("");
      setIsSearching(true);
      listKnowledgeCards({
        q: q.trim() || undefined,
        discipline: discipline || undefined,
        topic: topic || undefined,
        tags: tags.length > 0 ? tags : undefined,
        pinned: pinnedOnly || undefined,
        limit: 100,
      })
        .then(setCards)
        .catch((err) => setError(err instanceof Error ? err.message : String(err)))
        .finally(() => setIsSearching(false));
    }, 250);
    return () => clearTimeout(handle);
  }, [q, discipline, topic, tags, pinnedOnly]);

  // A genuinely empty tenant (zero cards, no filters narrowing anything) --
  // distinct from "this search/filter combination matched nothing", handled
  // separately below.
  const isEmptyTenant =
    cards !== null &&
    cards.length === 0 &&
    !q &&
    !discipline &&
    !topic &&
    tags.length === 0 &&
    !pinnedOnly;

  return (
    <div className="flex flex-col">
      <div className="border-b border-border px-4 sm:px-6 py-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl font-semibold text-pine-900">§ Knowledge Hub</h1>
            <p className="text-sm text-muted mt-1">
              Firm-specific rules of thumb, past calculation packs, and preferred configurations.
            </p>
            {/* Legend, Firm trust tier Phase 3 -- every card here carries a
                trust-tier badge (see TrustTierBadge.tsx); this line is the
                minimal legend explaining what it means. Deliberately not a
                separate legend component/page -- nothing like that exists
                anywhere else in this design system, and this prompt's own
                scope is "minimal." */}
            <p className="text-xs text-muted mt-1">
              &#8962; Firm precedent — authored or curated by your firm. Never a verified standards
              citation, and never rendered as one.
            </p>
          </div>
          <a
            href={KNOWLEDGE_HUB_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sm text-pine-800 hover:text-pine-900 underline underline-offset-2 shrink-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-pine-700 focus-visible:outline-offset-1 rounded"
          >
            Manage cards in Streamlit →
          </a>
        </div>

        <input
          type="text"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search duct sizing, pipe velocity, AS 1668.2…"
          className="mt-4 w-full max-w-2xl border border-border rounded-lg px-4 py-2.5 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40"
        />
      </div>

      <div className="flex flex-col lg:flex-row flex-1 min-w-0">
        <KnowledgeFacetRail
          facets={facets}
          discipline={discipline}
          onDiscipline={setDiscipline}
          topic={topic}
          onTopic={setTopic}
          tags={tags}
          onToggleTag={toggleTag}
          pinnedOnly={pinnedOnly}
          onPinnedOnly={setPinnedOnly}
        />

        <div className="flex-1 min-w-0 p-4 sm:p-6">
          {error && (
            <p role="alert" className="text-error text-sm mb-4">
              {error}
            </p>
          )}

          {cards === null && !error && <p className="text-sm text-muted">Loading…</p>}

          {isEmptyTenant && (
            <div className="max-w-md mx-auto text-center py-16">
              <p className="text-4xl mb-4" aria-hidden="true">
                📚
              </p>
              <h2 className="font-display text-xl font-semibold text-pine-900 mb-2">
                No knowledge cards yet
              </h2>
              <p className="text-sm text-muted mb-4">
                Firm-specific rules of thumb, calculation notes, and preferred configurations show up
                here once your firm starts adding them.
              </p>
              <p className="text-xs text-muted">
                Cards are currently authored in the Streamlit Knowledge Hub&rsquo;s Manage mode —{" "}
                <a
                  href={KNOWLEDGE_HUB_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-pine-800 underline underline-offset-2"
                >
                  open it here
                </a>
                .
              </p>
            </div>
          )}

          {cards && cards.length > 0 && (
            <>
              <p className="text-xs uppercase tracking-wide text-muted mb-3">
                {isSearching ? "Updating…" : `${cards.length} card${cards.length === 1 ? "" : "s"}`}
              </p>
              <div
                className={`columns-1 sm:columns-2 xl:columns-3 gap-4 transition-opacity ${
                  isSearching ? "opacity-50" : "opacity-100"
                }`}
              >
                {cards.map((card) => (
                  <KnowledgeCard key={card.id} card={card} />
                ))}
              </div>
            </>
          )}

          {cards && cards.length === 0 && !isEmptyTenant && (
            <p className="text-sm text-muted">
              No cards match this search. Try a different term or clear the filters.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
