"""Drawing Library Phase A -- Apply supabase/migrations/0003_drawings.sql,
verify the resulting schema, and prove the anti-laundering CHECK constraint
rejects a project_precedent + validated insert.

Disposable harness -- same convention as _prompt33_phase1_apply.py etc.
Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _drawings_phaseA_apply.py

DDL is idempotent (safe to re-run). The constraint-rejection proof runs
inside a transaction that is always rolled back at the end, so it never
persists a throwaway tenant or drawing row -- same "no rows appended"
posture as _prompt33_phase1_apply.py, just via rollback instead of avoidance
(a real FK-satisfying insert needs a real tenant_id to reference).
Reads connection credentials from .env via python-dotenv.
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

MIGRATION_PATH = Path("supabase/migrations/0003_drawings.sql")


# ── Connection ─────────────────────────────────────────────────────────────────
# entitlements.py/pg_store.py's direct db.{ref}.supabase.co host is AAAA-only
# and doesn't resolve from this machine (no working IPv6 stack) --
# "could not translate host name". _prompt33_phase1_apply.py's session-pooler
# workaround also failed here because its hardcoded default region
# (aws-0-ap-southeast-2) doesn't host this project. Probed the actual
# session-pooler region directly (tried aws-0/aws-1 x all AWS regions x
# ports 5432/6543); this project's pooler is aws-1-ap-northeast-1.

def _project_ref() -> str:
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    return urlparse(supabase_url).hostname.split(".")[0]


def _connect():
    ref = _project_ref()
    host = os.environ.get(
        "SUPABASE_POOLER_HOST",
        "aws-1-ap-northeast-1.pooler.supabase.com",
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
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    print(f"  Applied: {MIGRATION_PATH}")


# ── Verify schema ────────────────────────────────────────────────────────────────

def verify_schema(conn) -> list[str]:
    failures: list[str] = []

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:

        cur.execute("""
            SELECT column_name, data_type, is_nullable
              FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'drawings'
             ORDER BY ordinal_position
        """)
        cols = {r["column_name"]: dict(r) for r in cur.fetchall()}

        required = [
            "id", "tenant_id", "tier", "validation_status", "discipline",
            "drawing_no", "revision", "title", "project", "drawn_by",
            "checked_by", "approved_by", "drawing_date", "referenced_standards",
            "superseded_edition", "note", "source_ref", "search_vec", "created_at",
        ]
        for col in required:
            if col not in cols:
                failures.append(f"drawings: missing column '{col}'")

        if cols.get("id", {}).get("data_type") != "uuid":
            failures.append("drawings.id: expected uuid")
        if cols.get("tenant_id", {}).get("data_type") != "uuid":
            failures.append("drawings.tenant_id: expected uuid")
        if cols.get("referenced_standards", {}).get("data_type") != "jsonb":
            failures.append("drawings.referenced_standards: expected jsonb")
        if cols.get("search_vec", {}).get("data_type") != "tsvector":
            failures.append("drawings.search_vec: expected tsvector")
        for nullable_col in ("revision", "project", "drawn_by", "checked_by",
                              "approved_by", "superseded_edition", "note", "source_ref"):
            if cols.get(nullable_col, {}).get("is_nullable") != "YES":
                failures.append(f"drawings.{nullable_col}: must be nullable")

        # PK
        cur.execute("""
            SELECT kcu.column_name
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                   ON tc.constraint_name = kcu.constraint_name
                  AND tc.table_schema    = kcu.table_schema
             WHERE tc.constraint_type = 'PRIMARY KEY'
               AND tc.table_schema    = 'public'
               AND tc.table_name      = 'drawings'
        """)
        pk_cols = {r["column_name"] for r in cur.fetchall()}
        if "id" not in pk_cols:
            failures.append("drawings: PK missing on 'id'")

        # FK tenant_id -> tenants.tenant_id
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
               AND tc.table_name      = 'drawings'
        """)
        fks = {(r["src_col"], r["ref_table"], r["ref_col"]) for r in cur.fetchall()}
        if ("tenant_id", "tenants", "tenant_id") not in fks:
            failures.append("drawings: FK missing tenant_id -> tenants.tenant_id")

        # CHECK constraints present (enum checks + anti-laundering guard)
        cur.execute("""
            SELECT con.conname, pg_get_constraintdef(con.oid) AS def
              FROM pg_constraint con
              JOIN pg_class c ON c.oid = con.conrelid
              JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relname = 'drawings'
               AND con.contype = 'c'
        """)
        check_defs = [r["def"] for r in cur.fetchall()]
        if not any("project_precedent" in d and "validated" in d for d in check_defs):
            failures.append("drawings: anti-laundering CHECK constraint not found")

        # Indexes
        cur.execute("""
            SELECT indexname FROM pg_indexes
             WHERE schemaname = 'public' AND tablename = 'drawings'
        """)
        idx_names = {r["indexname"] for r in cur.fetchall()}
        for expected in ("drawings_tenant_idx", "drawings_search_vec_idx"):
            if expected not in idx_names:
                failures.append(f"Index missing: {expected}")

        # Trigger + function
        cur.execute("""
            SELECT t.tgname
              FROM pg_trigger t
              JOIN pg_class c ON c.oid = t.tgrelid
              JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relname = 'drawings'
               AND t.tgname = 'drawings_search_vec_trigger'
               AND NOT t.tgisinternal
        """)
        if not cur.fetchone():
            failures.append("Trigger missing: drawings_search_vec_trigger on drawings")

        cur.execute("""
            SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
             WHERE n.nspname = 'public' AND p.proname = 'drawings_update_search_vec'
        """)
        if not cur.fetchone():
            failures.append("Function missing: public.drawings_update_search_vec()")

        # RLS
        cur.execute("""
            SELECT rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'drawings'
        """)
        row = cur.fetchone()
        if not row or not row["rowsecurity"]:
            failures.append("RLS not enabled on drawings")

    return failures


