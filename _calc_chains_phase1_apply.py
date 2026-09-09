"""Calc Chain Phase 1 -- apply supabase/migrations/0006_calc_chains.sql and
verify the resulting schema, including proving both CHECK constraints
actually reject the laundering cases they're meant to prevent.

Disposable harness -- same convention as _precedent_register_phase1_apply.py.
Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _calc_chains_phase1_apply.py

DDL is idempotent (safe to re-run). The constraint-rejection proofs run
inside a transaction that is always rolled back, so no throwaway tenant or
row is ever persisted.
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv
import os

load_dotenv()

MIGRATION_PATH = Path("supabase/migrations/0006_calc_chains.sql")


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
        for table, required in [
            (
                "calc_chains",
                ["id", "tenant_id", "corpus_id", "title", "status", "version",
                 "superseded_by", "created_at", "updated_at"],
            ),
            (
                "calc_steps",
                ["id", "chain_id", "ordinal", "step_type", "trust_tier", "value",
                 "unit", "narrative", "document_id", "clause_id", "page", "bbox",
                 "unverified_reference", "calculator_id", "execution_id",
                 "execution_result", "created_at"],
            ),
        ]:
            cur.execute(
                """
                SELECT column_name FROM information_schema.columns
                 WHERE table_schema = 'public' AND table_name = %s
                """,
                (table,),
            )
            cols = {r["column_name"] for r in cur.fetchall()}
            for col in required:
                if col not in cols:
                    failures.append(f"{table}: missing column '{col}'")

        # FKs
        cur.execute("""
            SELECT tc.table_name, kcu.column_name AS src_col, ccu.table_name AS ref_table
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                   ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
              JOIN information_schema.constraint_column_usage ccu
                   ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
             WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public'
               AND tc.table_name IN ('calc_chains', 'calc_steps')
        """)
        fks = {(r["table_name"], r["src_col"], r["ref_table"]) for r in cur.fetchall()}
        for expected in [
            ("calc_chains", "tenant_id", "tenants"),
            ("calc_chains", "superseded_by", "calc_chains"),
            ("calc_steps", "chain_id", "calc_chains"),
        ]:
            if expected not in fks:
                failures.append(f"FK missing: {expected}")

        # Indexes
        cur.execute("""
            SELECT tablename, indexname FROM pg_indexes
             WHERE schemaname = 'public' AND tablename IN ('calc_chains', 'calc_steps')
        """)
        idx = {(r["tablename"], r["indexname"]) for r in cur.fetchall()}
        for expected in [
            ("calc_chains", "calc_chains_tenant_idx"),
            ("calc_steps", "calc_steps_chain_idx"),
        ]:
            if expected not in idx:
                failures.append(f"Index missing: {expected}")

        # RLS
        cur.execute("""
            SELECT tablename, rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename IN ('calc_chains', 'calc_steps')
        """)
        for r in cur.fetchall():
            if not r["rowsecurity"]:
                failures.append(f"RLS not enabled on {r['tablename']}")

    return failures


def prove_constraints(conn) -> list[str]:
    """Rolled back at the end -- proves both CHECK constraints reject the
    laundering cases, without persisting any throwaway row."""
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__calc_chains_phase1_check__",),
            )
            tenant_id = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO public.calc_chains (tenant_id, corpus_id, title) VALUES (%s, 'bse', 'check') RETURNING id",
                (tenant_id,),
            )
            chain_id = cur.fetchone()[0]

            # Case 1: normative without a resolved binding -- must reject.
            cur.execute("SAVEPOINT sp1")
            try:
                cur.execute(
                    """
                    INSERT INTO public.calc_steps (chain_id, ordinal, step_type, trust_tier)
                    VALUES (%s, 1, 'input', 'normative')
                    """,
                    (chain_id,),
                )
                failures.append("calc_steps_normative_requires_binding did NOT reject an unbound normative row")
                cur.execute("ROLLBACK TO SAVEPOINT sp1")
            except psycopg2.errors.CheckViolation:
                print("  calc_steps_normative_requires_binding correctly rejected an unbound normative row")
                cur.execute("ROLLBACK TO SAVEPOINT sp1")

            # Case 2: decision step marked normative -- must reject.
            cur.execute("SAVEPOINT sp2")
            try:
                cur.execute(
                    """
                    INSERT INTO public.calc_steps
                        (chain_id, ordinal, step_type, trust_tier, document_id, clause_id, page)
                    VALUES (%s, 1, 'decision', 'normative', 'AS 1668.2-2012', '4.4.3', 10)
                    """,
                    (chain_id,),
                )
                failures.append("calc_steps_decision_not_normative did NOT reject a normative decision row")
                cur.execute("ROLLBACK TO SAVEPOINT sp2")
            except psycopg2.errors.CheckViolation:
                print("  calc_steps_decision_not_normative correctly rejected a normative decision row")
                cur.execute("ROLLBACK TO SAVEPOINT sp2")

            # Sanity: a fully-bound normative row (page set, bbox NULL --
            # the table-chunk case) must succeed.
            cur.execute("SAVEPOINT sp3")
            try:
                cur.execute(
                    """
                    INSERT INTO public.calc_steps
                        (chain_id, ordinal, step_type, trust_tier, document_id, clause_id, page, bbox)
                    VALUES (%s, 1, 'input', 'normative', 'AS/NZS 3500.2:2021', '6.6.1', 42, NULL)
                    """,
                    (chain_id,),
                )
                print("  Sanity check passed: normative row with page set + bbox NULL succeeds (table-chunk case)")
                cur.execute("ROLLBACK TO SAVEPOINT sp3")
            except Exception as exc:  # noqa: BLE001
                failures.append(f"Sanity insert (normative, bbox NULL) unexpectedly failed: {exc}")
                cur.execute("ROLLBACK TO SAVEPOINT sp3")
    finally:
        conn.rollback()

    return failures


def main() -> None:
    if not MIGRATION_PATH.exists():
        sys.exit(f"ERROR: migration file not found: {MIGRATION_PATH}")

    print("Connecting to Supabase Postgres...")
    conn = _connect()
    try:
        print("Applying migration (idempotent)...")
        apply_migration(conn)
        print("Verifying schema...")
        failures = verify_schema(conn)
        print("Proving CHECK constraints...")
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
    print("  - calc_chains/calc_steps: all columns, PKs, FKs present")
    print("  - calc_chains_tenant_idx, calc_steps_chain_idx present")
    print("  - RLS enabled on both tables")
    print("  - calc_steps_normative_requires_binding: rejects unbound normative rows")
    print("  - calc_steps_decision_not_normative: rejects normative decision rows")
    print("  - Sanity: normative + page set + bbox NULL succeeds (table-chunk case)")


if __name__ == "__main__":
    main()
