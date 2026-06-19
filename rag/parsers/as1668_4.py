"""
rag/parsers/as1668_4.py

Production parser for AS 1668.4-2012 (Natural Ventilation of Buildings).

Uses pdfplumber for text and table extraction. The PDF is digital-native with a
clean text layer, so no OCR is required.

Key structural features handled:
  - Two-column layout — right column (x > 200 pts) extracted via page.crop()
  - Normative sections 1-4 with hierarchical clause numbering
  - Commentary blocks (C-prefixed clause IDs, is_normative=False)
  - Appendices A-B, both informative
  - Three single-page tables (3.1, 4.1, 4.2) — no multi-page accumulation needed
  - Spaced section headers (S E C T I O N  1  ...) collapsed before clause detection
  - Figure stubs (dimensional diagrams)
  - Noise stripping: running headers, footers, access watermarks, left-column title
"""

from __future__ import annotations

import re
from pathlib import Path

from .base import DocumentParser, ParsedChunk

# ── Noise patterns (applied before structural parsing) ────────────────────────

_NOISE_PATTERNS = [
    re.compile(r'AS\s+1668\.4[—\-–—]+2012'),
    re.compile(r'www\.standards\.org\.au'),
    re.compile(r'©\s*Standards Australia'),
    re.compile(r'Accessed by.*?printed\)', re.DOTALL),
    re.compile(r'This document has expired.*?docum', re.DOTALL),
    re.compile(r'^\s*\d+\s*$', re.MULTILINE),
    re.compile(r'STANDARDS\s+AUSTRALIA'),
    re.compile(r'Australian Standard'),
]

# ── Structural patterns ───────────────────────────────────────────────────────

# Spaced section header: "S E C T I O N  1  S C O P E  A N D  G E N E R A L"
_SPACED_SECTION_RE = re.compile(
    r'S\s+E\s+C\s+T\s+I\s+O\s+N\s+(\d+)\s+((?:[A-Z]\s+)+[A-Z]+)',
    re.IGNORECASE,
)

# Section header already collapsed to compact form: "SECTION 1"
_SECTION_HEADER_RE = re.compile(r'^S\s*E\s*C\s*T\s*I\s*O\s*N\s+(\d+)')

# Top-level section clause: "3.4 Simple Method" — first char uppercase, rest free
_SECTION_CLAUSE_RE = re.compile(r'^(\d+\.\d+)\s+([A-Z].+)$')

# Sub-clause: "3.4.1 Some title" or "4.3.3 Some title"
_SUB_CLAUSE_RE = re.compile(r'^(\d+\.\d+\.\d+(?:\.\d+)?)\s+(.+)$')

# Commentary: "C2.2.1 Some title"
_COMMENTARY_RE = re.compile(r'^C(\d+\.\d+(?:\.\d+)?)\s+(.+)$')

# Appendix paragraph: "A1  Some Title"
_APPENDIX_PARA_RE = re.compile(r'^([A-Z]\d+)\s+([A-Z].+)$')

# Table identifier
_TABLE_RE = re.compile(r'^TABLE\s+([A-Z]?\d+(?:\.\d+)?(?:\s*\(continued\))?)', re.IGNORECASE)

# Figure identifier
_FIGURE_RE = re.compile(r'^FIGURE\s+(\d+\.\d+(?:[a-z])?|\w+\d+)', re.IGNORECASE)

# Appendix header line: "APPENDIX A"
_APPENDIX_RE = re.compile(r'^APPENDIX\s+([A-Z])\s*$')

_NORMATIVE_RE = re.compile(r'^\(Normative\)$', re.IGNORECASE)
_INFORMATIVE_RE = re.compile(r'^\(Informative\)$', re.IGNORECASE)

# Cross-reference extraction
_XREF_RE = re.compile(
    r'(?:Clause|Clauses|Table|Appendix|Figure|Section|Paragraph)\s+'
    r'([A-Z]?\d+(?:\.\d+)*(?:\s+(?:to|and)\s+[A-Z]?\d+(?:\.\d+)*)?)',
    re.IGNORECASE,
)

