import type { KnowledgeFacets } from "@/lib/types";

// Left facet rail (Knowledge Hub Phase 4, search-first spine). Discipline is
// the primary facet group (larger, always-visible pills); Topic/Tags/Pinned
// are secondary. Facet counts come from GET /knowledge/facets, which is
// deliberately never narrowed by discipline/topic/tags themselves (see
// backend/app/knowledge_hub_store.py's get_facets() docstring) -- so every
// option here always shows an honest count, never zero-from-self-filtering.
export default function KnowledgeFacetRail({
  facets,
  discipline,
  onDiscipline,
  topic,
  onTopic,
  tags,
  onToggleTag,
  pinnedOnly,
  onPinnedOnly,
}: {
  facets: KnowledgeFacets | null;
  discipline: string;
  onDiscipline: (d: string) => void;
  topic: string;
  onTopic: (t: string) => void;
  tags: string[];
  onToggleTag: (t: string) => void;
  pinnedOnly: boolean;
  onPinnedOnly: (v: boolean) => void;
}) {
  const disciplineEntries = Object.entries(facets?.discipline ?? {}).sort((a, b) => b[1] - a[1]);
  const topicEntries = Object.entries(facets?.topic ?? {}).sort((a, b) => b[1] - a[1]);
  // Capped to the 20 most common tags -- this tenant's data alone has ~60
  // distinct tags, and a flat unbounded list stops being scannable well
  // before that. Demo-tier scope; a searchable tag picker is a reasonable
  // later refinement, not required here.
  const tagEntries = Object.entries(facets?.tag ?? {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, 20);

  return (
    <aside className="w-full lg:w-64 lg:shrink-0 flex flex-col gap-6 border-b lg:border-b-0 lg:border-r border-border p-4">
      <div>
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
          Discipline
        </h2>
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => onDiscipline("")}
            className={`rounded-full px-3 py-1.5 text-sm border transition-colors ${
              discipline === "" ? "bg-pine-900 text-cream border-pine-900" : "border-border text-ink hover:border-pine-700"
            }`}
          >
            All
          </button>
          {disciplineEntries.map(([d, n]) => (
            <button
              key={d}
              type="button"
              onClick={() => onDiscipline(d)}
              className={`rounded-full px-3 py-1.5 text-sm border transition-colors ${
                discipline === d ? "bg-pine-900 text-cream border-pine-900" : "border-border text-ink hover:border-pine-700"
              }`}
            >
              {d} <span className="text-xs opacity-70">({n})</span>
            </button>
          ))}
        </div>
      </div>

      <div>
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Topic</h2>
        <select
          value={topic}
          onChange={(e) => onTopic(e.target.value)}
          className="w-full border border-border rounded-md px-2.5 py-1.5 bg-cream text-sm focus:outline-none focus:border-pine-700"
        >
          <option value="">All topics</option>
          {topicEntries.map(([t, n]) => (
            <option key={t} value={t}>
              {t} ({n})
            </option>
          ))}
        </select>
      </div>

      <div>
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">Tags</h2>
        <div className="flex flex-wrap gap-1.5">
          {tagEntries.map(([tag, n]) => {
            const active = tags.includes(tag);
            return (
              <button
                key={tag}
                type="button"
                onClick={() => onToggleTag(tag)}
                aria-pressed={active}
                className={`rounded-full px-2.5 py-1 text-xs border transition-colors ${
                  // NOT retokenised -- see the theming follow-on's Phase 3
                  // report: --color-accent (amber-500) measures 2.02:1
                  // against --color-surface, failing even the 3:1
                  // UI-boundary threshold, let alone 4.5:1 for text. The
                  // original amber-500 border / amber-900 text split used
                  // two different shades for exactly this reason -- a
                  // single-value token can't reproduce that split. Reported,
                  // not silently patched; left on raw Tailwind pending a
                  // decision (either accept amber-500 text as a known
                  // regression, or define --color-accent-ink).
                  active ? "bg-amber-100 border-amber-500 text-amber-900" : "border-border text-muted hover:border-pine-700"
                }`}
              >
                #{tag} <span className="opacity-70">({n})</span>
              </button>
            );
          })}
        </div>
      </div>

      <div>
        <label className="flex items-center gap-2 text-sm text-ink cursor-pointer">
          <input
            type="checkbox"
            checked={pinnedOnly}
            onChange={(e) => onPinnedOnly(e.target.checked)}
            className="rounded border-border"
          />
          Pinned only
        </label>
      </div>
    </aside>
  );
}
