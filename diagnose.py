"""
Meridian — PDF extraction diagnostic (tiered pipeline).
Classifies every PDF in documents/ subfolders and previews extracted text
so you can confirm the correct extractor is being selected.

Run from the project root:
    python diagnose.py
"""

from __future__ import annotations

import os

_SCAN_DIRS = [
    "documents/standards",
    "documents/design_guides",
    "documents/firm_knowledge",
]


def main() -> None:
    # Collect all PDFs
    pdf_paths: list[str] = []
    for folder in _SCAN_DIRS:
        if os.path.isdir(folder):
            for root, _, files in os.walk(folder):
                for fname in files:
                    if fname.lower().endswith(".pdf"):
                        pdf_paths.append(os.path.join(root, fname))

    if not pdf_paths:
        print(
            "No PDFs found — place licensed standard documents in "
            "documents/standards/ before running"
        )
        return

    print(f"Found {len(pdf_paths)} PDF(s). Running tiered extraction checks...\n")

    from rag.pdf_utils import extract_pdf

    col_w = max(len(os.path.basename(p)) for p in pdf_paths) + 2
    col_w = max(col_w, 20)
    hdr = (
        f"{'FILENAME':<{col_w}} | {'TIER':<12} | {'EXTRACTOR':<10} "
        f"| {'CHARS':>10} | {'STATUS'}"
    )
    print(hdr)
    print("-" * len(hdr))

    reports = []
    for path in pdf_paths:
        fname = os.path.basename(path)
        try:
            pages, report = extract_pdf(path)
            status = "OK" if report["total_chars_extracted"] > 1000 else "LOW YIELD"
            reports.append((fname, report, pages, status))
            print(
                f"{fname:<{col_w}} | {report['tier']:<12} | "
                f"{report['extractor_used']:<10} | "
                f"{report['total_chars_extracted']:>10,} | {status}"
            )
        except Exception as exc:
            print(f"{fname:<{col_w}} | {'ERROR':<12} | {'—':<10} | {'—':>10} | {exc}")
            reports.append((fname, {}, [], "ERROR"))

    # Detailed preview section
    print("\n" + "=" * 70)
    print("EXTRACTION PREVIEWS (page 10 or last page)")
    print("=" * 70)

    for fname, report, pages, status in reports:
        if not pages:
            continue
        preview_idx = min(9, len(pages) - 1)
        preview_text = pages[preview_idx]

        print(f"\n{fname}")
        print(f"  Tier: {report.get('tier','?')} | "
              f"Extractor: {report.get('extractor_used','?')} | "
              f"Confidence: {report.get('confidence', 0):.0%}")
        print(f"  Notes: {report.get('notes','')}")

        # Search for clause references in all pages
        sample_refs = ["3.10", "Table", "Clause", "shall"]
        found_refs = []
        for ref in sample_refs:
            for p in pages:
                if ref in p:
                    found_refs.append(ref)
                    break
        print(f"  Found references: {', '.join(found_refs) if found_refs else 'none detected'}")

        print(f"  Page {preview_idx + 1} preview (first 400 chars):")
        print(f"  {repr(preview_text[:400])}")

        for w in report.get("extraction_warnings", []):
            print(f"  ! Warning: {w}")

    # Actionable summary
    print("\n" + "=" * 70)
    print("SUMMARY AND RECOMMENDATIONS")
    print("=" * 70)

    tiers = {"digital": [], "scanned_ocr": [], "unreadable": [], "ERROR": []}
    for fname, report, _, status in reports:
        tier = report.get("tier", "ERROR") if status != "ERROR" else "ERROR"
        tiers.get(tier, tiers["ERROR"]).append(fname)

    for tier, files in tiers.items():
        if not files:
            continue
        if tier == "digital":
            print(f"\nDigital ({len(files)} file(s)) — clean extraction via pdfminer:")
            for f in files:
                print(f"  {f}")
        elif tier == "scanned_ocr":
            print(f"\nScanned/OCR ({len(files)} file(s)) — using pymupdf extractor:")
            print("  Text quality may vary; review sample output above.")
            for f in files:
                print(f"  {f}")
        elif tier == "unreadable":
            print(f"\nUnreadable ({len(files)} file(s)) — requires manual OCR:")
            for f in files:
                print(f"  {f}")
                print("    Run: ocrmypdf --force-ocr input.pdf output.pdf")
        elif tier == "ERROR":
            print(f"\nErrors ({len(files)} file(s)):")
            for f in files:
                print(f"  {f}")


if __name__ == "__main__":
    main()
