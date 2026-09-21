"""Silent failure audit, Phase 2 -- recover the conversations lost to the
pg_store.persist_query() outage that Phase 0 measured empirically (broken
db.py connection recipe; see CLAUDE.md's "Postgres Connections" section for
the incident itself, and persistence_failures.py for the Phase 1 fix that
stops it from ever being silent again).

## What this recovers, and what it can't

logs/query_log.jsonl is the one place a completed query's text survives
independently of Postgres -- dual_logging.py's log_completed_query() writes
the QueryRecord (via log_query(), unconditional, no try/except around the
file write itself failing the request) BEFORE it ever attempts
pg_store.persist_query(). So an "eligible" record here -- real tenant_id,
no error -- is one that streamed a real answer to a real tenant and SHOULD
have a row in public.conversations/public.messages, but may not.

What's recoverable: query text, response text, tenant_id, route,
route_confidence, binding_mode, corpus_watermark, and the original
timestamp. What's NOT recoverable, and never fabricated here:
  - sources (the retrieved-chunk citation list) -- query_log.jsonl's
    retrieved_chunks field is a different, coarser shape than the
    context_nodes-derived SourceItem list build_sources_payload() builds
    for the live payload; reconstructing one from the other would be a
    guess, not a recovery.
  - calculations -- not logged to query_log.jsonl at all.
  - detected_standards -- not logged to query_log.jsonl at all.
  - conversation grouping -- QueryRecord carries no conversation_id/session
    linkage, so a multi-turn conversation that lost some turns cannot be
    reassembled; every reconciled query becomes its own single-turn
    conversation.
Every reconciled payload carries "reconciled": true plus a
"reconciliation_note" explaining the above, so nobody mistakes an empty
sources/calculations list on one of these rows for "this query genuinely
had none" -- it means "we don't know."

## Idempotency

Safe to re-run. Before inserting, this script fetches every
payload->>'query_id' already present in public.messages and skips any
query_log.jsonl entry whose query_id is already there -- whether reconciled
by an earlier run of this script or persisted live by the fixed connection
factory since.

## Usage

    ./venv/Scripts/python.exe _silent_failure_audit_phase2_reconcile.py            # dry run (default)
    ./venv/Scripts/python.exe _silent_failure_audit_phase2_reconcile.py --execute  # actually writes

Dry-run is the default deliberately -- this performs real, tenant-visible
writes to production-shaped conversation history; --execute is the one
explicit, unambiguous way to commit to it, same spirit as
_knowledge_hub_phase2_migrate_data.py's required --tenant-id.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

import psycopg2.extras  # noqa: E402

from db import get_connection  # noqa: E402

QUERY_LOG_PATH = "logs/query_log.jsonl"


def _load_eligible_records() -> list[dict]:
    """QueryRecord lines only (no "type" key -- that marks a calc_extract/
    calc_execute/citation_click sibling record in the same file), with a
    real tenant_id and no error -- the same "would have reached
    persist_query()" filter Phase 0 used to measure the outage."""
    records = []
    with open(QUERY_LOG_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if "type" in rec:
                continue
            tenant_id = rec.get("tenant_id")
            if not tenant_id or tenant_id == "default" or rec.get("error"):
                continue
            records.append(rec)
    return records


def _already_persisted_query_ids(conn) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT payload->>'query_id' FROM public.messages "
            "WHERE role = 'assistant' AND payload ? 'query_id'"
        )
        return {row[0] for row in cur.fetchall()}


def _reconcile_one(conn, rec: dict) -> str:
    """Insert one standalone single-turn conversation for a lost query.
    Direct SQL (not pg_store.persist_query()) so the original query
    timestamp can be preserved as created_at -- persist_query() always
    uses now(), correct for the live path but wrong for a backfill.
    Returns the new conversation_id."""
    ts_str = rec.get("timestamp")
    try:
        ts = datetime.fromisoformat(ts_str) if ts_str else datetime.now(timezone.utc)
    except ValueError:
        ts = datetime.now(timezone.utc)
    user_ts = ts
    assistant_ts = ts + timedelta(seconds=1)  # guarantees stable ORDER BY created_at ASC

    payload = {
        "query_id": rec["query_id"],
        "route": rec.get("route"),
        "route_confidence": rec.get("route_confidence"),
        "binding_mode": rec.get("binding_mode", "production"),
        "corpus_watermark": rec.get("corpus_watermark", False),
        "sources": [],
        "calculations": [],
        "detected_standards": [],
        "reconciled": True,
        "reconciled_at": datetime.now(timezone.utc).isoformat(),
        "reconciled_from": QUERY_LOG_PATH,
        "reconciliation_note": (
            "This conversation was recovered after the fact from "
            "logs/query_log.jsonl following a pg_store.persist_query() "
            "outage -- see CLAUDE.md's Postgres Connections section. "
            "sources/calculations/detected_standards are empty because "
            "they were never logged anywhere outside Postgres, not "
            "because the original answer had none. Original conversation "
            "grouping (if this turn was part of a longer exchange) could "
            "not be recovered -- this is a standalone single-turn "
            "conversation."
        ),
    }

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.conversations (tenant_id, title, created_at, updated_at)
            VALUES (%s, %s, %s, %s)
            RETURNING id::text
            """,
            (rec["tenant_id"], rec.get("query", "")[:120], user_ts, assistant_ts),
        )
        conversation_id = cur.fetchone()[0]

        cur.execute(
            """
            INSERT INTO public.messages (conversation_id, role, content, created_at)
            VALUES (%s, 'user', %s, %s)
            """,
            (conversation_id, rec.get("query", ""), user_ts),
        )
        cur.execute(
            """
            INSERT INTO public.messages (conversation_id, role, content, payload, created_at)
            VALUES (%s, 'assistant', %s, %s, %s)
            """,
            (conversation_id, rec.get("response", ""), psycopg2.extras.Json(payload), assistant_ts),
        )
    conn.commit()
    return conversation_id


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually write to Postgres. Without this flag, reports what would happen and writes nothing.",
    )
    args = parser.parse_args()

    eligible = _load_eligible_records()
    print(f"Loaded {len(eligible)} eligible record(s) from {QUERY_LOG_PATH} "
          f"(real tenant_id, no error).")

    conn = get_connection()
    try:
        already = _already_persisted_query_ids(conn)
        print(f"{len(already)} query_id(s) already present in Postgres.")

        missing = [r for r in eligible if r["query_id"] not in already]
        by_tenant: dict[str, int] = {}
        for r in missing:
            by_tenant[r["tenant_id"]] = by_tenant.get(r["tenant_id"], 0) + 1

        print(f"{len(missing)} record(s) reconcilable, by tenant:")
        for tenant_id, count in sorted(by_tenant.items()):
            print(f"  {tenant_id}: {count}")

        if not args.execute:
            print("\nDry run only -- no writes made. Re-run with --execute to reconcile.")
            if missing:
                print("Sample query_ids that would be reconciled:")
                for r in missing[:5]:
                    print(f"  {r['query_id']}  tenant={r['tenant_id']}  ts={r.get('timestamp')}")
            return

        reconciled = 0
        failed: list[tuple[str, str]] = []
        for rec in missing:
            try:
                _reconcile_one(conn, rec)
                reconciled += 1
            except Exception as exc:
                conn.rollback()
                failed.append((rec["query_id"], f"{type(exc).__name__}: {exc}"))

        print(f"\nReconciled {reconciled}/{len(missing)} record(s).")
        if failed:
            print(f"{len(failed)} record(s) FAILED (not reconciled, logged below):")
            for query_id, err in failed:
                print(f"  {query_id}: {err}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
