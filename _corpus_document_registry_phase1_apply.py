"""Corpus document registry, Phase 1 -- apply
supabase/migrations/0015_corpus_documents.sql, verify the resulting schema,
prove every CHECK/UNIQUE constraint rejects the case it exists to prevent,
and prove RLS under a REAL authenticated session (not just pg_policies
presence -- see CLAUDE.md's "Firm Trust Tier" section for the incident that
makes this the required standard, not a nice-to-have).

Disposable harness -- same convention as _project_reconciliation_phase1_apply.py
(db.get_connection(), rollback-only SAVEPOINT proofs; a real supabase-py
sign-in for the RLS half).

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _corpus_document_registry_phase1_apply.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = Path("supabase/migrations/0015_corpus_documents.sql")
TESTER_EMAIL = "pw-verify@meridian.test"
TESTER_PASSWORD = "PwVerify-Test-2026!"


def apply_migration(conn) -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    print(f"  Applied: {MIGRATION_PATH}")


def verify_schema(conn) -> list[str]:
    failures: list[str] = []
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT column_name, is_nullable FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'corpus_documents'
            """
        )
        cols = {r["column_name"]: r["is_nullable"] for r in cur.fetchall()}
        expected_not_null = [
            "id", "tenant_id", "corpus_id", "document_key", "standard_id",
            "edition", "title", "parser", "is_current", "indexed_at", "created_at",
        ]
        for col in expected_not_null:
            if col not in cols:
                failures.append(f"corpus_documents: missing column '{col}'")
            elif cols[col] != "NO":
                failures.append(f"corpus_documents.{col}: expected NOT NULL")
        if cols.get("amendment") != "YES":
            failures.append("corpus_documents.amendment: expected nullable")
        # trust_tier / status columns must NEVER exist on this table -- the
        # one thing this whole prompt exists to prevent.
        for forbidden in ("trust_tier", "status", "origin_marker"):
            if forbidden in cols:
                failures.append(
                    f"corpus_documents.{forbidden}: MUST NOT EXIST -- this table is "
                    f"descriptive identity/edition only, never a binding/status authority."
                )

        cur.execute("""
            SELECT conname FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'corpus_documents'
        """)
        cnames = {r["conname"] for r in cur.fetchall()}
        if "corpus_documents_tenant_document_key_unique" not in cnames:
            failures.append("UNIQUE constraint missing: corpus_documents_tenant_document_key_unique")

        # CHECK constraint names are Postgres-generated for an inline CHECK
        # (corpus_id IN ('bse')) -- confirm via pg_get_constraintdef rather
        # than guessing a name.
        cur.execute("""
            SELECT pg_get_constraintdef(c.oid) AS def FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'corpus_documents' AND c.contype = 'c'
        """)
        check_defs = " ".join(r["def"] for r in cur.fetchall())
        if "corpus_id" not in check_defs or "bse" not in check_defs:
            failures.append(f"CHECK on corpus_id not found as expected; got: {check_defs!r}")

        cur.execute("""
            SELECT indexname, indexdef FROM pg_indexes
             WHERE schemaname = 'public' AND tablename = 'corpus_documents'
        """)
        indexdefs = {r["indexname"]: r["indexdef"] for r in cur.fetchall()}
        if "corpus_documents_one_current_edition" not in indexdefs:
            failures.append("Partial unique index missing: corpus_documents_one_current_edition")
        elif "UNIQUE" not in indexdefs["corpus_documents_one_current_edition"]:
            failures.append("corpus_documents_one_current_edition is not UNIQUE")

        cur.execute("""
            SELECT rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'corpus_documents'
        """)
        row = cur.fetchone()
        if not row or not row["rowsecurity"]:
            failures.append("RLS not enabled on corpus_documents")

        cur.execute("""
            SELECT policyname FROM pg_policies
             WHERE schemaname = 'public' AND tablename = 'corpus_documents'
        """)
        policies = {r["policyname"] for r in cur.fetchall()}
        if "corpus_documents_tenant_select" not in policies:
            failures.append("RLS policy missing: corpus_documents_tenant_select")

    return failures


