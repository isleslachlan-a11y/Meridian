"""
Synthetic smoke test for rag/parsers/as3500.py.

No AS/NZS 3500 source PDFs exist in documents/standards/ yet, so this test
bypasses _extract_raw_pages() and feeds hand-built page dicts (matching the
{"page_num", "text", "tables"} shape) directly into _find_body_start() and
_parse_document_structure(). It exercises:
  - front matter skipping (_find_body_start)
  - SECTION / CLAUSE_RE hierarchy (incl. 4-level clause)
  - optional commentary clause (C-prefixed)
  - multi-page table accumulation + (continued)
  - dynamic appendix normative/informative detection (inline + following-line)
  - appendix paragraph clause_id format "A::A.1"
  - cross-reference extraction
  - joint AU/NZ content passthrough

Run: ./venv/Scripts/python.exe scripts/_as3500_smoke_test.py
"""

from rag.parsers.as3500 import AS3500Parser

FRONT_MATTER_PAGES = [
    {
        "page_num": 1,
        "text": "AS/NZS 3500.1:2021\n\nPREFACE\nThis Standard was prepared by Joint Committee...\ni",
        "tables": [],
    },
    {
        "page_num": 2,
        "text": "CONTENTS\nSECTION 1 SCOPE AND GENERAL ... 5\nSECTION 3 PIPE SIZING ... 20\nii",
        "tables": [],
    },
]

BODY_PAGES = [
    {
        "page_num": 3,
        "text": (
            "SECTION 1 SCOPE AND GENERAL\n"
            "\n"
            "1.1  SCOPE\n"
            "This Standard sets out requirements for water services in and "
            "adjacent to buildings. See Clause 1.2 for referenced documents "
            "and refer to Appendix A for worked examples.\n"
            "\n"
            "1.2  REFERENCED DOCUMENTS\n"
            "This Standard refers to the documents listed in Appendix B.\n"
            "In New Zealand, additional requirements of NZS 4452 also apply.\n"
            "\n"
            "C1.2  Referenced documents\n"
            "This commentary clause explains why the referenced documents in "
            "Clause 1.2 were selected and provides background on alignment "
            "with NZS 4452 for New Zealand projects.\n"
        ),
        "tables": [],
    },
    {
        "page_num": 4,
        "text": (
            "SECTION 3 PIPE SIZING\n"
            "\n"
            "3.4  VELOCITY AND PRESSURE LIMITATIONS\n"
            "This Clause sets out velocity and pressure limitations for "
            "cold and heated water piping systems.\n"
            "\n"
            "3.4.3  Velocity limitations\n"
            "The velocity in any pipe shall not exceed 3.0 m/s under maximum "
            "demand conditions, determined in accordance with Table 3.1 and "
            "Clauses 3.4.1 to 3.4.2.\n"
            "\n"
            "3.4.3.1  Special case for fire services\n"
            "A higher velocity limit may apply to fire service piping in "
            "accordance with AS 2419.1.\n"
            "\n"
            "TABLE 3.1 — Loading units and pipe sizes\n"
        ),
        "tables": [
            {
                "raw_id": "3.1",
                "rows": [
                    ["Pipe size", "Maximum loading units", "Velocity limit"],
                    ["DN15", "8", "3.0 m/s"],
                    ["DN20", "20", "3.0 m/s"],
                ],
                "page_num": 4,
            }
        ],
    },
    {
        "page_num": 5,
        "text": (
            "TABLE 3.1 (continued)\n"
            "NOTE: Loading units are cumulative for branch pipework.\n"
        ),
        "tables": [
            {
                "raw_id": "3.1 (CONTINUED)",
                "rows": [
                    ["Pipe size", "Maximum loading units", "Velocity limit"],
                    ["DN25", "42", "3.0 m/s"],
                ],
                "page_num": 5,
            }
        ],
    },
    {
        "page_num": 6,
        "text": (
            "APPENDIX A\n"
            "(Normative)\n"
            "WORKED EXAMPLES\n"
            "\n"
            "A.1  General\n"
            "This Appendix provides worked examples for the pipe sizing "
            "method described in Clause 3.4.3.\n"
            "\n"
            "A.1.2  Example calculation\n"
            "In New Zealand, the example uses fixture loading units from "
            "NZS 4452 Table 2.\n"
        ),
        "tables": [],
    },
    {
        "page_num": 7,
        "text": (
            "APPENDIX C (Informative) BIBLIOGRAPHY\n"
            "\n"
            "C.1  General\n"
            "This Appendix lists documents referenced for guidance only and "
            "is not mandatory under this Standard.\n"
        ),
        "tables": [],
    },
]


