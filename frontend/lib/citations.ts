/**
 * Citation → region resolver (Prompt 36 Phase 1).
 *
 * Joins a clicked inline citation string (e.g. "[AS 1668.2 Cl. 4.3.2]") to
 * its matching SourceItem from the already-received SSE sources payload on
 * (document_id, clause_id), and returns the normalised highlight region or a
 * typed failure reason.
 *
 * Two distinct failure modes — never collapsed:
 *   "not_in_sources"  – clause was cited in the answer but not retrieved;
 *                       no SourceItem exists to open.
 *   "no_position"     – SourceItem found but bbox is null (table chunk or
 *                       pre-Prompt-35 index entry); open to page_number without
 *                       the header marker.
 *
 * Bare table citations (e.g. "[AS 1668.2-2012 Table A1]", no clause number)
 * are a THIRD input shape, joined differently from clause citations, not a
 * third failure mode: a table chunk's own `clause_id` anchors to the
 * *enclosing* clause or appendix, not the table's own displayed number
 * (confirmed against real retrieval data — a chunk whose text begins "TABLE
 * B1 — ..." can carry `clause_id: "A"`), so the table number has to be
 * matched against `SourceItem.text_snippet`'s own "TABLE <n> — ..." heading
 * instead of `clause_id`. Every real table chunk observed carries `bbox:
 * null` (matches the Eval Bbox Coverage Guard's documented invariant —
 * tables have no single header line to anchor a marker to), so this path is
 * expected to always land on `no_position` in practice, never `ok` — the
 * `ok` branch is kept for correctness rather than assumed dead.
 *
 * Resolution never touches the backend — it operates on the sources array the
 * frontend already holds.  The page-serving endpoint (Phase 2) is where the
 * entitlement check lives.
 */

import type { SourceItem } from "./types";

// ── Highlight schema ──────────────────────────────────────────────────────────

/** Normalised single-header-line anchor, forward-compatible list wrapper. */
export interface HighlightRegion {
  document_id: string;
  /** Display-friendly short name extracted from the inline citation. */
  standard: string;
  clause_id: string;
  /** Length-1 in practice (one captured header bbox per clause). */
  regions: Array<{ page: number; bbox: [number, number, number, number] }>;
}

export type CitationResolveResult =
  | {
      ok: true;
      highlight: HighlightRegion;
      /** The matched SourceItem, available for snippet / normativity display. */
      source: SourceItem;
    }
  | {
      ok: false;
      reason: "not_in_sources";
      /** Best-effort standard name parsed from the citation text. */
      standard: string;
      clause_id: string;
    }
  | {
      ok: false;
      reason: "no_position";
      /** Matched SourceItem — page_number is reliable even without bbox. */
      source: SourceItem;
      document_id: string;
      standard: string;
      clause_id: string;
    };

// ── Standard-name → document_id map ──────────────────────────────────────────
//
// LLM-generated citations use short names that omit year/edition suffixes.
// The agent prompt explicitly shows "[AS 1668.2 Cl. 4.3.2]" and
// "[NCC 2022 Vol. 1 Cl. C2D3]" as canonical forms, so both the full
// "Volume N" spelling and the "Vol. N" abbreviation are listed.

const DOCUMENT_ID_MAP: Record<string, string> = {
  "AS 1668.2":            "AS 1668.2-2012",
  "AS 1668.4":            "AS 1668.4-2012",
  "NCC 2022 Volume One":  "NCC 2022 Volume One",
  "NCC 2022 Vol. 1":      "NCC 2022 Volume One",
  "NCC 2022 Volume Two":  "NCC 2022 Volume Two",
  "NCC 2022 Vol. 2":      "NCC 2022 Volume Two",
  "NCC 2022 Volume Three":"NCC 2022 Volume Three",
  "NCC 2022 Vol. 3":      "NCC 2022 Volume Three",
  "AS/NZS 3500.1":        "AS/NZS 3500.1:2021",
  "AS/NZS 3500.2":        "AS/NZS 3500.2:2021",
  "AS/NZS 3500.3":        "AS/NZS 3500.3:2021",
  "AS/NZS 3500.4":        "AS/NZS 3500.4:2021",
  // "AS 3500.N" without the "/NZS" prefix — the LLM occasionally omits it
  "AS 3500.1":            "AS/NZS 3500.1:2021",
  "AS 3500.2":            "AS/NZS 3500.2:2021",
  "AS 3500.3":            "AS/NZS 3500.3:2021",
  "AS 3500.4":            "AS/NZS 3500.4:2021",
  // AIRAH handbook — LLM cites as "AIRAH" or "AIRAH Technical Handbook"
  "AIRAH":                         "AIRAH Technical Handbook 4th Edition",
  "AIRAH Technical Handbook":      "AIRAH Technical Handbook 4th Edition",
};

/**
 * Map a standard short name extracted from an inline citation to the
 * canonical document_id used by SourceItem.
 *
 * Two-tier resolution:
 *  1. Exact / alias lookup in DOCUMENT_ID_MAP.
 *  2. Fallback: first document_id in `knownIds` that starts with `name`
 *     (handles future standards not yet in the static map).
 */
function resolveDocumentId(name: string, knownIds: string[]): string | null {
  const mapped = DOCUMENT_ID_MAP[name];
  if (mapped) return mapped;
  // Fallback: prefix match against live document_ids from the sources array
  const match = knownIds.find((id) => id.startsWith(name));
  return match ?? null;
}

// ── Inline citation parser ────────────────────────────────────────────────────

export type ParsedCitation =
  | { kind: "clause"; standard: string; clause_id: string }
  | { kind: "table"; standard: string; table_ref: string };

