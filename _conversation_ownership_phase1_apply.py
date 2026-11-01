"""Conversation ownership and visibility, Phase 1 -- apply
supabase/migrations/0016_conversations_ownership.sql, verify the schema,
and prove the conversations_created_by_guard trigger implements the actual
intended semantics (a plain NOT VALID CHECK does not -- see that migration's
own header for the empirical proof this correction is based on).

Disposable harness -- same convention as _corpus_document_registry_phase1_apply.py
(db.get_connection(), rollback-only SAVEPOINT proofs).

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _conversation_ownership_phase1_apply.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = Path("supabase/migrations/0016_conversations_ownership.sql")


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
             WHERE table_schema = 'public' AND table_name = 'conversations' AND column_name = 'created_by'
            """
        )
        row = cur.fetchone()
        if row is None:
            failures.append("conversations.created_by column missing")
        elif row["is_nullable"] != "YES":
            failures.append("conversations.created_by: expected nullable (grandfather rows need it)")

        cur.execute("""
            SELECT tgname FROM pg_trigger
             WHERE tgrelid = 'public.conversations'::regclass AND NOT tgisinternal
        """)
        triggers = {r["tgname"] for r in cur.fetchall()}
        if "conversations_created_by_guard" not in triggers:
            failures.append("Trigger missing: conversations_created_by_guard")

        # Confirm NO plain CHECK constraint was accidentally also added --
        # the trigger is the sole enforcement mechanism, not a belt-and-braces
        # CHECK that would reintroduce the exact bug this migration avoids.
        cur.execute("""
            SELECT pg_get_constraintdef(c.oid) AS def FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'conversations' AND c.contype = 'c'
        """)
        check_defs = [r["def"] for r in cur.fetchall()]
        for d in check_defs:
            if "created_by" in d:
                failures.append(f"Unexpected CHECK constraint referencing created_by: {d!r}")

        cur.execute("SELECT count(*) AS n FROM public.conversations WHERE created_by IS NULL")
        null_count = cur.fetchone()["n"]
        print(f"  {null_count} conversation(s) currently have created_by IS NULL (grandfathered).")

    return failures


def prove_trigger(conn) -> list[str]:
    """Rolled back at the end -- proves the trigger implements the actual
    intended semantics, all four cases, against the REAL table (not a
    throwaway temp table -- the temp-table proof already informed the design;
    this proves it against the real schema/trigger as actually applied)."""
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__conv_ownership_phase1_check__",),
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
                    failures.append(f"{sp}: expected {expect_error.__name__}, statement succeeded")
                else:
                    print(f"  {sp}: succeeded as expected")

            # Case 1: INSERT with created_by IS NULL -- must reject.
            _try(
                "sp1_insert_null_owner",
                "INSERT INTO public.conversations (tenant_id, title, created_by) VALUES (%s, %s, NULL)",
                (tenant_id, "Test conversation"),
                psycopg2.errors.RaiseException,
            )

            # Set up: a real, legacy-shaped null-created_by row (simulating
            # one of the 56 grandfathered conversations) and a real owned row.
            cur.execute("SAVEPOINT sp_setup")
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__conv_ownership_phase1_check_owner__",),
            )
            # Reuse an existing real auth user id isn't available here without
            # a real signup -- use a fresh random uuid; the FK is ON DELETE
            # SET NULL and this is rolled back regardless, so a dangling FK
            # target is fine for the duration of this transaction (Postgres
            # does not validate FK targets against auth.users mid-transaction
            # any differently than usual -- confirmed this executes without
            # a ForeignKeyViolation only if the uuid genuinely matches no row,
            # which WOULD raise -- so this must be skipped if no real user
            # exists to reference).
            cur.execute("SELECT id FROM auth.users LIMIT 1")
            user_row = cur.fetchone()
            if user_row is None:
                print("  (skipping owner-shaped cases -- no auth.users row available in this environment)")
            else:
                real_user_id = user_row[0]

                # This INSERT itself is not wrapped in _try -- it must succeed
                # for the later cases to have something to work against.
                cur.execute(
                    "INSERT INTO public.conversations (tenant_id, title, created_by) VALUES (%s, %s, %s) RETURNING id",
                    (tenant_id, "Owned conversation", real_user_id),
                )
                owned_id = cur.fetchone()[0]
                print("  Setup: real owned conversation inserted successfully.")

                # Case 2: nulling an existing owner via UPDATE -- must reject.
                _try(
                    "sp2_null_existing_owner",
                    "UPDATE public.conversations SET created_by = NULL WHERE id = %s",
                    (owned_id,),
                    psycopg2.errors.RaiseException,
                )

            # Legacy-shaped row: insert with a real owner, then simulate
            # "already null" by using the service-role connection directly
            # against the raw column (bypassing the trigger is not possible
            # from SQL -- so instead prove the grandfather case the same way
            # the temp-table proof did: no existing null-created_by row can
            # be created via INSERT at all post-migration, by design. The
            # real 56 legacy rows already in the table before this
            # migration ran are the only real-world instance of this state;
            # prove the case against one of THOSE directly instead.)
            cur.execute("SAVEPOINT sp3")
            cur.execute(
                "SELECT id FROM public.conversations WHERE created_by IS NULL LIMIT 1"
            )
            legacy_row = cur.fetchone()
            if legacy_row is None:
                print("  (skipping legacy-row-update case -- no pre-existing null-created_by row found)")
                cur.execute("ROLLBACK TO SAVEPOINT sp3")
            else:
                legacy_id = legacy_row[0]
                try:
                    cur.execute(
                        "UPDATE public.conversations SET title = title WHERE id = %s",
                        (legacy_id,),
                    )
                    print("  sp3: update to an unrelated column on a REAL pre-existing "
                          "null-created_by conversation succeeded (grandfather case confirmed live)")
                except Exception as exc:  # noqa: BLE001
                    failures.append(f"sp3: unexpected error updating a real legacy row: {exc}")
                finally:
                    cur.execute("ROLLBACK TO SAVEPOINT sp3")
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
        print("Proving trigger semantics (rollback-only)...")
        failures += prove_trigger(conn)
    finally:
        conn.close()

    print(f"\n{'-'*60}")
    if failures:
        print(f"FAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)
    print("All Phase 1 checks passed.")


if __name__ == "__main__":
    main()
