"""
rag/parsers/as1668_2.py

Production parser for AS 1668.2-2012 (Mechanical Ventilation and Air-conditioning).

Uses pdfplumber for text and table extraction. The PDF is digital-native with a
clean text layer, so no OCR is required.

Key structural features handled:
  - Normative sections 1-5 with hierarchical clause numbering
  - Commentary blocks (C-prefixed clause IDs, is_normative=False)
  - Appendices A-O with normative/informative designation from APPENDIX_NORMATIVE map
  - Table A1 and B1 spanning multiple pages — accumulated into single chunks
  - Figure stubs (garbled flow chart text replaced with a clean reference)
  - Noise stripping: running headers, footers, access watermarks
"""

from __future__ import annotations

import re
from pathlib import Path

from .base import DocumentParser, ParsedChunk

# ── Noise patterns (applied before structural parsing) ────────────────────────

_NOISE_PATTERNS = [
    re.compile(r'AS\s+1668\.2[—\-–—]+2012'),
    re.compile(r'www\.standards\.org\.au'),
    re.compile(r'©\s*Standards Australia'),
    re.compile(r'Accessed by.*?printed\)', re.DOTALL),
    re.compile(r'This document has expired.*?docum', re.DOTALL),
    re.compile(r'^\s*\d+\s*$', re.MULTILINE),
]

# ── Structural patterns ───────────────────────────────────────────────────────

# Top-level numbered clause: "1.1  SCOPE" (all-caps title required)
_SECTION_CLAUSE_RE = re.compile(r'^(\d+\.\d+)\s+([A-Z][A-Z\s,\-]+)$')

# Sub-clause: "2.8.5  Some title" or "2.8.5.4  Some title"
_SUB_CLAUSE_RE = re.compile(r'^(\d+\.\d+\.\d+(?:\.\d+)?)\s+(.+)$')

# Commentary: "C2.8.3  Some title"
_COMMENTARY_RE = re.compile(r'^C(\d+\.\d+(?:\.\d+)*)\s+(.+)$')

# Appendix paragraph: "D1  Some Title" — only matched while inside an appendix
_APPENDIX_PARA_RE = re.compile(r'^([A-Z]\d+)\s+([A-Z].+)$')

# Section header in spaced caps: "S E C T I O N  2"
_SECTION_HEADER_RE = re.compile(r'^S\s*E\s*C\s*T\s*I\s*O\s*N\s+(\d+)')

# Table identifier: "TABLE 2.1" or "TABLE A1 (continued)"
_TABLE_RE = re.compile(r'^TABLE\s+([A-Z]?\d+(?:\.\d+)?(?:\s*\(continued\))?)', re.IGNORECASE)

# Figure identifier
_FIGURE_RE = re.compile(r'^FIGURE\s+(\d+\.\d+|\w+\d+)', re.IGNORECASE)

# Appendix header line: "APPENDIX A"
_APPENDIX_RE = re.compile(r'^APPENDIX\s+([A-Z])\s*$')

_NORMATIVE_RE = re.compile(r'^\(Normative\)$', re.IGNORECASE)
_INFORMATIVE_RE = re.compile(r'^\(Informative\)$', re.IGNORECASE)

# Cross-reference extraction
_XREF_RE = re.compile(
    r'(?:Clause|Clauses|Table|Appendix|Figure|Paragraph|Section)\s+'
    r'([A-Z]?\d+(?:\.\d+)*(?:\s+(?:to|and)\s+[A-Z]?\d+(?:\.\d+)*)?)',
    re.IGNORECASE,
)

# ── Document constants ────────────────────────────────────────────────────────

_SECTION_MAP = {
    "1": "Scope and General",
    "2": "Mechanical Ventilation — Supply Systems",
    "3": "Mechanical Ventilation — Exhaust Systems",
    "4": "Ventilation of Enclosures Used by Vehicles with Combustion Engines",
    "5": "Mechanical Ventilation of Enclosures Used for Particular Health Care Functions",
}

