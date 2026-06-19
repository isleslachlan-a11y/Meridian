# check_ncc.py — run with: python check_ncc.py
from rag.parsers.ncc_vol1 import NCCVol1Parser
from pathlib import Path
import pdfplumber, re

PDF = Path("documents/standards/ncc_vol1.pdf")

# --- 1. Parser validation output ---
parser = NCCVol1Parser()
chunks = parser.parse(PDF)
print(f"\nTotal chunks: {len(chunks)}")

from collections import Counter
section_counts = Counter()
type_counts = Counter()
for c in chunks:
    section_counts[c.section_number or "?"] += 1
    type_counts["table" if c.is_table else "state" if getattr(c, "is_state_schedule", False) else "clause"] += 1

print("\nChunks by type:")
for k, v in sorted(type_counts.items()): print(f"  {k}: {v}")

print("\nChunks by section:")
for k, v in sorted(section_counts.items()): print(f"  {k}: {v}")

print("\nFirst 20 clause IDs:")
for c in chunks[:20]: print(f"  {c.clause_id!r:30} {c.clause_title[:50]!r}")

print("\n--- J6D3 chunk ---")
match = [c for c in chunks if c.clause_id == "J6D3"]
if match:
    print(f"clause_id: {match[0].clause_id}")
    print(f"clause_title: {match[0].clause_title}")
    print(f"text preview: {match[0].text[:400]}")
else:
    print("J6D3 NOT FOUND — check NCC_CLAUSE_RE still failing")

# --- 2. Raw pdfplumber output for Part J6 page ---
print("\n\n--- RAW PDFPLUMBER OUTPUT: page 480 (Part J6) ---")
with pdfplumber.open(PDF) as pdf:
    page = pdf.pages[479]  # 0-indexed
    text = page.extract_text() or ""
    print(repr(text[:2000]))

print("\n--- FIRST 50 LINES OF PAGE 480 ---")
with pdfplumber.open(PDF) as pdf:
    page = pdf.pages[479]
    text = page.extract_text() or ""
    for i, line in enumerate(text.split("\n")[:50]):
        print(f"{i:3}: {line!r}")