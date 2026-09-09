"""
rag/parsers/airah_handbook.py

Document-specific parser for the AIRAH Technical Handbook, 4th Edition (2007).

This document is structurally unlike the other custom-parsed documents
(NCC, AS 1668.2, AS 1668.4):
  - No clause numbering — content is organised by topic heading, not by clause.
  - Two-column layout, with real content in both columns.
  - Primarily data tables (design data, metric conversions, fan/pump tables, etc.)
  - Side-margin section labels (e.g. "Design data") that appear as noise lines
    in extracted text and must be stripped.
  - Chunking is therefore topic-heading-based with synthetic chunk IDs, not
    clause-ID-based.

Pages 1-12 are front matter (skipped). Pages 13-253 are the main content
(parsed). Pages 254-264 are bonus material / index (skipped).

is_normative is ALWAYS False for this document — the handbook is industry
guidance and reference data, not a regulatory requirement. Mandatory
requirements come from AS standards and the NCC.
"""

from __future__ import annotations

import re
from pathlib import Path

from .base import DocumentParser, ParsedChunk

# ── Document structure constants ──────────────────────────────────────────────

SECTION_MAP = {
    1:  "General information",
    2:  "Design data",
    3:  "Metric data",
    4:  "Air distribution systems",
    5:  "Pipe systems",
    6:  "Heating, Ventilation and Air Conditioning",
    7:  "Sustainability",
    8:  "Electrical data",
    9:  "Fuels",
    10: "Noise and Vibration",
    11: "Refrigeration",
    12: "Bonus material",
}

SECTION_START_PAGES = {
    1: 13, 2: 30, 3: 56, 4: 64, 5: 86, 6: 144,
    7: 194, 8: 204, 9: 210, 10: 214, 11: 225, 12: 254,
}

# ── Noise patterns (applied before structural parsing) ────────────────────────

NOISE_PATTERNS = [
    re.compile(r'AIRAH\s+technical\s+handbook[©\s\w]+2007', re.IGNORECASE),  # Running header
    re.compile(r'Return\s+to\s+contents\s+Index', re.IGNORECASE),            # Footer navigation
    re.compile(r'Return\s+to\s+contents', re.IGNORECASE),                    # Partial footer
    re.compile(r'^\s*Index\s*$', re.IGNORECASE | re.MULTILINE),              # Partial footer
    re.compile(r'^\s*\d+\s*$', re.MULTILINE),                                # Standalone page numbers
]

# Side-margin section labels — extracted as standalone lines, treated as noise.
SIDE_MARGIN_LABELS = {
    "General information", "Design data", "Metric data",
    "Air distribution systems", "Pipe systems",
    "Heating, Ventilation and Air Conditioning",
    "Sustainability", "Electrical data", "Fuels",
    "Noise and Vibration", "Refrigeration", "Bonus material",
    "Heating, Ventilation",   # truncated variants
    "and Air Conditioning",
}

# ── Table extraction settings ─────────────────────────────────────────────────

AIRAH_TABLE_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 3,
    "join_tolerance": 3,
    "edge_min_length": 10,
    "min_words_vertical": 1,
    "min_words_horizontal": 1,
    "intersection_tolerance": 3,
    "text_tolerance": 3,
}

# ── Chart/graph stub page ranges ──────────────────────────────────────────────

CHART_PAGES = {
    range(51, 55),   # Section 2: Psychrometric frequency data charts
    range(66, 68),   # Section 4: Duct pressure loss curves
    range(68, 72),   # Section 4: Bend/tee loss coefficient figures
    range(144, 146), # Section 6: Psychrometric plotting
    range(146, 147), # Section 6: Psychrometric chart
    range(195, 196), # Section 7: Hourly weather data
}

# ── Cross-reference extraction ────────────────────────────────────────────────

# Leading \b prevents mid-word false positives (e.g. "EN" inside "density",
# "ISO" inside "isolation") under re.IGNORECASE, while still matching
# abbreviation+number forms like "EN779" (no boundary needed between
# letters and digits).
XREF_RE = re.compile(
    r'\b(?:AS|AS/NZS|AIRAH|ASHRAE|EN|ISO)\s*[\w/\-\.]+(?:\s*[-–]\s*\d+)?',
    re.IGNORECASE
)

