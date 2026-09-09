"""
rag/parsers/ncc_vol3.py

Production parser for NCC 2022 Volume Three (Plumbing Code of Australia, PCA 2022).

Structural features handled:
  - NCC clause IDs: {Section}{Part}{Type}{Sequence} e.g. B2D5, B2P3, A1G1
  - Same type-letter set as Vol One: O/F (informative) / P/D/V/G (normative)
  - is_normative derived from type letter: O/F → False, P/D/V/G → True
  - Applications scope blocks accumulated into parent clause (same as Vol One)
  - Explanatory Information blocks: included in clause body, informative_subtype="explanatory"
  - Notes blocks: included in clause body, informative_subtype="note"
  - State departures: "Delete X and insert STATE X as follows:"
  - jurisdiction + varies_clause_id emitted in metadata for state-departure chunks
  - Legacy 2019-edition references [2019: ...] extracted as metadata, stripped from text
  - Tables via pdfplumber structured extraction

IMPORTANT — page range constants require PDF survey to calibrate.
MAIN_BODY_START_PAGE, MAIN_BODY_END_PAGE, and STATE_PAGE_RANGES are estimated
from the spec (~p219 NSW, ~p245 SA, ~p302 VIC). Run scripts/preprocess_pdf.py
on the actual PDF, then update these constants from the survey output.

Shares regex patterns and helpers with NCCVol1Parser (imported, not duplicated).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .base import DocumentParser, ParsedChunk

# ── Import shared patterns from Vol One (do not duplicate) ───────────────────

from .ncc_vol1 import (
    NCC_CLAUSE_RE,
    LEGACY_REF_RE,
    LEGACY_LINE_RE,
    TABLE_RE,
    PART_RE,
    SECTION_HEADING_RE,
    APPLICATIONS_RE,
    INTRO_RE,
    _XREF_RE,
    SPEC_RE,
    MOD_REPLACE_FULL_RE,
    MOD_REPLACE_SUB_RE,
    MOD_INSERT_RE,
    STATE_CLAUSE_RE,
    STATE_PART_RE,
    STATE_MARKER_RE,
    NCC_CONTENT_TYPES,
    NCCParsedChunk,
    NCCVol1Parser,
)

# ── Vol Three-specific patterns ───────────────────────────────────────────────

# "Explanatory Information" heading (with or without trailing colon)
_EXPLANATORY_RE = re.compile(r'^\s*Explanatory\s+Inform(?:ation)?\s*:?\s*$', re.IGNORECASE)

# "Notes" or "Note" heading (with or without trailing colon)
_NOTES_RE = re.compile(r'^\s*Notes?\s*:?\s*$', re.IGNORECASE)

# Vol Three page header noise — updated after PDF survey as needed
_VOL3_NOISE_PATTERNS = [
    re.compile(r'NCC\s+2022\s+Volume\s+Three[^\n]*Page\s+\d+'),
    re.compile(r'Plumbing\s+Code\s+of\s+Australia[^\n]*'),
    re.compile(r'\(1\s+May\s+2023\)'),
    re.compile(r'^\s*[A-Z]\d[A-Z]\d+\s*$', re.MULTILINE),
]

# ── Constants ─────────────────────────────────────────────────────────────────

# Type letters that produce normative chunks (all others → is_normative=False)
_NORMATIVE_TYPES: frozenset[str] = frozenset({"P", "D", "V", "G"})

# PCA section map — confirmed against NCC_vol3_processed.pdf survey (2026-06-21).
# Vol Three's main body has only Sections A-E (no F/G/H/I/J — those letters in
# Vol Three text are cross-references to Volume One sections, not own headings).
SECTION_MAP_VOL3: dict[str, str] = {
    "A": "Governing Requirements",
    "B": "Water Services",
    "C": "Sanitary Plumbing and Drainage Systems",
    "D": "Excessive Noise",
    "E": "Facilities and Ancillary Additions",
}

_MAX_CLAUSE_CHARS = 2000
_MIN_CHUNK_CHARS = 30

DOCUMENT_ID_VOL3 = "NCC 2022 Volume Three"


# ── Extended chunk type ───────────────────────────────────────────────────────

@dataclass
class NCCVol3ParsedChunk(NCCParsedChunk):
    """NCCParsedChunk extended with Vol Three-specific metadata.

    informative_subtype: set when informative sub-blocks (Explanatory Information
    or Notes) are present in the clause body. The whole chunk may still be
    normative (is_normative=True) while informative_subtype records that the
    extracted text includes informative commentary.
    """

    informative_subtype: str = ""   # "applications" | "explanatory" | "note" | ""

    def to_metadata(self) -> dict:
        base = super().to_metadata()
        base.update({
            "informative_subtype": self.informative_subtype,
            # Vol Three uses 'jurisdiction' + 'varies_clause_id' as semantic
            # aliases for the base ParsedChunk state-schedule fields so that
            # consumers can filter by these names without knowing the Vol One
            # field names.
            "jurisdiction": self.state,
            "varies_clause_id": self.modifies_clause,
        })
        return base


# ── Parser ────────────────────────────────────────────────────────────────────

class NCCVol3Parser(NCCVol1Parser):
    """Document-specific parser for NCC 2022 Volume Three (Plumbing Code of Australia).

    Inherits extraction, table-building, and state-schedule helpers from
    NCCVol1Parser. Overrides structural constants and the main parsing loop
    for Vol Three differences:
      - is_normative derived from type letter
      - Explanatory Information and Notes block detection
      - NCCVol3ParsedChunk (adds informative_subtype, jurisdiction, varies_clause_id)

    PAGE RANGES: calibrated 2026-06-21 against documents/standards/NCC_vol3_processed.pdf
    (344 pages total, preprocessed via scripts/preprocess_pdf.py). Main body runs
    Section A (Governing Requirements) through Schedule 2 (Referenced Documents);
    state schedules follow Commonwealth Schedule 3 (pp 207-212, footnotes only,
    not parsed) and ACT Schedule 4 (pp 213-216, footnotes only, not parsed — same
    as Vol One, ACT's PCA appendix is informational only in this edition).
    """

    DOCUMENT_ID = DOCUMENT_ID_VOL3

    MAIN_BODY_START_PAGE: int = 26    # Section A Governing Requirements starts
    MAIN_BODY_END_PAGE: int = 205     # last page of Schedule 2 Referenced Documents

    # Confirmed via PDF survey (2026-06-21). ACT (Schedule 4, pp 213-216) is
    # footnotes-only — no PCA clause modifications — and is intentionally excluded,
    # consistent with NCCVol1Parser's treatment of ACT.
    STATE_PAGE_RANGES: dict[str, tuple[int, int]] = {
        "NSW": (217, 232),
        "NT":  (233, 238),
        "QLD": (239, 244),
        "SA":  (245, 258),
        "TAS": (259, 301),
        "VIC": (302, 337),
        "WA":  (338, 343),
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

        normative_count = sum(1 for c in chunks if c.is_normative and not c.is_table)
        informative_count = sum(1 for c in chunks if not c.is_normative and not c.is_table)
        table_count = sum(1 for c in chunks if c.is_table)
        state_count = sum(1 for c in chunks if getattr(c, "is_state_schedule", False))

        print(
            f"  [NCC Vol3] Total: {len(chunks)} chunks "
            f"({normative_count} normative, {informative_count} informative, "
            f"{table_count} tables, {state_count} state schedule)"
        )
        return chunks

    # ── Override noise patterns for Vol Three headers ─────────────────────────

    def _clean_page_text(self, text: str) -> str:
        for pattern in _VOL3_NOISE_PATTERNS:
            text = pattern.sub("", text)
        text = LEGACY_LINE_RE.sub("", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    # ── Override table prefix for Vol Three ──────────────────────────────────

    def _make_ncc_table_prefix(self, table_id: str, table_title: str) -> str:
        return (
            f"[Summary: PCA compliance table — {table_title}. "
            f"Table {table_id} from NCC 2022 Volume Three.]"
        )

    def _make_table_chunk(self, table_id, table_title, rows, parent_clause_id, context):
        """Build a NCCVol3ParsedChunk for an NCC Vol Three inline table."""
        if not rows:
            return None

        header, data_rows = self._collapse_header_rows(rows)

        _ARTEFACT_RE = re.compile(r'^[²2³m\s]*$')
        data_rows = [
            r for r in data_rows
            if not all(_ARTEFACT_RE.match(str(c)) for c in r)
        ]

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
        rows_str = "\n".join(" | ".join(str(c) for c in row) for row in filled_rows)
        prefix = self._make_ncc_table_prefix(table_id, table_title)
        text = f"Table {table_id}: {table_title}\n{prefix}\nColumns: {col_str}\n{rows_str}"

        if len(text.strip()) < _MIN_CHUNK_CHARS:
            return None

        clause_meta = self._parse_clause_metadata(parent_clause_id or table_id)

        return NCCVol3ParsedChunk(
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
            informative_subtype="",
        )

    # ── Override section map lookup ───────────────────────────────────────────

    def _section_title(self, section_letter: str, fallback: str) -> str:
        return SECTION_MAP_VOL3.get(section_letter.upper(), fallback)

    # ── Main parsing loop (Vol Three differences: is_normative + informative blocks) ──

    def _parse_document_structure(
        self, pages: list[dict], source_file: str = ""
    ) -> list[ParsedChunk]:
        """Walk pages sequentially, tracking NCC Vol Three clause hierarchy."""
        chunks: list[ParsedChunk] = []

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
        current_informative_subtype: str = ""

        in_applications: bool = False
        in_informative_block: bool = False
        in_spec: bool = False

        pending_state_markers: list[str] = []
        table_accum: dict[str, dict] = {}

        # Clause-header positional capture (Prompt 35)
        pending_header_page: int = 0
        pending_header_bbox: tuple[float, float, float, float] | None = None
        _page_words: list[dict] = []
        _page_width: float = 1.0
        _page_height: float = 1.0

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
            nonlocal in_informative_block, current_informative_subtype

            if not current_clause_id or not current_body_lines:
                current_body_lines = []
                current_applications_lines = []
                in_applications = False
                in_informative_block = False
                current_informative_subtype = ""
                return

            body = "\n".join(current_body_lines).strip()
            if len(body) < _MIN_CHUNK_CHARS:
                current_body_lines = []
                current_applications_lines = []
                in_applications = False
                in_informative_block = False
                current_informative_subtype = ""
                return

            cid = current_clause_id
            heading = f"{cid}  {current_clause_title}" if current_clause_title else cid
            full_text = f"{heading}\n{body}"

            if len(full_text) > _MAX_CLAUSE_CHARS:
                paragraphs = re.split(r"\n\n+", full_text)
                chunk_texts: list[str] = []
                current_chunk = ""
                for para in paragraphs:
                    candidate = (
                        (current_chunk + "\n\n" + para).strip()
                        if current_chunk else para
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
            inf_subtype = current_informative_subtype

            for chunk_text in chunk_texts:
                if len(chunk_text.strip()) < _MIN_CHUNK_CHARS:
                    continue
                chunks.append(
                    NCCVol3ParsedChunk(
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
                        informative_subtype=inf_subtype,
                    )
                )

            current_body_lines = []
            current_applications_lines = []
            in_applications = False
            in_informative_block = False
            current_informative_subtype = ""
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

        def _extend_table(tbl_id: str, rows: list):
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

        def _capture_header_bbox(first_token: str, page_num: int) -> None:
            nonlocal pending_header_page, pending_header_bbox
            pending_header_page = page_num
            pending_header_bbox = self._locate_header_bbox(
                first_token, _page_words, _page_width, _page_height
            )

        for page_data in pages:
            page_num = page_data["page_num"]
            raw_text = page_data["text"]
            page_tables = page_data["tables"]
            _page_words = page_data.get("words", [])
            _page_width = page_data.get("width", 1.0)
            _page_height = page_data.get("height", 1.0)

            for tbl in page_tables:
                tbl_id = tbl.get("raw_id", "").strip()
                title = tbl.get("title", "")
                rows = tbl.get("rows", [])

                if not tbl_id:
                    if table_accum:
                        last_key = list(table_accum)[-1]
                        table_accum[last_key]["rows"].extend(rows)
                    continue

                if tbl_id in table_accum:
                    _extend_table(tbl_id, rows)
                else:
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
                    current_section_title = self._section_title(
                        current_section, m.group(2).strip()
                    )
                    current_part = ""
                    in_spec = False
                    continue

                # ── Specification heading ─────────────────────────────────────
                m = SPEC_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox("Specification", page_num)
                    spec_num = m.group(1)
                    spec_title = m.group(2).strip()
                    spec_title, _ = self._extract_legacy_ref(spec_title)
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
                    part_id = m.group(1)
                    part_title = m.group(2).strip()
                    part_title, _ = self._extract_legacy_ref(part_title)
                    sec_letter = part_id[0]
                    current_section = sec_letter
                    current_section_title = self._section_title(sec_letter, sec_letter)
                    current_part = part_id
                    in_spec = False
                    current_clause_id = f"{part_id}::intro"
                    current_clause_title = part_title
                    current_is_normative = False
                    pending_state_markers = []
                    continue

                # ── "Introduction to this Part" label ────────────────────────
                m = INTRO_RE.match(line)
                if m:
                    continue

                # ── NCC clause heading ────────────────────────────────────────
                m = NCC_CLAUSE_RE.match(line)
                if m:
                    _emit_clause()
                    clause_id = m.group(1)
                    _capture_header_bbox(clause_id, page_num)
                    title_raw = m.group(2).strip()
                    title_clean, leg_ref = self._extract_legacy_ref(title_raw)
                    type_letter = clause_id[2] if len(clause_id) > 2 else ""

                    current_clause_id = clause_id
                    current_clause_title = title_clean
                    current_is_normative = type_letter in _NORMATIVE_TYPES
                    current_legacy_ref = leg_ref
                    current_state_variations = list(pending_state_markers)
                    pending_state_markers = []
                    in_applications = False
                    in_informative_block = False

                    sec_letter = clause_id[0]
                    current_section = sec_letter
                    current_section_title = self._section_title(
                        sec_letter, current_section_title
                    )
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
                    in_informative_block = True
                    if not current_informative_subtype:
                        current_informative_subtype = "applications"
                    continue

                # ── Explanatory Information block ─────────────────────────────
                if _EXPLANATORY_RE.match(line):
                    in_informative_block = True
                    if not current_informative_subtype:
                        current_informative_subtype = "explanatory"
                    current_body_lines.append(line)
                    continue

                # ── Notes block ───────────────────────────────────────────────
                if _NOTES_RE.match(line):
                    in_informative_block = True
                    if not current_informative_subtype:
                        current_informative_subtype = "note"
                    current_body_lines.append(line)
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
                    current_body_lines.append(line)
                else:
                    current_body_lines.append(line)

        _emit_clause()
        _flush_tables()

        return chunks

    # ── State schedule parsing (override to emit NCCVol3ParsedChunk) ─────────

    def _parse_one_state(
        self,
        pages: list,
        state_code: str,
        start_page_num: int,
    ) -> list[ParsedChunk]:
        """Parse state departure clauses for one state, emitting NCCVol3ParsedChunk.

        Uses the same modification patterns as Vol One. Emitted chunks have
        is_state_schedule=True, state=state_code, modifies_clause=base_clause,
        and additional Vol Three metadata (jurisdiction, varies_clause_id) via
        NCCVol3ParsedChunk.to_metadata().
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

        # Every state schedule opens with a table-of-contents page (1-2 pages for
        # states with many departures, e.g. TAS/VIC) that lists each clause title
        # as a standalone heading-style line with no body — these lines match
        # STATE_CLAUSE_RE/STATE_PART_RE identically to a real heading, and Section/
        # Part lines within the ToC don't otherwise trigger a flush, so contiguous
        # ToC garbage can bleed into a later real clause's body. Skip everything
        # until the first real modification instruction, which always precedes the
        # actual departure content. WA has no modification instructions at all
        # (its schedule only touches Schedule 1/2) — in_toc stays True, correctly
        # producing zero chunks for WA.
        in_toc = True
        # True when current_text_lines was seeded with the heading line itself
        # (STATE_CLAUSE_RE / STATE_PART_RE) rather than starting empty — kept as a
        # second line of defense against any heading-only entry that still slips
        # past the in_toc gate.
        current_seeded_with_heading = False

        def emit_chunk() -> None:
            nonlocal current_text_lines, current_base_clause
            nonlocal current_state_clause_id, current_clause_title, current_mod_type
            nonlocal current_seeded_with_heading

            if not current_text_lines or not current_base_clause:
                current_text_lines.clear()
                return

            # ToC entry: heading-only, no body text accumulated after the seed line.
            if current_seeded_with_heading and len(current_text_lines) <= 1:
                current_text_lines.clear()
                current_mod_type = None
                return

            text = "\n".join(current_text_lines).strip()
            text, _ = self._extract_legacy_ref(text)
            text = self._clean_page_text(text)
            if len(text.strip()) < _MIN_CHUNK_CHARS:
                current_text_lines.clear()
                current_mod_type = None
                return

            prefix = (
                f"[{state_name} variation of PCA clause {current_base_clause}. "
                f"{current_clause_title}. Applies in {state_name} only.]"
            )
            full_text = f"{prefix}\n{text}"

            clause_id = f"{state_code}::{current_base_clause}"
            section = current_base_clause[0] if current_base_clause else ""

            chunks.append(
                NCCVol3ParsedChunk(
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
                    ncc_content_type="",
                    ncc_part="",
                    ncc_section=section,
                    legacy_ref="",
                    state_variations=[],
                    applications_text="",
                    informative_subtype="",
                )
            )
            current_text_lines.clear()
            # Reset mod_type after a successful emit so the next STATE_CLAUSE_RE
            # that is NOT preceded by an instruction line gets "new_clause".
            current_mod_type = None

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

                m = MOD_REPLACE_FULL_RE.match(line_stripped)
                if m:
                    in_toc = False
                    emit_chunk()
                    _capture_sched_bbox("Delete")
                    current_base_clause = m.group(1)
                    current_mod_type = "replace_full"
                    current_state_clause_id = f"{m.group(2)} {m.group(1)}"
                    current_clause_title = ""
                    current_text_lines = []
                    current_seeded_with_heading = False
                    continue

                m = MOD_REPLACE_SUB_RE.match(line_stripped)
                if m:
                    in_toc = False
                    emit_chunk()
                    _capture_sched_bbox("Delete")
                    current_base_clause = m.group(1)
                    current_mod_type = "replace_sub"
                    current_state_clause_id = f"{m.group(2)} {m.group(1)}"
                    current_clause_title = ""
                    current_text_lines = []
                    current_seeded_with_heading = False
                    continue

                m = MOD_INSERT_RE.match(line_stripped)
                if m:
                    in_toc = False
                    emit_chunk()
                    _capture_sched_bbox("Insert")
                    current_state_clause_id = m.group(1)
                    current_base_clause = m.group(2)
                    current_mod_type = "insert"
                    current_clause_title = ""
                    current_text_lines = []
                    current_seeded_with_heading = False
                    continue

                if in_toc:
                    continue

                m = STATE_CLAUSE_RE.match(line_stripped)
                if m and m.group(1) == state_code:
                    emit_chunk()
                    _capture_sched_bbox(state_code)
                    current_base_clause = m.group(2)
                    current_state_clause_id = f"{m.group(1)} {m.group(2)}"
                    current_clause_title = m.group(3)
                    # Preserve mod_type from a preceding instruction line (replace_full /
                    # replace_sub / insert); only default to "new_clause" when no
                    # instruction preceded this heading.
                    if not current_mod_type:
                        current_mod_type = "new_clause"
                    current_text_lines = [line_stripped]
                    current_seeded_with_heading = True
                    continue

                m = STATE_PART_RE.match(line_stripped)
                if m and m.group(1) == state_code:
                    emit_chunk()
                    _capture_sched_bbox(state_code)
                    current_base_clause = f"Part {m.group(2)}"
                    current_state_clause_id = f"{m.group(1)} Part {m.group(2)}"
                    current_clause_title = m.group(3)
                    if not current_mod_type:
                        current_mod_type = "new_clause"
                    current_text_lines = [line_stripped]
                    current_seeded_with_heading = True
                    continue

                m = SECTION_HEADING_RE.match(line_stripped)
                if m:
                    section_title = self._section_title(
                        m.group(1).upper(), m.group(2).strip()
                    )
                    continue

                if current_base_clause:
                    current_text_lines.append(line_stripped)

        emit_chunk()
        return chunks


# ── Validation entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m rag.parsers.ncc_vol3 <path_to_pdf>")
        print("Note: page-range constants may need calibration from PDF survey first.")
        sys.exit(1)

    filepath = Path(sys.argv[1])
    parser = NCCVol3Parser()
    chunks = parser.parse(filepath)

    print(f"\n=== NCC 2022 Volume Three Parser Validation ===")
    print(f"Total chunks: {len(chunks)}")

    o_count = sum(1 for c in chunks if not c.is_table and not getattr(c, 'is_state_schedule', False) and c.clause_id[2:3] == 'O')
    f_count = sum(1 for c in chunks if not c.is_table and not getattr(c, 'is_state_schedule', False) and c.clause_id[2:3] == 'F')
    p_count = sum(1 for c in chunks if not c.is_table and not getattr(c, 'is_state_schedule', False) and c.clause_id[2:3] == 'P')
    d_count = sum(1 for c in chunks if not c.is_table and not getattr(c, 'is_state_schedule', False) and c.clause_id[2:3] == 'D')
    t_count = sum(1 for c in chunks if c.is_table)

    print(f"Objectives (O):            {o_count}")
    print(f"Functional Stmts (F):      {f_count}")
    print(f"Performance Req (P):       {p_count}")
    print(f"Deemed-to-Satisfy (D):     {d_count}")
    print(f"Table chunks:              {t_count}")

    print(f"\n--- Sample: B2D5 (Outlet temperature limits) ---")
    match = [c for c in chunks if c.clause_id == "B2D5"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"is_normative: {match[0].is_normative}")
        meta = match[0].to_metadata()
        print(f"ncc_content_type: {meta.get('ncc_content_type')}")
        print(f"informative_subtype: {meta.get('informative_subtype')}")
        print(f"text preview: {match[0].text[:300]}")
    else:
        print("NOT FOUND")

    print(f"\n--- State schedule counts ---")
    for sc in ["NSW", "SA", "VIC"]:
        n = sum(1 for c in chunks
                if getattr(c, "state", "") == sc
                and getattr(c, "is_state_schedule", False))
        print(f"  {sc}: {n} chunks")

    print(f"\n--- NSW B2D5 state variation ---")
    match = [c for c in chunks
             if getattr(c, 'is_state_schedule', False)
             and getattr(c, 'modifies_clause', '') == 'B2D5'
             and getattr(c, 'state', '') == 'NSW']
    if match:
        print(f"clause_id: {match[0].clause_id}")
        meta = match[0].to_metadata()
        print(f"jurisdiction: {meta.get('jurisdiction')}")
        print(f"varies_clause_id: {meta.get('varies_clause_id')}")
        print(f"modification_type: {match[0].modification_type}")
        print(f"text preview: {match[0].text[:200]}")
    else:
        print("NOT FOUND")
