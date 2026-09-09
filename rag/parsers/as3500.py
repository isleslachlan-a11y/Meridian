"""
rag/parsers/as3500.py

Production parser for AS/NZS 3500:2021 Parts 1-4 (Plumbing and Drainage):
  Part 1 — Water services
  Part 2 — Sanitary plumbing and drainage
  Part 3 — Stormwater drainage
  Part 4 — Heated water services

A single configurable AS3500Parser handles all four parts — document structure
(clause numbering, section layout, table conventions, appendix labelling) is
identical across parts; only the document_id, title and page count differ.

Uses pdfplumber for text and table extraction. PDFs are digital-native with a
clean text layer, so no OCR is required.

Key structural features handled:
  - Uniform multi-level clause numbering (CLAUSE_RE) — up to 4 levels deep
    e.g. "5.18.4.3", "10.11.3" — no split top-level/sub-clause patterns
  - Optional C-prefixed commentary clauses (sparse or absent in some parts)
  - Appendices with normative/informative status detected DYNAMICALLY from
    "(normative)"/"(informative)" text following the "Appendix X" heading
  - Tables with em-dash separated titles, multi-page accumulation via
    "Table X (continued)"
  - Joint AU/NZ content (e.g. "In New Zealand...") included as-is, no special flag
  - Noise stripping: running headers, footers, copyright notices, page numbers —
    handles both normal-spaced and letter-spaced variants
"""

from __future__ import annotations

import re
from pathlib import Path

from .base import DocumentParser, ParsedChunk

# ── Per-part configuration ─────────────────────────────────────────────────────

PART_CONFIG: dict[int, dict] = {
    1: {
        "document_id": "AS/NZS 3500.1:2021",
        "title": "Water services",
        "page_count": 132,
    },
    2: {
        "document_id": "AS/NZS 3500.2:2021",
        "title": "Sanitary plumbing and drainage",
        "page_count": 238,
    },
    3: {
        "document_id": "AS/NZS 3500.3:2021",
        "title": "Stormwater drainage",
        "page_count": 202,
    },
    4: {
        "document_id": "AS/NZS 3500.4:2021",
        "title": "Heated water services",
        "page_count": 156,
    },
}


def _spaced(s: str) -> str:
    """Build a regex matching `s` with optional whitespace between every character.

    A single pattern built this way matches both the normal-spaced and the
    letter-spaced ("A S / N Z S") variants of running headers/footers that
    appear in AS/NZS 3500 PDFs.
    """
    return r"\s*".join(re.escape(c) for c in s)


# ── Noise patterns (applied before structural parsing) ─────────────────────────

NOISE_PATTERNS: list[re.Pattern] = [
    # Running header: "AS/NZS 3500.X:2021" — normal or letter-spaced, any part number
    re.compile(_spaced("AS/NZS 3500") + r"\s*\.\s*[1-4]\s*:\s*2\s*0\s*2\s*1", re.IGNORECASE),
    # Copyright footer — "© Standards Australia" / "Standards New Zealand", either spacing
    re.compile(r"©\s*" + _spaced("Standards Australia"), re.IGNORECASE),
    re.compile(_spaced("Standards New Zealand"), re.IGNORECASE),
    re.compile(r"©.*?Standards.*?(?:Australia|New Zealand).*?(?=\n|$)", re.IGNORECASE),
    # "Accessed by / Licensed copy" watermark notices
    re.compile(r"Accessed by.*?(?=\n|$)", re.IGNORECASE),
    re.compile(r"This (?:is a )?(?:free|licensed) (?:preview|copy).*?(?=\n|$)", re.IGNORECASE),
    # Standalone page numbers — arabic
    re.compile(r"^\s*\d+\s*$", re.MULTILINE),
    # Standalone page numbers — roman numerals (front matter)
    re.compile(r"^\s*[ivxlcdm]+\s*$", re.MULTILINE | re.IGNORECASE),
]

# ── Structural patterns ─────────────────────────────────────────────────────────

# Uniform clause numbering at all levels — "1.1 Scope", "5.18.4.3 Some title",
# "10.11.3 Some title". Real pdfplumber extraction collapses the spec's
# multi-space heading separator to a single space, so this matches on \s+
# rather than \s{2,}. The leading "^" anchor (matched per-line) is the
# primary disambiguator against inline cross-references such as
# "see 3.4.2 for details", which appear mid-line, not at line start.
CLAUSE_RE = re.compile(r"^(\d+(?:\.\d+)+)\s+(.+)$")

# Section heading — "SECTION 1 SCOPE AND GENERAL" or letter-spaced "S E C T I O N  1".
# Title may be inline or on the following line.
SECTION_RE = re.compile(r"^S\s*E\s*C\s*T\s*I\s*O\s*N\s+(\d+)\s*(.*)$", re.IGNORECASE)

# Appendix header — "APPENDIX A", optionally followed by (normative)/(informative)
# and/or the title, all on the same line.
APPENDIX_RE = re.compile(r"^APPENDIX\s+([A-Z])\b\s*(.*)$", re.IGNORECASE)

# Appendix paragraph — "A.1 Title" or "A.1.2 Title" (only matched inside an
# appendix). \s+ — see CLAUSE_RE note above. clause_id is built as
# "{letter}::{letter}.{number}" e.g. "A::A.1".
APPENDIX_PARA_RE = re.compile(r"^([A-Z])\.(\d+(?:\.\d+)*)\s+(.+)$")

# Commentary clause — "C1.1 Title" or "C5.18.4.3 Title". \s+ — see CLAUSE_RE
# note above. Optional — may be sparse or entirely absent in some parts.
COMMENTARY_RE = re.compile(r"^C(\d+(?:\.\d+)+)\s+(.+)$")

