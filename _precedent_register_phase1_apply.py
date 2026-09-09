"""Firm Precedent Register Phase 1 -- Apply supabase/migrations/0004_decisions.sql
and verify the resulting schema.

Disposable harness -- same convention as _drawings_phaseA_apply.py. Run from
meridian/ as cwd:

    ./venv/Scripts/python.exe _precedent_register_phase1_apply.py

DDL is idempotent (safe to re-run). Reads connection credentials from .env via
python-dotenv. Uses the session-mode pooler host (same fix applied to
entitlements.py/drawings seeding -- the direct db.{ref}.supabase.co host is
AAAA-only and doesn't resolve from every environment).
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv
import os

load_dotenv()

MIGRATION_PATH = Path("supabase/migrations/0004_decisions.sql")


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
        cur.execute("""
            SELECT column_name, data_type, is_nullable, column_default
              FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'decisions'
             ORDER BY ordinal_position
        """)
        cols = {r["column_name"]: dict(r) for r in cur.fetchall()}

        required = [
            "id", "tenant_id", "project_name", "building_type", "jurisdiction",
            "decision_date", "clause_refs", "decision_statement", "rationale",
            "equipment_spec", "author", "status", "superseded_by", "created_at",
        ]
        for col in required:
            if col not in cols:
                failures.append(f"decisions: missing column '{col}'")

        if cols.get("id", {}).get("data_type") != "uuid":
            failures.append("decisions.id: expected uuid")
        if cols.get("tenant_id", {}).get("data_type") != "uuid":
            failures.append("decisions.tenant_id: expected uuid")
        if cols.get("superseded_by", {}).get("data_type") != "uuid":
            failures.append("decisions.superseded_by: expected uuid")
        if cols.get("clause_refs", {}).get("data_type") != "ARRAY":
            failures.append("decisions.clause_refs: expected array (text[])")
        if cols.get("decision_date", {}).get("data_type") != "date":
            failures.append("decisions.decision_date: expected date")
        for nullable_col in ("equipment_spec", "superseded_by"):
            if cols.get(nullable_col, {}).get("is_nullable") != "YES":
                failures.append(f"decisions.{nullable_col}: must be nullable")

        # PK
        cur.execute("""
            SELECT kcu.column_name
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                   ON tc.constraint_name = kcu.constraint_name
                  AND tc.table_schema    = kcu.table_schema
             WHERE tc.constraint_type = 'PRIMARY KEY'
               AND tc.table_schema    = 'public'
               AND tc.table_name      = 'decisions'
        """)
        pk_cols = {r["column_name"] for r in cur.fetchall()}
        if "id" not in pk_cols:
            failures.append("decisions: PK missing on 'id'")

        # FKs
        cur.execute("""
            SELECT kcu.column_name AS src_col, ccu.table_name AS ref_table,
                   ccu.column_name AS ref_col
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                   ON tc.constraint_name = kcu.constraint_name
                  AND tc.table_schema    = kcu.table_schema
              JOIN information_schema.constraint_column_usage ccu
                   ON ccu.constraint_name = tc.constraint_name
                  AND ccu.table_schema    = tc.table_schema
             WHERE tc.constraint_type = 'FOREIGN KEY'
               AND tc.table_schema    = 'public'
               AND tc.table_name      = 'decisions'
        """)
        fks = {(r["src_col"], r["ref_table"], r["ref_col"]) for r in cur.fetchall()}
        if ("tenant_id", "tenants", "tenant_id") not in fks:
            failures.append("decisions: FK missing tenant_id -> tenants.tenant_id")
        if ("superseded_by", "decisions", "id") not in fks:
            failures.append("decisions: FK missing superseded_by -> decisions.id")

        # CHECK constraint (status enum)
        cur.execute("""
            SELECT con.conname, pg_get_constraintdef(con.oid) AS def
              FROM pg_constraint con
              JOIN pg_class c ON c.oid = con.conrelid
              JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relname = 'decisions'
               AND con.contype = 'c'
        """)
        check_defs = [r["def"] for r in cur.fetchall()]
        if not any("verified" in d and "superseded" in d and "demo" in d for d in check_defs):
            failures.append("decisions: status enum CHECK constraint not found")

        # Indexes
        cur.execute("""
            SELECT indexname FROM pg_indexes
             WHERE schemaname = 'public' AND tablename = 'decisions'
        """)
        idx_names = {r["indexname"] for r in cur.fetchall()}
        for expected in ("decisions_tenant_idx", "decisions_clause_refs_idx"):
            if expected not in idx_names:
                failures.append(f"Index missing: {expected}")

        # RLS
        cur.execute("""
            SELECT rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'decisions'
        """)
        row = cur.fetchone()
        if not row or not row["rowsecurity"]:
            failures.append("RLS not enabled on decisions")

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
    finally:
        conn.close()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("All checks passed:")
    print("  - decisions table: all columns, PK, FK tenant_id->tenants present")
    print("  - FK superseded_by -> decisions.id present")
    print("  - status enum CHECK constraint present")
    print("  - decisions_tenant_idx, decisions_clause_refs_idx (GIN) present")
    print("  - RLS enabled on decisions")


if __name__ == "__main__":
    main()