# ── Internal table-processing constants ───────────────────────────────────────

# A row containing any digit is treated as a data row; leading rows without
# digits are treated as (possibly multi-row) column headers.
_AIRAH_DATA_ROW_RE = re.compile(r'\d')

# Stray superscript/unit artefact cells left over from PDF text extraction.
_ARTEFACT_CELL_RE = re.compile(r'^[²³¹°\s]*$')

_MIN_CHUNK_CHARS = 4


class AIRAHHandbookParser(DocumentParser):
    """Document-specific parser for the AIRAH Technical Handbook, 4th Edition (2007)."""

    DOCUMENT_ID = "AIRAH Technical Handbook 4th Edition"
    PARSE_START_PAGE = 13   # Skip front matter (1-indexed)
    PARSE_END_PAGE = 253    # Skip bonus material index

    def __init__(self) -> None:
        # Tracks how many times each "S{section}::p{page}::{slug}" base has
        # been generated, so _make_chunk_id can append a unique counter.
        self._chunk_id_counts: dict[str, int] = {}

    @property
    def document_id(self) -> str:
        return self.DOCUMENT_ID

    def parse(self, filepath: str | Path) -> list[ParsedChunk]:
        filepath = Path(filepath)
        self._chunk_id_counts = {}
        pages = self._extract_raw_pages(filepath)
        return self._parse_document_structure(pages)

    # ── Extraction ────────────────────────────────────────────────────────────

    def _extract_raw_pages(self, filepath: Path) -> list[dict]:
        """
        Extract pages PARSE_START_PAGE to PARSE_END_PAGE.

        For each page, return:
        {
            page_num: int,
            text: str,         # combined left+right column text, reading order
            full_text: str,    # for fallback (section detection, table titles)
            tables: list[dict] # pdfplumber table extractions
        }
        """
        import pdfplumber

        result: list[dict] = []
        with pdfplumber.open(str(filepath)) as pdf:
            total_pages = len(pdf.pages)
            end_page = min(self.PARSE_END_PAGE, total_pages)

            for page_num in range(self.PARSE_START_PAGE, end_page + 1):
                page = pdf.pages[page_num - 1]

                full_text = page.extract_text() or ""

                tables: list[dict] = []
                tables_found = []
                try:
                    tables_found = page.find_tables(table_settings=AIRAH_TABLE_SETTINGS)
                except Exception:
                    tables_found = []

                for tbl_obj in tables_found:
                    try:
                        raw = tbl_obj.extract()
                    except Exception:
                        raw = None
                    if not raw:
                        continue
                    cleaned_rows = []
                    for row in raw:
                        cleaned_row = [
                            (cell.strip().replace("\n", " ") if cell else "")
                            for cell in row
                        ]
                        if any(c for c in cleaned_row):
                            cleaned_rows.append(cleaned_row)
                    if cleaned_rows:
                        tables.append({"rows": cleaned_rows})

                # Crop table regions out of the page before column-splitting so
                # table cell content isn't duplicated as body text.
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

                    text_page = page.filter(_not_in_table)
                else:
                    text_page = page

                left_text, right_text = self._split_columns(text_page)
                left_text = self._clean_text(left_text)
                right_text = self._clean_text(right_text)
                combined_text = "\n".join(t for t in (left_text, right_text) if t)

                result.append({
                    "page_num": page_num,
                    "text": combined_text,
                    "full_text": self._clean_text(full_text),
                    "tables": tables,
                    "words": page.extract_words(),
                    "width": float(page.width),
                    "height": float(page.height),
                })

        return result

    def _clean_text(self, text: str) -> str:
        """Strip all noise patterns and side-margin labels."""
        if not text:
            return ""

        for pattern in NOISE_PATTERNS:
            text = pattern.sub("", text)

        lines = [
            line for line in text.splitlines()
            if line.strip() not in SIDE_MARGIN_LABELS
        ]
        text = "\n".join(lines)

        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _split_columns(self, page) -> tuple[str, str]:
        """
        Split a two-column page into left and right column text.
        Returns (left_text, right_text).
        Falls back to single full-page text if no clear boundary found.
        """
        words = page.extract_words()
        if not words:
            return page.extract_text() or "", ""

        x_positions = [w['x0'] for w in words]
        if not x_positions:
            return page.extract_text() or "", ""

        mid_words = [x for x in x_positions if 200 < x < 400]
        if len(mid_words) < 5:
            return page.extract_text() or "", ""

        mid_words_sorted = sorted(set(int(x/10)*10 for x in mid_words))
        if len(mid_words_sorted) < 2:
            return page.extract_text() or "", ""

        max_gap = 0
        boundary = 310  # default
        for i in range(len(mid_words_sorted) - 1):
            gap = mid_words_sorted[i+1] - mid_words_sorted[i]
            if gap > max_gap:
                max_gap = gap
                boundary = (mid_words_sorted[i] + mid_words_sorted[i+1]) / 2

        if max_gap < 15:
            return page.extract_text() or "", ""

        left = page.crop((0, 0, boundary, page.height))
        right = page.crop((boundary, 0, page.width, page.height))
        return left.extract_text() or "", right.extract_text() or ""

    # ── Section detection ─────────────────────────────────────────────────────

    def _detect_section_from_page(self, page_num: int, text: str) -> int | None:
        """
        Detect section number from page content.
        Check SECTION_START_PAGES first, then look for section heading text.
        Returns section number 1-11, or None if not detectable.
        """
        candidate: int | None = None
        for section in sorted(SECTION_START_PAGES):
            if SECTION_START_PAGES[section] <= page_num:
                candidate = section
            else:
                break
        if candidate is not None:
            return candidate

        for section, name in SECTION_MAP.items():
            if name and name in text:
                return section

        return None

    # ── Topic heading detection ───────────────────────────────────────────────

    def _is_topic_heading(self, line: str) -> bool:
        """
        Detect whether a line is a topic heading.
        Returns True if the line appears to be a section or topic heading.
        """
        line = line.strip()
        if not line or len(line) < 4 or len(line) > 120:
            return False
        if not line[0].isupper():
            return False
        body_starters = (
            "The ", "For ", "Where", "Note", "Source:", "Values",
            "If ", "This ", "When ", "To ", "In ", "A ", "An ",
            "Based", "Refer", "As ", "See ", "It ", "Each ",
        )
        if any(line.startswith(s) for s in body_starters):
            return False
        if line.isupper() and len(line) < 10:
            return False
        if line in SIDE_MARGIN_LABELS:
            return False
        if '|' in line or re.search(r'\d+\s*(kPa|L/s|m³|kg|°C|W/m)', line):
            return False
        return True

    # ── Synthetic chunk IDs ────────────────────────────────────────────────────

    def _make_chunk_id(self, section: int, page: int, topic: str) -> str:
        """
        Generate a synthetic chunk ID for AIRAH handbook content.
        Format: S{section:02d}::p{page:03d}::{topic_slug}::{counter}
        e.g.: "S02::p039::minimum_outdoor_air_requirements::0"

        counter starts at 0 and increments each time the same
        section/page/slug combination is requested again, guaranteeing
        a unique ID without a separate post-hoc dedup pass.
        """
        slug = re.sub(r'[^\w\s]', '', topic.lower())
        slug = re.sub(r'\s+', '_', slug.strip())
        slug = slug[:40]  # limit slug length
        base = f"S{section:02d}::p{page:03d}::{slug}"
        counter = self._chunk_id_counts.get(base, 0)
        self._chunk_id_counts[base] = counter + 1
        return f"{base}::{counter}"

    # ── Cross-reference extraction ────────────────────────────────────────────

    def _extract_cross_refs(self, text: str) -> list[str]:
        return list(set(XREF_RE.findall(text)))

    # ── Table processing ──────────────────────────────────────────────────────

    def _collapse_header_rows(
        self, rows: list[list[str]]
    ) -> tuple[list[str], list[list[str]]]:
        """
        Separate and collapse multi-row column headers from data rows.

        Header rows are the leading contiguous rows that contain no digits.
        Each column's header fragments are joined with a space and
        whitespace-normalised. Mirrors as1668_2.AS16682Parser._collapse_header_rows.
        """
        if not rows:
            return [], []

        header_end = 0
        for i, row in enumerate(rows):
            row_text = " ".join(str(c) for c in row if c)
            if _AIRAH_DATA_ROW_RE.search(row_text):
                header_end = i
                break
        else:
            header_end = len(rows)

        header_rows = rows[:header_end]
        data_rows = rows[header_end:]

        if not header_rows:
            n_cols = len(rows[0]) if rows else 0
            return [f"Column {i + 1}" for i in range(n_cols)], data_rows

        header_rows = [
            r for r in header_rows
            if not all(_ARTEFACT_CELL_RE.match(str(c or "")) for c in r)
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
            collapsed = re.sub(r'\s+', ' ', " ".join(fragments)).strip()
            header.append(collapsed or f"Column {col_idx + 1}")

        return header, data_rows

    def _forward_fill_first_column(self, rows: list[list[str]]) -> list[list[str]]:
        """Forward-fill column 0 for merged-cell row groups (e.g. category labels)."""
        last_val = ""
        filled: list[list[str]] = []
        for row in rows:
            row = list(row)
            if row and row[0].strip():
                last_val = row[0].strip()
            elif row and not row[0].strip() and last_val:
                row[0] = last_val
            filled.append(row)
        return filled

    def _make_airah_table_prefix(self, section: int, topic: str,
                                  table_title: str) -> str:
        section_name = SECTION_MAP.get(section, "")
        return (
            f"[AIRAH Technical Handbook — {section_name}. "
            f"Table: {table_title}. "
            f"Context: {topic}]"
        )

    def _make_table_chunks(self, tables: list, context: dict) -> list[ParsedChunk]:
        """
        Convert pdfplumber tables to ParsedChunks.
        Apply header collapse and first-column forward-fill.
        Prepend summary prefix.
        """
        chunks: list[ParsedChunk] = []

        section = context.get("section", 1)
        page = context.get("page", 0)
        topic = context.get("topic", "")
        page_text = context.get("page_text", "")
        page_lines = [ln.strip() for ln in page_text.splitlines() if ln.strip()]

        for table in tables:
            rows = table.get("rows", [])
            if not rows:
                continue

            header, data_rows = self._collapse_header_rows(rows)

            data_rows = [
                r for r in data_rows
                if not all(_ARTEFACT_CELL_RE.match(str(c or "")) for c in r)
            ]
            if not data_rows:
                continue

            data_rows = self._forward_fill_first_column(data_rows)

            # Table title = line immediately preceding the table in page text;
            # if none found, fall back to the current topic heading.
            table_title = topic
            first_cell = str(data_rows[0][0]).strip() if data_rows[0] else ""
            if first_cell:
                for i, line in enumerate(page_lines):
                    if i > 0 and first_cell in line:
                        candidate = page_lines[i - 1]
                        if self._is_topic_heading(candidate):
                            table_title = candidate
                        break

            col_str = " | ".join(header)
            rows_str = "\n".join(
                " | ".join(str(c) for c in row) for row in data_rows
            )

            prefix = self._make_airah_table_prefix(section, topic, table_title)
            text = f"{prefix}\nColumns: {col_str}\n{rows_str}"

            if len(text.strip()) < _MIN_CHUNK_CHARS:
                continue

            table_id = self._make_chunk_id(section, page, table_title)

            chunks.append(
                ParsedChunk(
                    text=text,
                    document_id=self.DOCUMENT_ID,
                    clause_id=self._make_chunk_id(section, page, topic),
                    section_title=SECTION_MAP.get(section, ""),
                    clause_title=topic,
                    section_number=str(section),
                    is_normative=False,
                    is_commentary=False,
                    is_table=True,
                    is_appendix=False,
                    table_id=table_id,
                    table_title=table_title,
                    cross_refs=self._extract_cross_refs(text),
                    page_number=page,
                    source_file="",
                )
            )

        return chunks

    # ── Main parsing logic ────────────────────────────────────────────────────

    def _parse_document_structure(self, pages: list[dict]) -> list[ParsedChunk]:
        """
        Walk pages sequentially tracking:
        - Current section number (detected from SECTION_START_PAGES or
          section heading text)
        - Current topic heading
        - Current page number
        Emit a chunk for each topic heading boundary and for each table.
        """
        chunks: list[ParsedChunk] = []

        current_section = 1
        current_topic = ""
        topic_start_page = pages[0]["page_num"] if pages else self.PARSE_START_PAGE
        body_lines: list[str] = []

        # Clause-header positional capture (Prompt 35)
        pending_header_bbox: tuple[float, float, float, float] | None = None
        _page_words: list[dict] = []
        _page_width: float = 1.0
        _page_height: float = 1.0

        def _flush_topic():
            nonlocal body_lines
            body = "\n".join(body_lines).strip()
            body_lines = []

            if current_topic:
                # Emit a heading-only chunk if no body text was accumulated —
                # otherwise a topic heading immediately followed by another
                # heading-like line (common in Section 1's dense formula
                # reference pages) would silently disappear.
                full_text = f"{current_topic}\n{body}" if body else current_topic
            else:
                full_text = body

            if len(full_text.strip()) < _MIN_CHUNK_CHARS:
                return
            chunks.append(
                ParsedChunk(
                    text=full_text,
                    document_id=self.DOCUMENT_ID,
                    clause_id=self._make_chunk_id(
                        current_section, topic_start_page, current_topic or "general"
                    ),
                    section_title=SECTION_MAP.get(current_section, ""),
                    clause_title=current_topic,
                    section_number=str(current_section),
                    is_normative=False,
                    is_commentary=False,
                    is_table=False,
                    is_appendix=False,
                    cross_refs=self._extract_cross_refs(full_text),
                    page_number=topic_start_page,
                    bbox=pending_header_bbox,
                    source_file="",
                )
            )

        for page in pages:
            page_num = page["page_num"]
            _page_words = page.get("words", [])
            _page_width = page.get("width", 1.0)
            _page_height = page.get("height", 1.0)

            detected_section = self._detect_section_from_page(page_num, page["full_text"])
            if detected_section is not None and detected_section != current_section:
                _flush_topic()
                current_section = detected_section
                current_topic = ""
                topic_start_page = page_num

            # Chart/graph stub pages — emit a placeholder chunk and skip
            # normal text/table parsing for this page.
            if any(page_num in r for r in CHART_PAGES):
                _flush_topic()
                topic_start_page = page_num
                text = (
                    f"[Chart/graph page from AIRAH Technical Handbook — "
                    f"{SECTION_MAP.get(current_section, 'Section ' + str(current_section))}. "
                    f"Topic: {current_topic}. "
                    f"This page contains graphical data (chart or nomograph). "
                    f"Refer to the printed handbook for the visual content.]"
                )
                chunks.append(
                    ParsedChunk(
                        text=text,
                        document_id=self.DOCUMENT_ID,
                        clause_id=self._make_chunk_id(
                            current_section, page_num, current_topic or "chart"
                        ),
                        section_title=SECTION_MAP.get(current_section, ""),
                        clause_title=current_topic,
                        section_number=str(current_section),
                        is_normative=False,
                        is_commentary=False,
                        is_table=False,
                        is_appendix=False,
                        cross_refs=[],
                        page_number=page_num,
                        source_file="",
                    )
                )
                continue

            # Walk text lines in reading order (combined left+right column text).
            for line in page["text"].splitlines():
                line = line.strip()
                if not line:
                    continue
                if self._is_topic_heading(line):
                    _flush_topic()
                    first_token = line.split()[0] if line else ""
                    pending_header_bbox = self._locate_header_bbox(
                        first_token, _page_words, _page_width, _page_height
                    )
                    current_topic = line
                    topic_start_page = page_num
                else:
                    body_lines.append(line)

            # Tables on this page.
            if page["tables"]:
                context = {
                    "section": current_section,
                    "page": page_num,
                    "topic": current_topic,
                    "page_text": page["full_text"],
                }
                chunks.extend(self._make_table_chunks(page["tables"], context))

        _flush_topic()
        return chunks


# ── Validation entry point ──────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m rag.parsers.airah_handbook <path_to_pdf>")
        sys.exit(1)

    filepath = Path(sys.argv[1])
    parser = AIRAHHandbookParser()
    chunks = parser.parse(filepath)

    print("\n=== AIRAH Technical Handbook Parser Validation ===")
    print(f"Total chunks: {len(chunks)}")
    table_chunks = [c for c in chunks if c.is_table]
    text_chunks = [c for c in chunks if not c.is_table]
    print(f"Table chunks: {len(table_chunks)}")
    print(f"Text/topic chunks: {len(text_chunks)}")

    print("\n--- Chunks by section ---")
    section_counts: dict[str, int] = {}
    for c in chunks:
        section_counts[c.section_number] = section_counts.get(c.section_number, 0) + 1
    for sec in sorted(section_counts, key=lambda x: int(x) if x.isdigit() else 99):
        name = SECTION_MAP.get(int(sec), "?") if sec.isdigit() else "?"
        print(f"  Section {sec} ({name}): {section_counts[sec]} chunks")

    print("\n--- Section 2 sample: outdoor air requirements ---")
    match = [
        c for c in chunks
        if 'outdoor' in c.clause_title.lower()
        and 'air' in c.clause_title.lower()
        and c.section_number == '2'
    ]
    if match:
        c = match[0]
        print(f"clause_id: {c.clause_id}")
        print(f"clause_title: {c.clause_title}")
        print(f"is_normative: {c.is_normative} (expected: False)")
        print(f"text length: {len(c.text)} chars")
        print(f"text preview: {c.text[:400]}")
    else:
        print("NOT FOUND — check topic heading detection for Section 2")

    print("\n--- Heat gain from people table ---")
    match = [
        c for c in chunks
        if 'heat gain from people' in c.clause_title.lower()
        or 'heat gain from people' in c.table_title.lower()
    ]
    if match:
        c = match[0]
        print(f"clause_id: {c.clause_id}")
        print(f"is_table: {c.is_table} (expected: True)")
        print(f"text length: {len(c.text)} chars")
        print(f"text preview: {c.text[:300]}")
    else:
        print("NOT FOUND — check table detection")

    print("\n--- Fan Laws sample ---")
    match = [
        c for c in chunks
        if 'fan laws' in c.clause_title.lower()
        or 'fan law' in c.clause_title.lower()
    ]
    if match:
        c = match[0]
        print(f"clause_id: {c.clause_id}")
        print(f"text preview: {c.text[:300]}")
    else:
        print("NOT FOUND — check Fan Laws topic heading detection")

    print("\n--- Properties of saturated steam sample ---")
    match = [c for c in chunks if 'saturated steam' in c.clause_title.lower()]
    if match:
        c = match[0]
        print(f"clause_id: {c.clause_id}")
        print(f"is_table: {c.is_table}")
        print(f"text length: {len(c.text)} chars")
    else:
        print("NOT FOUND — check saturated steam topic/table detection")

    print("\n--- Cross-reference sample ---")
    with_refs = [c for c in chunks if c.cross_refs]
    print(f"Chunks with cross-refs: {len(with_refs)}")
    if with_refs:
        print(f"Sample cross_refs: {with_refs[0].cross_refs}")
        print(f"From clause_id: {with_refs[0].clause_id}")

    print("\n--- is_normative check ---")
    normative_count = sum(1 for c in chunks if c.is_normative)
    print(f"Chunks with is_normative=True: {normative_count} (expected: 0)")
