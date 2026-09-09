"""Answer surface chrome, Phase 2 -- apply
supabase/migrations/0008_terms_acceptance.sql and verify the resulting
schema.

Disposable harness -- same convention as _profile_phase1_apply.py /
_calc_chains_phase1_apply.py. Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _answer_chrome_phase2_apply.py

DDL is idempotent (ADD COLUMN IF NOT EXISTS, safe to re-run). The
round-trip sanity check runs inside a transaction that is always rolled
back, so no throwaway row is ever persisted -- same reasoning as
_profile_phase1_apply.py's own round-trip proof (user_profiles.user_id is a
hard FK to auth.users, so a real --user-id is required for that part).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv
import os

load_dotenv()

MIGRATION_PATH = Path("supabase/migrations/0008_terms_acceptance.sql")


def _connect():
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    ref = urlparse(supabase_url).hostname.split(".")[0]
    host = os.environ.get("SUPABASE_POOLER_HOST", "aws-1-ap-northeast-1.pooler.supabase.com")
    return psycopg2.connect(
        host=host,
        port=5432,
        dbname="postgres",
        user=f"postgres.{ref}",
        password=os.environ["SUPABASE_DATABASE_PASSWORD"],
        connect_timeout=10,
        sslmode="require",
    )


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
            SELECT column_name, data_type FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'user_profiles'
            """
        )
        cols = {r["column_name"]: r["data_type"] for r in cur.fetchall()}
        for col in ["terms_accepted_version", "terms_accepted_at"]:
            if col not in cols:
                failures.append(f"user_profiles: missing column '{col}'")
        if cols.get("terms_accepted_at") not in (None, "timestamp with time zone"):
            failures.append(
                f"terms_accepted_at: expected timestamptz, got {cols.get('terms_accepted_at')!r}"
            )

        # No CHECK constraint on terms_accepted_version -- deliberate, see
        # migration comment (versioning is enforced in application code).
        cur.execute(
            """
            SELECT con.conname FROM pg_constraint con
              JOIN pg_class rel ON rel.oid = con.conrelid
             WHERE rel.relname = 'user_profiles' AND con.contype = 'c'
            """
        )
        check_constraints = [r["conname"] for r in cur.fetchall()]
        if check_constraints:
            failures.append(
                f"user_profiles has unexpected CHECK constraint(s): {check_constraints}"
            )

    return failures


def prove_round_trip(conn, user_id: str) -> list[str]:
    """Insert a real terms-acceptance record for an EXISTING auth.users row
    (passed explicitly via --user-id, never fabricated), read it back
    through the exact shape profile_store.py's get/record functions will
    use, then roll back -- proves the columns work without persisting
    anything.
    """
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute("SAVEPOINT sp1")
            cur.execute(
                """
                INSERT INTO public.user_profiles (user_id, terms_accepted_version, terms_accepted_at)
                VALUES (%s, '2026-09-08', now())
                ON CONFLICT (user_id) DO UPDATE
                    SET terms_accepted_version = EXCLUDED.terms_accepted_version,
                        terms_accepted_at = EXCLUDED.terms_accepted_at
                """,
                (user_id,),
            )
            cur.execute(
                "SELECT terms_accepted_version, terms_accepted_at FROM public.user_profiles WHERE user_id = %s",
                (user_id,),
            )
            row = cur.fetchone()
            if row is None or row[0] != "2026-09-08" or row[1] is None:
                failures.append(f"Round-trip insert/select mismatch: got {row!r}")
            else:
                print("  Round-trip insert + select: OK")
            cur.execute("ROLLBACK TO SAVEPOINT sp1")
    finally:
        conn.rollback()
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--user-id",
        default=None,
        help="A real auth.users UUID to run the round-trip insert/select proof against "
             "(rolled back, nothing persisted). Schema-only verification runs without it.",
    )
    args = parser.parse_args()

    if not MIGRATION_PATH.exists():
        sys.exit(f"ERROR: migration file not found: {MIGRATION_PATH}")

    print("Connecting to Supabase Postgres...")
    conn = _connect()
    try:
        print("Applying migration (idempotent)...")
        apply_migration(conn)
        print("Verifying schema...")
        failures = verify_schema(conn)
        if args.user_id:
            print("Proving round-trip insert/select (rolled back)...")
            failures += prove_round_trip(conn, args.user_id)
        else:
            print("No --user-id given -- skipping round-trip proof (schema-only run).")
    finally:
        conn.close()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("All checks passed:")
    print("  - user_profiles: terms_accepted_version, terms_accepted_at present")
    print("  - No CHECK constraint on terms_accepted_version (deliberate)")
    if args.user_id:
        print("  - Round-trip insert/select proof passed (rolled back, nothing persisted)")


if __name__ == "__main__":
    main()
