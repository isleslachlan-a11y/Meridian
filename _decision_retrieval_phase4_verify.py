"""Decision Retrieval Phase 4 -- verify the five fixture decisions seeded by
_decision_retrieval_phase4_seed.py each land in the correct bucket. Read-only,
disposable, no golden-set harness involved (per explicit instruction not to
run the golden set this phase).
"""
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

load_dotenv()

from backend.app.decision_retrieval_store import lookup_canonical_decisions

PW_VERIFY_TENANT = "9c96ce5b-1712-43c3-9005-166121a2ed83"

FIXTURES = {
    "agreeing": ("734bc3be-df35-42d6-88ea-fe94ae50764c", "AS/NZS 3500.1:2021", "3.3.2"),
    "stricter": ("a250430b-7c10-4ad2-a427-7665ba9c029d", "AS/NZS 3500.4:2021", "1.11.1"),
    "contradicting": ("3023ff2e-b830-4678-8daa-7450e29087fd", "AS/NZS 3500.4:2021", "10.2"),
    "needs_review": ("48309cf4-0a4b-4cdc-9008-5ff0e327c33a", "AS 1668.2-2012", "3.3.2.2"),
    "earlier_edition": ("8f2cbbff-050f-4bba-8106-c083e07b04f9", "AS/NZS 3500.1:2021", "4.5"),
}

resolved_clauses = [(doc, clause) for _, doc, clause in FIXTURES.values()]
result = lookup_canonical_decisions(PW_VERIFY_TENANT, resolved_clauses, limit=3)

buckets = {
    "synthesis": {d["id"] for d in result.synthesis},
    "additional": {d["id"] for d in result.additional},
    "earlier_edition": {d["id"] for d in result.earlier_edition},
    "needs_review": {d["id"] for d in result.needs_review},
}

EXPECTED_BUCKET = {
    "agreeing": "synthesis",
    "stricter": "synthesis",
    "contradicting": "synthesis",
    "needs_review": "needs_review",
    "earlier_edition": "earlier_edition",
}

print("Bucket sizes:", {k: len(v) for k, v in buckets.items()})
print()

all_ok = True
for name, (decision_id, _, _) in FIXTURES.items():
    expected = EXPECTED_BUCKET[name]
    actual_buckets = [b for b, ids in buckets.items() if decision_id in ids]
    ok = actual_buckets == [expected]
    all_ok = all_ok and ok
    print(f"{'OK ' if ok else 'FAIL'} {name:16s} id={decision_id} expected={expected!r} actual={actual_buckets!r}")

print()
if not all_ok:
    print("SOME FIXTURES LANDED IN THE WRONG BUCKET")
    sys.exit(1)
print("ALL 5 FIXTURES LANDED IN THEIR EXPECTED BUCKET")
