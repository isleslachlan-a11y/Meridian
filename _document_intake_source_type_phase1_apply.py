"""Document intake source-type tagging, Phase 1 -- apply
supabase/migrations/0014_document_submissions_source_type.sql and prove
every CHECK constraint and the source_type immutability trigger actually
reject the cases they exist to prevent.

Disposable harness -- same convention as _firm_trust_tier_phase1_apply.py
(db.get_connection(), rollback-only proofs via SAVEPOINT). The
document_submissions table is confirmed empty (Phase 0), so this migration
needs no backfill step, unlike the trust-tier migration this harness is
otherwise modelled on.

Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _document_intake_source_type_phase1_apply.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = Path("supabase/migrations/0014_document_submissions_source_type.sql")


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
             WHERE table_schema = 'public' AND table_name = 'document_submissions'
               AND column_name IN ('source_type', 'project_id', 'declared_standard')
            """
        )
        cols = {r["column_name"]: r for r in cur.fetchall()}
        if cols.get("source_type", {}).get("is_nullable") != "NO":
            failures.append("document_submissions.source_type: expected NOT NULL")
        if cols.get("project_id", {}).get("is_nullable") != "YES":
            failures.append("document_submissions.project_id: expected nullable")
        if cols.get("declared_standard", {}).get("is_nullable") != "YES":
            failures.append("document_submissions.declared_standard: expected nullable (now conditional)")

        cur.execute("""
            SELECT conname FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'document_submissions' AND c.contype = 'c'
        """)
        check_names = {r["conname"] for r in cur.fetchall()}
        for expected in [
            "document_submissions_source_type_check",
            "document_submissions_declared_standard_conditional",
            "document_submissions_project_id_required_by_type",
        ]:
            if expected not in check_names:
                failures.append(f"CHECK constraint missing: {expected}")

        cur.execute("""
            SELECT tgname FROM pg_trigger
             WHERE tgrelid = 'public.document_submissions'::regclass AND NOT tgisinternal
        """)
        triggers = {r["tgname"] for r in cur.fetchall()}
        if "document_submissions_source_type_immutable" not in triggers:
            failures.append("Trigger missing: document_submissions_source_type_immutable")

        # FK name is Postgres-default-generated from ADD COLUMN ... REFERENCES;
        # confirm via pg_constraint's own relationships, not by guessing a name.
        cur.execute("""
            SELECT count(*) AS n FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
              JOIN pg_class ft ON ft.oid = c.confrelid
             WHERE t.relname = 'document_submissions' AND ft.relname = 'projects' AND c.contype = 'f'
        """)
        if cur.fetchone()["n"] == 0:
            failures.append("Foreign key document_submissions.project_id -> projects not found")

    return failures


