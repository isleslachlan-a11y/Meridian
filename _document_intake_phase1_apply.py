"""Tenant Document Intake Queue Phase 1 -- apply
supabase/migrations/0009_document_submissions.sql and verify the resulting
schema, including proving every CHECK/UNIQUE constraint actually rejects the
case it exists to prevent.

Disposable harness -- same convention as _calc_chains_phase1_apply.py, but
uses db.get_connection() (the single connection factory) rather than a raw
psycopg2.connect() -- db.py did not exist yet when the calc_chains script was
written; this one follows the current convention (see
_silent_failure_audit_phase2_reconcile.py for the other recent example).

Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _document_intake_phase1_apply.py

DDL is idempotent (safe to re-run). The constraint-rejection proofs run
inside a transaction that is always rolled back, so no throwaway tenant or
row is ever persisted.
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2
import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = Path("supabase/migrations/0009_document_submissions.sql")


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
            SELECT column_name FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'document_submissions'
            """
        )
        cols = {r["column_name"] for r in cur.fetchall()}
        for col in [
            "id", "tenant_id", "uploader_user_id", "original_filename",
            "storage_key", "content_hash", "declared_standard", "submitted_at",
            "state", "corpus_document_id", "rejection_reason",
        ]:
            if col not in cols:
                failures.append(f"document_submissions: missing column '{col}'")

        cur.execute(
            """
            SELECT column_name FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'app_users'
               AND column_name = 'is_platform_staff'
            """
        )
        if not cur.fetchall():
            failures.append("app_users: missing column 'is_platform_staff'")

        # FKs -- via pg_constraint/pg_get_constraintdef, not
        # information_schema.constraint_column_usage: the connecting role
        # doesn't have full information_schema visibility into the `auth`
        # schema (auth.users is owned by supabase_auth_admin), so the
        # uploader_user_id -> auth.users FK silently doesn't show up there
        # even though it's really present -- confirmed by cross-checking
        # pg_constraint directly. pg_constraint is authoritative regardless
        # of cross-schema information_schema grants.
        cur.execute("""
            SELECT pg_get_constraintdef(c.oid) AS def
              FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
              JOIN pg_namespace n ON n.oid = t.relnamespace
             WHERE n.nspname = 'public' AND t.relname = 'document_submissions'
               AND c.contype = 'f'
        """)
        fk_defs = " | ".join(r["def"] for r in cur.fetchall())
        for expected_snippet in [
            "FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id)",
            "FOREIGN KEY (uploader_user_id) REFERENCES auth.users(id)",
        ]:
            if expected_snippet not in fk_defs:
                failures.append(f"FK missing: {expected_snippet}")

        # Index
        cur.execute("""
            SELECT tablename, indexname FROM pg_indexes
             WHERE schemaname = 'public' AND tablename = 'document_submissions'
        """)
        idx = {r["indexname"] for r in cur.fetchall()}
        if "document_submissions_tenant_submitted_idx" not in idx:
            failures.append("Index missing: document_submissions_tenant_submitted_idx")

        # RLS enabled
        cur.execute("""
            SELECT rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'document_submissions'
        """)
        row = cur.fetchone()
        if not row or not row["rowsecurity"]:
            failures.append("RLS not enabled on document_submissions")

        # Real per-row policies present
        cur.execute("""
            SELECT policyname FROM pg_policies
             WHERE schemaname = 'public' AND tablename = 'document_submissions'
        """)
        policies = {r["policyname"] for r in cur.fetchall()}
        for expected in [
            "document_submissions_tenant_select",
            "document_submissions_tenant_admin_insert",
            "document_submissions_platform_staff_select",
            "document_submissions_platform_staff_update",
        ]:
            if expected not in policies:
                failures.append(f"RLS policy missing: {expected}")

    return failures


def prove_constraints(conn) -> list[str]:
    """Rolled back at the end -- proves every CHECK/UNIQUE constraint rejects
    the case it exists to prevent, without persisting any throwaway row."""
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__document_intake_phase1_check__",),
            )
            tenant_id = cur.fetchone()[0]

            def _try_insert(sp: str, sql: str, params: tuple, expect_error) -> None:
                """expect_error=None means this insert must SUCCEED (a sanity
                check); otherwise it must fail with exactly that exception
                type."""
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

            base_cols = "(tenant_id, original_filename, storage_key, content_hash, declared_standard, state{extra_cols})"
            base_vals = "(%s, 'test.pdf', 'submissions/x/test.pdf', %s, 'AS 1668.2-2012', %s{extra_vals})"

            # Case 1: rejected without a reason -- must reject.
            _try_insert(
                "sp1_rejected_no_reason",
                f"INSERT INTO public.document_submissions {base_cols.format(extra_cols='')} "
                f"VALUES {base_vals.format(extra_vals='')}",
                (tenant_id, "hash1", "rejected"),
                psycopg2.errors.CheckViolation,
            )

            # Case 2: not rejected, but a reason is set -- must reject.
            _try_insert(
                "sp2_reason_without_rejected",
                f"INSERT INTO public.document_submissions {base_cols.format(extra_cols=', rejection_reason')} "
                f"VALUES {base_vals.format(extra_vals=', %s')}",
                (tenant_id, "hash2", "submitted", "not actually rejected"),
                psycopg2.errors.CheckViolation,
            )

            # Case 3: rejected AND linked to a corpus document -- must reject.
            _try_insert(
                "sp3_rejected_and_linked",
                f"INSERT INTO public.document_submissions "
                f"{base_cols.format(extra_cols=', rejection_reason, corpus_document_id')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')}",
                (tenant_id, "hash3", "rejected", "bad scan", "AS 1668.2-2012"),
                psycopg2.errors.CheckViolation,
            )

            # Case 4: rejected with a reason, no link -- must succeed.
            _try_insert(
                "sp4_rejected_with_reason_sanity",
                f"INSERT INTO public.document_submissions {base_cols.format(extra_cols=', rejection_reason')} "
                f"VALUES {base_vals.format(extra_vals=', %s')}",
                (tenant_id, "hash4", "rejected", "duplicate of an existing standard"),
                None,
            )

            # Case 5: duplicate content_hash within the same tenant -- must reject.
            cur.execute(
                f"INSERT INTO public.document_submissions {base_cols.format(extra_cols='')} "
                f"VALUES {base_vals.format(extra_vals='')}",
                (tenant_id, "hash5-dupe", "submitted"),
            )
            _try_insert(
                "sp5_duplicate_hash",
                f"INSERT INTO public.document_submissions {base_cols.format(extra_cols='')} "
                f"VALUES {base_vals.format(extra_vals='')}",
                (tenant_id, "hash5-dupe", "submitted"),
                psycopg2.errors.UniqueViolation,
            )
    finally:
        conn.rollback()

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
        print("Proving constraints...")
        failures += prove_constraints(conn)
    finally:
        conn.close()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("All checks passed:")
    print("  - document_submissions: all columns, FKs, index present")
    print("  - app_users.is_platform_staff present")
    print("  - RLS enabled + all 4 named policies present")
    print("  - document_submissions_rejection_reason_iff_rejected: rejects both directions")
    print("  - document_submissions_no_link_if_rejected: rejects rejected+linked")
    print("  - document_submissions_tenant_hash_unique: rejects a duplicate hash within one tenant")


if __name__ == "__main__":
    main()
