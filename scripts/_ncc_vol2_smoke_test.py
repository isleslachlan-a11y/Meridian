"""
Synthetic smoke test for rag/parsers/ncc_vol2.py.

No NCC 2022 Volume Two PDF is needed — this test bypasses _extract_raw_pages()
and feeds hand-built page dicts ({"page_num", "text", "tables"} shape) directly
into _parse_document_structure() and _parse_one_state(), following the same
pattern as scripts/_ncc_vol3_smoke_test.py. It exercises:

  - Governing-requirement clause parsing (A7G1, A7G2) — shared NCC_CLAUSE_RE
  - is_normative derived from type letter, same convention as Vol One/Three
    (G -> True; O -> False), proving an informative clause IS classified
    is_normative=False (not just "has an informative_subtype")
  - Specification sub-clause parsing (S2C1, S2C7) — Vol Two-specific, with
    ncc_part correctly associating S2C7 with parent Specification 2
  - Cross-match guard: SPEC_CLAUSE_RE never matches a governing-requirement
    heading and NCC_CLAUSE_RE never matches a specification sub-clause heading
  - "No is_normative=True without an identifiable normative form" — an
    invariant check across every parsed chunk
  - Explanatory Information inline colon-subtitle form (Vol Two-specific —
    Volume Three's own-line-only form does not match this)
  - Main-body Schedule heading (Schedule 1 Definitions) -> schedule_id="1"
  - provenance_2019 metadata generalises [2019: ...] / [New for 2022] /
    bare [3.12.0] bracket forms
  - State departure parsing via the existing instruction grammar
    (Delete/insert subclause) AND the Volume Two-specific whole-new-clause
    form ("Insert QLD H1P3 as follows:")
  - get_parser_for_document() registry lookup for "ncc_vol2" and ordering
    against the generic "ncc_2022" key

Run: ./venv/Scripts/python.exe scripts/_ncc_vol2_smoke_test.py
"""

from __future__ import annotations

from rag.parsers.ncc_vol2 import (
    NCCVol2Parser,
    NCCVol2ParsedChunk,
    SPEC_CLAUSE_RE,
    SCHEDULE_HEADING_RE,
    MOD_INSERT_NEW_CLAUSE_RE,
)
from rag.parsers.ncc_vol1 import NCC_CLAUSE_RE
from rag.parsers import get_parser_for_document


# ── Synthetic main-body page data ─────────────────────────────────────────────

MAIN_PAGES = [
    {
        "page_num": 32,
        "text": (
            "Section A  Governing requirements\n"
            "Part A7  United buildings\n"
            "Governing Requirements\n"
            "A7G1  United buildings\n"
            "[New for 2022]\n"
            "Buildings are deemed united when two or more buildings adjoining each "
            "other are connected and used as one building.\n"
            "(1) For A7G1, two or more buildings are taken to be a single building "
            "if they are connected by a fire wall.\n"
            "\n"
            "A7G2  Alterations in a united building\n"
            "[2019: A7.2]\n"
            "Explanatory Information: Alterations\n"
            "Alterations to a united building must not increase the fire hazard to "
            "an unacceptable level for occupants of adjoining buildings.\n"
            "\n"
            "Specification 2  Descriptions of elements referred to in Specification 1\n"
            "S2C1  Scope\n"
            "[2019: Sch. 5: 1]\n"
            "This Specification describes elements referred to in Specification 1.\n"
            "\n"
            "S2C7  Plaster reinforcement\n"
            "[2019: Sch. 5: 7]\n"
            "If plaster used as fire protection on walls is more than 19 mm thick it "
            "must be reinforced with expanded metal lath that has a mass per unit "
            "area of not less than 1.84 kg per square metre.\n"
        ),
        "tables": [],
    },
    {
        "page_num": 76,
        "text": (
            "Section H  Class 1 and 10 buildings\n"
            "Part H1  Structure\n"
            "Objectives\n"
            "H1O1  Objective\n"
            "[3.12.0]\n"
            "The objective of this Part is to safeguard occupants from injury "
            "caused by structural failure.\n"
        ),
        "tables": [],
    },
    {
        "page_num": 157,
        "text": (
            "Schedule 1  Definitions\n"
            "Accessible: Having access for people with a disability as required by "
            "this Code.\n"
            "Backflow prevention device: A mechanical device installed to prevent "
            "backflow of water at the point where a water service is connected to "
            "a fixture or appliance.\n"
        ),
        "tables": [],
    },
]