# Table identifier — "TABLE 3.1 — Loading units" or "TABLE A1 (continued)".
# Title (after an em-dash/en-dash/hyphen) and "(continued)" are both optional.
TABLE_RE = re.compile(
    r"^TABLE\s+([A-Z]?\d+(?:\.\d+)*)\s*(\(continued\))?\s*(?:[—\-–]\s*(.+))?$",
    re.IGNORECASE,
)

# Figure identifier — "FIGURE 3.1 — Some caption".
FIGURE_RE = re.compile(
    r"^FIGURE\s+([A-Z]?\d+(?:\.\d+)*)\s*(?:[—\-–]\s*(.+))?$",
    re.IGNORECASE,
)

# Inline (normative)/(informative) markers — searched, not matched, since they
# may appear inline after the appendix letter or alone on their own line.
NORMATIVE_RE = re.compile(r"\(\s*normative\s*\)", re.IGNORECASE)
INFORMATIVE_RE = re.compile(r"\(\s*informative\s*\)", re.IGNORECASE)

# Cross-reference extraction — "Clause 3.4.2", "Clauses 3.4 to 3.6", "Table A.1",
# "Appendix B", "Figure 2.1", "Section 5".
# Numbered reference — "3.1", "5.18.4.3", "A1" (letter+digits), "A.1"/"A.1.2"
# (appendix paragraph style, letter+dot+digits).
_XREF_NUM = r"(?:[A-Z]\.?\d+(?:\.\d+)*|\d+(?:\.\d+)*)"
# Bare letter — "Appendix A". Only used for the primary match, not the
# "to"/"and" continuation, so it doesn't greedily consume the next word
# (e.g. the "T" of "and Table ...").
_XREF_LETTER = r"[A-Z]"
XREF_RE = re.compile(
    # No IGNORECASE: keywords and the bare-letter appendix reference
    # ([A-Z]) rely on the source's reliable capitalisation (e.g. "Clause",
    # "Table", "Appendix A"). Matching case-insensitively would let
    # _XREF_LETTER match the first letter of any following lowercase word
    # (e.g. "Appendix provides" -> "p", "Appendix lists" -> "l").
    r"(?:Clause|Clauses|Table|Appendix|Figure|Section)\s+"
    rf"((?:{_XREF_NUM}|{_XREF_LETTER})(?:\s+(?:to|and)\s+{_XREF_NUM})?)",
)

_MAX_CLAUSE_CHARS = 1200
_MIN_CHUNK_CHARS = 30


# ── Garble detection (overlay-text mitigation) ──────────────────────────────────

# Some pages — most often appendix title pages where a "(normative)" /
# "(informative)" designation is overlaid on the title — have a second text
# run that pdfminer (via pdfplumber) interleaves character-by-character with
# the first, producing nonsense like:
#
#   "Interna(nl oprimpea tdiviaem) eters"
#       -> should read "Internal pipe diameters (normative)"
#   "Maximum length of fixtu (rneo rdmisacthivaer)g e pipe"
#       -> should read "Maximum length of fixture discharge pipe (informative)"
#   "Site-mixed c o(inncforermtea ftoivre m) inor works"
#       -> should read "Site-mixed concrete for minor works (informative)"
#
# PyMuPDF (fitz) reads these same pages correctly because its layout engine
# resolves the two overlapping text runs in the right order.
#
# Both ends of the token must be LETTERS (not punctuation) — this is what
# distinguishes a true mid-token interleave (e.g. "t(sin", "rdmisacthivaer)g",
# both ends alphabetic) from normal prose where a parenthetical abuts
# punctuation, e.g. "(NZBC)," "(PCA)." "fitting(s)" — all of which have a
# non-letter ('.', ',', ')') at one end and so do NOT match.
_GARBLE_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z()]*[()][A-Za-z()]*[A-Za-z]$")

# A second, narrower interleaving pattern: a bare 2-character token that is
# either a single letter immediately followed by "(", or ")" immediately
# followed by a single letter — e.g. "r(" or ")g". This happens when the
# interleave splits the overlay text right at the parenthesis itself, so the
# stray "(" or ")" ends up adjacent to just one letter of the other run with
# whitespace on the far side. In normal prose an opening "(" is always
# immediately followed by its content (no space) and a closing ")" always
# immediately follows its content — so a "(" or ")" with whitespace on the
# side away from a single neighbouring letter essentially never occurs.
# List markers like "(a)" or "(i)" are 3 characters and so do not match.
_GARBLE_PAREN_EDGE_RE = re.compile(r"^(?:[A-Za-z]\(|\)[A-Za-z])$")