# ── Prove the CHECK constraint rejects precedent+validated ─────────────────────

def prove_constraint_rejects_precedent_validated(conn) -> list[str]:
    """Runs entirely inside a transaction that is rolled back at the end --
    no throwaway tenant or drawing row is ever persisted."""
    failures: list[str] = []
    # Clear any idle-in-transaction state left by verify_schema()'s unclosed
    # reads before starting a fresh transaction here.
    conn.rollback()
    try:
        with conn.cursor() as cur:
            # Throwaway tenant, satisfies the tenant_id FK; rolled back below.
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__drawings_phaseA_check__",),
            )
            tenant_id = cur.fetchone()[0]

            cur.execute("SAVEPOINT before_bad_insert")
            rejected = False
            try:
                cur.execute(
                    """
                    INSERT INTO public.drawings
                        (tenant_id, tier, validation_status, discipline,
                         drawing_no, title, drawing_date)
                    VALUES (%s, 'project_precedent', 'validated', 'hydraulic',
                            'TEST-001', 'Constraint rejection test', '2026')
                    """,
                    (tenant_id,),
                )
            except psycopg2.errors.CheckViolation as exc:
                rejected = True
                print(f"  CHECK constraint correctly rejected the insert: {exc}".strip())
                cur.execute("ROLLBACK TO SAVEPOINT before_bad_insert")

            if not rejected:
                failures.append(
                    "CHECK constraint did NOT reject a project_precedent + validated insert"
                )

            # Sanity: the same insert with validation_status='unverified' must succeed.
            cur.execute("SAVEPOINT before_good_insert")
            try:
                cur.execute(
                    """
                    INSERT INTO public.drawings
                        (tenant_id, tier, validation_status, discipline,
                         drawing_no, title, drawing_date)
                    VALUES (%s, 'project_precedent', 'unverified', 'hydraulic',
                            'TEST-002', 'Constraint sanity test', '2026')
                    """,
                    (tenant_id,),
                )
                print("  Sanity check passed: project_precedent + unverified insert succeeds")
            except Exception as exc:  # noqa: BLE001
                failures.append(f"Sanity insert (precedent+unverified) unexpectedly failed: {exc}")
                cur.execute("ROLLBACK TO SAVEPOINT before_good_insert")
    finally:
        conn.rollback()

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
        failures = verify_schema(conn)

        print("Proving the anti-laundering CHECK constraint...")
        failures += prove_constraint_rejects_precedent_validated(conn)
    finally:
        conn.close()

    if failures:
        print(f"\n{'-'*60}")
        print(f"FAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("All checks passed:")
    print("  - drawings table: all columns, PK, FK tenant_id->tenants present")
    print("  - anti-laundering CHECK constraint present and enforced")
    print("  - drawings_tenant_idx, drawings_search_vec_idx (GIN) present")
    print("  - drawings_search_vec_trigger + function present")
    print("  - RLS enabled on drawings")
    print("  - project_precedent + validated insert: REJECTED")
    print("  - project_precedent + unverified insert: succeeds (sanity)")


if __name__ == "__main__":
    main()
