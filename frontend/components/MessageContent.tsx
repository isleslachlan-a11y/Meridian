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
//
// Decision Retrieval: INLINE_RE ("any bracket with a digit") also matches
// "[decision:<uuid>]" -- a UUID contains digits. Left unhandled, a firm-
// precedent citation would render as .clause-ref and, on click, resolve to
// Meridian's red "hallucination" notice (frontend/lib/citations.ts's
// resolveCitation() correctly returns not_in_sources for it, since a
// decision citation can never resolve as a clause) -- precisely inverted
// meaning for a citation that's actually legitimate. isDecisionCitation()
// below is the early branch that prevents this; the permanent regression
// guard is citations.decision-citation.test.mts (lib/), which asserts a
// decision span never ends up styled/treated as .clause-ref anywhere this
// component's own logic is exercised.
//
// Phase 3: styled with --color-decision-block (globals.css) -- the same
// block-level, non-corpus-trust-axis token DecisionPrecedentPanel.tsx uses
// for its container, so an inline [decision:<id>] citation and the "Firm
// precedent" section it points into read as visually the same kind of
// thing. onCitationClick still fires uniformly for both citation kinds --
// the caller (Chat.tsx/WorkspaceConversation.tsx) is what branches on
// isDecisionCitation() to open DecisionRecordDetailModal instead of the PDF
// source viewer for a decision span.
// Exported so callers (Chat.tsx/WorkspaceConversation.tsx) can branch their
// own onCitationClick handler on citation kind without re-deriving this
// regex independently -- one definition, shared, matching
// citations.ts's own DECISION_CITATION_RE exactly.
export function isDecisionCitation(citationText: string): boolean {
  return /^\[decision:[A-Za-z0-9-]+\]$/.test(citationText);
}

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
      const isDecision = isDecisionCitation(citation);
      // Decision Retrieval, Phase 2: deliberately NOT .clause-ref and
      // deliberately neutral, not a real design pass -- Q3 of this
      // feature's own Phase 0 confirmed the eventual treatment is a new,
      // separately-reviewed BLOCK-level token (never the corpus-trust
      // axis, never confusable with the red hallucination signal), which
      // Phase 3 builds alongside the actual "Firm precedent" answer
      // section. This class only has to be provably NOT .clause-ref for
      // now -- see citations.decision-citation.test.mts.
      const citationClassName = isDecision
        ? "decision-ref border border-decision-block bg-decision-block-subtle text-decision-block-ink rounded px-1 font-mono text-sm"
        : "clause-ref";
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
        // one problem. Decision citations skip the amber hover treatment
        // entirely (same reasoning: amber already means corpus-trust
        // precedent elsewhere, not applicable here).
        parts.push(
          <button
            key={key++}
            type="button"
            onClick={() => onCitationClick(citation)}
            aria-label={isDecision ? `View firm precedent for ${citation}` : `View source for ${citation}`}
            className={
              isDecision
                ? `${citationClassName} cursor-pointer hover:opacity-80 transition-opacity focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-decision-block`
                : `${citationClassName} cursor-pointer hover:bg-amber-50 hover:border-amber-500 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400`
            }
          >
            {citation}
          </button>,
        );
      } else {
        parts.push(
          <span key={key++} className={citationClassName}>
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