def _is_text_garbled(text: str) -> bool:
    """Return True if `text` shows signs of glyph-decode or overlay-text garbling.

    Any of the following flags the text as garbled:
      - U+FFFD replacement characters (pdfminer failed to map a glyph's CID
        to a character).
      - Literal "(cid:" glyph references left in the text stream.
      - A whitespace-delimited token, at least 3 chars, that starts and ends
        with a letter but has a '(' or ')' somewhere inside (see
        _GARBLE_TOKEN_RE). Normal prose only places parentheses at word
        boundaries — "(normative)", "fitting(s)", "(NZBC)," all have
        non-letter characters ('(' or ')' or trailing punctuation) at one
        end — so a parenthesis sandwiched between letters on both sides
        means an overlapping text run was interleaved into this one
        character-by-character. See the module-level examples above; e.g.
        "t(sin" and "rdmisacthivaer)g" both have letters on both sides of
        the stray paren.
      - A bare 2-character token of the form "<letter>(" or ")<letter>" (see
        _GARBLE_PAREN_EDGE_RE) — e.g. "Preferred sizes of pipe fo r( innofonr-
        mciartciuvela) t ory typical single-storey" contains the token "r(".
        A "(" or ")" with whitespace on one side and only a single letter on
        the other essentially never occurs in normal prose (list markers like
        "(a)" are 3 characters and do not match).

    >>> _is_text_garbled("Interna(nl oprimpea tdiviaem) eters")
    True
    >>> _is_text_garbled("Maximum length of fixtu (rneo rdmisacthivaer)g e pipe")
    True
    >>> _is_text_garbled("Site-mixed c o(inncforermtea ftoivre m) inor works")
    True
    >>> _is_text_garbled("Preferred sizes of pipe fo r( innofonr-mciartciuvela) t ory typical single-storey")
    True
    >>> _is_text_garbled("Internal pipe diameters (normative)")
    False
    >>> _is_text_garbled("Replace the fitting(s) as required")
    False
    >>> _is_text_garbled("the National Construction Code (NCC), the Plumbing Code of Australia (PCA).")
    False
    >>> _is_text_garbled("Refer to item (a) and item (b) below")
    False
    """
    if "�" in text:
        return True
    if "(cid:" in text.lower():
        return True
    for token in text.split():
        if len(token) >= 3 and _GARBLE_TOKEN_RE.match(token):
            return True
        if _GARBLE_PAREN_EDGE_RE.match(token):
            return True
    return False