def main():
    parser = AS3500Parser(1)

    pages = FRONT_MATTER_PAGES + BODY_PAGES
    body_start = parser._find_body_start(pages)
    print(f"_find_body_start -> index {body_start} "
          f"(expected {len(FRONT_MATTER_PAGES)})")
    assert body_start == len(FRONT_MATTER_PAGES), "front matter not skipped correctly"

    chunks = parser._parse_document_structure(
        pages[body_start:], source_file="synthetic.pdf"
    )

    print(f"\nTotal chunks: {len(chunks)}")
    for c in chunks:
        kind = (
            "TABLE" if c.is_table else
            "COMMENTARY" if c.is_commentary else
            "APPENDIX" if c.is_appendix else
            "CLAUSE"
        )
        print(f"  [{kind}] clause_id={c.clause_id!r} title={c.clause_title!r} "
              f"section={c.section_number!r} normative={c.is_normative} "
              f"xrefs={c.cross_refs}")

    by_id = {c.clause_id: c for c in chunks}

    # ── Assertions ──────────────────────────────────────────────────────────
    assert "1.1" in by_id, "1.1 SCOPE not found"
    assert by_id["1.1"].is_normative
    assert "Appendix A" in by_id["1.1"].text or "1.2" in by_id["1.1"].cross_refs
    print("\n[OK] 1.1 SCOPE clause parsed, normative")

    assert "C1.2" in by_id, "C1.2 commentary not found"
    assert by_id["C1.2"].is_commentary
    assert not by_id["C1.2"].is_normative
    print("[OK] C1.2 commentary clause parsed (is_commentary=True, is_normative=False)")

    assert "3.4.3" in by_id, "3.4.3 not found"
    assert "3.1" in by_id["3.4.3"].cross_refs, by_id["3.4.3"].cross_refs
    assert "3.4.1 to 3.4.2" in by_id["3.4.3"].cross_refs, by_id["3.4.3"].cross_refs
    print("[OK] 3.4.3 cross_refs include Table 3.1 and Clause range 3.4.1 to 3.4.2")

    assert "3.4.3.1" in by_id, "4-level clause 3.4.3.1 not found"
    print("[OK] 4-level clause 3.4.3.1 parsed")

    table_chunks = [c for c in chunks if c.is_table and c.table_id == "3.1"]
    assert len(table_chunks) == 1, f"expected 1 merged Table 3.1 chunk, got {len(table_chunks)}"
    tbl = table_chunks[0]
    assert "DN15" in tbl.text and "DN20" in tbl.text and "DN25" in tbl.text, tbl.text
    assert "cumulative for branch pipework" in tbl.text
    print("[OK] Table 3.1 accumulated across pages 4-5 (DN15/DN20/DN25 + NOTE)")

    appendix_a = [c for c in chunks if c.is_appendix and c.section_number == "A"]
    assert appendix_a, "Appendix A chunks not found"
    assert all(c.is_normative for c in appendix_a), "Appendix A should be normative"
    assert any(c.clause_id == "A::A.1" for c in appendix_a), \
        [c.clause_id for c in appendix_a]
    assert any(c.clause_id == "A::A.1.2" for c in appendix_a), \
        [c.clause_id for c in appendix_a]
    print("[OK] Appendix A detected as Normative (from following-line marker), "
          "clause_ids A::A.1 / A::A.1.2")

    appendix_c = [c for c in chunks if c.is_appendix and c.section_number == "C"]
    assert appendix_c, "Appendix C chunks not found"
    assert all(not c.is_normative for c in appendix_c), "Appendix C should be informative"
    assert any(c.clause_id == "C::C.1" for c in appendix_c), \
        [c.clause_id for c in appendix_c]
    print("[OK] Appendix C detected as Informative (inline marker), clause_id C::C.1")

    nz_chunks = [c for c in chunks if "New Zealand" in c.text or "NZS 4452" in c.text]
    assert nz_chunks, "NZ content not found in any chunk"
    print(f"[OK] Joint AU/NZ content present in {len(nz_chunks)} chunk(s), no special flag")

    print("\nAll smoke-test assertions passed.")


if __name__ == "__main__":
    main()