# ── Document constants ────────────────────────────────────────────────────────

_SECTION_MAP = {
    "1": "Scope and General",
    "2": "Principles of Ventilation",
    "3": "Ventilation of Occupied Spaces",
    "4": "Ventilation of Enclosures Used by Vehicles with Combustion Engines",
}

_APPENDIX_NORMATIVE: dict[str, bool] = {
    "A": False,  # Performance-Based Approach — Informative
    "B": False,  # Metabolic Rates — Informative
}

# Hardcoded BM25 summary prefixes for the three known tables.
_TABLE_SUMMARIES: dict[str, str] = {
    "3.1": (
        "[Summary: This table lists percentage floor area required as natural ventilation "
        "openings by occupancy activity level (metabolic rate) and floor area per occupant. "
        "Use for determining minimum opening area for offices, classrooms, residential, "
        "commercial buildings.]"
    ),
    "4.1": (
        "[Summary: Ventilation coefficients for natural ventilation openings by slope angle "
        "and unobstructed distance. Use for car park natural ventilation detailed procedure "
        "calculations.]"
    ),
    "4.2": (
        "[Summary: Cross-ventilation coefficients for groups of natural ventilation openings. "
        "Use for car park natural ventilation detailed procedure formula.]"
    ),
}

_MAX_CLAUSE_CHARS = 1200
_MIN_CHUNK_CHARS = 30