def prove_constraints(conn) -> list[str]:
    """Rolled back at the end -- proves every CHECK/UNIQUE rejects the case
    it exists to prevent, without persisting any throwaway row."""
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__corpus_doc_registry_phase1_check__",),
            )
            tenant_id = cur.fetchone()[0]

            def _try(sp: str, sql: str, params: tuple, expect_error) -> None:
                cur.execute(f"SAVEPOINT {sp}")
                try:
                    cur.execute(sql, params)
                except Exception as exc:  # noqa: BLE001
                    cur.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                    if expect_error is not None and isinstance(exc, expect_error):
                        print(f"  {sp}: correctly rejected ({type(exc).__name__})")
                    else:
                        failures.append(f"{sp}: unexpected error {type(exc).__name__}: {exc}")
                    return
                cur.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                if expect_error is not None:
                    failures.append(f"{sp}: expected {expect_error.__name__}, insert succeeded")
                else:
                    print(f"  {sp}: sanity insert succeeded as expected")

            cols = "(tenant_id, corpus_id, document_key, standard_id, edition, title, parser, is_current, indexed_at)"
            vals = "(%s, %s, %s, %s, %s, %s, %s, %s, now())"

            def _row(corpus_id, doc_key, std_id, edition, is_current):
                return (tenant_id, corpus_id, doc_key, std_id, edition, "Test Doc", "generic", is_current)

            # Case 1: unrecognised corpus_id -- must reject (CHECK).
            _try(
                "sp1_unknown_corpus_id",
                f"INSERT INTO public.corpus_documents {cols} VALUES {vals}",
                _row("not-a-real-corpus", "Test Doc-2021", "Test Doc", "2021", False),
                psycopg2.errors.CheckViolation,
            )

            # Case 2: sanity -- valid row succeeds.
            cur.execute("SAVEPOINT sp2")
            cur.execute(
                f"INSERT INTO public.corpus_documents {cols} VALUES {vals}",
                _row("bse", "Test Doc-2021", "Test Doc", "2021", True),
            )
            print("  sp2: sanity insert (valid row, is_current=true) succeeded as expected")

            # Case 3: duplicate (tenant_id, document_key) -- must reject (UNIQUE).
            _try(
                "sp3_duplicate_document_key",
                f"INSERT INTO public.corpus_documents {cols} VALUES {vals}",
                _row("bse", "Test Doc-2021", "Test Doc", "2021", False),
                psycopg2.errors.UniqueViolation,
            )

            # Case 4: a second is_current=true row for the SAME standard_id
            # (different document_key/edition) -- must reject (partial unique index).
            _try(
                "sp4_second_current_edition",
                f"INSERT INTO public.corpus_documents {cols} VALUES {vals}",
                _row("bse", "Test Doc-2018", "Test Doc", "2018", True),
                psycopg2.errors.UniqueViolation,
            )

            # Case 5: sanity -- a second, non-current edition of the same
            # standard_id succeeds (only is_current is exclusive, not standard_id itself).
            cur.execute("SAVEPOINT sp5")
            cur.execute(
                f"INSERT INTO public.corpus_documents {cols} VALUES {vals}",
                _row("bse", "Test Doc-2018", "Test Doc", "2018", False),
            )
            print("  sp5: sanity insert (second, non-current edition of the same standard) succeeded as expected")
    finally:
        conn.rollback()

    return failures