/**
 * Parse "[Standard Name [Table N[,]] Cl. X.Y.Z]" into
 * { kind: "clause", standard, clause_id } when a " Cl. " marker is present.
 *
 * Standard name ends at the first " Table " or " Cl. " token, whichever
 * comes first.  This correctly handles "[AS 1668.2 Table 2, Cl. 4.3]"
 * (standard = "AS 1668.2", clause_id = "4.3").
 *
 * Falls back to { kind: "table", standard, table_ref } for a BARE table
 * reference with no clause number at all, e.g. "[AS 1668.2-2012 Table A1]"
 * -- previously returned null unconditionally (see git history), which made
 * every bare-table citation report "not_in_sources" regardless of whether
 * the table was actually retrieved. table_ref is matched against
 * SourceItem.text_snippet in resolveCitation, not clause_id -- see this
 * module's header comment for why.
 *
 * Returns null only when neither shape parses (e.g. no "Cl." and no
 * "Table" token at all -- not a citation this resolver understands).
 */
export function parseCitationText(text: string): ParsedCitation | null {
  // Strip surrounding brackets if present
  const inner = text.replace(/^\[|\]$/g, "").trim();

  const clIndex = inner.indexOf(" Cl. ");
  if (clIndex !== -1) {
    const tableIndex = inner.indexOf(" Table ");
    const standardEnd =
      tableIndex !== -1 && tableIndex < clIndex ? tableIndex : clIndex;

    const standard = inner.slice(0, standardEnd).trim();
    // Clause ID is everything after " Cl. ", stripping trailing punctuation
    const rawClause = inner.slice(clIndex + 5).trim();
    const clause_id = rawClause.replace(/[,;.)\s]+$/, "").trim();

    if (!standard || !clause_id) return null;
    return { kind: "clause", standard, clause_id };
  }

  // No "Cl." marker -- try a bare "... Table <ref>" shape, e.g.
  // "AS 1668.2-2012 Table A1" or "AS 1668.2 Table 3.1".
  const tableMatch = inner.match(/^(.*?)\s+Table\s+([A-Za-z0-9.]+)\s*$/);
  if (tableMatch) {
    const standard = tableMatch[1].trim();
    const table_ref = tableMatch[2].trim();
    if (!standard || !table_ref) return null;
    return { kind: "table", standard, table_ref };
  }

  return null;
}

// ── Public resolver ───────────────────────────────────────────────────────────

/**
 * Resolve a clicked inline citation text to a highlight region, operating
 * entirely on the client-held `sources` array.
 *
 * @param citationText  The full matched citation string, e.g.
 *                      "[AS 1668.2 Cl. 4.3.2]" — brackets included.
 * @param sources       The SourceItem[] from the current SSE sources event.
 */
export function resolveCitation(
  citationText: string,
  sources: SourceItem[],
): CitationResolveResult {
  const parsed = parseCitationText(citationText);
  if (!parsed) {
    return {
      ok: false,
      reason: "not_in_sources",
      standard: citationText,
      clause_id: "",
    };
  }

  // Collect all document_ids present in this answer's sources for the
  // fallback prefix-match tier.
  const knownIds = Array.from(new Set(sources.map((s) => s.document_id)));

  if (parsed.kind === "table") {
    return resolveTableCitation(parsed.standard, parsed.table_ref, sources, knownIds);
  }

  const { standard, clause_id } = parsed;
  const document_id = resolveDocumentId(standard, knownIds);

  if (!document_id) {
    return { ok: false, reason: "not_in_sources", standard, clause_id };
  }

  const source = sources.find(
    (s) => s.document_id === document_id && s.clause_id === clause_id,
  );

  if (!source) {
    return { ok: false, reason: "not_in_sources", standard, clause_id };
  }

  if (!source.bbox) {
    return {
      ok: false,
      reason: "no_position",
      source,
      document_id,
      standard,
      clause_id,
    };
  }

  return {
    ok: true,
    source,
    highlight: {
      document_id,
      standard,
      clause_id,
      regions: [{ page: source.page_number, bbox: source.bbox }],
    },
  };
}

/**
 * Resolve a bare "Table <ref>" citation (no clause number -- see
 * parseCitationText). Matches table_ref against the candidate source's own
 * displayed heading in text_snippet (e.g. "TABLE A1 — ...") rather than
 * clause_id, which anchors to the enclosing clause/appendix instead of the
 * table's own number (see this module's header comment). `clause_id` in the
 * returned result is a display string ("Table A1"), not a real corpus
 * clause_id -- PdfViewerPanel only ever uses it for display text.
 */
function resolveTableCitation(
  standard: string,
  table_ref: string,
  sources: SourceItem[],
  knownIds: string[],
): CitationResolveResult {
  const displayClauseId = `Table ${table_ref}`;
  const document_id = resolveDocumentId(standard, knownIds);

  if (!document_id) {
    return { ok: false, reason: "not_in_sources", standard, clause_id: displayClauseId };
  }

  const escaped = table_ref.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const tableHeadingRe = new RegExp(`TABLE\\s+${escaped}\\b`, "i");
  const source = sources.find(
    (s) => s.document_id === document_id && s.is_table && tableHeadingRe.test(s.text_snippet),
  );

  if (!source) {
    return { ok: false, reason: "not_in_sources", standard, clause_id: displayClauseId };
  }

  if (!source.bbox) {
    return {
      ok: false,
      reason: "no_position",
      source,
      document_id,
      standard,
      clause_id: displayClauseId,
    };
  }

  return {
    ok: true,
    source,
    highlight: {
      document_id,
      standard,
      clause_id: displayClauseId,
      regions: [{ page: source.page_number, bbox: source.bbox }],
    },
  };
}