class AS16684Parser(DocumentParser):
    """Document-specific parser for AS 1668.4-2012."""

    DOCUMENT_ID = "AS 1668.4-2012"

    @property
    def document_id(self) -> str:
        return self.DOCUMENT_ID

    def parse(self, filepath: str | Path) -> list[ParsedChunk]:
        filepath = Path(filepath)
        pages = self._extract_raw_pages(filepath)
        return self._parse_document_structure(pages, source_file=str(filepath))

    # ── Extraction ────────────────────────────────────────────────────────────

    def _extract_raw_pages(self, filepath: Path) -> list[dict]:
        """Extract text from right column only, plus structured tables from full page."""
        import pdfplumber

        result = []
        with pdfplumber.open(str(filepath)) as pdf:
            for i, page in enumerate(pdf.pages):
                tables_found = page.find_tables()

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

                    # Crop to right column, then exclude table cells
                    right_col = page.crop((200, 0, page.width, page.height))
                    text = right_col.filter(_not_in_table).extract_text() or ""
                else:
                    right_col = page.crop((200, 0, page.width, page.height))
                    text = right_col.extract_text() or ""

                # Fallback: if crop returns empty (e.g. cover/ToC pages), use full page
                if not text.strip():
                    text = page.extract_text() or ""

                tables = self._extract_tables_from_page(page, i + 1, tables_found)
                result.append({"page_num": i + 1, "text": text, "tables": tables})

        return result

    def _collapse_spaced_headers(self, text: str) -> str:
        """Collapse 'S E C T I O N  1  S C O P E  A N D  G E N E R A L' to 'SECTION 1 SCOPEANDGENERAL'."""
        def _collapse_match(m: re.Match) -> str:
            section_num = m.group(1)
            title_spaced = m.group(2)
            title = re.sub(r'\s+', '', title_spaced)
            return f"SECTION {section_num} {title}"

        return _SPACED_SECTION_RE.sub(_collapse_match, text)

    def _clean_page_text(self, text: str) -> str:
        """Strip noise patterns and collapse spaced section headers."""
        for pattern in _NOISE_PATTERNS:
            text = pattern.sub("", text)
        # Collapse before whitespace normalization so regex sees original spacing
        text = self._collapse_spaced_headers(text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _extract_tables_from_page(
        self, page, page_num: int, tables_found=None
    ) -> list[dict]:
        """Extract structured table data. Matches tables to headings by page order."""
        tables = []
        try:
            if tables_found is None:
                tables_found = page.find_tables()

            full_text = page.extract_text() or ""
            table_headings = []
            for line in full_text.splitlines():
                stripped = line.strip()
                m = _TABLE_RE.match(stripped)
                if not m:
                    de_doubled = re.sub(r'(.)\1+', r'\1', stripped)
                    m = _TABLE_RE.match(de_doubled)
                if m:
                    table_headings.append(m.group(1).strip())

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

    _DATA_ROW_RE = re.compile(
        r'\d+\s*%|\d+\.\d+|\d+\s*m²|See\s+\w|^\d+$',
        re.IGNORECASE,
    )

    def _collapse_header_rows(
        self, rows: list[list[str]]
    ) -> tuple[list[str], list[list[str]]]:
        """Separate and collapse multi-row column headers from data rows."""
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

    def _make_table_prefix(self, table_id: str, table_title: str, rows: list) -> str:
        """Return the hardcoded BM25 summary for a known table, or a generic fallback."""
        return _TABLE_SUMMARIES.get(
            table_id,
            f"[Summary: {table_title or f'Table {table_id}'}]",
        )

    def _make_table_chunks(self, table: dict, context: dict) -> list[ParsedChunk]:
        """Convert an accumulated table dict to a ParsedChunk."""
        rows = table.get("rows", [])
        if not rows:
            return []

        tbl_id = table.get("id", "")
        title = table.get("title", "")
        notes = table.get("notes", "")

        header, data_rows = self._collapse_header_rows(rows)

        _ARTEFACT_RE = re.compile(r'^[²2³m\s]*$')
        data_rows = [
            r for r in data_rows
            if not all(_ARTEFACT_RE.match(str(c)) for c in r)
        ]

        # Forward-fill occupancy/group column (col 0) for merged-cell groups
        last_occ = ""
        filled_rows: list[list[str]] = []
        for row in data_rows:
            row = list(row)
            if row and row[0].strip():
                last_occ = row[0].strip()
            elif row and not row[0].strip() and last_occ:
                row[0] = last_occ
            filled_rows.append(row)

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
        """Walk pages sequentially, tracking clause hierarchy. Emits a ParsedChunk at every clause boundary."""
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

        # Table accumulator — no multi-page tables, but same structure for consistency
        table_accum: dict[str, dict] = {}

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
                        source_file=source_file,
                    )
                )

            current_body_lines = []

        def _flush_tables():
            for tbl_id, tbl in list(table_accum.items()):
                for chunk in self._make_table_chunks(tbl, tbl["context"]):
                    chunks.append(chunk)
            table_accum.clear()

        def _register_table(base_id: str, rows: list, page_num: int, title: str = ""):
            table_accum[base_id] = {
                "id": base_id,
                "rows": rows,
                "title": title,
                "notes": "",
                "page_num": page_num,
                "context": _current_context(),
            }

        # ── Page loop ─────────────────────────────────────────────────────────

        for page_data in pages:
            page_num = page_data["page_num"]
            raw_text = page_data["text"]
            page_tables = page_data["tables"]

            for tbl in page_tables:
                raw_id = (tbl["raw_id"] or "").strip().upper()

                if not raw_id:
                    # No heading detected — append rows to the last open table.
                    # Handles Table 4.2 which has two physical sub-tables on one page.
                    if table_accum:
                        last_key = list(table_accum)[-1]
                        table_accum[last_key]["rows"].extend(tbl["rows"])
                    continue

                # Emit any other complete tables before registering a new one
                complete = [k for k in table_accum if k != raw_id]
                for k in complete:
                    for chunk in self._make_table_chunks(
                        table_accum[k], table_accum[k]["context"]
                    ):
                        chunks.append(chunk)
                    del table_accum[k]

                _register_table(raw_id, tbl["rows"], page_num)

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

                # ── SECTION header ────────────────────────────────────────────
                m = _SECTION_HEADER_RE.match(line)
                if m:
                    current_section = m.group(1)
                    current_section_title = _SECTION_MAP.get(current_section, "")
                    continue

                # ── APPENDIX header ───────────────────────────────────────────
                m = _APPENDIX_RE.match(line)
                if m:
                    _emit_clause()
                    current_appendix = m.group(1)
                    current_is_normative = _APPENDIX_NORMATIVE.get(
                        current_appendix, False
                    )
                    current_section = current_appendix
                    current_section_title = f"Appendix {current_appendix}"
                    in_commentary = False
                    current_clause_id = current_appendix
                    current_clause_title = ""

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
                        "[Dimensional diagram — refer to document for dimensions and layout.]"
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

                # ── TABLE heading in text ─────────────────────────────────────
                m = _TABLE_RE.match(line)
                if m:
                    tbl_raw_id = m.group(1).strip().upper()
                    if tbl_raw_id in table_accum and not table_accum[tbl_raw_id]["title"]:
                        if i < len(lines):
                            next_line = lines[i].strip()
                            if next_line and not re.match(r"^\d", next_line):
                                table_accum[tbl_raw_id]["title"] = next_line
                                i += 1
                    continue

                # ── Commentary heading ────────────────────────────────────────
                m = _COMMENTARY_RE.match(line)
                if m:
                    _emit_clause()
                    in_commentary = True
                    current_clause_id = m.group(1)
                    current_clause_title = m.group(2).strip()
                    current_is_normative = False
                    continue

                # ── Sub-clause heading ────────────────────────────────────────
                m = _SUB_CLAUSE_RE.match(line)
                if m:
                    _emit_clause()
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
                        current_clause_id = f"{current_appendix}::{para_id}"
                        current_clause_title = m.group(2).strip()
                        continue

                # ── Body text ─────────────────────────────────────────────────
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
        print("Usage: python -m rag.parsers.as1668_4 <path_to_pdf>")
        sys.exit(1)

    filepath = Path(sys.argv[1])
    parser = AS16684Parser()
    chunks = parser.parse(filepath)

    print(f"\n=== AS 1668.4-2012 Parser Validation ===")
    print(f"Total chunks: {len(chunks)}")
    print(f"Normative clauses: {sum(1 for c in chunks if c.is_normative and not c.is_commentary and not c.is_table)}")
    print(f"Commentary clauses: {sum(1 for c in chunks if c.is_commentary)}")
    print(f"Table chunks: {sum(1 for c in chunks if c.is_table)}")
    print(f"Appendix chunks: {sum(1 for c in chunks if c.is_appendix)}")

    print(f"\n--- Sample: Clause 3.4 ---")
    match = [c for c in chunks if c.clause_id == "3.4"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"clause_title: {match[0].clause_title}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND — check parser logic")

    print(f"\n--- Sample: Commentary C2.2.1 ---")
    match = [c for c in chunks if c.clause_id == "C2.2.1"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"is_commentary: {match[0].is_commentary}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text preview: {match[0].text[:200]}")
    else:
        print("NOT FOUND — check commentary detection")

    print(f"\n--- Sample: Table 3.1 ---")
    match = [c for c in chunks if c.table_id == "3.1"]
    if match:
        print(f"table_id: {match[0].table_id}")
        print(f"table_title: {match[0].table_title}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text length: {len(match[0].text)} chars")
        print(f"text preview: {match[0].text[:400]}")
    else:
        print("NOT FOUND — check table detection")

    print(f"\n--- Sample: Table 4.1 ---")
    match = [c for c in chunks if c.table_id == "4.1"]
    if match:
        print(f"table_id: {match[0].table_id}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text length: {len(match[0].text)} chars")
    else:
        print("NOT FOUND")

    print(f"\n--- Appendix A normative status ---")
    app_a = [c for c in chunks if c.is_appendix and c.section_number == "A"]
    if app_a:
        print(f"is_normative: {app_a[0].is_normative} (expected: False)")
    else:
        print("NO APPENDIX A CHUNKS FOUND")

    print(f"\n--- Cross-references in Clause 3.5 ---")
    match = [c for c in chunks if c.clause_id == "3.5"]
    if match:
        print(f"cross_refs: {match[0].cross_refs}")
    else:
        print("NOT FOUND")