def prove_constraints(conn) -> list[str]:
    """Rolled back at the end -- proves every CHECK/trigger rejects the case
    it exists to prevent, without persisting any throwaway row."""
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__doc_intake_source_type_phase1_check__",),
            )
            tenant_id = cur.fetchone()[0]

            cur.execute(
                "INSERT INTO public.projects (tenant_id, name) VALUES (%s, %s) RETURNING id",
                (tenant_id, "Phase1 check project"),
            )
            project_id = cur.fetchone()[0]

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

            cols = (
                "(tenant_id, original_filename, storage_key, content_hash, "
                "declared_standard, source_type, project_id)"
            )
            vals = "(%s, 'test.pdf', %s, %s, %s, %s, %s)"

            def _row(hash_suffix, declared_standard, source_type, proj_id):
                return (tenant_id, f"storage/{hash_suffix}", f"hash-{hash_suffix}",
                        declared_standard, source_type, proj_id)

            # Case 1: unrecognised source_type -- must reject (CHECK).
            _try(
                "sp1_unknown_source_type",
                f"INSERT INTO public.document_submissions {cols} VALUES {vals}",
                _row("c1", None, "made_up_type", None),
                psycopg2.errors.CheckViolation,
            )

            # Case 2: declared_standard present on a non-licensed_standard type -- must reject (CHECK).
            _try(
                "sp2_declared_standard_on_wrong_type",
                f"INSERT INTO public.document_submissions {cols} VALUES {vals}",
                _row("c2", "AS 1668.2-2012", "design_guide", None),
                psycopg2.errors.CheckViolation,
            )

            # Case 3: declared_standard absent on licensed_standard -- must reject (CHECK).
            _try(
                "sp3_licensed_standard_missing_declared_standard",
                f"INSERT INTO public.document_submissions {cols} VALUES {vals}",
                _row("c3", None, "licensed_standard", None),
                psycopg2.errors.CheckViolation,
            )

            # Case 4: project_report without project_id -- must reject (CHECK).
            _try(
                "sp4_project_report_missing_project_id",
                f"INSERT INTO public.document_submissions {cols} VALUES {vals}",
                _row("c4", None, "project_report", None),
                psycopg2.errors.CheckViolation,
            )

            # Case 5: design_guide (does not require a project) WITH a project_id
            # -- must reject too, since the CHECK is symmetric, not just a
            # one-directional "at least these types require it".
            _try(
                "sp5_design_guide_with_project_id",
                f"INSERT INTO public.document_submissions {cols} VALUES {vals}",
                _row("c5", None, "design_guide", project_id),
                psycopg2.errors.CheckViolation,
            )

            # Case 6: sanity -- valid licensed_standard succeeds.
            cur.execute("SAVEPOINT sp6")
            cur.execute(
                f"INSERT INTO public.document_submissions {cols} VALUES {vals} RETURNING id",
                _row("c6", "AS 1668.2-2012", "licensed_standard", None),
            )
            licensed_id = cur.fetchone()[0]
            print("  sp6: sanity insert (licensed_standard + declared_standard, no project) succeeded as expected")

            # Case 7: sanity -- valid project_report succeeds.
            cur.execute("SAVEPOINT sp7")
            cur.execute(
                f"INSERT INTO public.document_submissions {cols} VALUES {vals} RETURNING id",
                _row("c7", None, "project_report", project_id),
            )
            print("  sp7: sanity insert (project_report + project_id, no declared_standard) succeeded as expected")

            # Case 8: sanity -- client_guideline is a legal STORED value (API,
            # not the DB, is the actual gate for this one -- Phase 2).
            cur.execute("SAVEPOINT sp8")
            cur.execute(
                f"INSERT INTO public.document_submissions {cols} VALUES {vals}",
                _row("c8", None, "client_guideline", None),
            )
            print("  sp8: sanity insert (client_guideline, DB layer) succeeded as expected -- API rejects this in Phase 2, not the schema")
            cur.execute("ROLLBACK TO SAVEPOINT sp8")

            # Case 9: UPDATE source_type on an existing row -- must reject (trigger).
            _try(
                "sp9_update_source_type",
                "UPDATE public.document_submissions SET source_type = 'design_guide' WHERE id = %s",
                (licensed_id,),
                psycopg2.errors.RaiseException,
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
        print("Proving constraints + immutability trigger...")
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
    print("  - source_type NOT NULL; project_id/declared_standard nullable")
    print("  - All 3 CHECK constraints present; trigger present; FK to projects present")
    print("  - Unrecognised source_type: correctly rejected")
    print("  - declared_standard present on a non-licensed_standard type: correctly rejected")
    print("  - declared_standard absent on licensed_standard: correctly rejected")
    print("  - project_id absent on project_report: correctly rejected")
    print("  - project_id present on design_guide (doesn't require one): correctly rejected")
    print("  - Valid licensed_standard insert: correctly succeeds")
    print("  - Valid project_report insert: correctly succeeds")
    print("  - client_guideline insert at DB layer: correctly succeeds (API is the gate, Phase 2)")
    print("  - UPDATE source_type on an existing row: correctly rejected (immutability trigger)")


if __name__ == "__main__":
    main()
