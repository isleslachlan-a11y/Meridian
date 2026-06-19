"""
Synthetic smoke test for rag/parsers/ncc_vol3.py.

No NCC 2022 Volume Three PDF is needed — this test bypasses _extract_raw_pages()
and feeds hand-built page dicts ({"page_num", "text", "tables"} shape) directly
into _parse_document_structure() and _parse_one_state(). It exercises:

  - NCC clause ID parsing (B2D5, B2O1, B2F3)
  - is_normative derived from type letter (O/F → False, P/D/V/G → True)
  - Legacy [2019: X] ref extraction from body text and heading
  - Explanatory Information block → informative_subtype="explanatory"
  - Notes block → informative_subtype="note"
  - Applications scope block → applications_text populated
  - State departure patterns (Delete B2D5 and insert NSW B2D5 as follows:)
  - NCCVol3ParsedChunk.to_metadata() exports jurisdiction + varies_clause_id
  - Table chunk generation (is_table=True)
  - get_parser_for_document() registry lookup for "ncc_vol3" and "plumbing_code"

Run: ./venv/Scripts/python.exe scripts/_ncc_vol3_smoke_test.py
"""

from __future__ import annotations

from rag.parsers.ncc_vol3 import NCCVol3Parser, NCCVol3ParsedChunk
from rag.parsers import get_parser_for_document


# ── Synthetic page data ───────────────────────────────────────────────────────

MAIN_PAGES = [
    {
        "page_num": 10,
        "text": (
            "Section B  Plumbing\n"
            "\n"
            "Part B2  Heated water services\n"
            "\n"
            "Introduction to this Part\n"
            "This Part sets out the requirements for heated water services.\n"
            "\n"
            "B2O1  Objective [2019: B1O1]\n"
            "The objective of this Part is to provide for the health and safety of "
            "people in or about a building through the supply of heated water at "
            "appropriate temperatures.\n"
            "\n"
            "B2F1  Functional Statement\n"
            "A heated water service must be capable of delivering water at a "
            "temperature that avoids the risk of scalding to occupants.\n"
            "\n"
            "B2P1  Performance Requirement\n"
            "Heated water services must be designed and installed to—\n"
            "(a) prevent the growth of Legionella; and\n"
            "(b) deliver water at a temperature that minimises scalding risk.\n"
        ),
        "tables": [],
    },
    {
        "page_num": 11,
        "text": (
            "B2D5  Outlet temperature control [2019: B2D3]\n"
            "Heated water must be delivered from a heated water service outlet at a "
            "temperature not exceeding 50°C in a Class 2 to 9 building.\n"
            "The outlet temperature must not exceed 45°C for outlets in the following "
            "areas:\n"
            "(a) early childhood centres;\n"
            "(b) healthcare facilities;\n"
            "(c) aged care buildings;\n"
            "(d) areas specifically designed for use by people with disabilities.\n"
            "\n"
            "Explanatory Information\n"
            "These temperature limits are intended to reduce scalding risk. "
            "Thermostatic mixing valves (TMVs) complying with AS 4032.1 are the "
            "typical means of achieving compliance with this clause.\n"
            "See AS/NZS 3500.4 Clause 1.11.1 for the plumbing standard cross-reference.\n"
            "\n"
            "B2D6  Legionella control\n"
            "A heated water service must be capable of maintaining storage "
            "temperature of not less than 60°C.\n"
            "\n"
            "Notes\n"
            "Refer to AIRAH DA09 for guidance on system design and balancing.\n"
        ),
        "tables": [],
    },
    {
        "page_num": 12,
        "text": (
            "B2D8  Cold water storage\n"
            "Applications\n"
            "This clause applies to gravity-fed cold water storage tanks only.\n"
            "A cold water storage tank must be sized for the peak demand of the "
            "building served, calculated in accordance with AS/NZS 3500.1.\n"
            "\n"
            "Table B2D5:  Maximum outlet temperatures\n"
        ),
        "tables": [
            {
                "raw_id": "B2D5",
                "title": "Maximum outlet temperatures",
                "rows": [
                    ["Building type / area", "Max outlet temperature (°C)"],
                    ["Class 2–9 general", "50"],
                    ["Early childhood centres", "45"],
                    ["Healthcare facilities", "45"],
                    ["Aged care buildings", "45"],
                    ["Accessible areas", "45"],
                ],
            }
        ],
    },
]

# Synthetic pdfplumber page objects for state schedule test
class _FakePage:
    """Minimal pdfplumber page stub for _parse_one_state."""
    def __init__(self, text: str):
        self._text = text

    def extract_text(self) -> str:
        return self._text