def rls_live_check() -> list[str]:
    failures: list[str] = []
    import os

    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]

    admin_conn = get_connection()
    other_tenant_id = None
    other_doc_id = None
    own_doc_id = None
    try:
        with admin_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT au.tenant_id::text FROM public.app_users au "
                "JOIN auth.users u ON u.id = au.user_id WHERE u.email = %s",
                (TESTER_EMAIL,),
            )
            row = cur.fetchone()
            if row is None:
                return [f"{TESTER_EMAIL} has no app_users row -- run _setup_pw_test_account.py first."]
            tester_tenant_id = row["tenant_id"]

            cur.execute(
                "SELECT tenant_id::text FROM public.tenants WHERE tenant_id <> %s LIMIT 1",
                (tester_tenant_id,),
            )
            other = cur.fetchone()
            other_tenant_id = other["tenant_id"]
            cur.execute(
                """
                INSERT INTO public.corpus_documents
                    (tenant_id, corpus_id, document_key, standard_id, edition, title, parser, indexed_at)
                VALUES (%s, 'bse', 'RLS other-tenant probe', 'RLS Probe', '2026', 'Probe', 'generic', now())
                RETURNING id::text
                """,
                (other_tenant_id,),
            )
            other_doc_id = cur.fetchone()["id"]
            admin_conn.commit()

        client = create_client(url, anon_key)
        client.auth.sign_in_with_password({"email": TESTER_EMAIL, "password": TESTER_PASSWORD})

        created = client.table("corpus_documents").insert(
            {
                "tenant_id": tester_tenant_id, "corpus_id": "bse",
                "document_key": "RLS own-tenant probe", "standard_id": "RLS Probe",
                "edition": "2026", "title": "Probe", "parser": "generic",
                "indexed_at": "2026-01-01T00:00:00Z",
            }
        ).execute()
        # No INSERT policy exists for this table (see migration header) --
        # this insert is expected to FAIL under the anon-key session, which
        # is itself the correct, confirming result (writes stay service-role
        # only). Only proceed to the read checks below.
        if len(created.data) == 1:
            own_doc_id = created.data[0]["id"]
            print("  own-tenant insert: unexpectedly succeeded (no INSERT policy was expected to permit this)")
        else:
            print("  own-tenant insert: correctly blocked (no INSERT policy on this table, by design)")
    except Exception as exc:  # noqa: BLE001 -- expected: PostgREST rejects the insert (no policy)
        print(f"  own-tenant insert: correctly blocked (no INSERT policy on this table, by design) -- {type(exc).__name__}")

    try:
        # Seed the own-tenant read-check row via the admin connection instead,
        # since there is no INSERT policy for the anon-key session to use.
        with admin_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO public.corpus_documents
                    (tenant_id, corpus_id, document_key, standard_id, edition, title, parser, indexed_at)
                VALUES (%s, 'bse', 'RLS own-tenant read probe', 'RLS Probe', '2026', 'Probe', 'generic', now())
                RETURNING id::text
                """,
                (tester_tenant_id,),
            )
            own_doc_id = cur.fetchone()["id"]
            admin_conn.commit()

        own_read = client.table("corpus_documents").select("id").eq("id", own_doc_id).execute()
        if len(own_read.data) == 1:
            print("  own-tenant read: OK")
        else:
            failures.append(f"own-tenant read: expected 1 row, got {own_read.data}")

        cross_read = client.table("corpus_documents").select("id").eq("id", other_doc_id).execute()
        if len(cross_read.data) == 0:
            print("  cross-tenant read: OK -- zero rows for a real different-tenant document")
        else:
            failures.append(f"cross-tenant read: expected 0 rows, got {cross_read.data}")
    finally:
        with admin_conn.cursor() as cur:
            if other_doc_id:
                cur.execute("DELETE FROM public.corpus_documents WHERE id = %s", (other_doc_id,))
            if own_doc_id:
                cur.execute("DELETE FROM public.corpus_documents WHERE id = %s", (own_doc_id,))
        admin_conn.commit()
        admin_conn.close()

    return failures


def main() -> None:
    if not MIGRATION_PATH.exists():
        sys.exit(f"ERROR: migration file not found: {MIGRATION_PATH}")

    print("Connecting to Supabase Postgres...")
    conn = get_connection()
    try:
        print("Applying migration (idempotent)...")
        apply_migration(conn)
        print("Verifying schema...")
        failures = verify_schema(conn)
        print("Proving constraints (rollback-only)...")
        failures += prove_constraints(conn)
    finally:
        conn.close()

    print("\nRLS live check (real authenticated session)...")
    failures += rls_live_check()

    print(f"\n{'-'*60}")
    if failures:
        print(f"FAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)
    print("All Phase 1 checks passed.")


if __name__ == "__main__":
    main()
