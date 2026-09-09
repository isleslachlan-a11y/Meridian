"""Knowledge Hub Phase 2 -- apply supabase/migrations/0005_knowledge_cards.sql
and verify the resulting schema.

Disposable harness -- same convention as _precedent_register_phase1_apply.py.
Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _knowledge_hub_phase2_apply.py

DDL is idempotent (safe to re-run).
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

MIGRATION_PATH = Path("supabase/migrations/0005_knowledge_cards.sql")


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
            SELECT column_name, data_type, is_nullable
              FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'knowledge_cards'
             ORDER BY ordinal_position
        """)
        cols = {r["column_name"]: dict(r) for r in cur.fetchall()}

        required = [
            "id", "tenant_id", "title", "topic", "discipline", "tags", "summary",
            "content", "source", "source_page", "pinned", "ai_generated",
            "colour", "icon", "created_at", "updated_at",
        ]
        for col in required:
            if col not in cols:
                failures.append(f"knowledge_cards: missing column '{col}'")

        if cols.get("id", {}).get("data_type") != "uuid":
            failures.append("knowledge_cards.id: expected uuid")
        if cols.get("tenant_id", {}).get("data_type") != "uuid":
            failures.append("knowledge_cards.tenant_id: expected uuid")
        if cols.get("tags", {}).get("data_type") != "ARRAY":
            failures.append("knowledge_cards.tags: expected array (text[])")
        for nullable_col in ("colour", "icon"):
            if cols.get(nullable_col, {}).get("is_nullable") != "YES":
                failures.append(f"knowledge_cards.{nullable_col}: must be nullable")

        cur.execute("""
            SELECT kcu.column_name
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                   ON tc.constraint_name = kcu.constraint_name
                  AND tc.table_schema    = kcu.table_schema
             WHERE tc.constraint_type = 'PRIMARY KEY'
               AND tc.table_schema    = 'public'
               AND tc.table_name      = 'knowledge_cards'
        """)
        pk_cols = {r["column_name"] for r in cur.fetchall()}
        if "id" not in pk_cols:
            failures.append("knowledge_cards: PK missing on 'id'")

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
               AND tc.table_name      = 'knowledge_cards'
        """)
        fks = {(r["src_col"], r["ref_table"], r["ref_col"]) for r in cur.fetchall()}
        if ("tenant_id", "tenants", "tenant_id") not in fks:
            failures.append("knowledge_cards: FK missing tenant_id -> tenants.tenant_id")

        cur.execute("""
            SELECT indexname FROM pg_indexes
             WHERE schemaname = 'public' AND tablename = 'knowledge_cards'
        """)
        idx_names = {r["indexname"] for r in cur.fetchall()}
        for expected in ("knowledge_cards_tenant_idx", "knowledge_cards_tags_idx"):
            if expected not in idx_names:
                failures.append(f"Index missing: {expected}")

        cur.execute("""
            SELECT rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'knowledge_cards'
        """)
        row = cur.fetchone()
        if not row or not row["rowsecurity"]:
            failures.append("RLS not enabled on knowledge_cards")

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
    print("  - knowledge_cards table: all columns, PK, FK tenant_id->tenants present")
    print("  - knowledge_cards_tenant_idx, knowledge_cards_tags_idx (GIN) present")
    print("  - RLS enabled on knowledge_cards")


if __name__ == "__main__":
    main()
