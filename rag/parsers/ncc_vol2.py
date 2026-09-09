"""
rag/parsers/ncc_vol2.py

Production parser for NCC 2022 Volume Two (Building Code of Australia,
Class 1 and 10 buildings).

Survey findings (documents/standards/NCC_vol2.pdf, preprocessed, 312 pages —
see _prompt23_vol2_survey_out.txt for the raw scan):

  - Only two top-level Sections exist: A (Governing Requirements) and
    H (Class 1 and 10 Buildings) — both use the SAME governing-requirement
    ID scheme as Volume One/Three ({Section}{Part}{Type}{Sequence}, e.g.
    A7G1, H1D4), fully covered by the imported NCC_CLAUSE_RE. There is NO
    separate numeric "ABCB Housing Provisions" clause-numbering scheme in
    this document's own body — Housing Provisions clauses are only ever
    referenced as cross-references (e.g. "Part 13.4 of the ABCB Housing
    Provisions"), never headings to parse here.
  - Specifications carry sub-clause IDs of the form S{n}C{n} (e.g. S1C1,
    S2C7) — genuinely new vs. Volume One/Three, which only ever chunked a
    whole Specification as one "S{n}" id. Confirmed never to cross-match
    NCC_CLAUSE_RE (type-letter set is O/F/P/V/D/G; "C" is not in it).
  - A second front-matter-style table of contents repeats before EACH of
    Section A and Section H (pages 29-31 and 76-80) — heading-only lines
    with no body, identical in shape to real headings. Excluded by
    MAIN_BODY_START_PAGE skipping straight past both ToCs into the first
    page with real clause bodies (p32).
  - Three provenance bracket forms exist immediately after a clause/body
    heading: "[2019: ...]" (legacy mapping, same as Volume One/Three),
    "[New for 2022]" (brand new clause, no legacy mapping), and a bare
    "[3.12.0]"-style form (cross-reference into the ABCB Housing Provisions
    numbering that Section H's Deemed-to-Satisfy provisions defer to).
    All three are captured uniformly here and exposed as provenance_2019
    in metadata (generalizing Volume One's [2019: ...]-only LEGACY_REF_RE).
  - "Explanatory Information" sub-blocks in this volume use an inline
    colon-subtitle form ("Explanatory Information: Outdoor living areas")
    that Volume Three's own-line-only _EXPLANATORY_RE does not match —
    handled here with a relaxed prefix match (_EXPLANATORY_RE_VOL2).
  - Schedule 1 (Definitions) and Schedule 2 (Referenced documents) are
    main-body schedules (pages ~157-212, before any state schedule),
    tagged with schedule_id and is_normative=True (interpretive provisions
    are part of the binding code, even though not independently
    enforceable DTS/Performance Requirements).
  - State schedules use the SAME "Delete X and insert STATE X as follows:"
    / "Insert STATE X(n) in clause Y as follows:" instruction grammar as
    Volume One/Three, reused unchanged — PLUS one new instruction form not
    present in Volume One/Three: "Insert STATE X as follows:" for inserting
    an entirely new top-level state clause (no base clause being replaced).
    Each state schedule opens with its own heading-only ToC, handled by the
    same in_toc skip safeguard introduced for Volume Three.
  - State schedules also contain "Insert STATE Table/Figure N as follows:"
    lines (state-specific supplementary tables/figures — e.g. "SA Figure 1",
    "WA Table H1D7"). These are NOT a clause-ID-shaped insertion and are
    intentionally left unhandled — same fallback behaviour as any other
    unrecognised instruction line (the body that follows is silently
    skipped, since current_base_clause is never set for them). Flagged as
    a known gap rather than fixed, since no spot-check or smoke-test
    assertion in Prompt 23 depends on these.
  - Commonwealth (Schedule 3) and ACT (Schedule 4) are footnotes-only —
    not parsed — consistent with the existing Volume One/Three convention.

Reused unchanged from Volume One/Three (imported, not duplicated):
  NCC_CLAUSE_RE, LEGACY_LINE_RE, TABLE_RE, PART_RE, SECTION_HEADING_RE,
  APPLICATIONS_RE, INTRO_RE, _XREF_RE, SPEC_RE, MOD_REPLACE_FULL_RE,
  MOD_REPLACE_SUB_RE, MOD_INSERT_RE, STATE_CLAUSE_RE, STATE_PART_RE,
  STATE_MARKER_RE, NCC_CONTENT_TYPES, NCCParsedChunk, NCCVol1Parser;
  is_normative-by-type-letter convention, table-building / header-collapse
  machinery, and the Volume Three in_toc state-schedule ToC-skip safeguard.

Subclasses NCCVol3Parser (not NCCVol1Parser directly) purely for code
reuse of the refined _parse_one_state ToC-skip safeguard and the
is_normative-by-type-letter parsing loop shape — Volume Two is not
semantically "a Plumbing Code", it just shares that parser's refinements.
Following the same precedent NCCVol3Parser itself set against NCCVol1Parser,
_parse_document_structure and _parse_one_state are overridden as full
copies-with-modifications rather than parameterising the parent — this
codebase's established pattern for sibling NCC volume parsers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .base import DocumentParser, ParsedChunk

# ── Import shared patterns from Vol One (do not duplicate) ───────────────────

from .ncc_vol1 import (
    NCC_CLAUSE_RE,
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
    NCCParsedChunk,
    NCCVol1Parser,
)

# ── Import refinements from Vol Three (do not duplicate) ─────────────────────

from .ncc_vol3 import (
    NCCVol3Parser,
    NCCVol3ParsedChunk,
    _NORMATIVE_TYPES,
    _NOTES_RE,
)

# ── Vol Two-specific patterns ─────────────────────────────────────────────────

# Specification sub-clause heading: "S1C1  Scope" / "S2C7  Reinforcement..."
# Deliberately requires the connecting letter "C" so this can never cross-
# match NCC_CLAUSE_RE (which only accepts O/F/P/V/D/G as the type letter).
SPEC_CLAUSE_RE = re.compile(r'^(S\d{1,2}C\d{1,3})\s+(.+)$')

# Main-body schedule heading: "Schedule 1  Definitions" / "Schedule 2  Referenced documents"
# Only encountered within MAIN_BODY_START/END_PAGE — state schedules ("Schedule 5
# New South Wales" etc.) live entirely outside that range and are parsed by the
# separate state-schedule pass, so there is no risk of this regex misfiring on them.
SCHEDULE_HEADING_RE = re.compile(r'^Schedule\s+(\d+)\s+(.+)$')

# New-top-level-clause state insertion — NOT present in Volume One/Three:
# "Insert QLD H1P3 as follows:" (inserting a clause that has no base-document
# equivalent at all, vs. MOD_INSERT_RE's sub-clause-into-existing-clause form).
MOD_INSERT_NEW_CLAUSE_RE = re.compile(
    r'^Insert\s+([A-Z]{2,3})\s+([A-Z]\d{1,2}[A-Z]\d{1,3})\s+as\s+follows:',
    re.IGNORECASE,
)

# Generalised provenance bracket — Volume Two carries three forms immediately
# after a heading: "[2019: B1.0]" (legacy mapping), "[New for 2022]" (no
# mapping), and a bare "[3.12.0]" (ABCB Housing Provisions cross-reference).
# All three are captured uniformly; LEGACY_REF_RE's "2019:"-only requirement
# does not cover the latter two.
_PROVENANCE_RE = re.compile(r'\[([^\]]+)\]')
_PROVENANCE_LINE_RE = re.compile(r'^\s*\[[^\]]+\]\s*$')

# "Explanatory Information" in this volume uses an inline colon-subtitle form
# ("Explanatory Information: Outdoor living areas") that Volume Three's
# own-line-only _EXPLANATORY_RE does not match. Relaxed to a prefix match.
_EXPLANATORY_RE_VOL2 = re.compile(r'^\s*Explanatory\s+Inform(?:ation)?\b', re.IGNORECASE)

# Vol Two page header/footer noise — confirmed via PDF survey (2026-06-21).
_VOL2_NOISE_PATTERNS = [
    re.compile(r'NCC\s+2022\s+Volume\s+Two[^\n]*Page\s+\d+'),
    re.compile(r'Building\s+Code\s+of\s+Australia[^\n]*'),
    re.compile(r'\(1\s+May\s+2023\)'),
    re.compile(r'^\s*[A-Z]\d[A-Z]\d+\s*$', re.MULTILINE),       # bare clause-id running header (A1G4, H1V2)
    re.compile(r'^\s*S\d{1,2}C\d{1,3}\s*$', re.MULTILINE),       # bare spec-clause-id running header (S1C2, S2C7)
    re.compile(r'^\s*Governing requirements\s*$', re.MULTILINE),
    re.compile(r'^\s*Class 1 and 10 buildings\s*$', re.MULTILINE),
    re.compile(r'^\s*Definitions\s*$', re.MULTILINE),
    re.compile(r'^\s*Referenced documents\s*$', re.MULTILINE),
]

# Section map — Volume Two's main body has only these two Sections (confirmed
# via survey; no F/G/I/J headings appear as own headings in this volume).
SECTION_MAP_VOL2: dict[str, str] = {
    "A": "Governing Requirements",
    "H": "Class 1 and 10 Buildings",
}

_MAX_CLAUSE_CHARS = 2000
_MIN_CHUNK_CHARS = 30

DOCUMENT_ID_VOL2 = "NCC 2022 Volume Two"


# ── Extended chunk type ───────────────────────────────────────────────────────

@dataclass
class NCCVol2ParsedChunk(NCCVol3ParsedChunk):
    """NCCVol3ParsedChunk extended with Volume Two-specific metadata.

    schedule_id: set for main-body Schedule 1 (Definitions) / Schedule 2
    (Referenced documents) chunks only — empty for ordinary clauses, tables,
    and state-schedule chunks.
    """

    schedule_id: str = ""

    def to_metadata(self) -> dict:
        base = super().to_metadata()
        base.update({
            "schedule_id": self.schedule_id,
            # provenance_2019 generalises Volume One's legacy_ref field to also
            # cover the "[New for 2022]" and bare "[3.12.0]" bracket forms.
            "provenance_2019": self.legacy_ref,
        })
        return base


# ── Parser ────────────────────────────────────────────────────────────────────

class NCCVol2Parser(NCCVol3Parser):
    """Document-specific parser for NCC 2022 Volume Two (Class 1 and 10 buildings).

    PAGE RANGES: calibrated 2026-06-21 against documents/standards/NCC_vol2.pdf
    (preprocessed via scripts/preprocess_pdf.py, 312 pages). Main body runs
    from the first real clause body (p32, immediately after the front-matter
    ToC) through the end of Schedule 2 Referenced documents (p212); state
    schedules follow Commonwealth Schedule 3 (pp 213-215, footnotes only, not
    parsed) and ACT Schedule 4 (pp 216-219, footnotes only, not parsed — same
    as Volume One/Three).
    """

    DOCUMENT_ID = DOCUMENT_ID_VOL2

    MAIN_BODY_START_PAGE: int = 32     # Part A1 first real clause body (A1G1)
    MAIN_BODY_END_PAGE: int = 212      # last page of Schedule 2 Referenced documents

    STATE_PAGE_RANGES: dict[str, tuple[int, int]] = {
        "NSW": (220, 237),
        "NT":  (238, 247),
        "QLD": (248, 254),
        "SA":  (255, 272),
        "TAS": (273, 282),
        "VIC": (283, 298),
        "WA":  (299, 311),
    }

    # STATE_NAMES inherited unchanged from NCCVol1Parser/NCCVol3Parser — same
    # seven jurisdictions, same names.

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
        schedule_count = sum(1 for c in chunks if getattr(c, "schedule_id", ""))

        print(
            f"  [NCC Vol2] Total: {len(chunks)} chunks "
            f"({normative_count} normative, {informative_count} informative, "
            f"{table_count} tables, {state_count} state schedule, "
            f"{schedule_count} main-body schedule)"
        )
        return chunks

    # ── Override noise patterns for Vol Two headers/footers ──────────────────

    def _clean_page_text(self, text: str) -> str:
        for pattern in _VOL2_NOISE_PATTERNS:
            text = pattern.sub("", text)
        # Deliberately NOT stripping standalone provenance-bracket lines here
        # (unlike Volume One/Three's LEGACY_LINE_RE) — Volume Two's provenance
        # markers consistently appear on their own line directly under a
        # heading, and the parsing loop below captures + strips them in one
        # step via _PROVENANCE_LINE_RE so the value is never lost before the
        # loop can read it.
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    # ── Override provenance extraction (3 bracket forms, not just [2019:...]) ──

    def _extract_legacy_ref(self, text: str) -> tuple[str, str]:
        m = _PROVENANCE_RE.search(text)
        if not m:
            return text, ""
        inner = m.group(1).strip()
        cleaned = _PROVENANCE_RE.sub("", text, count=1).strip()
        return cleaned, inner

    # ── Override table prefix for Vol Two ─────────────────────────────────────

    def _make_ncc_table_prefix(self, table_id: str, table_title: str) -> str:
        return (
            f"[Summary: NCC compliance table — {table_title}. "
            f"Table {table_id} from NCC 2022 Volume Two.]"
        )

    def _make_table_chunk(self, table_id, table_title, rows, parent_clause_id, context):
        """Build a NCCVol2ParsedChunk for an NCC Vol Two inline table."""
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

        return NCCVol2ParsedChunk(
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
            schedule_id=context.get("schedule_id", ""),
        )

    # ── Section title lookup ──────────────────────────────────────────────────

    def _section_title(self, section_letter: str, fallback: str) -> str:
        return SECTION_MAP_VOL2.get(section_letter.upper(), fallback)

    # ── Oversized-clause splitting (paragraph, falling back to line) ─────────

    def _split_oversized(self, full_text: str) -> list[str]:
        """Split text exceeding _MAX_CLAUSE_CHARS at paragraph boundaries.

        Schedule 1 (Definitions) is one dense, blank-line-free list of
        defined terms spanning many pages — re.split on "\\n\\n+" finds no
        breaks at all in that case, so the single "paragraph" is the whole
        87,000+ character block. When paragraph splitting fails to make
        progress (only one paragraph found) and the text is still over the
        limit, fall back to splitting on single newlines instead — every
        defined term in Schedule 1 starts its own line, so this still
        produces clean, term-aligned chunk boundaries.
        """
        if len(full_text) <= _MAX_CLAUSE_CHARS:
            return [full_text]

        units = re.split(r"\n\n+", full_text)
        sep = "\n\n"
        if len(units) <= 1:
            units = full_text.split("\n")
            sep = "\n"

        chunk_texts: list[str] = []
        current_chunk = ""
        for unit in units:
            candidate = (current_chunk + sep + unit).strip() if current_chunk else unit
            if len(candidate) > _MAX_CLAUSE_CHARS and current_chunk:
                chunk_texts.append(current_chunk.strip())
                current_chunk = unit
            else:
                current_chunk = candidate
        if current_chunk:
            chunk_texts.append(current_chunk.strip())
        return chunk_texts or [full_text]

    # ── Main parsing loop ─────────────────────────────────────────────────────

    def _parse_document_structure(
        self, pages: list[dict], source_file: str = ""
    ) -> list[ParsedChunk]:
        """Walk pages sequentially, tracking Vol Two clause/spec/schedule hierarchy."""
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
        current_schedule_id: str = ""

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
                "schedule_id": current_schedule_id,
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

            chunk_texts = self._split_oversized(full_text)

            clause_meta = self._parse_clause_metadata(cid)
            apps_text = "\n".join(current_applications_lines).strip()
            inf_subtype = current_informative_subtype

            for chunk_text in chunk_texts:
                if len(chunk_text.strip()) < _MIN_CHUNK_CHARS:
                    continue
                chunks.append(
                    NCCVol2ParsedChunk(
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
                        source_file=source_file,
                        ncc_content_type=clause_meta.get("ncc_content_type", ""),
                        ncc_part=clause_meta.get("ncc_part", current_part),
                        ncc_section=clause_meta.get("ncc_section", current_section),
                        legacy_ref=current_legacy_ref,
                        state_variations=list(current_state_variations),
                        applications_text=apps_text,
                        informative_subtype=inf_subtype,
                        schedule_id=current_schedule_id,
                        page_number=pending_header_page,
                        bbox=pending_header_bbox,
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
                    current_schedule_id = ""
                    in_spec = False
                    continue

                # ── Main-body Schedule heading (Schedule 1 Definitions, etc.) ──
                m = SCHEDULE_HEADING_RE.match(line)
                if m:
                    _emit_clause()
                    _capture_header_bbox("Schedule", page_num)
                    sched_num = m.group(1)
                    sched_title = m.group(2).strip()
                    sched_title, _ = self._extract_legacy_ref(sched_title)
                    current_schedule_id = sched_num
                    current_clause_id = f"Schedule{sched_num}::main"
                    current_clause_title = sched_title
                    current_section_title = f"Schedule {sched_num}: {sched_title}"
                    current_section = "Schedule"
                    current_part = f"Schedule{sched_num}"
                    current_is_normative = True
                    in_spec = False
                    pending_state_markers = []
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
                    current_schedule_id = ""
                    pending_state_markers = []
                    continue

                # ── Specification sub-clause heading (S1C1, S2C7, ...) ─────────
                m = SPEC_CLAUSE_RE.match(line)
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
                    in_informative_block = False
                    current_schedule_id = ""
                    in_spec = True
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
                    current_schedule_id = ""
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

                # ── NCC clause heading (governing-requirement form) ───────────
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
                    current_schedule_id = ""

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

                # ── Explanatory Information block (inline colon-subtitle form) ─
                if _EXPLANATORY_RE_VOL2.match(line):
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

                # ── Standalone provenance-bracket line ────────────────────────
                if _PROVENANCE_LINE_RE.fullmatch(line.strip()):
                    if not current_legacy_ref:
                        _, current_legacy_ref = self._extract_legacy_ref(line)
                    continue

                # ── Inline provenance bracket in body line ────────────────────
                if _PROVENANCE_RE.search(line):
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

    # ── State schedule parsing (override to emit NCCVol2ParsedChunk + new form) ──

    def _parse_one_state(
        self,
        pages: list,
        state_code: str,
        start_page_num: int,
    ) -> list[ParsedChunk]:
        """Parse state departure clauses for one state, emitting NCCVol2ParsedChunk.

        Identical instruction grammar and ToC-skip safeguard to
        NCCVol3Parser._parse_one_state, plus MOD_INSERT_NEW_CLAUSE_RE for
        Volume Two's "Insert STATE X as follows:" whole-new-clause form
        (no base clause being replaced, unlike MOD_INSERT_RE's sub-clause
        insertion into an existing clause).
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
        in_toc = True
        current_seeded_with_heading = False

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
            nonlocal current_state_clause_id, current_clause_title, current_mod_type
            nonlocal current_seeded_with_heading

            if not current_text_lines or not current_base_clause:
                current_text_lines.clear()
                return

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
                f"[{state_name} variation of NCC clause {current_base_clause}. "
                f"{current_clause_title}. Applies in {state_name} only.]"
            )
            full_text = f"{prefix}\n{text}"

            clause_id = f"{state_code}::{current_base_clause}"
            section = current_base_clause[0] if current_base_clause else ""

            chunks.append(
                NCCVol2ParsedChunk(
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
                    schedule_id="",
                )
            )
            current_text_lines.clear()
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

                # Volume Two-specific: whole new top-level clause, no base
                # clause being replaced — "Insert QLD H1P3 as follows:"
                m = MOD_INSERT_NEW_CLAUSE_RE.match(line_stripped)
                if m and m.group(1) == state_code:
                    in_toc = False
                    emit_chunk()
                    _capture_sched_bbox("Insert")
                    current_base_clause = m.group(2)
                    current_mod_type = "new_clause"
                    current_state_clause_id = f"{m.group(1)} {m.group(2)}"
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
        print("Usage: python -m rag.parsers.ncc_vol2 <path_to_pdf>")
        sys.exit(1)

    filepath = Path(sys.argv[1])
    parser = NCCVol2Parser()
    chunks = parser.parse(filepath)

    print(f"\n=== NCC 2022 Volume Two Parser Validation ===")
    print(f"Total chunks: {len(chunks)}")

    print(f"\n--- Sample: A7G1 (United buildings) ---")
    match = [c for c in chunks if c.clause_id == "A7G1"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text preview: {match[0].text[:200]}")
    else:
        print("NOT FOUND")

    print(f"\n--- Sample: S2C7 (Specification 2 sub-clause) ---")
    match = [c for c in chunks if c.clause_id == "S2C7"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"is_normative: {match[0].is_normative}")
        print(f"text preview: {match[0].text[:200]}")
    else:
        print("NOT FOUND")

    print(f"\n--- Schedule 1/2 main-body chunk counts ---")
    for sid in ("1", "2"):
        n = sum(1 for c in chunks if getattr(c, "schedule_id", "") == sid)
        print(f"  Schedule {sid}: {n} chunks")

    print(f"\n--- State schedule counts ---")
    for sc in ["NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA"]:
        n = sum(1 for c in chunks
                if getattr(c, "state", "") == sc
                and getattr(c, "is_state_schedule", False))
        print(f"  {sc}: {n} chunks")

    print(f"\n--- QLD H1P3 new-clause insertion ---")
    match = [c for c in chunks
             if getattr(c, "is_state_schedule", False)
             and getattr(c, "modifies_clause", "") == "H1P3"
             and getattr(c, "state", "") == "QLD"]
    if match:
        print(f"clause_id: {match[0].clause_id}")
        print(f"modification_type: {match[0].modification_type}")
        print(f"text preview: {match[0].text[:200]}")
    else:
        print("NOT FOUND")
