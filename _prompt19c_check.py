"""Scratch check: full text of Part 4 Cl 3.3 (genuine clause) and Cl 10.3.2 (Flow rates table)
to determine which clause actually states the TMV outlet temperature limit."""
from pathlib import Path
from rag.parsers.as3500 import AS3500Parser

p4 = AS3500Parser(4)
c4 = p4.parse(Path("documents/standards/AS3500.4-2021.pdf"))

print("=== Part 4: Cl 3.3 (all chunks) ===")
for c in c4:
    if c.clause_id == "3.3":
        print(f"is_table={c.is_table} title={c.clause_title!r}")
        print(f"text:\n{c.text}\n---")

print("\n=== Part 4: Cl 10.3.2 ===")
for c in c4:
    if c.clause_id == "10.3.2":
        print(f"is_table={c.is_table} title={c.clause_title!r}")
        print(f"text:\n{c.text}\n---")

print("\n=== Part 4: Cl 10.1, 10.3 (context) ===")
for c in c4:
    if c.clause_id in ("10.1", "10.3"):
        print(f"clause_id={c.clause_id} is_table={c.is_table} title={c.clause_title!r}")
        print(f"text[:400]={c.text[:400]!r}")