# ── Synthetic pdfplumber page objects for state schedule test ────────────────

class _FakePage:
    """Minimal pdfplumber page stub for _parse_one_state."""
    def __init__(self, text: str):
        self._text = text

    def extract_text(self) -> str:
        return self._text


QLD_STATE_PAGES = [
    _FakePage(
        "Queensland\n"
        "Section H  Class 1 and 10 buildings\n"
        "Part H1  Structure\n"
        "Delete H1P2 and insert QLD H1P2 as follows:\n"
        "QLD H1P2  Buildings in flood areas\n"
        "This clause has deliberately been left blank. Building work in "
        "designated flood hazard areas is regulated by the Building Act 1975.\n"
        "\n"
        "Insert QLD H1P3 as follows:\n"
        "QLD H1P3  Termite management measures\n"
        "[2019: QLD P2.1.3]\n"
        "The risk of a primary building element in a Class 1 or 10 building "
        "being damaged by subterranean termites must be adequately minimised by "
        "the use of a suitable termite management measure.\n"
    ),
]


# ── Test helpers ──────────────────────────────────────────────────────────────

_passes = 0
_failures = 0


def _check(label: str, condition: bool, detail: str = "") -> None:
    global _passes, _failures
    if condition:
        _passes += 1
        print(f"  PASS  {label}")
    else:
        _failures += 1
        detail_str = f"  ({detail})" if detail else ""
        print(f"  FAIL  {label}{detail_str}")


# ── Run tests ─────────────────────────────────────────────────────────────────

