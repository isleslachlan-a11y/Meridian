// Human-readable display names for corpus_id values.
//
// Single canonical source -- do not hardcode this mapping at another call
// site. It previously existed only inline in the now-deleted /settings
// page, then got duplicated once more into AccountFooterPopover.tsx when
// that page's corpus-access display was relocated there (Phase 4).
// Consolidated here now that SourcesInScope.tsx (Phase 7) needs the same
// mapping a third time -- two independent copies was tolerable, three
// wasn't.
const CORPUS_DISPLAY_NAMES: Record<string, string> = {
  bse: "Building Services Engineering",
};

export function corpusLabel(id: string): string {
  return CORPUS_DISPLAY_NAMES[id] ?? id.toUpperCase();
}
