"""
rag/parsers/ncc_vol1.py

Production parser for NCC 2022 Volume One (Building Code of Australia).

Phase 1: Main body Sections A–J (pages 41–558) plus Schedule 1 (Definitions,
pages 559–616). State Schedules (pages 617–884) are deferred to Phase 2.

Key structural features handled:
  - NCC clause IDs: {Section}{Part}{Type}{Sequence} e.g. F6D3, J6P1, A2G2
  - Content type metadata: Objective/Functional/Performance/Verification/DTS/General
  - Part introductions emitted as is_normative=False chunks
  - Applications scope blocks accumulated into parent clause
  - State variation markers (NSW/VIC/etc.) stored as metadata
  - Inline tables titled "Table {id}: {title}" — pdfplumber structured extraction
  - Specifications numbered 1–45
  - Legacy 2019-edition references [2019: ...] extracted as metadata, stripped from text
  - Notes blocks accumulated into parent clause
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .base import DocumentParser, ParsedChunk

# ── Noise patterns ────────────────────────────────────────────────────────────

_NOISE_PATTERNS = [
    re.compile(r'NCC\s+2022\s+Volume\s+One[^\n]*Page\s+\d+'),
    re.compile(r'Building\s+Code\s+of\s+Australia[^\n]*'),
    re.compile(r'\(1\s+May\s+2023\)'),
    re.compile(r'^\s*[A-Z]\d[A-Z]\d+\s*$', re.MULTILINE),
]

# ── Structural patterns ───────────────────────────────────────────────────────

# Primary NCC clause heading: "F6D3  Ventilation of rooms"
NCC_CLAUSE_RE = re.compile(
    r'^([A-Z]\d{1,2}[OFPVDG]\d{1,3})\s+(.+)$'
)

# Legacy 2019 edition reference: "[2019: F4.5]"
LEGACY_REF_RE = re.compile(r'\[2019:[^\]]+\]')

# Standalone legacy-ref line (page noise) — stripped during page cleaning,
# in addition to the inline LEGACY_REF_RE handling in _parse_document_structure
LEGACY_LINE_RE = re.compile(r'^\s*\[2019:[^\]]+\]\s*$', re.MULTILINE)

# State variation marker before a clause: "NSW F6D6" or "NT Part J6"
STATE_MARKER_RE = re.compile(
    r'^(NSW|VIC|QLD|SA|WA|TAS|NT|ACT)\s+([A-Z]\d{1,2}[OFPVDG]\d{1,3}|Part\s+[A-Z]\d)'
)

# Inline table heading: "Table F6V1:  Maximum contaminant limits..."
TABLE_RE = re.compile(
    r'^Table\s+([A-Z]\d[A-Z]\d+[a-z]?):\s+(.+)$',
    re.IGNORECASE,
)

# Specification heading: "Specification 17  Basement car parks"
SPEC_RE = re.compile(r'^Specification\s+(\d+)\s+(.+)$')

# Part heading: "Part F6  Light and ventilation"
PART_RE = re.compile(r'^Part\s+([A-Z]\d{1,2})\s+(.+)$')

# Section heading: "Section F  Health and Amenity"
SECTION_HEADING_RE = re.compile(r'^Section\s+([A-J])\s+(.+)$', re.IGNORECASE)

# Applications scope block header
APPLICATIONS_RE = re.compile(r'^\s*Applications\s*$')

# "Introduction to this Part" — descriptive label, skip as heading
INTRO_RE = re.compile(r'^Introduction\s+to\s+this\s+Part\s*$', re.IGNORECASE)

# Cross-references (NCC clause IDs and generic refs)
_XREF_RE = re.compile(
    r'(?:Clause|Clauses|Table|Specification|Part|Section|see)\s+'
    r'([A-Z]\d{1,2}[OFPVDG]\d{1,3}|[A-Z]\d{1,2})',
    re.IGNORECASE,
)

# ── State schedule patterns (Phase 2) ─────────────────────────────────────────

# Full clause replacement: "Delete F6D6 and insert NSW F6D6 as follows:"
MOD_REPLACE_FULL_RE = re.compile(
    r'Delete\s+([A-Z]\d{1,2}[A-Z]\d{1,3})\s+and\s+insert\s+([A-Z]{2,3})\s+\1\s+as\s+follows:',
    re.IGNORECASE,
)

# Sub-clause replacement: "Delete C3D6(3) and insert NSW C3D6(3) as follows:"
MOD_REPLACE_SUB_RE = re.compile(
    r'Delete\s+([A-Z]\d{1,2}[A-Z]\d{1,3}\([^)]+\))\s+and\s+insert\s+([A-Z]{2,3})\s+\1\s+as\s+follows:',
    re.IGNORECASE,
)

# Sub-clause insertion: "Insert subclause NSW C4D12(10) in clause C4D12 as follows:"
MOD_INSERT_RE = re.compile(
    r'Insert\s+(?:subclause\s+)?([A-Z]{2,3}\s+[A-Z]\d{1,2}[A-Z]\d{1,3}\([^)]+\))\s+in\s+clause\s+([A-Z]\d{1,2}[A-Z]\d{1,3})\s+as\s+follows:',
    re.IGNORECASE,
)

# State-prefixed new clause heading: "NSW A6G7    Class 6 buildings"
STATE_CLAUSE_RE = re.compile(
    r'^([A-Z]{2,3})\s+([A-Z]\d{1,2}[A-Z]\d{1,3})\s+(.+)$'
)

# State-prefixed new Part heading: "NSW Part I4  Entertainment venues..."
STATE_PART_RE = re.compile(
    r'^([A-Z]{2,3})\s+Part\s+([A-Z]\d{1,2})\s+(.+)$'
)

# ── Document constants ────────────────────────────────────────────────────────

NCC_CONTENT_TYPES: dict[str, str] = {
    "O": "Objective",
    "F": "Functional Statement",
    "P": "Performance Requirement",
    "V": "Verification Method",
    "D": "Deemed-to-Satisfy",
    "G": "General",
}

SECTION_MAP: dict[str, str] = {
    "A": "Governing Requirements",
    "B": "Structure",
    "C": "Fire Resistance",
    "D": "Access and Egress",
    "E": "Services and Equipment",
    "F": "Health and Amenity",
    "G": "Ancillary Provisions",
    "I": "Special Use Buildings",
    "J": "Energy Efficiency",
}

_MAX_CLAUSE_CHARS = 2000
_MIN_CHUNK_CHARS = 30


# ── NCC-extended chunk type ───────────────────────────────────────────────────

@dataclass
class NCCParsedChunk(ParsedChunk):
    """ParsedChunk extended with NCC-specific metadata fields."""

    ncc_content_type: str = ""        # human-readable type from NCC_CONTENT_TYPES
    ncc_part: str = ""                # e.g. "F6", "J6"
    ncc_section: str = ""             # single letter e.g. "F"
    legacy_ref: str = ""              # 2019 edition reference e.g. "F4.5"
    state_variations: list = field(default_factory=list)  # e.g. ["NSW", "SA"]
    applications_text: str = ""       # scope-limiting Applications block text

    @property
    def metadata(self) -> dict:
        """Convenience property for validation block compatibility."""
        return self.to_metadata()

    def to_metadata(self) -> dict:
        base = super().to_metadata()
        base.update({
            "ncc_content_type": self.ncc_content_type,
            "ncc_part": self.ncc_part,
            "ncc_section": self.ncc_section,
            "legacy_ref": self.legacy_ref,
            "state_variations": self.state_variations,
            "applications_text": self.applications_text,
        })
        return base


# ── Parser ────────────────────────────────────────────────────────────────────

class NCCVol1Parser(DocumentParser):
    """Document-specific parser for NCC 2022 Volume One, Phase 1 (main body + schedules)."""

    DOCUMENT_ID = "NCC 2022 Volume One"
    MAIN_BODY_START_PAGE = 41   # Part A1 starts page 41 (1-indexed)
    MAIN_BODY_END_PAGE = 616    # Schedules 1 and 2 end page 616; state schedules start 617

    # Pages are 1-indexed (matching PDF page numbers).
    # pdfplumber uses 0-indexed: subtract 1 in _parse_state_schedules.
    # ACT omitted: their schedule is maintained at https://www.legislation.act.gov.au/a/2004-11/
    # Commonwealth Schedule 3 (617–621) contains footnotes only — not parsed.
    STATE_PAGE_RANGES: dict[str, tuple[int, int]] = {
        "NSW": (632, 696),
        "NT":  (704, 719),
        "QLD": (723, 731),
        "SA":  (735, 763),
        "TAS": (774, 827),
        "VIC": (830, 860),
        "WA":  (867, 881),
    }

    STATE_NAMES: dict[str, str] = {
        "NSW": "New South Wales",
        "NT":  "Northern Territory",
        "QLD": "Queensland",
        "SA":  "South Australia",
        "TAS": "Tasmania",
        "VIC": "Victoria",
        "WA":  "Western Australia",
    }

    @property
    def document_id(self) -> str:
        return self.DOCUMENT_ID

    def parse(self, filepath: str | Path) -> list[ParsedChunk]:
        filepath = Path(filepath)
        pages = self._extract_raw_pages(filepath)
        chunks = self._parse_document_structure(pages, source_file=str(filepath))
        state_chunks = self._parse_state_schedules(filepath)
        chunks.extend(state_chunks)
        print(
            f"  [NCC] Total: {len(chunks)} chunks "
            f"({len(chunks) - len(state_chunks)} main body, "
            f"{len(state_chunks)} state schedule)"
        )
        return chunks

    # ── Extraction ────────────────────────────────────────────────────────────

    def _extract_raw_pages(self, filepath: Path) -> list[dict]:
        """Extract text and structured tables from pages 41–616 (0-indexed 40–615)."""
        import pdfplumber

        result = []
        start = self.MAIN_BODY_START_PAGE - 1   # 0-indexed
        end = self.MAIN_BODY_END_PAGE            # exclusive slice end

        with pdfplumber.open(str(filepath)) as pdf:
            pages_slice = pdf.pages[start:end]
            for page_obj in pages_slice:
                page_num = page_obj.page_number  # pdfplumber: 1-indexed

                tables_found = page_obj.find_tables()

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

                    text = page_obj.filter(_not_in_table).extract_text() or ""
                else:
                    text = page_obj.extract_text() or ""

                tables = self._extract_tables_from_page(page_obj, page_num, tables_found)
                result.append({
                    "page_num": page_num,
                    "text": text,
                    "tables": tables,
                    "words": page_obj.extract_words(),
                    "width": float(page_obj.width),
                    "height": float(page_obj.height),
                })

        return result

    def _clean_page_text(self, text: str) -> str:
        """Strip noise patterns. Legacy refs are extracted inline during structure parsing."""
        for pattern in _NOISE_PATTERNS:
            text = pattern.sub("", text)
        text = LEGACY_LINE_RE.sub("", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _extract_tables_from_page(
        self, page, page_num: int, tables_found=None
    ) -> list[dict]:
        """Extract structured table data and match to Table headings by page order."""
        tables = []
        try:
            if tables_found is None:
                tables_found = page.find_tables()

            full_text = page.extract_text() or ""
            table_headings: list[tuple[str, str]] = []
            for line in full_text.splitlines():
                stripped = line.strip()
                m = TABLE_RE.match(stripped)
                if m:
                    table_headings.append((m.group(1).strip(), m.group(2).strip()))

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

                tbl_id, tbl_title = (
                    table_headings[idx] if idx < len(table_headings) else ("", "")
                )
                tables.append({
                    "raw_id": tbl_id,
                    "title": tbl_title,
                    "rows": cleaned_rows,
                    "page_num": page_num,
                })

        except Exception:
            pass

        return tables

    # ── Table chunk builder ───────────────────────────────────────────────────

    _DATA_ROW_RE = re.compile(
        r'\d+(?:\s*(?:L/s|dB|mm|m|kPa|Pa|W|kW|°C|lux|%))|Yes|No|N/A|Acceptable|\d{2,}',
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

    def _make_ncc_table_prefix(self, table_id: str, table_title: str) -> str:
        return (
            f"[Summary: NCC compliance table — {table_title}. "
            f"Table {table_id} from NCC 2022 Volume One.]"
        )

    def _make_table_chunk(
        self,
        table_id: str,
        table_title: str,
        rows: list[list[str]],
        parent_clause_id: str,
        context: dict,
    ) -> NCCParsedChunk | None:
        """Build a ParsedChunk for an NCC inline table."""
        if not rows:
            return None

        header, data_rows = self._collapse_header_rows(rows)

        # Drop artefact-only rows
        _ARTEFACT_RE = re.compile(r'^[²2³m\s]*$')
        data_rows = [
            r for r in data_rows
            if not all(_ARTEFACT_RE.match(str(c)) for c in r)
        ]

        # Forward-fill first column for merged-cell groups
        last_val = ""
        filled_rows: list[list[str]] = []
        for row in data_rows:
            row = list(row)
            if row and row[0].strip():
                last_val = row[0].strip()
            elif row and not row[0].strip() and last_val:
                row[0] = last_val
            filled_rows.append(row)

        col_str = " | ".join(header)
        rows_str = "\n".join(
            " | ".join(str(c) for c in row) for row in filled_rows
        )

        prefix = self._make_ncc_table_prefix(table_id, table_title)
        text = f"Table {table_id}: {table_title}\n{prefix}\nColumns: {col_str}\n{rows_str}"

        if len(text.strip()) < _MIN_CHUNK_CHARS:
            return None

        clause_meta = self._parse_clause_metadata(parent_clause_id or table_id)

        return NCCParsedChunk(
            text=text,
            document_id=self.DOCUMENT_ID,
            clause_id=parent_clause_id or table_id,
            section_title=context.get("section_title", ""),
            clause_title=table_title,
            section_number=context.get("section_number", ""),
            is_normative=True,
            is_table=True,
            is_appendix=False,
            table_id=table_id,
            table_title=table_title,
            cross_refs=[],
            page_number=context.get("page_num", 0),
            source_file=context.get("source_file", ""),
            ncc_content_type=clause_meta.get("ncc_content_type", ""),
            ncc_part=clause_meta.get("ncc_part", ""),
            ncc_section=clause_meta.get("ncc_section", ""),
            legacy_ref="",
            state_variations=[],
            applications_text="",
        )

    # ── Metadata helpers ──────────────────────────────────────────────────────

    def _parse_clause_metadata(self, clause_id: str) -> dict:
        """Derive ncc_section, ncc_part, ncc_content_type from a clause ID."""
        m = re.match(r'^([A-Z])(\d{1,2})([OFPVDG])(\d{1,3})$', clause_id)
        if m:
            section = m.group(1)
            part = f"{section}{m.group(2)}"
            type_code = m.group(3)
            return {
                "ncc_section": section,
                "ncc_part": part,
                "ncc_content_type": NCC_CONTENT_TYPES.get(type_code, ""),
            }
        # Spec clause e.g. "S17", "S7C7"
        ms = re.match(r'^S(\d+)', clause_id)
        if ms:
            return {"ncc_section": "Spec", "ncc_part": f"S{ms.group(1)}", "ncc_content_type": ""}
        # Part intro e.g. "F6::intro"
        mp = re.match(r'^([A-Z])(\d{1,2})::intro$', clause_id)
        if mp:
            section = mp.group(1)
            return {
                "ncc_section": section,
                "ncc_part": f"{section}{mp.group(2)}",
                "ncc_content_type": "",
            }
        return {"ncc_section": "", "ncc_part": "", "ncc_content_type": ""}

    def _extract_legacy_ref(self, text: str) -> tuple[str, str]:
        """Extract [2019: XX] from text. Returns (cleaned_text, legacy_ref)."""
        m = LEGACY_REF_RE.search(text)
        if not m:
            return text, ""
        raw = m.group(0)
        inner = re.sub(r'\[2019:\s*', '', raw).rstrip(']').strip()
        cleaned = LEGACY_REF_RE.sub("", text).strip()
        return cleaned, inner

    def _extract_cross_refs(self, text: str) -> list[str]:
        return list(set(_XREF_RE.findall(text)))

    # ── Main parsing logic ────────────────────────────────────────────────────

    def _parse_document_structure(
        self, pages: list[dict], source_file: str = ""
    ) -> list[ParsedChunk]:
        """Walk pages sequentially, tracking NCC clause hierarchy and state."""
        chunks: list[ParsedChunk] = []

        # ── Parser state ──────────────────────────────────────────────────────
        current_section: str = ""
        current_section_title: str = ""
        current_part: str = ""
        current_clause_id: str = ""
        current_clause_title: str = ""
        current_is_normative: bool = True
        current_body_lines: list[str] = []
        current_legacy_ref: str = ""
        current_state_variations: list[str] = []
        current_applications_lines: list[str] = []
        in_applications: bool = False
        in_spec: bool = False
        current_spec_num: str = ""

        # Pending state markers collected before next clause heading
        pending_state_markers: list[str] = []

        # Clause-header positional capture (Prompt 35) — buffered at
        # header-detection time, consumed by _emit_clause.
        pending_header_page: int = 0
        pending_header_bbox: tuple[float, float, float, float] | None = None
        _page_words: list[dict] = []
        _page_width: float = 1.0
        _page_height: float = 1.0

        # Table accumulator for multi-page tables
        table_accum: dict[str, dict] = {}

        # ── Helpers ───────────────────────────────────────────────────────────

        def _current_context() -> dict:
            return {
                "section_title": current_section_title,
                "section_number": current_section,
                "clause_id": current_clause_id,
                "ncc_part": current_part,
                "source_file": source_file,
            }

        def _emit_clause():
            nonlocal current_body_lines, in_applications, current_applications_lines
            nonlocal current_state_variations, current_legacy_ref

            if not current_clause_id or not current_body_lines:
                current_body_lines = []
                current_applications_lines = []
                in_applications = False
                return

            body = "\n".join(current_body_lines).strip()
            if len(body) < _MIN_CHUNK_CHARS:
                current_body_lines = []
                current_applications_lines = []
                in_applications = False
                return

            cid = current_clause_id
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

            clause_meta = self._parse_clause_metadata(cid)
            apps_text = "\n".join(current_applications_lines).strip()

            for chunk_text in chunk_texts:
                if len(chunk_text.strip()) < _MIN_CHUNK_CHARS:
                    continue
                chunks.append(
                    NCCParsedChunk(
                        text=chunk_text,
                        document_id=self.DOCUMENT_ID,
                        clause_id=cid,
                        section_title=current_section_title,
                        clause_title=current_clause_title,
                        section_number=current_section,
                        is_normative=current_is_normative,
                        is_table=False,
                        is_appendix=False,
                        cross_refs=self._extract_cross_refs(chunk_text),
                        page_number=pending_header_page,
                        bbox=pending_header_bbox,
                        source_file=source_file,
                        ncc_content_type=clause_meta.get("ncc_content_type", ""),
                        ncc_part=clause_meta.get("ncc_part", current_part),
                        ncc_section=clause_meta.get("ncc_section", current_section),
                        legacy_ref=current_legacy_ref,
                        state_variations=list(current_state_variations),
                        applications_text=apps_text,
                    )
                )

            current_body_lines = []
            current_applications_lines = []
            in_applications = False
            current_state_variations = []
            current_legacy_ref = ""

        def _flush_tables():
            for tbl_id, tbl in list(table_accum.items()):
                chunk = self._make_table_chunk(
                    tbl["id"], tbl["title"], tbl["rows"],
                    tbl["context"].get("clause_id", ""),
                    {**tbl["context"], "page_num": tbl["page_num"]},
                )
                if chunk:
                    chunks.append(chunk)
            table_accum.clear()

        def _register_table(tbl_id: str, title: str, rows: list, page_num: int):
            table_accum[tbl_id] = {
                "id": tbl_id,
                "title": title,
                "rows": rows,
                "page_num": page_num,
                "context": _current_context(),
            }

        def _capture_header_bbox(first_token: str, page_num: int) -> None:
            nonlocal pending_header_page, pending_header_bbox
            pending_header_page = page_num
            pending_header_bbox = self._locate_header_bbox(
                first_token, _page_words, _page_width, _page_height
            )

        def _extend_table(tbl_id: str, rows: list):
            """Append continuation rows, skipping repeated header rows."""
            if not rows:
                return
            data_start = len(rows)
            for i, row in enumerate(rows):
                if self._DATA_ROW_RE.search(" ".join(str(c) for c in row if c)):
                    data_start = i
                    break
            new_data = rows[data_start:]
            if new_data:
                table_accum[tbl_id]["rows"] = table_accum[tbl_id]["rows"] + new_data

        # ── Page loop ─────────────────────────────────────────────────────────

        for page_data in pages:
            page_num = page_data["page_num"]
            raw_text = page_data["text"]
            page_tables = page_data["tables"]
            _page_words = page_data.get("words", [])
            _page_width = page_data.get("width", 1.0)
            _page_height = page_data.get("height", 1.0)

            # Register pdfplumber tables before text processing
            for tbl in page_tables:
                tbl_id = tbl.get("raw_id", "").strip()
                title = tbl.get("title", "")
                rows = tbl.get("rows", [])

                if not tbl_id:
                    # No heading — append to last open table (split sub-table case)
                    if table_accum:
                        last_key = list(table_accum)[-1]
                        table_accum[last_key]["rows"].extend(rows)
                    continue

                if tbl_id in table_accum:
                    # Continuation page for an existing table
                    _extend_table(tbl_id, rows)
                else:
                    # New table — flush unrelated open tables first
                    complete = [k for k in table_accum if k != tbl_id]
                    for k in complete:
                        c_tbl = table_accum[k]
                        chunk = self._make_table_chunk(
                            c_tbl["id"], c_tbl["title"], c_tbl["rows"],
                            c_tbl["context"].get("clause_id", ""),
                            {**c_tbl["context"], "page_num": c_tbl["page_num"]},
                        )
                        if chunk:
                            chunks.append(chunk)
                        del table_accum[k]
                    _register_table(tbl_id, title, rows, page_num)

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

                # ── State variation marker ────────────────────────────────────
                m = STATE_MARKER_RE.match(line)
                if m:
                    state_code = m.group(1)
                    if state_code not in pending_state_markers:
                        pending_state_markers.append(state_code)
                    continue

                # ── Section heading ───────────────────────────────────────────
                m = SECTION_HEADING_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox("Section", page_num)
                    current_section = m.group(1).upper()
                    current_section_title = SECTION_MAP.get(
                        current_section, m.group(2).strip()
                    )
                    current_part = ""
                    in_spec = False
                    continue

                # ── Specification heading ─────────────────────────────────────
                m = SPEC_RE.match(line)
                if m:
                    _emit_clause()
                    spec_num = m.group(1)
                    _capture_header_bbox("Specification", page_num)
                    spec_title = m.group(2).strip()
                    # Consume legacy ref from spec heading
                    spec_title, _ = self._extract_legacy_ref(spec_title)
                    current_spec_num = spec_num
                    in_spec = True
                    current_clause_id = f"S{spec_num}"
                    current_clause_title = spec_title
                    current_section_title = f"Specification {spec_num}: {spec_title}"
                    current_section = "Spec"
                    current_part = f"S{spec_num}"
                    current_is_normative = True
                    pending_state_markers = []
                    continue

                # ── Part heading ──────────────────────────────────────────────
                m = PART_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox("Part", page_num)
                    part_id = m.group(1)          # e.g. "F6"
                    part_title = m.group(2).strip()
                    part_title, _ = self._extract_legacy_ref(part_title)
                    sec_letter = part_id[0]
                    current_section = sec_letter
                    current_section_title = SECTION_MAP.get(sec_letter, sec_letter)
                    current_part = part_id
                    in_spec = False
                    # Set up Part intro chunk (is_normative=False)
                    current_clause_id = f"{part_id}::intro"
                    current_clause_title = part_title
                    current_is_normative = False
                    pending_state_markers = []
                    continue

                # ── "Introduction to this Part" label ────────────────────────
                m = INTRO_RE.match(line)
                if m:
                    continue  # Section label — skip, body follows

                # ── NCC clause heading ────────────────────────────────────────
                m = NCC_CLAUSE_RE.match(line)
                if m:
                    _emit_clause()
                    clause_id = m.group(1)
                    _capture_header_bbox(clause_id, page_num)
                    title_raw = m.group(2).strip()
                    title_clean, leg_ref = self._extract_legacy_ref(title_raw)
                    current_clause_id = clause_id
                    current_clause_title = title_clean
                    current_is_normative = True
                    current_legacy_ref = leg_ref
                    current_state_variations = list(pending_state_markers)
                    pending_state_markers = []
                    in_applications = False
                    # Derive section/part from clause ID
                    sec_letter = clause_id[0]
                    if sec_letter in SECTION_MAP:
                        current_section = sec_letter
                        current_section_title = SECTION_MAP[sec_letter]
                    continue

                # ── Table heading in text ─────────────────────────────────────
                m = TABLE_RE.match(line)
                if m:
                    tbl_id = m.group(1).strip()
                    if tbl_id in table_accum and not table_accum[tbl_id]["title"]:
                        table_accum[tbl_id]["title"] = m.group(2).strip()
                    continue

                # ── Applications scope block ──────────────────────────────────
                if APPLICATIONS_RE.match(line):
                    in_applications = True
                    continue

                # ── Legacy ref on its own line ────────────────────────────────
                legacy_m = LEGACY_REF_RE.fullmatch(line.strip())
                if legacy_m:
                    if not current_legacy_ref:
                        raw = legacy_m.group(0)
                        current_legacy_ref = (
                            re.sub(r'\[2019:\s*', '', raw).rstrip(']').strip()
                        )
                    continue

                # ── Inline legacy ref in body line ────────────────────────────
                if LEGACY_REF_RE.search(line):
                    line_clean, leg = self._extract_legacy_ref(line)
                    if leg and not current_legacy_ref:
                        current_legacy_ref = leg
                    line = line_clean
                    if not line.strip():
                        continue

                # ── Body text ─────────────────────────────────────────────────
                if in_applications:
                    current_applications_lines.append(line)
                    # Also add to body so it appears in the chunk text
                    current_body_lines.append(line)
                else:
                    current_body_lines.append(line)

        # End of document
        _emit_clause()
        _flush_tables()

        return chunks


    # ── Phase 2: State schedule parsing ──────────────────────────────────────

    def _parse_state_schedules(self, filepath: Path) -> list[ParsedChunk]:
        """Parse state schedule pages and return one ParsedChunk per modification.

        Each chunk has `is_state_schedule=True` plus `state`, `state_name`,
        `modifies_clause`, and `modification_type` metadata fields.
        """
        import pdfplumber

        all_state_chunks: list[ParsedChunk] = []

        with pdfplumber.open(str(filepath)) as pdf:
            for state_code, (start_page, end_page) in self.STATE_PAGE_RANGES.items():
                pages = pdf.pages[start_page - 1 : end_page]  # pdfplumber 0-indexed
                state_chunks = self._parse_one_state(pages, state_code, start_page)
                all_state_chunks.extend(state_chunks)
                print(f"  [NCC state] {state_code}: {len(state_chunks)} chunks")

        return all_state_chunks

    def _parse_one_state(
        self,
        pages: list,
        state_code: str,
        start_page_num: int,
    ) -> list[ParsedChunk]:
        """Parse all modification clauses for one state schedule.

        Walks pages sequentially, detects modification instruction lines to
        identify what is being modified, accumulates clause text until the
        next instruction or heading, then emits a ParsedChunk per modification.
        """
        chunks: list[ParsedChunk] = []
        state_name = self.STATE_NAMES.get(state_code, state_code)
        section_title = ""
        current_mod_type: str | None = None
        current_base_clause = ""
        current_state_clause_id = ""
        current_clause_title = ""
        current_text_lines: list[str] = []
        current_page = start_page_num
        # Clause-header positional capture (Prompt 35)
        pending_header_page: int = 0
        pending_header_bbox: tuple[float, float, float, float] | None = None
        _page_words: list[dict] = []
        _page_width: float = 1.0
        _page_height: float = 1.0

        def _capture_sched_bbox(first_token: str) -> None:
            nonlocal pending_header_page, pending_header_bbox
            pending_header_page = current_page
            pending_header_bbox = self._locate_header_bbox(
                first_token, _page_words, _page_width, _page_height
            )

        def emit_chunk() -> None:
            nonlocal current_text_lines, current_base_clause
            nonlocal current_state_clause_id, current_clause_title

            if not current_text_lines or not current_base_clause:
                current_text_lines.clear()
                return

            text = "\n".join(current_text_lines).strip()
            text, _ = self._extract_legacy_ref(text)
            text = self._clean_page_text(text)
            if len(text.strip()) < _MIN_CHUNK_CHARS:
                current_text_lines.clear()
                return

            prefix = (
                f"[{state_name} variation of NCC clause {current_base_clause}. "
                f"{current_clause_title}. Applies in {state_name} only.]"
            )
            full_text = f"{prefix}\n{text}"

            clause_id = f"{state_code}::{current_base_clause}"
            section = current_base_clause[0] if current_base_clause else ""

            chunks.append(
                ParsedChunk(
                    text=full_text,
                    document_id=self.DOCUMENT_ID,
                    clause_id=clause_id,
                    section_title=section_title,
                    clause_title=current_clause_title,
                    section_number=section,
                    is_normative=True,
                    is_commentary=False,
                    is_table=False,
                    is_appendix=False,
                    cross_refs=self._extract_cross_refs(text),
                    page_number=pending_header_page,
                    bbox=pending_header_bbox,
                    source_file="",
                    is_state_schedule=True,
                    state=state_code,
                    state_name=state_name,
                    modifies_clause=current_base_clause,
                    modification_type=current_mod_type or "new_clause",
                )
            )
            current_text_lines.clear()

        for page_idx, page in enumerate(pages):
            current_page = start_page_num + page_idx
            _page_words = page.extract_words()
            _page_width = float(page.width)
            _page_height = float(page.height)
            raw_text = page.extract_text() or ""
            cleaned = self._clean_page_text(raw_text)

            for line in cleaned.splitlines():
                line_stripped = line.strip()
                if not line_stripped:
                    continue

                # Modification instruction: full clause replacement
                m = MOD_REPLACE_FULL_RE.match(line_stripped)
                if m:
                    emit_chunk()
                    _capture_sched_bbox("Delete")
                    current_base_clause = m.group(1)
                    current_mod_type = "replace_full"
                    current_state_clause_id = f"{m.group(2)} {m.group(1)}"
                    current_clause_title = ""
                    current_text_lines = []
                    continue

                # Modification instruction: sub-clause replacement
                m = MOD_REPLACE_SUB_RE.match(line_stripped)
                if m:
                    emit_chunk()
                    _capture_sched_bbox("Delete")
                    current_base_clause = m.group(1)
                    current_mod_type = "replace_sub"
                    current_state_clause_id = f"{m.group(2)} {m.group(1)}"
                    current_clause_title = ""
                    current_text_lines = []
                    continue

                # Modification instruction: sub-clause insertion
                m = MOD_INSERT_RE.match(line_stripped)
                if m:
                    emit_chunk()
                    _capture_sched_bbox("Insert")
                    current_state_clause_id = m.group(1)
                    current_base_clause = m.group(2)
                    current_mod_type = "insert"
                    current_clause_title = ""
                    current_text_lines = []
                    continue

                # State-prefixed new clause heading (no main body equivalent)
                m = STATE_CLAUSE_RE.match(line_stripped)
                if m and m.group(1) == state_code:
                    emit_chunk()
                    _capture_sched_bbox(state_code)
                    current_base_clause = m.group(2)
                    current_state_clause_id = f"{m.group(1)} {m.group(2)}"
                    current_clause_title = m.group(3)
                    current_mod_type = "new_clause"
                    current_text_lines = [line_stripped]
                    continue

                # State-prefixed new Part heading
                m = STATE_PART_RE.match(line_stripped)
                if m and m.group(1) == state_code:
                    emit_chunk()
                    _capture_sched_bbox(state_code)
                    current_base_clause = f"Part {m.group(2)}"
                    current_state_clause_id = f"{m.group(1)} Part {m.group(2)}"
                    current_clause_title = m.group(3)
                    current_mod_type = "new_clause"
                    current_text_lines = [line_stripped]
                    continue

                # Section context header — update but don't emit
                m = SECTION_HEADING_RE.match(line_stripped)
                if m:
                    section_title = SECTION_MAP.get(m.group(1).upper(), m.group(2).strip())
                    continue

                # Accumulate body text
                if current_base_clause:
                    current_text_lines.append(line_stripped)

        emit_chunk()  # flush last chunk
        return chunks


# ── Validation entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m rag.parsers.ncc_vol1 <path_to_pdf>")
        sys.exit(1)

    filepath = Path(sys.argv[1])
    parser = NCCVol1Parser()
    chunks = parser.parse(filepath)

    print(f"\n=== NCC 2022 Volume One Parser Validation ===")
    print(f"Total chunks: {len(chunks)}")

    o_count = sum(1 for c in chunks if c.clause_id[2:3] == 'O' and not c.is_table)
    f_count = sum(1 for c in chunks if c.clause_id[2:3] == 'F' and not c.is_table and not c.clause_id.endswith('::intro'))
    p_count = sum(1 for c in chunks if c.clause_id[2:3] == 'P' and not c.is_table)
    v_count = sum(1 for c in chunks if c.clause_id[2:3] == 'V' and not c.is_table)
    d_count = sum(1 for c in chunks if c.clause_id[2:3] == 'D' and not c.is_table)
    t_count = sum(1 for c in chunks if c.is_table)

    print(f"Objectives (O):            {o_count}")
    print(f"Functional Statements (F): {f_count}")
    print(f"Performance Req (P):       {p_count}")
    print(f"Verification Methods (V):  {v_count}")
    print(f"Deemed-to-Satisfy (D):     {d_count}")
    print(f"Table chunks:              {t_count}")

    print(f"\n--- Sample: F6P3 (Outdoor air supply) ---")
    match = [c for c in chunks if c.clause_id == "F6P3"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"clause_title: {match[0].clause_title}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND")

    print(f"\n--- Sample: F6D6 (Ventilation of rooms) ---")
    match = [c for c in chunks if c.clause_id == "F6D6"]
    if match:
        meta = match[0].to_metadata()
        print(f"clause_id: {match[0].clause_id}")
        print(f"state_variations in text: {'NSW' in match[0].text or bool(meta.get('state_variations'))}")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND")

    print(f"\n--- Sample: Table F6V1 ---")
    match = [c for c in chunks if c.table_id == "F6V1"]
    if match:
        print(f"table_id: {match[0].table_id}")
        print(f"table_title: {match[0].table_title}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text length: {len(match[0].text)} chars")
        print(f"text preview: {match[0].text[:400]}")
    else:
        print("NOT FOUND")

    print(f"\n--- Sample: J6D3 (Air-conditioning system control) ---")
    match = [c for c in chunks if c.clause_id == "J6D3"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"text length: {len(match[0].text)} chars")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND")

    print(f"\n--- Sample: Table J6D3 ---")
    match = [c for c in chunks if c.table_id == "J6D3"]
    if match:
        print(f"table_id: {match[0].table_id}")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND")

    print(f"\n--- F6D6 state variations ---")
    match = [c for c in chunks if c.clause_id == "F6D6"]
    if match:
        meta = match[0].to_metadata()
        print(f"state_variations: {meta.get('state_variations', [])}")
        print(f"  (expected: ['NSW', 'SA'] or similar)")
    else:
        print("NOT FOUND")

    print(f"\n--- NSW F6D6 state variation ---")
    match = [c for c in chunks
             if c.clause_id == "NSW::F6D6"
             or (c.is_state_schedule and c.modifies_clause == "F6D6"
                 and c.state == "NSW")]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"state: {match[0].state}")
        print(f"modifies_clause: {match[0].modifies_clause}")
        print(f"modification_type: {match[0].modification_type}")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND")

    print(f"\n--- State schedule counts by state ---")
    for sc in ["NSW", "VIC", "QLD", "SA", "WA", "TAS", "NT"]:
        n = sum(1 for c in chunks
                if getattr(c, "state", "") == sc
                and getattr(c, "is_state_schedule", False))
        print(f"  {sc}: {n} chunks")
