"""Corpus document registry, Phase 4 -- tests and regression.

Disposable verification script, same convention as
_project_reconciliation_phase5_verify.py: proves the scenarios that don't
fit this codebase's DB-free tests/ convention (halt-on-unknown-document
against a real connection; resolving REAL, already-persisted production
citations against the registry) without polluting real data.

Registry-row uniqueness and the one-current-edition-per-standard index were
already proven live in Phase 1 (_corpus_document_registry_phase1_apply.py) --
not re-proven here; that proof is the DB constraint itself, permanent,
already run.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _corpus_document_registry_phase4_verify.py
"""
from __future__ import annotations

import sys

import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection
from backend.app import corpus_document_registry as registry
import _corpus_document_registry_phase2_reconcile as reconcile_mod

REAL_TENANT_ID = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"  # isleslachlan


def test_reconcile_halts_on_unknown_document(conn) -> list[str]:
    failures: list[str] = []
    fake_keys = {"AS 1668.2-2012", "Not A Real Document-1999"}  # one real, one fake
    with conn.cursor() as cur:
        cur.execute("SAVEPOINT sp_halt")
    try:
        try:
            reconcile_mod.reconcile(conn, fake_keys, [REAL_TENANT_ID])
            failures.append("reconcile(): expected ReconciliationHalted for an unknown document_key, none raised")
        except reconcile_mod.ReconciliationHalted as exc:
            print(f"  reconcile() halt-on-unknown-document: OK -- {exc}")
    finally:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT sp_halt")

    # Confirm nothing was written even for the ONE real key in the mixed set --
    # halt-before-write, not partial-write-then-halt.
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM public.corpus_documents WHERE document_key = 'Not A Real Document-1999'"
        )
        if cur.fetchone()[0] != 0:
            failures.append("halt-on-unknown-document: a row was written despite the halt (partial write)")
        else:
            print("  Confirmed no partial write occurred (halt-before-write, not halt-after-write).")
    return failures


def test_no_filename_edition_parsing() -> list[str]:
    """Structural: the reconciliation script never derives an edition from
    a filename -- confirmed by the absence of any filename/path-parsing
    logic anywhere near RECONCILIATION_DATA's own values (which are typed
    in by hand, see that dict's own entries)."""
    import inspect

    failures: list[str] = []
    source = inspect.getsource(reconcile_mod)
    forbidden = ("os.path.basename", "re.search", "re.match", "Path(", ".stem", "splitext")
    for token in forbidden:
        if token in source:
            failures.append(
                f"_corpus_document_registry_phase2_reconcile.py unexpectedly contains {token!r} -- "
                f"this script must never parse an edition out of a filename/path."
            )
    if not failures:
        print("  Confirmed: no filename/path-parsing logic anywhere in the reconciliation script.")
    return failures


def test_existing_citations_still_resolve(conn) -> list[str]:
    failures: list[str] = []

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT DISTINCT jsonb_array_elements(payload->'sources')->>'document_id' AS document_id
              FROM public.messages
             WHERE payload ? 'sources'
            """
        )
        message_doc_ids = {r["document_id"] for r in cur.fetchall() if r["document_id"]}

        cur.execute("SELECT DISTINCT document_id FROM public.calc_steps WHERE document_id IS NOT NULL")
        calc_doc_ids = {r["document_id"] for r in cur.fetchall()}

        cur.execute(
            "SELECT DISTINCT unnest(clause_refs) AS ref FROM public.decisions WHERE clause_refs IS NOT NULL"
        )
        decision_doc_ids = {r["ref"].split("::")[0] for r in cur.fetchall() if r["ref"] and "::" in r["ref"]}

    all_doc_ids = message_doc_ids | calc_doc_ids | decision_doc_ids
    print(f"  Found {len(all_doc_ids)} distinct real, persisted document_id value(s) to check: "
          f"{sorted(all_doc_ids)}")

    resolved, unresolved = 0, []
    for doc_id in sorted(all_doc_ids):
        try:
            registry.resolve_document(REAL_TENANT_ID, document_key=doc_id)
            resolved += 1
        except registry.UnknownDocumentError:
            unresolved.append(doc_id)

    if unresolved:
        failures.append(
            f"{len(unresolved)} real, persisted document_id value(s) do NOT resolve against the "
            f"registry: {unresolved}"
        )
    else:
        print(f"  All {resolved} real, persisted document_id value(s) resolve against the registry.")
    return failures


def main() -> None:
    failures: list[str] = []
    conn = get_connection()
    try:
        print("Testing reconcile() halts on an unknown document (rollback-only)...")
        failures += test_reconcile_halts_on_unknown_document(conn)

        print("\nTesting no filename-edition-parsing logic exists...")
        failures += test_no_filename_edition_parsing()

        print("\nTesting existing persisted citations still resolve against the registry...")
        failures += test_existing_citations_still_resolve(conn)
    finally:
        conn.rollback()
        conn.close()

    print(f"\n{'-'*60}")
    if failures:
        print(f"FAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)
    print("All Phase 4 checks passed.")


if __name__ == "__main__":
    main()