# Authoritative normative/informative status per appendix letter.
# Verified against the document structure — trust this map over any PDF line.
_APPENDIX_NORMATIVE: dict[str, bool] = {
    "A": True,   # Minimum Effective Outdoor Airflow Requirements Based on Occupancy
    "B": True,   # Minimum Mechanical Exhaust Air Requirements Based on Use of Enclosure
    "C": False,  # Outdoor Air Contaminant Levels
    "D": True,   # Principles of Ventilation Airflow Analysis
    "E": False,  # Kitchen Exhaust Hoods
    "F": False,  # Performance-Oriented Approaches
    "G": False,  # Rationale for Lag or Lead Time
    "H": False,  # Commentary on CO Exposure
    "I": False,  # Examples of Layouts
    "J": False,  # Basis of Airflow Rates Formulae
    "K": False,  # Basis for Length of Vehicle Queue
    "L": False,  # Derivation of Airflow Rates for Queuing Areas
    "M": False,  # Automatic Monitoring Systems
    "N": False,  # Performance Application to Car Park Ventilation
    "O": False,  # Local Exhaust Ventilation References
}

_MAX_CLAUSE_CHARS = 1200
_MIN_CHUNK_CHARS = 30


class AS16682Parser(DocumentParser):
    """Document-specific parser for AS 1668.2-2012."""

    DOCUMENT_ID = "AS 1668.2-2012"

    @property
    def document_id(self) -> str:
        return self.DOCUMENT_ID

    def parse(self, filepath: str | Path) -> list[ParsedChunk]:
        filepath = Path(filepath)
        pages = self._extract_raw_pages(filepath)
        return self._parse_document_structure(pages, source_file=str(filepath))

    # ── Extraction ────────────────────────────────────────────────────────────

    def _extract_raw_pages(self, filepath: Path) -> list[dict]:
        """Extract text (excluding table cells) and structured tables per page."""
        import pdfplumber

        result = []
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

                tables = self._extract_tables_from_page(page, i + 1, tables_found)
                result.append({
                    "page_num": i + 1,
                    "text": text,
                    "tables": tables,
                    # Raw word objects for clause-header bbox capture (Prompt 35).
                    # extract_words() includes table-cell words too, but header
                    # tokens are clause numbers so false-positive matches are
                    # effectively impossible.
                    "words": page.extract_words(),
                    "width": float(page.width),
                    "height": float(page.height),
                })

        return result

    def _clean_page_text(self, text: str) -> str:
        """Strip all noise patterns from extracted page text."""
        for pattern in _NOISE_PATTERNS:
            text = pattern.sub("", text)
        # Normalise whitespace left by stripped fragments
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _fallback_table_rows(self, page, tbl_obj) -> list[list[str]]:
        """
        Extract table rows using char-level x-positions when pdfplumber misses columns.

        Crops the full page width at the table's vertical extent. Words are split only
        by inter-word gaps (≥4pt), not by column boundaries, so spanning header text
        stays as one token and can be detected as a spanning word (start col ≠ end col)
        and dropped. Each non-spanning word is assigned to its starting column.

        Column boundaries (PDF points, calibrated against AS 1668.2-2012 Table A1):
          col 0 (Occupancy):     x < 185
          col 1 (Net floor area): 185 ≤ x < 245
          col 2 (Quantity):       245 ≤ x < 300
          col 3 (Unit):           300 ≤ x < 355
          col 4 (Comments):       x ≥ 355
        """
        _COL_THRESHOLDS = [185, 245, 300, 355]
        _N_COLS = 5
        _WATERMARK_X = 75  # chars west of this are page-margin watermark fragments

        def _col_for_x(x: float) -> int:
            for ci, thresh in enumerate(_COL_THRESHOLDS):
                if x < thresh:
                    return ci
            return _N_COLS - 1

        try:
            _, top, _, bottom = tbl_obj.bbox
            crop = page.within_bbox((0, top, page.width, bottom))
            chars = [c for c in crop.chars if c.get("x0", 0) >= _WATERMARK_X]
            if not chars:
                return []

            # Cluster chars into horizontal rows by y-position (6pt bins)
            line_map: dict[int, list] = {}
            for ch in chars:
                y_bin = round(ch["top"] / 6) * 6
                line_map.setdefault(y_bin, []).append(ch)

            rows = []
            for y_bin in sorted(line_map):
                line_chars = sorted(line_map[y_bin], key=lambda c: c["x0"])

                # Accumulate chars into gap-delimited words.
                # Track starting x (w_x0) separately — word is assigned to its STARTING
                # column and never reassigned as it drifts across a column boundary.
                words: list[tuple[int, str, float, float]] = []  # (col, text, x0, x1)
                w_text = ""
                w_x0: float | None = None
                w_x1: float | None = None
                w_col = 0

                for ch in line_chars:
                    gap = (ch["x0"] - w_x1) if w_x1 is not None else 0
                    if w_x1 is not None and gap > 4:
                        if w_text.strip():
                            words.append((w_col, w_text.strip(), w_x0, w_x1))
                        w_text = ch.get("text", "")
                        w_x0 = ch["x0"]
                        w_x1 = ch["x1"]
                        w_col = _col_for_x(ch["x0"])
                    else:
                        w_text += ch.get("text", "")
                        if w_x0 is None:
                            w_x0 = ch["x0"]
                            w_col = _col_for_x(ch["x0"])
                        w_x1 = ch["x1"]

                if w_text.strip():
                    words.append((w_col, w_text.strip(), w_x0 or 0, w_x1 or 0))

                row: list[str] = [""] * _N_COLS
                for col_idx, word, wx0, wx1 in words:
                    end_col = _col_for_x(wx1)
                    if end_col != col_idx:
                        continue  # spanning header text — skip
                    row[col_idx] = (row[col_idx] + " " + word).strip() if row[col_idx] else word

                if any(c for c in row):
                    rows.append(row)

            return rows
        except Exception:
            return []

    def _extract_tables_from_page(
        self, page, page_num: int, tables_found=None
    ) -> list[dict]:
        """Extract structured table data. Matches tables to headings by page order."""
        tables = []
        try:
            if tables_found is None:
                tables_found = page.find_tables()

            # Get TABLE headings from full page text (before cell exclusion)
            full_text = page.extract_text() or ""
            table_headings = []
            for line in full_text.splitlines():
                stripped = line.strip()
                m = _TABLE_RE.match(stripped)
                if not m:
                    # Handle garbled doubled characters (e.g. "TTAABBLLEE AA11 ((ccoonnttiinnuueedd))")
                    de_doubled = re.sub(r'(.)\1+', r'\1', stripped)
                    m = _TABLE_RE.match(de_doubled)
                if m:
                    table_headings.append(m.group(1).strip())

            for idx, tbl_obj in enumerate(tables_found):
                raw = tbl_obj.extract()
                if not raw:
                    continue

                # If pdfplumber missed columns (e.g. leftmost col outside bbox),
                # fall back to char-level column extraction.
                max_cols = max(len(row) for row in raw) if raw else 0
                if max_cols < 4:
                    fallback = self._fallback_table_rows(page, tbl_obj)
                    if fallback and max(len(r) for r in fallback) >= 4:
                        raw = fallback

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

    _DATA_ROW_RE = re.compile(
        r'\d+\s*L/s|L/s\.m|L/s\.person|air changes|\d+\s*m²|See\s+\w|^\d+$',
        re.IGNORECASE,
    )

    def _collapse_header_rows(
        self, rows: list[list[str]]
    ) -> tuple[list[str], list[list[str]]]:
        """
        Separate and collapse multi-row column headers from data rows.

        Header rows are the leading contiguous rows that contain no data signals
        (numeric units, "See X" cross-references, etc.). Each column's header
        fragments are joined with a space and whitespace-normalised.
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
        _ARTEFACT_CELL = re.compile(r'^[²2³m\s]*$')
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
            collapsed = re.sub(r'\s+', ' ', " ".join(fragments)).strip()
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

    def _make_table_prefix(
        self, table_id: str, table_title: str, rows: list
    ) -> str:
        """Generate a searchable BM25 prefix for a table chunk.

        Extracts occupancy/space type names from column 0 of the first 10
        data rows and embeds them in a summary line at the top of the chunk.
        This ensures BM25 can match the table on occupancy-type queries even
        when the relevant row appears deep in the table body.
        """
        sample_types: list[str] = []
        for row in rows[:10]:
            if row and row[0] and str(row[0]).strip():
                val = str(row[0]).strip()
                if len(val) > 2 and val not in sample_types:
                    sample_types.append(val)

        if sample_types:
            types_str = ", ".join(sample_types[:6])
            return (
                f"[Summary: This table lists minimum outdoor airflow rates for "
                f"various occupancy types including {types_str} and others. "
                f"Use this table to find ventilation rates for office areas, "
                f"commercial spaces, healthcare, education, and other building types.]"
            )
        return (
            f"[Summary: Minimum ventilation airflow rates table "
            f"for building occupancy types — {table_title}]"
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
        _ARTEFACT_RE = re.compile(r'^[²2³m\s]*$')
        data_rows = [
            r for r in data_rows
            if not all(_ARTEFACT_RE.match(str(c)) for c in r)
        ]

        # Forward-fill occupancy column (col 0) for merged-cell occupancy groups
        last_occ = ""
        filled_rows: list[list[str]] = []
        for row in data_rows:
            row = list(row)
            if row and row[0].strip():
                last_occ = row[0].strip()
            elif row and not row[0].strip() and last_occ:
                row[0] = last_occ
            filled_rows.append(self._merge_split_cells(row))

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
                document_id=self.DOCUMENT_ID,
                clause_id=context.get("clause_id", ""),
                section_title=context.get("section_title", ""),
                clause_title=context.get("clause_title", ""),
                section_number=context.get("section_number", ""),
                is_normative=context.get("is_normative", True),
                is_commentary=False,
                is_table=True,
                is_appendix=context.get("is_appendix", False),
                table_id=tbl_id,
                table_title=title,
                cross_refs=[],
                page_number=table.get("page_num", 0),
                source_file=context.get("source_file", ""),
            )
        ]

    # ── Cross-reference extraction ────────────────────────────────────────────

    def _extract_cross_refs(self, text: str) -> list[str]:
        return list(set(_XREF_RE.findall(text)))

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
        in_commentary: bool = False
        current_is_normative: bool = True
        current_body_lines: list[str] = []

        # Multi-page table accumulator: base_table_id → table dict
        table_accum: dict[str, dict] = {}

        # Positional state (Prompt 35) — set at header-detection time so
        # _emit_clause() always attaches the position of the header that
        # OPENS the clause, not the header that comes AFTER it.
        pending_header_page: int = 0
        pending_header_bbox: tuple[float, float, float, float] | None = None

        # Per-page pdfplumber word list and dimensions, updated in the page
        # loop below; read by _capture_header_bbox() via closure.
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
                        document_id=self.DOCUMENT_ID,
                        clause_id=cid,
                        section_title=current_section_title,
                        clause_title=current_clause_title,
                        section_number=current_section,
                        is_normative=current_is_normative,
                        is_commentary=in_commentary,
                        is_table=False,
                        is_appendix=bool(current_appendix),
                        cross_refs=self._extract_cross_refs(chunk_text),
                        page_number=pending_header_page,
                        bbox=pending_header_bbox,
                        source_file=source_file,
                    )
                )

            current_body_lines = []

        def _capture_header_bbox(first_token: str, page_num: int) -> None:
            """Buffer (page, bbox) for the clause header just detected.

            Called immediately AFTER _emit_clause() flushes the previous
            clause and BEFORE new clause state is set, so the pending
            values are always for the clause that is ABOUT TO BE accumulated
            (i.e. the one whose header was just found on this page).
            """
            nonlocal pending_header_page, pending_header_bbox
            pending_header_page = page_num
            pending_header_bbox = self._locate_header_bbox(
                first_token, _page_words, _page_width, _page_height
            )

        def _flush_tables():
            """Emit all accumulated table chunks and clear the accumulator."""
            for tbl_id, tbl in list(table_accum.items()):
                for chunk in self._make_table_chunks(tbl, tbl["context"]):
                    chunks.append(chunk)
            table_accum.clear()

        def _register_table(base_id: str, rows: list, page_num: int, title: str = ""):
            """Start accumulating a new table."""
            table_accum[base_id] = {
                "id": base_id,
                "rows": rows,
                "title": title,
                "notes": "",
                "page_num": page_num,
                "context": _current_context(),
            }

        def _extend_table(base_id: str, rows: list):
            """Append data rows from a continuation page, skipping all leading header rows."""
            if not rows:
                return
            # Find the first row with a data signal — skip all repeated header rows
            data_start = len(rows)  # default: nothing to extend if no data found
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
            # Refresh per-page pdfplumber data for _capture_header_bbox().
            # These are read by the nested function via closure at call time.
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
                        for chunk in self._make_table_chunks(
                            table_accum[k], table_accum[k]["context"]
                        ):
                            chunks.append(chunk)
                        del table_accum[k]
                    _register_table(base_id, tbl["rows"], page_num)
                # (continued) with no base entry yet — treat as new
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

                # ── SECTION header (spaced caps) ──────────────────────────────
                m = _SECTION_HEADER_RE.match(line)
                if m:
                    current_section = m.group(1)
                    current_section_title = _SECTION_MAP.get(current_section, "")
                    continue

                # ── APPENDIX header ───────────────────────────────────────────
                m = _APPENDIX_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox(line.strip().split()[0], page_num)
                    # Do NOT flush tables here — multi-page tables may span into appendices
                    current_appendix = m.group(1)
                    current_is_normative = _APPENDIX_NORMATIVE.get(
                        current_appendix, False
                    )
                    current_section = current_appendix
                    current_section_title = f"Appendix {current_appendix}"
                    in_commentary = False
                    current_clause_id = current_appendix
                    current_clause_title = ""

                    # Skip (Normative)/(Informative) line then read appendix title
                    while i < len(lines):
                        nxt = lines[i].strip()
                        i += 1
                        if _NORMATIVE_RE.match(nxt) or _INFORMATIVE_RE.match(nxt):
                            continue
                        if nxt:
                            current_clause_title = nxt
                        break
                    continue

                # ── FIGURE ────────────────────────────────────────────────────
                m = _FIGURE_RE.match(line)
                if m:
                    fig_id = m.group(1)
                    fig_title = ""
                    if i < len(lines):
                        next_line = lines[i].strip()
                        # Only consume next line as caption if it's not a structural heading
                        if next_line and not (
                            _SUB_CLAUSE_RE.match(next_line)
                            or _SECTION_CLAUSE_RE.match(next_line)
                            or _COMMENTARY_RE.match(next_line)
                            or _APPENDIX_RE.match(next_line)
                            or _APPENDIX_PARA_RE.match(next_line)
                        ):
                            fig_title = next_line
                            i += 1
                    chunk_text = (
                        f"FIGURE {fig_id}: {fig_title}. "
                        "[Flow chart — refer to document]"
                    )
                    chunks.append(
                        ParsedChunk(
                            text=chunk_text,
                            document_id=self.DOCUMENT_ID,
                            clause_id=current_clause_id,
                            section_title=current_section_title,
                            clause_title=current_clause_title,
                            section_number=current_section,
                            is_normative=current_is_normative,
                            is_commentary=in_commentary,
                            is_table=False,
                            is_appendix=bool(current_appendix),
                            page_number=page_num,
                            source_file=source_file,
                        )
                    )
                    continue

                # ── TABLE heading in text ────────────────────────────────────
                m = _TABLE_RE.match(line)
                if m:
                    tbl_raw_id = m.group(1).strip().upper()
                    is_continued = "(CONTINUED)" in tbl_raw_id
                    base_id = tbl_raw_id.replace("(CONTINUED)", "").strip()

                    if not is_continued and base_id in table_accum:
                        # Update title from text if not already set
                        if not table_accum[base_id]["title"] and i < len(lines):
                            next_line = lines[i].strip()
                            if next_line and not re.match(r"^\d", next_line):
                                table_accum[base_id]["title"] = next_line
                                i += 1
                    continue

                # ── Commentary heading ────────────────────────────────────────
                m = _COMMENTARY_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox(line.strip().split()[0], page_num)
                    in_commentary = True
                    current_clause_id = m.group(1)
                    current_clause_title = m.group(2).strip()
                    current_is_normative = False
                    continue

                # ── Sub-clause heading ────────────────────────────────────────
                m = _SUB_CLAUSE_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox(m.group(1), page_num)
                    in_commentary = False
                    current_clause_id = m.group(1)
                    current_clause_title = m.group(2).strip()
                    current_is_normative = (
                        _APPENDIX_NORMATIVE.get(current_appendix, False)
                        if current_appendix
                        else True
                    )
                    continue

                # ── Top-level section clause ──────────────────────────────────
                m = _SECTION_CLAUSE_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox(m.group(1), page_num)
                    in_commentary = False
                    current_clause_id = m.group(1)
                    current_clause_title = m.group(2).strip()
                    sec_num = current_clause_id.split(".")[0]
                    if sec_num in _SECTION_MAP:
                        current_section = sec_num
                        current_section_title = _SECTION_MAP[sec_num]
                    current_is_normative = (
                        _APPENDIX_NORMATIVE.get(current_appendix, False)
                        if current_appendix
                        else True
                    )
                    continue

                # ── Appendix paragraph (only inside an appendix) ──────────────
                if current_appendix:
                    m = _APPENDIX_PARA_RE.match(line)
                    if m and m.group(1)[0] == current_appendix:
                        _emit_clause()
                        para_id = m.group(1)
                        _capture_header_bbox(para_id, page_num)
                        current_clause_id = f"{current_appendix}::{para_id}"
                        current_clause_title = m.group(2).strip()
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


# ── Validation entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m rag.parsers.as1668_2 <path_to_pdf>")
        sys.exit(1)

    filepath = Path(sys.argv[1])
    parser = AS16682Parser()
    chunks = parser.parse(filepath)

    print(f"\n=== AS 1668.2-2012 Parser Validation ===")
    print(f"Total chunks: {len(chunks)}")
    print(f"Normative clauses: {sum(1 for c in chunks if c.is_normative and not c.is_commentary and not c.is_table)}")
    print(f"Commentary clauses: {sum(1 for c in chunks if c.is_commentary)}")
    print(f"Table chunks: {sum(1 for c in chunks if c.is_table)}")
    print(f"Appendix chunks: {sum(1 for c in chunks if c.is_appendix)}")

    print(f"\n--- Sample: Clause 2.8.2 ---")
    match = [c for c in chunks if c.clause_id == "2.8.2"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"clause_title: {match[0].clause_title}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND — check parser logic")

    print(f"\n--- Sample: Commentary C2.8.3 ---")
    match = [c for c in chunks if c.clause_id == "C2.8.3"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"is_commentary: {match[0].is_commentary}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text preview: {match[0].text[:200]}")
    else:
        print("NOT FOUND — check commentary detection")

    print(f"\n--- Sample: Table A1 ---")
    match = [c for c in chunks if c.table_id == "A1"]
    if match:
        print(f"table_id: {match[0].table_id}")
        print(f"table_title: {match[0].table_title}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text length: {len(match[0].text)} chars")
        print(f"text preview: {match[0].text[:400]}")
    else:
        print("NOT FOUND — check table accumulation logic")

    print(f"\n--- Cross-references in Clause 2.8.5.3 ---")
    match = [c for c in chunks if c.clause_id == "2.8.5.3"]
    if match:
        print(f"cross_refs: {match[0].cross_refs}")
    else:
        print("NOT FOUND")

    print(f"\n--- Appendix A normative status ---")
    app_a = [c for c in chunks if c.is_appendix and c.section_number == "A"]
    if app_a:
        print(f"is_normative: {app_a[0].is_normative} (expected: True)")
        print(f"Sample clause_id: {app_a[0].clause_id}")
    else:
        print("NO APPENDIX A CHUNKS FOUND")

    print(f"\n--- Appendix C normative status ---")
    app_c = [c for c in chunks if c.is_appendix and c.section_number == "C"]
    if app_c:
        print(f"is_normative: {app_c[0].is_normative} (expected: False)")
    else:
        print("NO APPENDIX C CHUNKS FOUND")