def run_tests():
    parser = NCCVol2Parser()

    # ── 1. Registry lookup ────────────────────────────────────────────────────
    print("\n--- Registry ---")
    p1 = get_parser_for_document("documents/standards/NCC_vol2.pdf")
    _check("NCC_vol2.pdf -> NCCVol2Parser", isinstance(p1, NCCVol2Parser),
           f"got {type(p1).__name__}")

    p2 = get_parser_for_document("documents/standards/ncc_2022_volume_2.pdf")
    # "ncc_2022" key would match Vol One — "ncc_2022_volume_2" must come first
    _check("ncc_2022_volume_2.pdf -> Vol Two (not Vol One)",
           isinstance(p2, NCCVol2Parser),
           f"got {type(p2).__name__}")

    p3 = get_parser_for_document("documents/standards/ncc_2022_generic.pdf")
    _check("unrelated ncc_2022 filename still resolves to Vol One",
           p3 is not None and "One" in getattr(p3, "DOCUMENT_ID", ""),
           f"got {type(p3).__name__} document_id={getattr(p3, 'DOCUMENT_ID', '?')}")

    # ── 2. Cross-match guard (regex level, no parsing needed) ────────────────
    print("\n--- Cross-match guard ---")
    _check("NCC_CLAUSE_RE does NOT match a spec sub-clause heading (S2C7)",
           NCC_CLAUSE_RE.match("S2C7  Plaster reinforcement") is None)
    _check("SPEC_CLAUSE_RE does NOT match a governing-requirement heading (A7G1)",
           SPEC_CLAUSE_RE.match("A7G1  United buildings") is None)
    _check("NCC_CLAUSE_RE matches the governing-requirement heading itself",
           NCC_CLAUSE_RE.match("A7G1  United buildings") is not None)
    _check("SPEC_CLAUSE_RE matches the spec sub-clause heading itself",
           SPEC_CLAUSE_RE.match("S2C7  Plaster reinforcement") is not None)
    _check("SCHEDULE_HEADING_RE matches 'Schedule 1  Definitions'",
           SCHEDULE_HEADING_RE.match("Schedule 1  Definitions") is not None)
    _check("SCHEDULE_HEADING_RE does NOT match a governing-requirement heading",
           SCHEDULE_HEADING_RE.match("A7G1  United buildings") is None)

    # ── 3. Main body parsing ──────────────────────────────────────────────────
    print("\n--- Main body parsing ---")
    chunks = parser._parse_document_structure(MAIN_PAGES, source_file="test.pdf")

    clause_ids = [c.clause_id for c in chunks]
    _check("A7G1 emitted", "A7G1" in clause_ids, str(clause_ids))
    _check("A7G2 emitted", "A7G2" in clause_ids)
    _check("H1O1 emitted", "H1O1" in clause_ids)
    _check("S2C1 emitted", "S2C1" in clause_ids)
    _check("S2C7 emitted", "S2C7" in clause_ids)
    _check("Schedule1::main emitted", "Schedule1::main" in clause_ids)

    a7g1 = next((c for c in chunks if c.clause_id == "A7G1"), None)
    a7g2 = next((c for c in chunks if c.clause_id == "A7G2"), None)
    h1o1 = next((c for c in chunks if c.clause_id == "H1O1"), None)
    s2c1 = next((c for c in chunks if c.clause_id == "S2C1"), None)
    s2c7 = next((c for c in chunks if c.clause_id == "S2C7"), None)
    sched1 = next((c for c in chunks if c.clause_id == "Schedule1::main"), None)

    # ── 4. Governing-requirement clause: normative, has heading ──────────────
    print("\n--- Governing-requirement clause (A7G1) ---")
    _check("A7G1 is_normative=True", a7g1 is not None and a7g1.is_normative)
    _check("A7G1 clause_title='United buildings'",
           a7g1 is not None and a7g1.clause_title == "United buildings",
           f"got '{getattr(a7g1, 'clause_title', '?')}'")
    _check("A7G1 provenance_2019='New for 2022'",
           a7g1 is not None and a7g1.to_metadata().get("provenance_2019") == "New for 2022",
           f"got '{a7g1.to_metadata().get('provenance_2019') if a7g1 else '?'}'")

    # ── 5. Specification sub-clause: normative, associated with parent spec ──
    print("\n--- Specification sub-clause (S2C7) ---")
    _check("S2C7 is_normative=True", s2c7 is not None and s2c7.is_normative)
    _check("S2C7 clause_title='Plaster reinforcement'",
           s2c7 is not None and s2c7.clause_title == "Plaster reinforcement",
           f"got '{getattr(s2c7, 'clause_title', '?')}'")
    _check("S2C7 ncc_part='S2' (associated with parent Specification 2)",
           s2c7 is not None and s2c7.ncc_part == "S2",
           f"got '{getattr(s2c7, 'ncc_part', '?')}'")
    _check("S2C1 ncc_part='S2' (same parent specification)",
           s2c1 is not None and s2c1.ncc_part == "S2",
           f"got '{getattr(s2c1, 'ncc_part', '?')}'")
    # Unlike Vol One/Three's LEGACY_REF_RE (which strips the "2019:" label,
    # keeping only the bare legacy clause number), Vol Two's generalised
    # _extract_legacy_ref keeps the full bracket content verbatim — this is
    # the only one of the three provenance forms that has a label to strip,
    # and "New for 2022" / bare "[3.12.0]" have nothing analogous to strip,
    # so keeping all three forms' raw content is the more consistent design.
    _check("S2C7 provenance_2019='2019: Sch. 5: 7' (full bracket content kept)",
           s2c7 is not None and s2c7.to_metadata().get("provenance_2019") == "2019: Sch. 5: 7",
           f"got '{s2c7.to_metadata().get('provenance_2019') if s2c7 else '?'}'")

    # ── 6. Informative clause: is_normative=False (not just a subtype tag) ───
    print("\n--- Informative clause (H1O1 Objective) ---")
    _check("H1O1 is_normative=False", h1o1 is not None and not h1o1.is_normative)
    _check("H1O1 provenance_2019='3.12.0' (bare bracket form, no '2019:' prefix)",
           h1o1 is not None and h1o1.to_metadata().get("provenance_2019") == "3.12.0",
           f"got '{h1o1.to_metadata().get('provenance_2019') if h1o1 else '?'}'")

    # ── 7. Explanatory Information inline colon-subtitle form ────────────────
    print("\n--- Explanatory Information (inline colon-subtitle form) ---")
    _check("A7G2 informative_subtype='explanatory'",
           a7g2 is not None and isinstance(a7g2, NCCVol2ParsedChunk)
           and a7g2.informative_subtype == "explanatory",
           f"got '{getattr(a7g2, 'informative_subtype', '?')}'")
    _check("A7G2 is_normative=True even though it has an explanatory sub-block "
           "(type letter G still governs; subtype is an annotation, not an override)",
           a7g2 is not None and a7g2.is_normative)
    _check("A7G2 body contains 'fire hazard' (explanatory text retained)",
           a7g2 is not None and "fire hazard" in a7g2.text.lower())

    # ── 8. Main-body Schedule heading ─────────────────────────────────────────
    print("\n--- Main-body Schedule (Schedule 1 Definitions) ---")
    _check("Schedule1::main schedule_id='1'",
           sched1 is not None and isinstance(sched1, NCCVol2ParsedChunk)
           and sched1.schedule_id == "1",
           f"got '{getattr(sched1, 'schedule_id', '?')}'")
    _check("Schedule1::main is_normative=True",
           sched1 is not None and sched1.is_normative)
    _check("Schedule1::main body contains 'Backflow prevention device'",
           sched1 is not None and "Backflow prevention device" in sched1.text)
    _check("Schedule1::main metadata has 'schedule_id' key",
           sched1 is not None and "schedule_id" in sched1.to_metadata())

    # ── 9. Invariant: no is_normative=True without an identifiable normative form ──
    print("\n--- Normativity invariant (across all parsed chunks) ---")
    bad = []
    for c in chunks:
        if not c.is_normative:
            continue
        is_governing = bool(NCC_CLAUSE_RE.match(f"{c.clause_id}  x")) and c.clause_id[2:3] in ("P", "D", "V", "G")
        is_spec_clause = bool(SPEC_CLAUSE_RE.match(f"{c.clause_id}  x"))
        is_schedule = bool(c.clause_id.startswith("Schedule") and "::main" in c.clause_id)
        is_table = c.is_table
        if not (is_governing or is_spec_clause or is_schedule or is_table):
            bad.append(c.clause_id)
    _check("Every is_normative=True chunk has an identifiable normative form",
           not bad, f"unidentified: {bad}")

    # ── 10. State departure parsing (QLD) — existing + new instruction forms ──
    print("\n--- State departure (QLD) ---")
    state_chunks = parser._parse_one_state(QLD_STATE_PAGES, "QLD", 248)

    _check("At least two QLD state chunks (H1P2 replace + H1P3 new-clause)",
           len(state_chunks) >= 2, f"got {len(state_chunks)}")

    qld_h1p2 = next(
        (c for c in state_chunks if getattr(c, "modifies_clause", "") == "H1P2"), None
    )
    qld_h1p3 = next(
        (c for c in state_chunks if getattr(c, "modifies_clause", "") == "H1P3"), None
    )

    _check("QLD H1P2 departure chunk found (replace_full form)", qld_h1p2 is not None)
    if qld_h1p2:
        _check("QLD H1P2 modification_type='replace_full'",
               qld_h1p2.modification_type == "replace_full",
               f"got '{qld_h1p2.modification_type}'")

    _check("QLD H1P3 departure chunk found (Vol Two new-clause-insert form)",
           qld_h1p3 is not None)
    if qld_h1p3:
        _check("QLD H1P3 is_state_schedule=True", qld_h1p3.is_state_schedule)
        _check("QLD H1P3 modification_type='new_clause'",
               qld_h1p3.modification_type == "new_clause",
               f"got '{qld_h1p3.modification_type}'")
        _check("QLD H1P3 clause_id='QLD::H1P3'",
               qld_h1p3.clause_id == "QLD::H1P3",
               f"got '{qld_h1p3.clause_id}'")
        _check("QLD H1P3 is NCCVol2ParsedChunk", isinstance(qld_h1p3, NCCVol2ParsedChunk))
        meta = qld_h1p3.to_metadata()
        _check("QLD H1P3 metadata jurisdiction='QLD'",
               meta.get("jurisdiction") == "QLD",
               f"got '{meta.get('jurisdiction')}'")
        _check("QLD H1P3 metadata varies_clause_id='H1P3'",
               meta.get("varies_clause_id") == "H1P3",
               f"got '{meta.get('varies_clause_id')}'")
        _check("QLD H1P3 text mentions 'Queensland'",
               "Queensland" in qld_h1p3.text)
        _check("QLD H1P3 text mentions 'termite' (body retained)",
               "termite" in qld_h1p3.text.lower())

    _check("MOD_INSERT_NEW_CLAUSE_RE matches 'Insert QLD H1P3 as follows:'",
           MOD_INSERT_NEW_CLAUSE_RE.match("Insert QLD H1P3 as follows:") is not None)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    run_tests()

    print(f"\n{'='*50}")
    total = _passes + _failures
    print(f"Results: {_passes}/{total} passed")
    if _failures:
        print(f"FAILED: {_failures} test(s) — review output above.")
        raise SystemExit(1)
    else:
        print("All tests passed.")
