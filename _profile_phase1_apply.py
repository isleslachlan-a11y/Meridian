"""Account & Settings Chrome Rework, Phase 1 -- apply
supabase/migrations/0007_user_profiles.sql and verify the resulting schema.

Disposable harness -- same convention as _calc_chains_phase1_apply.py /
_precedent_register_phase1_apply.py. Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _profile_phase1_apply.py

DDL is idempotent (safe to re-run). The round-trip sanity check runs inside
a transaction that is always rolled back, so no throwaway row is ever
persisted -- there is no real auth.users row to attach a real profile row
to here anyway (user_profiles.user_id is a hard FK to auth.users), so the
round-trip below inserts against a real user_id if one is passed via
--user-id, or is skipped (schema-only verification) otherwise.

NOT RUN AS PART OF WRITING THIS FILE -- this mutates the live Supabase
schema and is held for explicit confirmation before execution, per this
session's own operating principle for hard-to-reverse/outward-facing
actions, even though DDL here is idempotent and low-risk.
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

MIGRATION_PATH = Path("supabase/migrations/0007_user_profiles.sql")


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
            SELECT column_name FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'user_profiles'
            """
        )
        cols = {r["column_name"] for r in cur.fetchall()}
        for col in ["user_id", "discipline", "created_at", "updated_at"]:
            if col not in cols:
                failures.append(f"user_profiles: missing column '{col}'")

        # No CHECK constraint expected on discipline -- confirm none exists,
        # since the whole point of this table is to NOT invent an enum yet.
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
                f"user_profiles has unexpected CHECK constraint(s): {check_constraints} "
                f"(discipline was deliberately left unconstrained -- see migration comment)"
            )

        # FK to auth.users -- via pg_constraint directly. The
        # information_schema three-way join (table_constraints +
        # key_column_usage + constraint_column_usage) false-negatives on a
        # cross-schema reference (public -> auth) via this pooler
        # connection; pg_constraint.confrelid::regclass is unambiguous and
        # doesn't depend on information_schema's cross-schema visibility.
        cur.execute("""
            SELECT confrelid::regclass::text AS ref_table
              FROM pg_constraint
             WHERE conrelid = 'public.user_profiles'::regclass AND contype = 'f'
        """)
        fk_targets = {r["ref_table"] for r in cur.fetchall()}
        if "auth.users" not in fk_targets:
            failures.append(f"user_profiles: expected FK to auth.users not found (saw {fk_targets})")

        # RLS enabled
        cur.execute("""
            SELECT rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'user_profiles'
        """)
        row = cur.fetchone()
        if row is None:
            failures.append("user_profiles: table not found in pg_tables")
        elif not row["rowsecurity"]:
            failures.append("RLS not enabled on user_profiles")

    return failures


def prove_round_trip(conn, user_id: str) -> list[str]:
    """Insert a real discipline value for an EXISTING auth.users row (passed
    explicitly via --user-id, never fabricated), read it back through the
    exact query get_user_discipline() uses, then roll back -- proves the
    table + query work without persisting anything.
    """
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute("SAVEPOINT sp1")
            cur.execute(
                """
                INSERT INTO public.user_profiles (user_id, discipline)
                VALUES (%s, 'hydraulic')
                ON CONFLICT (user_id) DO UPDATE SET discipline = EXCLUDED.discipline
                """,
                (user_id,),
            )
            cur.execute(
                "SELECT discipline FROM public.user_profiles WHERE user_id = %s",
                (user_id,),
            )
            row = cur.fetchone()
            if row is None or row[0] != "hydraulic":
                failures.append(f"Round-trip insert/select mismatch: got {row!r}, expected ('hydraulic',)")
            else:
                print("  Round-trip insert + select via get_user_discipline()'s own query: OK")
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
    print("  - user_profiles: all columns, FK to auth.users present")
    print("  - No CHECK constraint on discipline (deliberate)")
    print("  - RLS enabled")
    if args.user_id:
        print("  - Round-trip insert/select proof passed (rolled back, nothing persisted)")


if __name__ == "__main__":
    main()
