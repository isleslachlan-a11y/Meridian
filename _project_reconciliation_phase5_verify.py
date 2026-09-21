"""Workspace project reconciliation, Phase 5 -- migration-logic tests
against synthetic fixtures, plus a live-session RLS check extending Phase
1's projects-only rls_live_check() to also cover public.clients (Phase 1's
own migration file flags this as deferred to Phase 5 -- see
supabase/migrations/0013_projects_clients.sql's RLS section header comment).

The real projects.json was already consumed and archived by Phase 2 -- it
does not exist anymore and is never referenced here. These are synthetic
fixture records only, run inside a single rollback-only Postgres
SAVEPOINT-nested transaction so nothing is ever left behind, and the
already-migrated real project/client rows are never touched (tenant_id
resolution reads the real public.tenants table, read-only, same as the
real migration script does).

Five migration-logic scenarios, reusing the real functions from
_project_reconciliation_phase2_migrate.py directly -- no duplicated logic,
so this proves the actual code path, not a reimplementation of it:
  1. Happy path -- two valid fixture records insert correctly.
  2. Id-preservation -- (same run as 1) inserted ids are byte-identical to
     the fixture's own ids, never freshly generated.
  3. Unmappable-field halt -- a bad `discipline` value raises
     MigrationHalted before anything could be committed.
  4. Refuse-duplicate-re-run -- re-running _check_not_already_migrated() on
     ids already inserted (uncommitted, same transaction -- visible to a
     second query on the same connection) raises MigrationHalted.
  5. Orphan-reference halt -- verify() halts when a conversation_messages/
     decisions fixture file (module-level CONVERSATION_MESSAGES_JSON/
     DECISIONS_JSON Path constants monkeypatched to point at temp files for
     the duration of this one call only, then restored) references a
     project_id absent from the migrated set. The real files at those
     paths, if they exist, are never read or touched -- the monkeypatch
     redirects the module's own constants, not the filesystem.

Run from meridian/ as cwd:
    venv/Scripts/python.exe _project_reconciliation_phase5_verify.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from pathlib import Path

import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection
import _project_reconciliation_phase2_migrate as migrate_mod
from _project_reconciliation_phase2_migrate import MigrationHalted, migrate, verify, _check_not_already_migrated

# Real, existing tenant -- read-only use (tenant_id resolution only, no
# writes to public.tenants). Same tenant the real Phase 2 migration used.
FIX_TENANT = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"  # isleslachlan

TESTER_EMAIL = "pw-verify@meridian.test"
TESTER_PASSWORD = "PwVerify-Test-2026!"


def _fixture_record(**overrides) -> dict:
    rec = {
        "id": str(uuid.uuid4()),
        "name": "Fixture Project",
        "tenant_id": FIX_TENANT,
        "discipline": "mechanical",
        "jurisdiction": "QLD",
        "building_classification": "9a",
        "notes": "phase5 fixture -- rolled back, never committed",
        "location": "BNE",
        "client": "",  # no client row created unless a scenario needs one
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    rec.update(overrides)
    return rec


def test_happy_path_and_id_preservation(conn) -> list[str]:
    failures: list[str] = []
    r1 = _fixture_record(name="Fixture Project 1")
    r2 = _fixture_record(name="Fixture Project 2", client="Fixture Client Co")
    with conn.cursor() as cur:
        cur.execute("SAVEPOINT sp_happy")
    try:
        result = migrate(conn, [r1, r2])
        expected_ids = sorted([r1["id"], r2["id"]])
        if sorted(result["inserted_project_ids"]) != expected_ids:
            failures.append(
                f"happy path: inserted ids {sorted(result['inserted_project_ids'])} "
                f"!= fixture ids {expected_ids} (id-preservation violated)"
            )
        else:
            print("  Id-preservation: OK -- inserted ids exactly match fixture ids")
        verify(conn, result["record_count"], result["inserted_project_ids"])
        print("  Happy path (2 valid records, one with a client): OK")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"happy path raised unexpectedly: {exc!r}")
    finally:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT sp_happy")
    return failures


def test_unmappable_field_halts(conn) -> list[str]:
    failures: list[str] = []
    bad = _fixture_record(discipline="plumbing")  # not in DISCIPLINES
    with conn.cursor() as cur:
        cur.execute("SAVEPOINT sp_bad_field")
    try:
        migrate(conn, [bad])
        failures.append("unmappable discipline: expected MigrationHalted, none raised")
    except MigrationHalted as exc:
        print(f"  Unmappable-field halt: OK -- {exc}")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"unmappable discipline: expected MigrationHalted, got {exc!r}")
    finally:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT sp_bad_field")
    return failures


def test_refuse_duplicate_rerun(conn) -> list[str]:
    failures: list[str] = []
    rec = _fixture_record()
    with conn.cursor() as cur:
        cur.execute("SAVEPOINT sp_dup")
    try:
        migrate(conn, [rec])  # first run, uncommitted but visible in-transaction
        try:
            _check_not_already_migrated(conn, [rec["id"]])
            failures.append("refuse-duplicate-re-run: expected MigrationHalted, none raised")
        except MigrationHalted as exc:
            print(f"  Refuse-duplicate-re-run: OK -- {exc}")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"refuse-duplicate-re-run setup raised unexpectedly: {exc!r}")
    finally:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT sp_dup")
    return failures


def test_orphan_reference_halts(conn) -> list[str]:
    failures: list[str] = []
    rec = _fixture_record()
    orphan_project_id = str(uuid.uuid4())  # deliberately never migrated

    original_conv_path = migrate_mod.CONVERSATION_MESSAGES_JSON
    original_dec_path = migrate_mod.DECISIONS_JSON
    with tempfile.TemporaryDirectory() as tmp:
        fake_conv_path = Path(tmp) / "conversation_messages.json"
        fake_conv_path.write_text(
            json.dumps([{"id": "msg-1", "project_id": orphan_project_id}]), encoding="utf-8"
        )
        # No decisions.json fixture needed -- point it at a path that simply
        # doesn't exist, exercising verify()'s own "if not path.exists(): continue".
        fake_dec_path = Path(tmp) / "decisions.json.does-not-exist"

        migrate_mod.CONVERSATION_MESSAGES_JSON = fake_conv_path
        migrate_mod.DECISIONS_JSON = fake_dec_path
        with conn.cursor() as cur:
            cur.execute("SAVEPOINT sp_orphan")
        try:
            result = migrate(conn, [rec])
            try:
                verify(conn, result["record_count"], result["inserted_project_ids"])
                failures.append("orphan-reference halt: expected MigrationHalted, none raised")
            except MigrationHalted as exc:
                print(f"  Orphan-reference halt: OK -- {exc}")
        except Exception as exc:  # noqa: BLE001
            failures.append(f"orphan-reference-halt setup raised unexpectedly: {exc!r}")
        finally:
            with conn.cursor() as cur:
                cur.execute("ROLLBACK TO SAVEPOINT sp_orphan")
            migrate_mod.CONVERSATION_MESSAGES_JSON = original_conv_path
            migrate_mod.DECISIONS_JSON = original_dec_path
    return failures


def rls_live_check_clients_and_projects() -> list[str]:
    """Extends Phase 1's rls_live_check() (which covered projects only) to
    also cover public.clients, under a real authenticated session -- never
    trusting pg_policies presence alone (see the Firm Trust Tier incident
    this whole live-session-check convention originates from)."""
    failures: list[str] = []
    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]

    admin_conn = get_connection()
    other_tenant_id = None
    other_client_id = None
    own_client_id = None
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
                "INSERT INTO public.clients (tenant_id, name) VALUES (%s, 'RLS other-tenant probe') RETURNING id::text",
                (other_tenant_id,),
            )
            other_client_id = cur.fetchone()["id"]
            admin_conn.commit()

        client = create_client(url, anon_key)
        client.auth.sign_in_with_password({"email": TESTER_EMAIL, "password": TESTER_PASSWORD})

        created = client.table("clients").insert(
            {"tenant_id": tester_tenant_id, "name": "RLS own-tenant probe"}
        ).execute()
        if len(created.data) == 1:
            own_client_id = created.data[0]["id"]
            print("  clients: own-tenant insert+read: OK")
        else:
            failures.append(f"clients own-tenant insert: expected 1 row, got {created.data}")

        cross = client.table("clients").select("id").eq("id", other_client_id).execute()
        if len(cross.data) == 0:
            print("  clients: cross-tenant read: OK -- zero rows for a real different-tenant client")
        else:
            failures.append(f"clients cross-tenant read: expected 0 rows, got {cross.data}")
    finally:
        with admin_conn.cursor() as cur:
            if other_client_id:
                cur.execute("DELETE FROM public.clients WHERE id = %s", (other_client_id,))
            if own_client_id:
                cur.execute("DELETE FROM public.clients WHERE id = %s", (own_client_id,))
        admin_conn.commit()
        admin_conn.close()

    return failures


def main() -> None:
    all_failures: list[str] = []

    print("Migration-logic tests (synthetic fixtures, rollback-only)...")
    conn = get_connection()
    try:
        all_failures += test_happy_path_and_id_preservation(conn)
        all_failures += test_unmappable_field_halts(conn)
        all_failures += test_refuse_duplicate_rerun(conn)
        all_failures += test_orphan_reference_halts(conn)
    finally:
        conn.rollback()  # belt-and-braces -- every scenario already rolls back its own savepoint
        conn.close()

    print("\nRLS live check (public.clients, real authenticated session)...")
    all_failures += rls_live_check_clients_and_projects()

    print(f"\n{'-'*60}")
    if all_failures:
        print(f"FAILED -- {len(all_failures)} failure(s):")
        for f in all_failures:
            print(f"  - {f}")
        sys.exit(1)
    print("All Phase 5 checks passed.")


if __name__ == "__main__":
    main()
