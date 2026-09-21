"""Workspace project reconciliation Phase 2 -- migrate projects.json into
public.projects/public.clients, once, inside a single transaction.

Sequencing (why): the DB transaction (insert + verify) happens FIRST and is
committed only if verification passes. projects.json is archived (moved,
not deleted) ONLY AFTER a successful commit -- so any failure leaves
projects.json completely untouched at its original path, safe to retry.
File operations aren't transactional with Postgres, so this ordering is the
only way to guarantee "the JSON file never gets moved unless the migration
actually succeeded."

ROLLBACK PATH (documented here, not in DEPLOY.md -- see the Phase 2 report:
DEPLOY.md does not exist on this branch, confirmed via ls before writing
this; CLAUDE.md itself already notes it exists only on the unmerged
deploy/single-vps-tester-gate branch):
  1. If this script exits non-zero, the DB transaction was already rolled
     back automatically (see `finally: conn.rollback()` below) -- nothing
     to undo in Postgres. projects.json was never touched. Just fix
     whatever halted the migration and re-run this script.
  2. If this script succeeded and a LATER problem is found (e.g. Phase 3
     reveals bad data), restore from the archived file:
       - Find it: projects.json.archived-<timestamp>Z (this run prints the
         exact filename).
       - `git checkout` is NOT involved -- this file was never committed
         (see .gitignore) -- restore by copying the archive back to
         projects.json.
       - Revert the Postgres side: `DELETE FROM public.projects WHERE id =
         ANY(ARRAY[...])` using the id list this run printed (every id was
         preserved from the original record, so this is exact), then
         `DELETE FROM public.clients WHERE id = ANY(ARRAY[...])` using the
         client id list also printed below.
  3. Re-running this script after a successful prior run is refused (see
     `_check_not_already_migrated()`) rather than silently duplicating
     rows -- if you genuinely need to re-run after a revert, the DELETE
     statements in (2) are what make that safe again.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _project_reconciliation_phase2_migrate.py
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

PROJECTS_JSON = Path("projects.json")
CONVERSATION_MESSAGES_JSON = Path("conversation_messages.json")
DECISIONS_JSON = Path("decisions.json")

# Confirmed in Phase 0 with the user -- the one stale pre-tenancy stub value
# ("default", from before real Supabase tenancy existed), remapped to the
# real tenant it actually belongs to. Not guessed -- explicitly confirmed.
TENANT_REMAP = {
    "default": "ae7275b7-4e49-4baa-a8b5-00070e528c1c",  # isleslachlan
}

# Mirrors backend/app/projects_store.py's own constants exactly -- imported
# by value (that module isn't importable standalone without the rest of the
# backend package context in this disposable script), not redeclared with
# different values.
BUILDING_CLASSIFICATIONS = frozenset([
    "1a", "1b", "2", "3", "4", "5", "6", "7a", "7b", "8", "9a", "9b", "9c",
    "10a", "10b", "10c",
])
JURISDICTIONS = frozenset(["QLD", "NSW", "VIC", "SA", "WA", "TAS", "NT", "ACT"])
DISCIPLINES = frozenset(["hydraulic", "mechanical", "both"])


class MigrationHalted(Exception):
    """A record could not be mapped -- per this prompt's own explicit rule,
    halt, never skip."""


def _resolve_tenant_id(conn, raw_tenant_id: str, record_id: str) -> str:
    if raw_tenant_id in TENANT_REMAP:
        return TENANT_REMAP[raw_tenant_id]
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM public.tenants WHERE tenant_id = %s", (raw_tenant_id,))
        if cur.fetchone() is None:
            raise MigrationHalted(
                f"project {record_id}: tenant_id {raw_tenant_id!r} matches no real tenant "
                f"and has no confirmed remap in TENANT_REMAP. Halting rather than guessing."
            )
    return raw_tenant_id


def _check_not_already_migrated(conn, record_ids: list[str]) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT id::text FROM public.projects WHERE id = ANY(%s::uuid[])", (record_ids,))
        existing = [r[0] for r in cur.fetchall()]
        if existing:
            raise MigrationHalted(
                f"{len(existing)} of these ids already exist in public.projects: {existing}. "
                f"Refusing to re-run -- this migration is not idempotent by design (INSERT, not "
                f"upsert), to avoid silently duplicating rows. If this is a genuine re-run after a "
                f"documented rollback, delete those rows first."
            )


def migrate(conn, records: list[dict]) -> dict:
    record_ids = [r.get("id") for r in records]
    _check_not_already_migrated(conn, [rid for rid in record_ids if rid])

    inserted_project_ids: list[str] = []
    inserted_client_ids: list[str] = []
    client_cache: dict[tuple, str] = {}

    with conn.cursor() as cur:
        for rec in records:
            record_id = rec.get("id")
            if not record_id:
                raise MigrationHalted(f"a record has no id at all: {rec!r}")

            name = (rec.get("name") or "").strip()
            if not name:
                raise MigrationHalted(f"project {record_id}: name is empty -- cannot migrate.")

            tenant_id = _resolve_tenant_id(conn, rec.get("tenant_id", ""), record_id)

            discipline = rec.get("discipline") or "both"
            if discipline not in DISCIPLINES:
                raise MigrationHalted(f"project {record_id}: unrecognised discipline {discipline!r}")

            jurisdiction = rec.get("jurisdiction") or None
            if jurisdiction == "":
                jurisdiction = None
            if jurisdiction is not None and jurisdiction not in JURISDICTIONS:
                raise MigrationHalted(f"project {record_id}: unrecognised jurisdiction {jurisdiction!r}")

            building_classification = rec.get("building_classification") or ""
            ncc_building_classes = [building_classification] if building_classification else []
            for bc in ncc_building_classes:
                if bc not in BUILDING_CLASSIFICATIONS:
                    raise MigrationHalted(f"project {record_id}: unrecognised building class {bc!r}")

            notes = rec.get("notes") or ""
            location = (rec.get("location") or "").strip() or None

            created_at = rec.get("created_at")
            if not created_at:
                raise MigrationHalted(f"project {record_id}: missing created_at.")
            updated_at = rec.get("updated_at") or created_at

            # Client: confirmed decision -- create a real clients row from
            # the free-text value (name-shaped, not prose -- a lossless
            # transform, not a guess).
            client_raw = (rec.get("client") or "").strip()
            client_id = None
            if client_raw:
                cache_key = (tenant_id, client_raw)
                if cache_key in client_cache:
                    client_id = client_cache[cache_key]
                else:
                    cur.execute(
                        "INSERT INTO public.clients (tenant_id, name) VALUES (%s, %s) RETURNING id::text",
                        (tenant_id, client_raw),
                    )
                    client_id = cur.fetchone()[0]
                    client_cache[cache_key] = client_id
                    inserted_client_ids.append(client_id)

            cur.execute(
                """
                INSERT INTO public.projects
                    (id, tenant_id, name, client_id, discipline, notes, location,
                     ncc_building_classes, jurisdiction, status, created_by, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', NULL, %s, %s)
                """,
                (record_id, tenant_id, name, client_id, discipline, notes, location,
                 ncc_building_classes, jurisdiction, created_at, updated_at),
            )
            inserted_project_ids.append(record_id)

    return {
        "inserted_project_ids": inserted_project_ids,
        "inserted_client_ids": inserted_client_ids,
        "record_count": len(records),
    }


def verify(conn, expected_count: int, expected_ids: list[str]) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.projects WHERE id = ANY(%s::uuid[])", (expected_ids,))
        n = cur.fetchone()[0]
        if n != expected_count:
            raise MigrationHalted(f"count mismatch: expected {expected_count}, found {n} in public.projects")

        cur.execute("SELECT id::text FROM public.projects WHERE id = ANY(%s::uuid[]) ORDER BY id", (expected_ids,))
        found_ids = sorted(r[0] for r in cur.fetchall())
        if sorted(expected_ids) != found_ids:
            raise MigrationHalted(f"id mismatch: expected {sorted(expected_ids)}, found {found_ids}")
        print(f"  Verified: {n} project(s), all ids preserved exactly.")

        for path, label in [
            (CONVERSATION_MESSAGES_JSON, "conversation_messages.json"),
            (DECISIONS_JSON, "decisions.json"),
        ]:
            if not path.exists():
                continue
            recs = json.loads(path.read_text(encoding="utf-8"))
            checked = 0
            for rec in recs:
                pid = rec.get("project_id")
                if pid is None:
                    continue
                cur.execute("SELECT 1 FROM public.projects WHERE id = %s", (pid,))
                if cur.fetchone() is None:
                    raise MigrationHalted(f"{label}: project_id {pid!r} does not resolve against public.projects")
                checked += 1
            print(f"  Verified: {label} -- {len(recs)} record(s), {checked} project_id reference(s), all resolve.")


def archive_projects_json() -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive_path = Path(f"projects.json.archived-{timestamp}")
    shutil.move(str(PROJECTS_JSON), str(archive_path))
    return str(archive_path)


def main() -> None:
    if not PROJECTS_JSON.exists():
        sys.exit("ERROR: projects.json not found -- nothing to migrate.")

    records = json.loads(PROJECTS_JSON.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        sys.exit("ERROR: projects.json is not a JSON array.")

    print(f"Read {len(records)} record(s) from projects.json.")
    print("Connecting to Supabase Postgres...")
    conn = get_connection()
    result = None
    try:
        print("Migrating (single transaction)...")
        result = migrate(conn, records)
        print(f"  Inserted {len(result['inserted_project_ids'])} project(s), "
              f"{len(result['inserted_client_ids'])} client(s).")
        print("Verifying...")
        verify(conn, result["record_count"], result["inserted_project_ids"])
        conn.commit()
        print("Transaction committed.")
    except MigrationHalted as exc:
        conn.rollback()
        sys.exit(f"HALTED -- migration rolled back, projects.json untouched. Reason: {exc}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    archive_path = archive_projects_json()

    print(f"\n{'-'*60}")
    print("Migration complete.")
    print(f"  Archived: {archive_path}")
    print(f"  Migrated project id(s): {result['inserted_project_ids']}")
    print(f"  Migrated client id(s):  {result['inserted_client_ids']}")
    print("  See this script's own module docstring for the rollback path.")


if __name__ == "__main__":
    main()