class AS3500Parser(DocumentParser):
    """Configurable document-specific parser for AS/NZS 3500:2021 Parts 1-4.

    Document structure (clause numbering, section layout, table conventions,
    appendix labelling) is identical across parts — only document_id, title
    and page count differ, all sourced from PART_CONFIG.
    """

    def __init__(self, part: int):
        assert part in (1, 2, 3, 4), f"part must be 1-4, got {part}"
        self.part = part

    @property
    def document_id(self) -> str:
        return PART_CONFIG[self.part]["document_id"]

    def parse(self, filepath: str | Path) -> list[ParsedChunk]:
        filepath = Path(filepath)
        pages = self._extract_raw_pages(filepath)
        body_start = self._find_body_start(pages)
        return self._parse_document_structure(
            pages[body_start:], source_file=str(filepath)
        )

    # ── Extraction ────────────────────────────────────────────────────────────

    def _extract_raw_pages(self, filepath: Path) -> list[dict]:
        """Extract text (excluding table cells) and structured tables per page.

        Pages whose pdfplumber text is flagged by _is_text_garbled() are
        re-extracted with PyMuPDF (fitz), which resolves the overlapping
        text runs correctly — see _is_text_garbled for examples. Table
        extraction always uses pdfplumber's find_tables(); only the running
        text is substituted.
        """
        import fitz
        import pdfplumber

        result = []
        garbled_pages: list[int] = []
        fitz_doc = fitz.open(str(filepath))
        try:
            with pdfplumber.open(str(filepath)) as pdf:
                for i, page in enumerate(pdf.pages):
                    tables_found = page.find_tables()

                    # Crop table bounding boxes out of text extraction so table
                    # cell content doesn't appear twice (once in text, once structured).
                    if tables_found:
                        table_bboxes = [t.bbox for t in tables_found]

                        def _not_in_table(obj, bboxes=table_bboxes):
                            for x0, top, x1, bottom in bboxes:
                                if (
                                    obj.get("x0", 0) >= x0 - 2
                                    and obj.get("x1", 0) <= x1 + 2
                                    and obj.get("top", 0) >= top - 2
                                    and obj.get("bottom", 0) <= bottom + 2
                                ):
                                    return False
                            return True

                        text = page.filter(_not_in_table).extract_text() or ""
                    else:
                        text = page.extract_text() or ""

                    if _is_text_garbled(text):
                        fitz_text = fitz_doc[i].get_text()
                        if fitz_text.strip():
                            text = fitz_text
                            garbled_pages.append(i + 1)

                    tables = self._extract_tables_from_page(page, i + 1, tables_found)
                    result.append({
                        "page_num": i + 1,
                        "text": text,
                        "tables": tables,
                        "words": page.extract_words(),
                        "width": float(page.width),
                        "height": float(page.height),
                    })
        finally:
            fitz_doc.close()

        if garbled_pages:
            print(
                f"    [{self.document_id}] garble-detected, re-extracted via "
                f"PyMuPDF: {len(garbled_pages)} page(s) {garbled_pages}"
            )

        return result

    def _clean_page_text(self, text: str) -> str:
        """Strip all noise patterns from extracted page text."""
        for pattern in NOISE_PATTERNS:
            text = pattern.sub("", text)
        # Collapse excessive whitespace left by stripped fragments to a
        # double space (CLAUSE_RE/COMMENTARY_RE/APPENDIX_PARA_RE match on
        # \s+ so any run of whitespace works as a separator).
        text = re.sub(r"[ \t]{3,}", "  ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    # A "SECTION 1" match whose remainder looks like a Contents-page entry —
    # leader dots ("....") or a trailing page number — rather than the actual
    # section heading.
    _TOC_ARTIFACT_RE = re.compile(r"\.{2,}|\s\d+\s*$")

    def _find_body_start(self, pages: list[dict]) -> int:
        """Find the index of the first page containing the "SECTION 1" heading.

        Front matter (cover, preface, foreword, contents) varies in length
        between parts, so no page number is hardcoded — pages are scanned
        until SECTION_RE matches with group(1) == "1". Contents-page entries
        for "SECTION 1" (which carry leader dots and/or a trailing page
        number) are skipped via _TOC_ARTIFACT_RE.
        """
        for idx, page in enumerate(pages):
            text = self._clean_page_text(page["text"])
            for line in text.splitlines():
                m = SECTION_RE.match(line.strip())
                if m and m.group(1) == "1" and not self._TOC_ARTIFACT_RE.search(m.group(2)):
                    return idx
        return 0

    def _extract_tables_from_page(
        self, page, page_num: int, tables_found=None
    ) -> list[dict]:
        """Extract structured table data. Matches tables to TABLE headings by page order."""
        tables = []
        try:
            if tables_found is None:
                tables_found = page.find_tables()

            # Get TABLE headings from full page text (before cell exclusion)
            full_text = page.extract_text() or ""
            table_headings = []
            for line in full_text.splitlines():
                stripped = line.strip()
                m = TABLE_RE.match(stripped)
                if not m:
                    # Handle garbled doubled characters (e.g. "TTAABBLLEE 33..11")
                    de_doubled = re.sub(r"(.)\1+", r"\1", stripped)
                    m = TABLE_RE.match(de_doubled)
                if m:
                    raw_id = m.group(1).strip().upper()
                    if m.group(2):
                        raw_id += " (CONTINUED)"
                    table_headings.append(raw_id)

            for idx, tbl_obj in enumerate(tables_found):
                raw = tbl_obj.extract()
                if not raw:
                    continue

                cleaned_rows = []
                for row in raw:
                    cleaned_row = [
                        cell.strip().replace("\n", " ") if cell else ""
                        for cell in row
                    ]
                    if any(c for c in cleaned_row):
                        cleaned_rows.append(cleaned_row)

                if not cleaned_rows:
                    continue

                heading = table_headings[idx] if idx < len(table_headings) else ""
                tables.append(
                    {"raw_id": heading, "rows": cleaned_rows, "page_num": page_num}
                )

        except Exception:
            pass

        return tables

    # ── Table chunk builder ───────────────────────────────────────────────────

    # Signals that a row contains data rather than header text — pipe/fitting
    # sizes, pressures, flow/velocity units, fixture units, temperatures,
    # gradients, or a bare leading number.
    _DATA_ROW_RE = re.compile(
        r"\bDN\s*\d+|\d+\s*mm|\d+\s*kPa|\d+(?:\.\d+)?\s*(?:L/s|m/s|m³|kW)|"
        r"\bFU\b|\d+\s*°C|\d\s*:\s*\d+|^\d+(?:\.\d+)?$|See\s+\w",
        re.IGNORECASE,
    )

    def _collapse_header_rows(
        self, rows: list[list[str]]
    ) -> tuple[list[str], list[list[str]]]:
        """
        Separate and collapse multi-row column headers from data rows.

        Header rows are the leading contiguous rows that contain no data signals
        (pipe sizes, pressures, flow units, "See X" cross-references, etc.). Each
        column's header fragments are joined with a space and whitespace-normalised.
        """
        if not rows:
            return [], []

        header_end = 0
        for i, row in enumerate(rows):
            row_text = " ".join(str(c) for c in row if c)
            if self._DATA_ROW_RE.search(row_text):
                header_end = i
                break
        else:
            header_end = len(rows)

        header_rows = rows[:header_end]
        data_rows = rows[header_end:]

        if not header_rows:
            n_cols = len(rows[0]) if rows else 0
            return [f"Column {i + 1}" for i in range(n_cols)], data_rows

        # Drop artefact-only rows (e.g. the "m" and "2" rows from a superscript m²)
        _ARTEFACT_CELL = re.compile(r"^[²2³m\s]*$")
        header_rows = [
            r for r in header_rows
            if not all(_ARTEFACT_CELL.match(str(c or "")) for c in r)
        ]

        if not header_rows:
            n_cols = len(rows[0]) if rows else 0
            return [f"Column {i + 1}" for i in range(n_cols)], data_rows

        n_cols = max(len(r) for r in header_rows)
        header: list[str] = []
        for col_idx in range(n_cols):
            fragments = []
            for row in header_rows:
                if col_idx < len(row):
                    cell = (row[col_idx] or "").strip()
                    if cell:
                        fragments.append(cell)
            collapsed = re.sub(r"\s+", " ", " ".join(fragments)).strip()
            header.append(collapsed or f"Column {col_idx + 1}")

        return header, data_rows

    def _merge_split_cells(self, row: list[str]) -> list[str]:
        """
        Merge adjacent cells split mid-word by pdfplumber's column boundary.

        Triggers when cell[i] is a single token fragment (no spaces) and
        cell[i+1] starts with a lowercase letter (word continuation).
        """
        if len(row) <= 1:
            return row
        result = list(row)
        i = 0
        while i < len(result) - 1:
            cell = (result[i] or "").rstrip()
            nxt = result[i + 1] or ""
            if cell and " " not in cell and nxt and nxt[0].islower():
                result[i] = cell + nxt
                result[i + 1] = ""
            i += 1
        return result

    def _forward_fill_first_column(self, rows: list[list[str]]) -> list[list[str]]:
        """
        Forward-fill column 0 for merged-cell groups (e.g. a single fixture or
        pipe-material name spanning several rows of differing values), then
        merge any cells split mid-word by a column boundary.
        """
        last_val = ""
        filled: list[list[str]] = []
        for row in rows:
            row = list(row)
            if row and row[0].strip():
                last_val = row[0].strip()
            elif row and not row[0].strip() and last_val:
                row[0] = last_val
            filled.append(self._merge_split_cells(row))
        return filled

    def _make_table_prefix(self, table_id: str, table_title: str, rows: list) -> str:
        """Generate a searchable BM25 prefix for a table chunk.

        Extracts the first column's leading values from up to 10 data rows and
        embeds them in a summary line at the top of the chunk, so BM25 can match
        the table on those terms even when the relevant row is deep in the body.
        """
        part_title = PART_CONFIG[self.part]["title"]

        samples: list[str] = []
        for row in rows[:10]:
            if row and row[0] and str(row[0]).strip():
                val = str(row[0]).strip()
                if len(val) > 1 and val not in samples:
                    samples.append(val)

        if samples:
            sample_str = ", ".join(samples[:6])
            return (
                f"[Summary: This table from {self.document_id} ({part_title}) "
                f"lists values for {sample_str} and other items"
                + (f", under {table_title}" if table_title else "")
                + f". Use this table for {part_title.lower()} design and compliance "
                f"checks referencing {table_id}.]"
            )
        return (
            f"[Summary: {self.document_id} Table {table_id}"
            + (f" — {table_title}" if table_title else "")
            + f" ({part_title}).]"
        )

    def _make_table_chunks(self, table: dict, context: dict) -> list[ParsedChunk]:
        """Convert an accumulated table dict to a ParsedChunk."""
        rows = table.get("rows", [])
        if not rows:
            return []

        tbl_id = table.get("id", "")
        title = table.get("title", "")
        notes = table.get("notes", "")

        # Collapse multi-row headers into a single header list
        header, data_rows = self._collapse_header_rows(rows)

        # Drop artefact rows consisting only of superscript/unit fragments (m, ², 2, m²)
        _ARTEFACT_RE = re.compile(r"^[²2³m\s]*$")
        data_rows = [
            r for r in data_rows
            if not all(_ARTEFACT_RE.match(str(c)) for c in r)
        ]

        filled_rows = self._forward_fill_first_column(data_rows)

        col_str = " | ".join(header)
        rows_str = "\n".join(
            " | ".join(str(c) for c in row) for row in filled_rows
        )

        prefix = self._make_table_prefix(tbl_id, title, filled_rows)

        text = f"TABLE {tbl_id}"
        if title:
            text += f" — {title}"
        text += f"\n{prefix}\nColumns: {col_str}\n{rows_str}"
        if notes:
            text += f"\nNOTES: {notes}"

        if len(text.strip()) < _MIN_CHUNK_CHARS:
            return []

        return [
            ParsedChunk(
                text=text,
                document_id=self.document_id,
                clause_id=context.get("clause_id", ""),
                section_title=context.get("section_title", ""),
                clause_title=context.get("clause_title", ""),
                section_number=context.get("section_number", ""),
                is_normative=context.get("is_normative", True),
                is_commentary=False,
                is_table=True,
                is_appendix=context.get("is_appendix", False),
                normative_uncertain=context.get("normative_uncertain", False),
                table_id=tbl_id,
                table_title=title,
                cross_refs=[],
                page_number=table.get("page_num", 0),
                source_file=context.get("source_file", ""),
            )
        ]

    # ── Cross-reference extraction ────────────────────────────────────────────

    def _extract_cross_refs(self, text: str) -> list[str]:
        return list(set(XREF_RE.findall(text)))

    # ── Main parsing logic ────────────────────────────────────────────────────

    def _parse_document_structure(
        self, pages: list[dict], source_file: str = ""
    ) -> list[ParsedChunk]:
        """
        Walk pages sequentially, tracking clause hierarchy.
        Emits a ParsedChunk at every clause boundary.
        """
        chunks: list[ParsedChunk] = []

        # ── Parser state ──────────────────────────────────────────────────────
        current_section: str = ""
        current_section_title: str = ""
        current_clause_id: str = ""
        current_clause_title: str = ""
        current_appendix: str = ""
        current_appendix_normative: bool = False
        current_appendix_normative_uncertain: bool = False
        in_commentary: bool = False
        current_is_normative: bool = True
        current_body_lines: list[str] = []

        # Multi-page table accumulator: base_table_id → table dict
        table_accum: dict[str, dict] = {}

        # Clause-header positional capture (Prompt 35) — buffered at
        # header-detection time, consumed by _emit_clause.
        pending_header_page: int = 0
        pending_header_bbox: tuple[float, float, float, float] | None = None
        _page_words: list[dict] = []
        _page_width: float = 1.0
        _page_height: float = 1.0

        # ── Helpers ───────────────────────────────────────────────────────────

        def _current_context() -> dict:
            return {
                "clause_id": current_clause_id,
                "section_title": current_section_title,
                "clause_title": current_clause_title,
                "section_number": current_section,
                "is_normative": current_is_normative,
                "is_appendix": bool(current_appendix),
                "normative_uncertain": (
                    current_appendix_normative_uncertain if current_appendix else False
                ),
                "source_file": source_file,
            }

        def _emit_clause():
            """Flush current body lines as one or more clause chunks."""
            nonlocal current_body_lines

            if not current_clause_id or not current_body_lines:
                current_body_lines = []
                return

            body = "\n".join(current_body_lines).strip()
            if len(body) < _MIN_CHUNK_CHARS:
                current_body_lines = []
                return

            cid = f"C{current_clause_id}" if in_commentary else current_clause_id
            heading = f"{cid}  {current_clause_title}" if current_clause_title else cid
            full_text = f"{heading}\n{body}"

            # Split oversized clauses at paragraph boundaries
            if len(full_text) > _MAX_CLAUSE_CHARS:
                paragraphs = re.split(r"\n\n+", full_text)
                chunk_texts: list[str] = []
                current_chunk = ""
                for para in paragraphs:
                    candidate = (
                        (current_chunk + "\n\n" + para).strip()
                        if current_chunk
                        else para
                    )
                    if len(candidate) > _MAX_CLAUSE_CHARS and current_chunk:
                        chunk_texts.append(current_chunk.strip())
                        current_chunk = para
                    else:
                        current_chunk = candidate
                if current_chunk:
                    chunk_texts.append(current_chunk.strip())
            else:
                chunk_texts = [full_text]

            for chunk_text in chunk_texts:
                if len(chunk_text.strip()) < _MIN_CHUNK_CHARS:
                    continue
                chunks.append(
                    ParsedChunk(
                        text=chunk_text,
                        document_id=self.document_id,
                        clause_id=cid,
                        section_title=current_section_title,
                        clause_title=current_clause_title,
                        section_number=current_section,
                        is_normative=current_is_normative,
                        is_commentary=in_commentary,
                        is_table=False,
                        is_appendix=bool(current_appendix),
                        normative_uncertain=(
                            current_appendix_normative_uncertain if current_appendix else False
                        ),
                        cross_refs=self._extract_cross_refs(chunk_text),
                        page_number=pending_header_page,
                        bbox=pending_header_bbox,
                        source_file=source_file,
                    )
                )

            current_body_lines = []

        def _flush_tables():
            """Emit all accumulated table chunks and clear the accumulator."""
            for tbl_id, tbl in list(table_accum.items()):
                ctx = tbl["context"] or _current_context()
                for chunk in self._make_table_chunks(tbl, ctx):
                    chunks.append(chunk)
            table_accum.clear()

        def _register_table(base_id: str, rows: list, page_num: int, title: str = ""):
            """Start accumulating a new table.

            Context is left unset (None) here — pdfplumber tables are
            registered from page_tables BEFORE that page's text is
            processed, so _current_context() at this point still reflects
            the PREVIOUS page's trailing clause. The correct context is
            captured once the matching "TABLE n.n" heading is seen in the
            text (see the TABLE heading handler below), with a fallback to
            _current_context() at flush time if the heading is never found.
            """
            table_accum[base_id] = {
                "id": base_id,
                "rows": rows,
                "title": title,
                "notes": "",
                "page_num": page_num,
                "context": None,
            }

        def _capture_header_bbox(first_token: str, page_num: int) -> None:
            nonlocal pending_header_page, pending_header_bbox
            pending_header_page = page_num
            pending_header_bbox = self._locate_header_bbox(
                first_token, _page_words, _page_width, _page_height
            )

        def _extend_table(base_id: str, rows: list):
            """Append data rows from a continuation page, skipping all leading header rows."""
            if not rows:
                return
            data_start = len(rows)
            for i, row in enumerate(rows):
                row_text = " ".join(str(c) for c in row if c)
                if self._DATA_ROW_RE.search(row_text):
                    data_start = i
                    break
            new_data = rows[data_start:]
            if new_data:
                table_accum[base_id]["rows"] = table_accum[base_id]["rows"] + new_data

        # ── Page loop ─────────────────────────────────────────────────────────

        for page_data in pages:
            page_num = page_data["page_num"]
            raw_text = page_data["text"]
            page_tables = page_data["tables"]
            _page_words = page_data.get("words", [])
            _page_width = page_data.get("width", 1.0)
            _page_height = page_data.get("height", 1.0)

            # Register pdfplumber tables before processing text so context is current
            for tbl in page_tables:
                raw_id = (tbl["raw_id"] or "").strip().upper()
                is_continued = "(CONTINUED)" in raw_id
                base_id = raw_id.replace("(CONTINUED)", "").strip()

                if not base_id:
                    continue

                if is_continued and base_id in table_accum:
                    _extend_table(base_id, tbl["rows"])
                elif not is_continued:
                    # A new table — emit any complete unrelated tables first
                    complete = [k for k in table_accum if k != base_id]
                    for k in complete:
                        ctx = table_accum[k]["context"] or _current_context()
                        for chunk in self._make_table_chunks(table_accum[k], ctx):
                            chunks.append(chunk)
                        del table_accum[k]
                    _register_table(base_id, tbl["rows"], page_num)
                elif is_continued and base_id not in table_accum:
                    _register_table(base_id, tbl["rows"], page_num)

            # Process text lines
            text = self._clean_page_text(raw_text)
            lines = text.splitlines()
            i = 0

            while i < len(lines):
                line = lines[i].strip()
                i += 1

                if not line:
                    if current_body_lines:
                        current_body_lines.append("")
                    continue

                # ── SECTION header ─────────────────────────────────────────────
                m = SECTION_RE.match(line)
                if m:
                    # Flush any pending clause/commentary BEFORE updating section
                    # state — _emit_clause() reads current_section, in_commentary
                    # etc. at call time, so it must see the OLD section's values.
                    _emit_clause()
                    _capture_header_bbox(line.strip().split()[0], page_num)
                    current_appendix = ""
                    in_commentary = False
                    current_section = m.group(1)
                    title = m.group(2).strip()
                    if not title and i < len(lines):
                        nxt = lines[i].strip()
                        if nxt and not CLAUSE_RE.match(nxt) and not SECTION_RE.match(nxt):
                            title = nxt
                            i += 1
                    current_section_title = title
                    current_clause_id = current_section
                    current_clause_title = ""
                    current_is_normative = True
                    continue

                # ── APPENDIX header ───────────────────────────────────────────
                m = APPENDIX_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox(line.strip().split()[0], page_num)
                    # Do NOT flush tables here — multi-page tables may span into appendices
                    current_appendix = m.group(1).upper()
                    rest = m.group(2).strip()
                    in_commentary = False
                    current_section = current_appendix
                    current_clause_id = current_appendix
                    current_clause_title = ""

                    detected_normative: bool | None = None
                    if NORMATIVE_RE.search(rest):
                        detected_normative = True
                        rest = NORMATIVE_RE.sub("", rest).strip()
                    elif INFORMATIVE_RE.search(rest):
                        detected_normative = False
                        rest = INFORMATIVE_RE.sub("", rest).strip()

                    if rest:
                        current_clause_title = rest
                    else:
                        # Scan following lines for (Normative)/(Informative) then title
                        while i < len(lines):
                            nxt = lines[i].strip()
                            i += 1
                            if not nxt:
                                continue
                            if detected_normative is None and NORMATIVE_RE.search(nxt):
                                detected_normative = True
                                nxt = NORMATIVE_RE.sub("", nxt).strip()
                                if not nxt:
                                    continue
                            elif detected_normative is None and INFORMATIVE_RE.search(nxt):
                                detected_normative = False
                                nxt = INFORMATIVE_RE.sub("", nxt).strip()
                                if not nxt:
                                    continue
                            current_clause_title = nxt
                            break

                    if detected_normative is not None:
                        current_appendix_normative = detected_normative
                        current_appendix_normative_uncertain = False
                    else:
                        # Designation not found even after re-extraction (the
                        # PyMuPDF fallback in _extract_raw_pages already ran for
                        # any garbled page) — default to non-normative rather
                        # than assuming "(normative)", and flag the resulting
                        # chunks so the agent can surface the uncertainty.
                        current_appendix_normative = False
                        current_appendix_normative_uncertain = True
                    current_is_normative = current_appendix_normative
                    current_section_title = (
                        f"Appendix {current_appendix} — {current_clause_title}"
                        if current_clause_title
                        else f"Appendix {current_appendix}"
                    )
                    continue

                # ── FIGURE ────────────────────────────────────────────────────
                m = FIGURE_RE.match(line)
                if m:
                    fig_id = m.group(1)
                    fig_title = (m.group(2) or "").strip()
                    if not fig_title and i < len(lines):
                        next_line = lines[i].strip()
                        if next_line and not (
                            CLAUSE_RE.match(next_line)
                            or COMMENTARY_RE.match(next_line)
                            or SECTION_RE.match(next_line)
                            or APPENDIX_RE.match(next_line)
                            or APPENDIX_PARA_RE.match(next_line)
                            or TABLE_RE.match(next_line)
                        ):
                            fig_title = next_line
                            i += 1
                    chunk_text = (
                        f"FIGURE {fig_id}: {fig_title}. [Figure — refer to document]"
                        if fig_title
                        else f"FIGURE {fig_id}. [Figure — refer to document]"
                    )
                    chunks.append(
                        ParsedChunk(
                            text=chunk_text,
                            document_id=self.document_id,
                            clause_id=current_clause_id,
                            section_title=current_section_title,
                            clause_title=current_clause_title,
                            section_number=current_section,
                            is_normative=current_is_normative,
                            is_commentary=in_commentary,
                            is_table=False,
                            is_appendix=bool(current_appendix),
                            normative_uncertain=(
                                current_appendix_normative_uncertain if current_appendix else False
                            ),
                            page_number=page_num,
                            source_file=source_file,
                        )
                    )
                    continue

                # ── TABLE heading in text ────────────────────────────────────
                m = TABLE_RE.match(line)
                if m:
                    base_id = m.group(1).strip().upper()
                    is_continued = bool(m.group(2))
                    inline_title = (m.group(3) or "").strip()

                    if base_id in table_accum:
                        # First sighting of this table's heading in the body
                        # text — this is the most reliable point to capture
                        # clause/section context (see _register_table).
                        if table_accum[base_id]["context"] is None:
                            table_accum[base_id]["context"] = _current_context()
                        if inline_title and not table_accum[base_id]["title"]:
                            table_accum[base_id]["title"] = inline_title
                        elif (
                            not is_continued
                            and not table_accum[base_id]["title"]
                            and i < len(lines)
                        ):
                            next_line = lines[i].strip()
                            if (
                                next_line
                                and not re.match(r"^\d", next_line)
                                and not CLAUSE_RE.match(next_line)
                            ):
                                table_accum[base_id]["title"] = next_line
                                i += 1
                    continue

                # ── Commentary heading ────────────────────────────────────────
                m = COMMENTARY_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox(line.strip().split()[0], page_num)
                    in_commentary = True
                    current_clause_id = m.group(1)
                    current_clause_title = m.group(2).strip()
                    current_is_normative = False
                    continue

                # ── Uniform clause heading (all levels) ───────────────────────
                # Inside an appendix, genuine sub-clauses are numbered
                # "{AppendixLetter}.{n}" (e.g. "C.1", "C.2" — matched by
                # APPENDIX_PARA_RE below). A bare "\d+\.\d+" match here is
                # always a false positive — stray numeric data from a
                # figure/table (e.g. a worked-example diagram's "1.03  L/s
                # 0.88 L/s ...") misread as a clause heading — so CLAUSE_RE
                # is skipped while current_appendix is set and the line falls
                # through to body text instead.
                m = CLAUSE_RE.match(line) if not current_appendix else None
                if m:
                    _emit_clause()
                    _capture_header_bbox(m.group(1), page_num)
                    in_commentary = False
                    current_clause_id = m.group(1)
                    current_clause_title = m.group(2).strip()
                    current_section = current_clause_id.split(".")[0]
                    current_is_normative = True
                    continue

                # ── Appendix paragraph (only inside an appendix) ──────────────
                if current_appendix:
                    m = APPENDIX_PARA_RE.match(line)
                    if m and m.group(1) == current_appendix:
                        _emit_clause()
                        _capture_header_bbox(line.strip().split()[0], page_num)
                        in_commentary = False
                        para_num = m.group(2)
                        current_clause_id = f"{current_appendix}::{current_appendix}.{para_num}"
                        current_clause_title = m.group(3).strip()
                        current_is_normative = current_appendix_normative
                        continue

                # ── Body text ─────────────────────────────────────────────────
                # Detect inline NOTE lines for the most recently registered table
                if line.startswith("NOTE") and table_accum:
                    last_key = list(table_accum)[-1]
                    table_accum[last_key]["notes"] = (
                        (table_accum[last_key]["notes"] + " " + line).strip()
                    )
                    continue

                current_body_lines.append(line)

        # End of document
        _emit_clause()
        _flush_tables()

        return chunks


# ── Per-part subclasses for registry integration ───────────────────────────────
# get_parser_for_document() instantiates parser classes with no constructor
# arguments, so each AS/NZS 3500 part is exposed as its own named subclass.


class AS35001Parser(AS3500Parser):
    """AS/NZS 3500.1:2021 — Water services."""

    def __init__(self):
        super().__init__(1)


class AS35002Parser(AS3500Parser):
    """AS/NZS 3500.2:2021 — Sanitary plumbing and drainage."""

    def __init__(self):
        super().__init__(2)


class AS35003Parser(AS3500Parser):
    """AS/NZS 3500.3:2021 — Stormwater drainage."""

    def __init__(self):
        super().__init__(3)


class AS35004Parser(AS3500Parser):
    """AS/NZS 3500.4:2021 — Heated water services."""

    def __init__(self):
        super().__init__(4)


# ── Validation entry point ────────────────────────────────────────────────────

# Sample clause/table references per part, drawn from the calculator standards
# mapping in meridian/CLAUDE.md — used to spot-check parser output.
_SAMPLE_CLAUSES: dict[int, list[str]] = {
    1: ["3.4", "3.3.2"],            # velocity limit (3.0 m/s), pressure at outlets (50 kPa)
    2: ["3.4.1", "3.4.2", "3.4.3"], # minimum grade, reduced grades, steep grades
    3: ["1.1"],                     # scope (rational method clause unconfirmed)
    4: ["1.11.2", "3.3", "10.2"],   # storage temperature (60C), TMVs, temperature requirements (TMV outlet 50C)
}

_SAMPLE_TABLES: dict[int, list[str]] = {
    1: ["3.2.1"],   # minimum flow rates and loading units
    2: ["3.4.1"],   # minimum grade table
    3: [],
    4: [],
}

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("Usage: python -m rag.parsers.as3500 <part 1-4> <path_to_pdf>")
        sys.exit(1)

    part = int(sys.argv[1])
    filepath = Path(sys.argv[2])

    parser = AS3500Parser(part)
    chunks = parser.parse(filepath)

    cfg = PART_CONFIG[part]
    print(f"\n=== {cfg['document_id']} ({cfg['title']}) Parser Validation ===")
    print(f"Total chunks: {len(chunks)}")
    print(f"Normative clauses: "
          f"{sum(1 for c in chunks if c.is_normative and not c.is_commentary and not c.is_table)}")
    print(f"Commentary clauses: {sum(1 for c in chunks if c.is_commentary)}")
    print(f"Table chunks: {sum(1 for c in chunks if c.is_table)}")
    print(f"Appendix chunks: {sum(1 for c in chunks if c.is_appendix)}")

    for clause_id in _SAMPLE_CLAUSES.get(part, []):
        print(f"\n--- Sample: Clause {clause_id} ---")
        match = [c for c in chunks if c.clause_id == clause_id]
        if match:
            print(f"clause_id: {match[0].clause_id}")
            print(f"clause_title: {match[0].clause_title}")
            print(f"section_number: {match[0].section_number}")
            print(f"is_normative: {match[0].is_normative}")
            print(f"cross_refs: {match[0].cross_refs}")
            print(f"text preview: {match[0].text[:300]}")
        else:
            print("NOT FOUND — check parser logic")

    for table_id in _SAMPLE_TABLES.get(part, []):
        print(f"\n--- Sample: Table {table_id} ---")
        match = [c for c in chunks if c.table_id == table_id]
        if match:
            print(f"table_id: {match[0].table_id}")
            print(f"table_title: {match[0].table_title}")
            print(f"is_normative: {match[0].is_normative}")
            print(f"text length: {len(match[0].text)} chars")
            print(f"text preview: {match[0].text[:400]}")
        else:
            print("NOT FOUND — check table accumulation logic")

    print(f"\n--- Commentary sample ---")
    commentary = [c for c in chunks if c.is_commentary]
    if commentary:
        print(f"clause_id: {commentary[0].clause_id}")
        print(f"is_normative: {commentary[0].is_normative}")
        print(f"text preview: {commentary[0].text[:200]}")
    else:
        print("No commentary clauses found (may be expected for this part)")

    print(f"\n--- Appendix normative/informative breakdown ---")
    appendix_letters = sorted({
        c.section_number for c in chunks
        if c.is_appendix and len(c.section_number) == 1
    })
    if appendix_letters:
        normative_count = 0
        informative_count = 0
        uncertain_count = 0
        for letter in appendix_letters:
            sample = next(c for c in chunks if c.is_appendix and c.section_number == letter)
            status = "Normative" if sample.is_normative else "Informative"
            if sample.normative_uncertain:
                status += " (uncertain)"
                uncertain_count += 1
            elif sample.is_normative:
                normative_count += 1
            else:
                informative_count += 1
            print(f"Appendix {letter}: {status} — {sample.clause_title or sample.section_title}")
        print(
            f"\nTally: {normative_count} normative, {informative_count} informative, "
            f"{uncertain_count} uncertain (of {len(appendix_letters)} appendices)"
        )
    else:
        print("NO APPENDIX CHUNKS FOUND")