NSW_STATE_PAGES = [
    _FakePage(
        "New South Wales\n"
        "\n"
        "B2  Heated water services\n"
        "\n"
        "Delete B2D5 and insert NSW B2D5 as follows:\n"
        "\n"
        "NSW B2D5  Outlet temperature control\n"
        "In New South Wales, heated water must be delivered from a heated water "
        "service outlet at a temperature not exceeding 50°C. For residential "
        "Class 1 and 2 buildings, the outlet temperature must not exceed 45°C.\n"
        "\n"
        "Insert subclause NSW B2D5(3) in clause B2D5 as follows:\n"
        "NSW B2D5(3) Where a TMV is installed for compliance with B2D5 in a "
        "Class 2 building, it must comply with AS 4032.3.\n"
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
    parser = NCCVol3Parser()

    # ── 1. Registry lookup ────────────────────────────────────────────────────
    print("\n--- Registry ---")
    p1 = get_parser_for_document("documents/standards/ncc_vol3.pdf")
    _check("ncc_vol3.pdf -> NCCVol3Parser", isinstance(p1, NCCVol3Parser),
           f"got {type(p1).__name__}")

    p2 = get_parser_for_document("documents/standards/plumbing_code_2022.pdf")
    _check("plumbing_code_2022.pdf -> NCCVol3Parser", isinstance(p2, NCCVol3Parser),
           f"got {type(p2).__name__}")

    p3 = get_parser_for_document("documents/standards/ncc_2022_volume_3.pdf")
    # "ncc_2022" key would match Vol One — "ncc_2022_vol3" must come first
    _check("ncc_2022_volume_3.pdf -> not Vol One (Vol Three or None)",
           not isinstance(p3, type(None)) and hasattr(p3, 'DOCUMENT_ID')
           and "Three" in p3.DOCUMENT_ID,
           f"got {type(p3).__name__} document_id={getattr(p3, 'DOCUMENT_ID', '?')}")

    # ── 2. Main body parsing ──────────────────────────────────────────────────
    print("\n--- Main body parsing ---")
    chunks = parser._parse_document_structure(MAIN_PAGES, source_file="test.pdf")

    clause_ids = [c.clause_id for c in chunks]
    _check("B2O1 emitted", "B2O1" in clause_ids, str(clause_ids))
    _check("B2F1 emitted", "B2F1" in clause_ids)
    _check("B2P1 emitted", "B2P1" in clause_ids)
    _check("B2D5 emitted", "B2D5" in clause_ids)
    _check("B2D6 emitted", "B2D6" in clause_ids)
    _check("B2D8 emitted", "B2D8" in clause_ids)

    # ── 3. is_normative from type letter ─────────────────────────────────────
    print("\n--- is_normative ---")
    b2o1 = next((c for c in chunks if c.clause_id == "B2O1"), None)
    b2f1 = next((c for c in chunks if c.clause_id == "B2F1"), None)
    b2p1 = next((c for c in chunks if c.clause_id == "B2P1"), None)
    b2d5 = next((c for c in chunks if c.clause_id == "B2D5"), None)

    _check("B2O1 is_normative=False (Objective)", b2o1 is not None and not b2o1.is_normative)
    _check("B2F1 is_normative=False (Functional)", b2f1 is not None and not b2f1.is_normative)
    _check("B2P1 is_normative=True (Performance)", b2p1 is not None and b2p1.is_normative)
    _check("B2D5 is_normative=True (DTS)", b2d5 is not None and b2d5.is_normative)

    # ── 4. Legacy ref extraction ──────────────────────────────────────────────
    print("\n--- Legacy ref ---")
    _check("B2O1 legacy_ref='B1O1'",
           b2o1 is not None and b2o1.legacy_ref == "B1O1",
           f"got '{getattr(b2o1, 'legacy_ref', '?')}'")
    _check("B2D5 legacy_ref='B2D3'",
           b2d5 is not None and b2d5.legacy_ref == "B2D3",
           f"got '{getattr(b2d5, 'legacy_ref', '?')}'")
    _check("B2D5 text does NOT contain [2019:",
           b2d5 is not None and "[2019:" not in b2d5.text)

    # ── 5. Informative subtype ────────────────────────────────────────────────
    print("\n--- Informative subtype ---")
    _check("B2D5 informative_subtype='explanatory' (has Explanatory Info block)",
           b2d5 is not None and isinstance(b2d5, NCCVol3ParsedChunk)
           and b2d5.informative_subtype == "explanatory",
           f"got '{getattr(b2d5, 'informative_subtype', '?')}'")

    b2d6 = next((c for c in chunks if c.clause_id == "B2D6"), None)
    _check("B2D6 informative_subtype='note' (has Notes block)",
           b2d6 is not None and isinstance(b2d6, NCCVol3ParsedChunk)
           and b2d6.informative_subtype == "note",
           f"got '{getattr(b2d6, 'informative_subtype', '?')}'")

    b2d8 = next((c for c in chunks if c.clause_id == "B2D8"), None)
    _check("B2D8 informative_subtype='applications' (has Applications block)",
           b2d8 is not None and isinstance(b2d8, NCCVol3ParsedChunk)
           and b2d8.informative_subtype == "applications",
           f"got '{getattr(b2d8, 'informative_subtype', '?')}'")

    # ── 6. Explanatory text included in body ──────────────────────────────────
    print("\n--- Explanatory / Notes text in body ---")
    _check("B2D5 body contains 'scalding' (from Explanatory Info block)",
           b2d5 is not None and "scalding" in b2d5.text.lower())
    _check("B2D6 body contains 'AIRAH' (from Notes block)",
           b2d6 is not None and "AIRAH" in b2d6.text)

    # ── 7. Applications text captured ────────────────────────────────────────
    print("\n--- Applications ---")
    _check("B2D8 applications_text populated",
           b2d8 is not None and bool(b2d8.applications_text),
           f"got '{getattr(b2d8, 'applications_text', '')[:60]}'")
    _check("B2D8 applications_text mentions 'gravity-fed'",
           b2d8 is not None and "gravity" in b2d8.applications_text.lower())

    # ── 8. to_metadata() fields ───────────────────────────────────────────────
    print("\n--- to_metadata() ---")
    if b2d5:
        meta = b2d5.to_metadata()
        _check("metadata has 'document_id'", "document_id" in meta)
        _check("metadata has 'informative_subtype'", "informative_subtype" in meta)
        _check("metadata has 'jurisdiction'", "jurisdiction" in meta)
        _check("metadata has 'varies_clause_id'", "varies_clause_id" in meta)
        _check("metadata document_id='NCC 2022 Volume Three'",
               meta.get("document_id") == "NCC 2022 Volume Three",
               f"got '{meta.get('document_id')}'")
        _check("metadata ncc_content_type='Deemed-to-Satisfy'",
               meta.get("ncc_content_type") == "Deemed-to-Satisfy",
               f"got '{meta.get('ncc_content_type')}'")

    # ── 9. Table chunk ────────────────────────────────────────────────────────
    print("\n--- Table chunk ---")
    table_chunks = [c for c in chunks if c.is_table]
    _check("Table B2D5 chunk generated", any(c.table_id == "B2D5" for c in table_chunks),
           f"table_ids={[c.table_id for c in table_chunks]}")
    tbl = next((c for c in table_chunks if c.table_id == "B2D5"), None)
    if tbl:
        _check("Table chunk is NCCVol3ParsedChunk", isinstance(tbl, NCCVol3ParsedChunk))
        _check("Table chunk is_normative=True", tbl.is_normative)
        _check("Table chunk text contains '45'", "45" in tbl.text)

    # ── 10. Part intro chunk ──────────────────────────────────────────────────
    print("\n--- Part intro ---")
    intro = next((c for c in chunks if c.clause_id == "B2::intro"), None)
    _check("B2::intro chunk emitted", intro is not None)
    _check("B2::intro is_normative=False", intro is not None and not intro.is_normative)

    # ── 11. State departure parsing ───────────────────────────────────────────
    print("\n--- State departure (NSW) ---")
    state_chunks = parser._parse_one_state(NSW_STATE_PAGES, "NSW", 219)

    _check("At least one NSW state chunk", len(state_chunks) > 0,
           f"got {len(state_chunks)}")

    nsw_b2d5 = next(
        (c for c in state_chunks
         if getattr(c, 'modifies_clause', '') == 'B2D5'
         and getattr(c, 'state', '') == 'NSW'),
        None,
    )
    _check("NSW B2D5 departure chunk found", nsw_b2d5 is not None)
    if nsw_b2d5:
        _check("NSW B2D5 is_state_schedule=True", nsw_b2d5.is_state_schedule)
        _check("NSW B2D5 modification_type='replace_full'",
               nsw_b2d5.modification_type == "replace_full",
               f"got '{nsw_b2d5.modification_type}'")
        _check("NSW B2D5 clause_id='NSW::B2D5'",
               nsw_b2d5.clause_id == "NSW::B2D5",
               f"got '{nsw_b2d5.clause_id}'")
        _check("NSW B2D5 is NCCVol3ParsedChunk", isinstance(nsw_b2d5, NCCVol3ParsedChunk))
        meta = nsw_b2d5.to_metadata()
        _check("NSW B2D5 metadata jurisdiction='NSW'",
               meta.get("jurisdiction") == "NSW",
               f"got '{meta.get('jurisdiction')}'")
        _check("NSW B2D5 metadata varies_clause_id='B2D5'",
               meta.get("varies_clause_id") == "B2D5",
               f"got '{meta.get('varies_clause_id')}'")
        _check("NSW B2D5 text mentions 'New South Wales'",
               "New South Wales" in nsw_b2d5.text)

    # ── 12. Regex import consistency (shared with Vol One) ────────────────────
    print("\n--- Regex reuse check ---")
    from rag.parsers.ncc_vol1 import NCC_CLAUSE_RE, LEGACY_REF_RE
    _check("B2D5 matches NCC_CLAUSE_RE", bool(NCC_CLAUSE_RE.match("B2D5  Outlet temperature control")))
    _check("[2019: B1O1] matches LEGACY_REF_RE", bool(LEGACY_REF_RE.search("[2019: B1O1]")))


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
