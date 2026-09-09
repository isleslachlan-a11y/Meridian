// The § brand glyph -- one component, originally replacing five hand-rolled
// call sites (Chat.tsx, AppRail.tsx, ContextBar.tsx, ChainReviewSheet.tsx,
// CalculatorsTabs.tsx). ContextBar.tsx no longer exists (app shell
// consolidation deleted the top bar) -- AppRail.tsx's own mark now covers
// both the desktop rail and mobile drawer headers. There is no SVG asset
// for this mark (confirmed
// during the theming prompt's recon) -- it is, and remains, the literal
// Unicode section-sign character set in Cormorant.
//
// Takes a size, inherits colour: this component never sets its own `color`
// class. Every existing call site already carries the colour it wants on
// the element that WRAPS the glyph (a heading, a link, a brand span) --
// swapping the literal "§" for <MeridianMark /> inside that same wrapper
// means the colour cascades down for free, with zero change to the
// wrapper's own className. `size` only matters for the one call site
// (AppRail.tsx) where the glyph is its own standalone element with no
// surrounding text to inherit a font-size from; everywhere else the default
// (inherit font-size too) is correct since the glyph shares a heading/link
// with adjacent text at the same size.
//
// Always aria-hidden: the glyph carries no information a screen reader
// needs in any of its five contexts -- either it's glued to a visible label
// ("§ Meridian") where hiding it leaves the real label announced cleanly,
// or (AppRail) it's a sibling of a separately-rendered label already
// announced on its own.
const SIZE_CLASSES = {
  inherit: "",
  lg: "text-lg",
  xl: "text-xl",
  "2xl": "text-2xl",
  "3xl": "text-3xl",
} as const;

export type MeridianMarkSize = keyof typeof SIZE_CLASSES;

export default function MeridianMark({ size = "inherit" }: { size?: MeridianMarkSize }) {
  return (
    <span aria-hidden="true" className={SIZE_CLASSES[size]}>
      §
    </span>
  );
}
