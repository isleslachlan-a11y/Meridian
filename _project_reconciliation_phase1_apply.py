"""Workspace project reconciliation Phase 1 -- apply
supabase/migrations/0013_projects_clients.sql, verify the schema, and prove
RLS under a REAL authenticated session from the start (not just
pg_policies presence) -- learned directly from the Firm Trust Tier
incident, where checking policy definitions alone let a non-functional
policy through twice.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _project_reconciliation_phase1_apply.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = Path("supabase/migrations/0013_projects_clients.sql")
TESTER_EMAIL = "pw-verify@meridian.test"
TESTER_PASSWORD = "PwVerify-Test-2026!"


def apply_migration(conn) -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    print(f"  Applied: {MIGRATION_PATH}")


def verify_schema(conn) -> list[str]:
    failures: list[str] = []
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        for table, cols in [
            ("clients", ["id", "tenant_id", "name", "created_at"]),
            ("projects", [
                "id", "tenant_id", "name", "job_number", "client_id", "discipline",
                "notes", "location", "ncc_building_classes", "climate_zone",
                "jurisdiction", "status", "created_by", "created_at", "updated_at",
            ]),
        ]:
            cur.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name=%s",
                (table,),
            )
            present = {r["column_name"] for r in cur.fetchall()}
            for c in cols:
                if c not in present:
                    failures.append(f"{table}: missing column '{c}'")

        for table, col in [("conversations", "project_id"), ("calc_chains", "project_id")]:
            cur.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name=%s AND column_name=%s",
                (table, col),
            )
            if not cur.fetchall():
                failures.append(f"{table}: missing column '{col}'")

        cur.execute("""
            SELECT conname FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'projects' AND c.contype IN ('c', 'u')
        """)
        names = {r["conname"] for r in cur.fetchall()}
        for expected in ["projects_job_number_unique_per_tenant"]:
            if expected not in names:
                failures.append(f"constraint missing: {expected}")

        for table in ("clients", "projects"):
            cur.execute(
                "SELECT rowsecurity FROM pg_tables WHERE schemaname='public' AND tablename=%s",
                (table,),
            )
            row = cur.fetchone()
            if not row or not row["rowsecurity"]:
                failures.append(f"RLS not enabled on {table}")

        cur.execute("""
            SELECT tablename, policyname FROM pg_policies
             WHERE schemaname='public' AND tablename IN ('clients','projects')
        """)
        policies = {(r["tablename"], r["policyname"]) for r in cur.fetchall()}
        for expected in [
            ("clients", "clients_tenant_select"), ("clients", "clients_tenant_insert"),
            ("projects", "projects_tenant_select"), ("projects", "projects_tenant_insert"),
            ("projects", "projects_tenant_update"),
        ]:
            if expected not in policies:
                failures.append(f"RLS policy missing: {expected}")
    return failures


def prove_constraints(conn) -> list[str]:
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__project_reconciliation_phase1_check__",),
            )
            tenant_id = cur.fetchone()[0]

            def _try(sp, sql, params, expect_error):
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
                    failures.append(f"{sp}: expected {expect_error.__name__}, succeeded")
                else:
                    print(f"  {sp}: succeeded as expected")

            # Unrecognised building class -- must reject.
            _try(
                "sp1_bad_building_class",
                "INSERT INTO public.projects (tenant_id, name, ncc_building_classes) "
                "VALUES (%s, 'x', %s)",
                (tenant_id, ["99z"]),
                psycopg2.errors.CheckViolation,
            )
            # Unrecognised climate zone -- must reject.
            _try(
                "sp2_bad_climate_zone",
                "INSERT INTO public.projects (tenant_id, name, climate_zone) VALUES (%s, 'x', %s)",
                (tenant_id, "9"),
                psycopg2.errors.CheckViolation,
            )
            # Duplicate job_number within one tenant -- must reject.
            cur.execute("SAVEPOINT sp3setup")
            cur.execute(
                "INSERT INTO public.projects (tenant_id, name, job_number) VALUES (%s, 'a', 'JOB-1')",
                (tenant_id,),
            )
            _try(
                "sp3_duplicate_job_number",
                "INSERT INTO public.projects (tenant_id, name, job_number) VALUES (%s, 'b', 'JOB-1')",
                (tenant_id,),
                psycopg2.errors.UniqueViolation,
            )
            # Two NULL job_numbers in the same tenant -- must succeed (standard NULL semantics).
            _try(
                "sp4_two_null_job_numbers",
                "INSERT INTO public.projects (tenant_id, name) VALUES (%s, 'c')",
                (tenant_id,),
                None,
            )
    finally:
        conn.rollback()
    return failures


def rls_live_check() -> list[str]:
    failures: list[str] = []
    import os

    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]

    admin_conn = get_connection()
    other_tenant_id = None
    other_project_id = None
    own_project_id = None
    try:
        with admin_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT au.tenant_id::text FROM public.app_users au "
                "JOIN auth.users u ON u.id = au.user_id WHERE u.email = %s",
                (TESTER_EMAIL,),
            )
            row = cur.fetchone()
            if row is None:
                return [f"{TESTER_EMAIL} has no app_users row -- run _setup_pw_test_account.py first."]
            tester_tenant_id = row["tenant_id"]

            cur.execute(
                "SELECT tenant_id::text FROM public.tenants WHERE tenant_id <> %s LIMIT 1",
                (tester_tenant_id,),
            )
            other = cur.fetchone()
            other_tenant_id = other["tenant_id"]
            cur.execute(
                "INSERT INTO public.projects (tenant_id, name) VALUES (%s, 'RLS other-tenant probe') RETURNING id::text",
                (other_tenant_id,),
            )
            other_project_id = cur.fetchone()["id"]
            admin_conn.commit()

        client = create_client(url, anon_key)
        client.auth.sign_in_with_password({"email": TESTER_EMAIL, "password": TESTER_PASSWORD})

        # Own-tenant insert + read, through RLS (not the service-role connection).
        created = client.table("projects").insert({"tenant_id": tester_tenant_id, "name": "RLS own-tenant probe"}).execute()
        if len(created.data) == 1:
            own_project_id = created.data[0]["id"]
            print("  Own-tenant insert+read: OK")
        else:
            failures.append(f"Own-tenant insert: expected 1 row, got {created.data}")

        cross = client.table("projects").select("id").eq("id", other_project_id).execute()
        if len(cross.data) == 0:
            print("  Cross-tenant read: OK -- zero rows for a real different-tenant project")
        else:
            failures.append(f"Cross-tenant read: expected 0 rows, got {cross.data}")
    finally:
        with admin_conn.cursor() as cur:
            if other_project_id:
                cur.execute("DELETE FROM public.projects WHERE id = %s", (other_project_id,))
            if own_project_id:
                cur.execute("DELETE FROM public.projects WHERE id = %s", (own_project_id,))
        admin_conn.commit()
        admin_conn.close()

    return failures


def main() -> None:
    if not MIGRATION_PATH.exists():
        sys.exit(f"ERROR: migration file not found: {MIGRATION_PATH}")

    print("Connecting to Supabase Postgres...")
    conn = get_connection()
    failures: list[str] = []
    try:
        print("Applying migration (idempotent)...")
        apply_migration(conn)
        print("Verifying schema...")
        failures += verify_schema(conn)
        print("Proving constraints...")
        failures += prove_constraints(conn)
    finally:
        conn.close()

    print("Proving RLS under a real authenticated session...")
    failures += rls_live_check()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}\nAll Phase 1 checks passed (schema + constraints + real-session RLS).")


if __name__ == "__main__":
    main()
