"""Firm Precedent Register Phase 1 -- seed evals/seed/demo_decisions.jsonl into
public.decisions for one tenant.

Disposable harness -- same convention as _drawings_phaseA_seed.py. Idempotent:
re-running clears rows previously seeded by this script (matched by the
"__precedent_seed__" marker stashed in a throwaway column -- see below)
before re-inserting, so it never accumulates duplicates.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _precedent_register_phase1_seed.py [--tenant-id UUID]

Defaults to the sole tenant in public.tenants if --tenant-id is omitted; exits
loudly if there's more than one and none was specified, rather than guessing.

The JSONL's "__superseded_marker" field (values "backflow_pair_old" /
"backflow_pair_new") is seed-script-only plumbing, never written to the DB --
real UUIDs don't exist until after insert, so the pairing is resolved with a
second UPDATE pass after both rows are inserted.

There is no dedicated "seed marker" column on public.decisions (unlike
drawings' source_ref) -- re-seed dedup here matches on
(tenant_id, project_name, decision_statement) instead, which is unambiguous
for this fixed seed set.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv
import os

load_dotenv()

SEED_PATH = Path("evals/seed/demo_decisions.jsonl")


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


def _resolve_tenant_id(conn, explicit: str | None) -> str:
    if explicit:
        return explicit
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT tenant_id, name FROM public.tenants")
        rows = cur.fetchall()
    if len(rows) == 1:
        print(f"  Using sole tenant: {rows[0]['name']} ({rows[0]['tenant_id']})")
        return str(rows[0]["tenant_id"])
    if not rows:
        sys.exit("No tenants found in public.tenants -- create one before seeding.")
    sys.exit(
        f"Multiple tenants found ({[r['name'] for r in rows]}); "
        "pass --tenant-id explicitly rather than guessing."
    )


def _load_fixtures() -> list[dict]:
    if not SEED_PATH.exists():
        sys.exit(f"ERROR: seed file not found: {SEED_PATH}")
    fixtures = []
    with SEED_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                fixtures.append(json.loads(line))
    return fixtures


def seed(conn, tenant_id: str, fixtures: list[dict]) -> tuple[int, set[str]]:
    with conn.cursor() as cur:
        # Dedup on re-run: delete any prior seed rows for this tenant whose
        # (project_name, decision_statement) matches this fixture set exactly.
        pairs = [(f["project_name"], f["decision_statement"]) for f in fixtures]
        cur.execute(
            "DELETE FROM public.decisions WHERE tenant_id = %s AND (project_name, decision_statement) IN %s",
            (tenant_id, tuple(pairs)),
        )
        deleted = cur.rowcount

        marker_to_id: dict[str, str] = {}
        clause_refs_seen: set[str] = set()

        for fx in fixtures:
            marker = fx.get("__superseded_marker")
            clause_refs_seen.update(fx["clause_refs"])
            cur.execute(
                """
                INSERT INTO public.decisions
                    (tenant_id, project_name, building_type, jurisdiction,
                     decision_date, clause_refs, decision_statement, rationale,
                     equipment_spec, author, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    tenant_id, fx["project_name"], fx["building_type"], fx["jurisdiction"],
                    fx["decision_date"], fx["clause_refs"], fx["decision_statement"], fx["rationale"],
                    fx.get("equipment_spec"), fx["author"], fx.get("status", "demo"),
                ),
            )
            new_id = cur.fetchone()[0]
            if marker:
                marker_to_id[marker] = str(new_id)

        # Wire up the demonstrated supersession pair now that both rows have
        # real UUIDs.
        if "backflow_pair_old" in marker_to_id and "backflow_pair_new" in marker_to_id:
            cur.execute(
                "UPDATE public.decisions SET superseded_by = %s WHERE id = %s",
                (marker_to_id["backflow_pair_new"], marker_to_id["backflow_pair_old"]),
            )

    conn.commit()
    print(f"  Removed {deleted} previously-seeded row(s); inserted {len(fixtures)} fixture row(s).")
    return len(fixtures), clause_refs_seen


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", default=None)
    args = parser.parse_args()

    fixtures = _load_fixtures()

    conn = _connect()
    try:
        tenant_id = _resolve_tenant_id(conn, args.tenant_id)
        count, clause_refs = seed(conn, tenant_id, fixtures)
    finally:
        conn.close()

    print("Done.")
    print(f"\nSeeded {count} decisions for tenant {tenant_id}.")
    print(f"Clause refs covered ({len(clause_refs)}):")
    for ref in sorted(clause_refs):
        print(f"  - {ref}")


if __name__ == "__main__":
    main()
