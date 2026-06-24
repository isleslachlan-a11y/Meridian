"""Disposable survey harness for Prompt 23 (NCC 2022 Volume Two parser).

Surveys documents/standards/NCC_vol2.pdf (already preprocessed via
scripts/preprocess_pdf.py) to enumerate ID forms, schedule blocks, state
sections, and garbled/zero-text pages BEFORE any regex is fixed.

Not a general tool — same disposable pattern as scripts/_prompt19*.py.
"""

from __future__ import annotations

import re
import sys
from collections import Counter

import pdfplumber

PDF_PATH = "documents/standards/NCC_vol2.pdf"

# Candidate ID forms to probe for (do NOT assume these are exhaustive)
GOVERNING_RE = re.compile(r'^([A-Z]\d{1,2}[OFPVDG]\d{1,3})\s+(.+)$')
SPEC_CLAUSE_RE = re.compile(r'^(S\d{1,2}C\d{1,3})\s+(.+)$')
SPEC_HEADING_RE = re.compile(r'^Specification\s+(\d+)\s+(.+)$')
SCHEDULE_RE = re.compile(r'^Schedule\s+(\d+)\s*(.*)$')
PART_RE = re.compile(r'^Part\s+([A-Z0-9.]+)\s+(.+)$')
SECTION_HEADING_RE = re.compile(r'^Section\s+([A-Z])\s+(.+)$', re.IGNORECASE)
LEGACY_REF_RE = re.compile(r'\[2019:[^\]]+\]')
STATE_NAME_RE = re.compile(
    r'^(New South Wales|Victoria|Queensland|South Australia|Western Australia|'
    r'Tasmania|Northern Territory|Australian Capital Territory)\s*$'
)
NUMERIC_CLAUSE_RE = re.compile(r'^(\d+\.\d+(?:\.\d+)?)\s+(.+)$')


def main() -> None:
    with pdfplumber.open(PDF_PATH) as pdf:
        n_pages = len(pdf.pages)
        print(f"Total pages: {n_pages}\n")

        governing_hits: Counter = Counter()
        spec_clause_hits: Counter = Counter()
        spec_heading_pages: list[tuple[int, str]] = []
        schedule_pages: list[tuple[int, str]] = []
        section_pages: list[tuple[int, str]] = []
        state_name_pages: list[tuple[int, str]] = []
        numeric_clause_hits: Counter = Counter()
        legacy_ref_count = 0
        zero_text_pages: list[int] = []
        low_text_pages: list[tuple[int, int]] = []

        first_governing_page = None
        first_spec_page = None
        first_schedule_page = None
        first_state_page = None
        last_governing_page = None

        for page in pdf.pages:
            pno = page.page_number
            try:
                text = page.extract_text() or ""
            except Exception as exc:
                print(f"  [page {pno}] EXTRACT ERROR: {exc}")
                zero_text_pages.append(pno)
                continue

            if len(text.strip()) == 0:
                zero_text_pages.append(pno)
                continue
            if len(text.strip()) < 50:
                low_text_pages.append((pno, len(text.strip())))

            legacy_ref_count += len(LEGACY_REF_RE.findall(text))

            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue

                m = GOVERNING_RE.match(line)
                if m:
                    governing_hits[m.group(1)] += 1
                    if first_governing_page is None:
                        first_governing_page = (pno, line[:80])
                    last_governing_page = (pno, line[:80])
                    continue

                m = SPEC_CLAUSE_RE.match(line)
                if m:
                    spec_clause_hits[m.group(1)] += 1
                    if first_spec_page is None:
                        first_spec_page = (pno, line[:80])
                    continue

                m = SPEC_HEADING_RE.match(line)
                if m:
                    spec_heading_pages.append((pno, line[:80]))
                    continue

                m = SCHEDULE_RE.match(line)
                if m:
                    schedule_pages.append((pno, line[:80]))
                    if first_schedule_page is None:
                        first_schedule_page = (pno, line[:80])
                    continue

                m = SECTION_HEADING_RE.match(line)
                if m:
                    section_pages.append((pno, line[:80]))
                    continue

                m = STATE_NAME_RE.match(line)
                if m:
                    state_name_pages.append((pno, line[:80]))
                    if first_state_page is None:
                        first_state_page = (pno, line[:80])
                    continue

                m = NUMERIC_CLAUSE_RE.match(line)
                if m:
                    numeric_clause_hits[m.group(1).split(".")[0]] += 1
                    continue

        print("=== Governing-requirement IDs (A-style) ===")
        print(f"Distinct IDs: {len(governing_hits)}  Total hits: {sum(governing_hits.values())}")
        print(f"First seen: {first_governing_page}")
        print(f"Last seen: {last_governing_page}")
        print("Sample IDs:", list(governing_hits.keys())[:20])
        print()

        print("=== Specification clause IDs (S{n}C{n}-style) ===")
        print(f"Distinct IDs: {len(spec_clause_hits)}  Total hits: {sum(spec_clause_hits.values())}")
        print(f"First seen: {first_spec_page}")
        print("Sample IDs:", list(spec_clause_hits.keys())[:20])
        print()

        print("=== Specification headings ('Specification N ...') ===")
        print(f"Count: {len(spec_heading_pages)}")
        for pno, line in spec_heading_pages[:30]:
            print(f"  p{pno}: {line}")
        print()

        print("=== Schedule blocks ('Schedule N') ===")
        print(f"Count: {len(schedule_pages)}")
        for pno, line in schedule_pages[:30]:
            print(f"  p{pno}: {line}")
        print()

        print("=== Section headings ===")
        for pno, line in section_pages[:30]:
            print(f"  p{pno}: {line}")
        print()

        print("=== State name heading lines ===")
        print(f"Count: {len(state_name_pages)}")
        for pno, line in state_name_pages:
            print(f"  p{pno}: {line}")
        print()

        print("=== Numeric clause forms (N.N / N.N.N) by leading number ===")
        print(numeric_clause_hits.most_common(20))
        print()

        print(f"=== [2019: ...] legacy ref count: {legacy_ref_count} ===\n")

        print(f"=== Zero-text pages ({len(zero_text_pages)}) ===")
        print(zero_text_pages[:50])
        print()

        print(f"=== Low-text pages (<50 chars, possibly garbled) ({len(low_text_pages)}) ===")
        print(low_text_pages[:50])


if __name__ == "__main__":
    sys.exit(main())
