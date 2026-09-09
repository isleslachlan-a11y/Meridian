"use client";

// Renders assistant message text, styling clause citations like
// "[AS 1668.2 Cl. 4.3.2]" and rendering "**bold**" spans.
//
// When onCitationClick is provided (Workspace only), citation spans become
// accessible buttons that call the callback with the raw citation text.
// The parent (WorkspaceConversation) resolves the text against its sources
// array via resolveCitation() and opens PdfViewerPanel accordingly.
// When onCitationClick is absent (Chat, export), citations render as <span>
// — backward-compatible with all existing callers.
const INLINE_RE = /(\[[^\]]*\d[^\]]*\])|(\*\*[^*]+\*\*)/g;

export default function MessageContent({
  text,
  onCitationClick,
  cursorState,
}: {
  text: string;
  onCitationClick?: (citationText: string) => void;
  // Meridian streaming cursor (theming prompt, Phase 4) -- "streaming" adds
  // the .is-streaming class that drives the ::after pseudo-element cursor
  // (see globals.css). Optional and defaults to no cursor at all, so
  // Workspace/export callers that never pass it are unaffected.
  cursorState?: "streaming" | null;
}) {
  const parts: React.ReactNode[] = [];
  let lastIndex = 0;
  let key = 0;

  for (const match of text.matchAll(INLINE_RE)) {
    const index = match.index ?? 0;
    if (index > lastIndex) {
      parts.push(<span key={key++}>{text.slice(lastIndex, index)}</span>);
    }
    const [whole, citation, bold] = match;
    if (citation) {
      if (onCitationClick) {
        // Decorative hover/focus state (--color-accent axis, not trust-tier
        // -- the citation's own text colour comes from .clause-ref's
        // --color-mono-ink, unaffected either way). NOT retokenised:
        // --color-accent (amber-500) measures 2.02:1 against both
        // --color-surface and its own amber-50 hover fill -- fails the 3:1
        // UI-boundary threshold. The original amber-500 border / amber-900
        // text split (KnowledgeFacetRail.tsx's active-tag pill) used two
        // different shades for exactly this reason; --color-accent is a
        // single value and can't reproduce it. Same finding reported there;
        // not fixed independently here to avoid two different answers to
        // one problem.
        parts.push(
          <button
            key={key++}
            type="button"
            onClick={() => onCitationClick(citation)}
            aria-label={`View source for ${citation}`}
            className="clause-ref cursor-pointer hover:bg-amber-50 hover:border-amber-500 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400"
          >
            {citation}
          </button>,
        );
      } else {
        parts.push(
          <span key={key++} className="clause-ref">
            {citation}
          </span>,
        );
      }
    } else if (bold) {
      parts.push(<strong key={key++}>{bold.slice(2, -2)}</strong>);
    }
    lastIndex = index + whole.length;
  }
  if (lastIndex < text.length) {
    parts.push(<span key={key++}>{text.slice(lastIndex)}</span>);
  }

  // The base .meridian-cursor class must stay present even when NOT
  // streaming -- it's what carries the ::after rule's opacity transition.
  // Dropping the class entirely (rather than just is-streaming) would drop
  // the transition with it, turning "fade out over 400ms" into "vanish
  // instantly," since there'd be no ::after rule left to animate from.
  const cursorClass = cursorState === "streaming" ? " meridian-cursor is-streaming" : " meridian-cursor";
  return <p className={`whitespace-pre-wrap leading-relaxed${cursorClass}`}>{parts}</p>;
}
