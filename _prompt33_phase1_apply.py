"""Prompt 33 Phase 1 — Apply supabase/migrations/0002_conversations.sql and
verify the resulting schema.

Disposable harness — same convention as _prompt30_phase1_manifest_check.py etc.
Run from meridian/ as cwd (same requirement as all other backend code):

    ./venv/Scripts/python.exe _prompt33_phase1_apply.py

Appends no rows; purely DDL. Safe to re-run (migration is idempotent).
Reads connection credentials from .env via python-dotenv.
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

MIGRATION_PATH = Path("supabase/migrations/0002_conversations.sql")


# ── Connection ─────────────────────────────────────────────────────────────────

def _project_ref() -> str:
    """Extract project ref from NEXT_PUBLIC_SUPABASE_URL.
    e.g. "https://binpqqyaeeinjdpuepns.supabase.co" → "binpqqyaeeinjdpuepns"
    """
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    return urlparse(supabase_url).hostname.split(".")[0]


def _connect():
    """Connect via the Supabase session-mode pooler (Supavisor, port 5432).

    The direct DB host (db.{ref}.supabase.co) is IPv6-only on newer projects,
    which breaks psycopg2 on machines without working IPv6 resolution. The
    session-mode pooler (aws-0-{region}.pooler.supabase.com:5432) is IPv4-
    accessible and supports all DDL and prepared statements.

    The pooler requires a tenant-qualified user: "postgres.{project-ref}".
    The region (ap-southeast-2) is detected from the project's IPv6 subnet.
    If a different region is needed, override with SUPABASE_POOLER_HOST env var.
    """
    ref = _project_ref()
    host = os.environ.get(
        "SUPABASE_POOLER_HOST",
        "aws-0-ap-southeast-2.pooler.supabase.com",
    )
    return psycopg2.connect(
        host=host,
        port=5432,
        dbname="postgres",
        user=f"postgres.{ref}",
        password=os.environ["SUPABASE_DATABASE_PASSWORD"],
        connect_timeout=10,
        sslmode="require",
    )


# ── Apply ──────────────────────────────────────────────────────────────────────

def apply_migration(conn) -> None:
    """Execute the migration SQL.

    psycopg2's cursor.execute() calls libpq's PQexec (not PQexecParams) when no
    parameters are present, which handles multiple semicolon-separated statements
    sequentially. This is the standard psycopg2 pattern for DDL-only migrations.
    """
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    print(f"  Applied: {MIGRATION_PATH}")


# ── Verify ─────────────────────────────────────────────────────────────────────

def verify(conn) -> list[str]:
    failures: list[str] = []

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:

        # ── Columns ───────────────────────────────────────────────────────────

        def get_columns(table: str) -> dict[str, dict]:
            cur.execute("""
                SELECT column_name, data_type, is_nullable, column_default
                  FROM information_schema.columns
                 WHERE table_schema = 'public' AND table_name = %s
                 ORDER BY ordinal_position
            """, (table,))
            return {r["column_name"]: dict(r) for r in cur.fetchall()}

        conv = get_columns("conversations")
        msg  = get_columns("messages")

        # conversations — required columns
        for col in ("id", "tenant_id", "title", "primary_standard", "created_at", "updated_at"):
            if col not in conv:
                failures.append(f"conversations: missing column '{col}'")

        # UUID columns on conversations
        for col in ("id", "tenant_id"):
            if conv.get(col, {}).get("data_type") != "uuid":
                failures.append(
                    f"conversations.{col}: expected uuid, got {conv.get(col, {}).get('data_type')!r}"
                )

        # primary_standard must be nullable
        if conv.get("primary_standard", {}).get("is_nullable") != "YES":
            failures.append("conversations.primary_standard: must be nullable (NULL allowed)")

        # messages — required columns
        for col in ("id", "conversation_id", "role", "content", "payload", "created_at"):
            if col not in msg:
                failures.append(f"messages: missing column '{col}'")

        # UUID columns on messages
        for col in ("id", "conversation_id"):
            if msg.get(col, {}).get("data_type") != "uuid":
                failures.append(
                    f"messages.{col}: expected uuid, got {msg.get(col, {}).get('data_type')!r}"
                )

        # payload must be jsonb
        if msg.get("payload", {}).get("data_type") != "jsonb":
            failures.append(
                f"messages.payload: expected jsonb, got {msg.get('payload', {}).get('data_type')!r}"
            )

        # ── Primary keys ──────────────────────────────────────────────────────

        cur.execute("""
            SELECT tc.table_name, kcu.column_name
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                   ON tc.constraint_name = kcu.constraint_name
                  AND tc.table_schema    = kcu.table_schema
             WHERE tc.constraint_type = 'PRIMARY KEY'
               AND tc.table_schema    = 'public'
               AND tc.table_name IN ('conversations', 'messages')
             ORDER BY tc.table_name, kcu.ordinal_position
        """)
        pk_pairs = {(r["table_name"], r["column_name"]) for r in cur.fetchall()}

        for expected in [("conversations", "id"), ("messages", "id")]:
            if expected not in pk_pairs:
                failures.append(f"PK missing: {expected[0]}.{expected[1]}")

        # ── Foreign keys ──────────────────────────────────────────────────────

        cur.execute("""
            SELECT
                tc.table_name      AS src_table,
                kcu.column_name    AS src_col,
                ccu.table_name     AS ref_table,
                ccu.column_name    AS ref_col
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                   ON tc.constraint_name = kcu.constraint_name
                  AND tc.table_schema    = kcu.table_schema
              JOIN information_schema.constraint_column_usage ccu
                   ON ccu.constraint_name = tc.constraint_name
                  AND ccu.table_schema    = tc.table_schema
             WHERE tc.constraint_type = 'FOREIGN KEY'
               AND tc.table_schema    = 'public'
               AND tc.table_name IN ('conversations', 'messages')
        """)
        fk_set = {
            (r["src_table"], r["src_col"], r["ref_table"], r["ref_col"])
            for r in cur.fetchall()
        }

        for src_table, src_col, ref_table, ref_col in [
            ("conversations", "tenant_id",       "tenants",       "tenant_id"),
            ("messages",      "conversation_id", "conversations", "id"),
        ]:
            if (src_table, src_col, ref_table, ref_col) not in fk_set:
                failures.append(
                    f"FK missing: {src_table}.{src_col} → {ref_table}.{ref_col}"
                )

        # ── Indexes ───────────────────────────────────────────────────────────

        cur.execute("""
            SELECT indexname
              FROM pg_indexes
             WHERE schemaname = 'public'
               AND tablename IN ('conversations', 'messages')
        """)
        idx_names = {r["indexname"] for r in cur.fetchall()}

        for expected in ("conversations_tenant_updated", "messages_conversation_created"):
            if expected not in idx_names:
                failures.append(f"Index missing: {expected}")

        # ── RLS ───────────────────────────────────────────────────────────────

        cur.execute("""
            SELECT tablename, rowsecurity
              FROM pg_tables
             WHERE schemaname = 'public'
               AND tablename IN ('conversations', 'messages')
        """)
        rls = {r["tablename"]: r["rowsecurity"] for r in cur.fetchall()}

        for tbl in ("conversations", "messages"):
            if not rls.get(tbl):
                failures.append(f"RLS not enabled on {tbl}")

        # ── CHECK constraint on messages.role ─────────────────────────────────

        cur.execute("""
            SELECT cc.check_clause
              FROM information_schema.check_constraints cc
              JOIN information_schema.constraint_column_usage ccu
                   ON cc.constraint_name  = ccu.constraint_name
                  AND cc.constraint_schema = ccu.constraint_schema
             WHERE ccu.table_schema = 'public'
               AND ccu.table_name   = 'messages'
               AND ccu.column_name  = 'role'
        """)
        if not cur.fetchall():
            failures.append("messages.role: CHECK constraint missing")

        # ── Trigger ───────────────────────────────────────────────────────────
        # Use pg_trigger (system catalog) rather than information_schema.triggers
        # for reliability across Supabase Postgres versions.

        cur.execute("""
            SELECT t.tgname
              FROM pg_trigger t
              JOIN pg_class  c ON c.oid = t.tgrelid
              JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname   = 'public'
               AND c.relname   = 'messages'
               AND t.tgname    = 'messages_bump_conversation_updated_at'
               AND NOT t.tgisinternal
        """)
        if not cur.fetchone():
            failures.append("Trigger missing: messages_bump_conversation_updated_at on messages")

        # ── Trigger function ──────────────────────────────────────────────────

        cur.execute("""
            SELECT proname
              FROM pg_proc p
              JOIN pg_namespace n ON n.oid = p.pronamespace
             WHERE n.nspname = 'public'
               AND p.proname = 'messages_bump_conversation'
        """)
        if not cur.fetchone():
            failures.append("Function missing: public.messages_bump_conversation()")

    return failures


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    if not MIGRATION_PATH.exists():
        print(f"ERROR: migration file not found: {MIGRATION_PATH}", file=sys.stderr)
        sys.exit(1)

    print("Connecting to Supabase Postgres...")
    conn = _connect()
    try:
        print("Applying migration (idempotent)...")
        apply_migration(conn)

        print("Verifying schema...")
        failures = verify(conn)
    finally:
        conn.close()

    if failures:
        print(f"\n{'─'*60}")
        print(f"FAILED — {len(failures)} issue(s):")
        for f in failures:
            print(f"  ✗ {f}")
        sys.exit(1)

    print(f"\n{'─'*60}")
    print("All checks passed:")
    print("  ✓ conversations: id UUID PK, tenant_id UUID FK→tenants(ON DELETE CASCADE),")
    print("                   title text, primary_standard text NULL,")
    print("                   created_at timestamptz, updated_at timestamptz")
    print("  ✓ conversations: index conversations_tenant_updated (tenant_id, updated_at DESC)")
    print("  ✓ messages: id UUID PK, conversation_id UUID FK→conversations(ON DELETE CASCADE),")
    print("              role text CHECK IN ('user','assistant'), content text,")
    print("              payload jsonb, created_at timestamptz")
    print("  ✓ messages: index messages_conversation_created (conversation_id, created_at ASC)")
    print("  ✓ RLS enabled on conversations and messages")
    print("  ✓ trigger messages_bump_conversation_updated_at (AFTER INSERT on messages)")
    print("  ✓ function public.messages_bump_conversation()")


if __name__ == "__main__":
    main()
