"""Prompt 20 Step 2: turn negative feedback into golden-set case templates.

Reads feedback.jsonl (new schema: {timestamp, query_id, rating, notes,
user_id} -- see pages/01_Standards_Specialist.py log_feedback()) and joins
each "negative" entry to its full record in logs/query_log.jsonl via
query_id, then prints a pre-filled golden_set.jsonl-style template for the
engineer to review, prune, and append by hand.

Legacy feedback.jsonl entries (written before Prompt 20, with no query_id)
are counted and skipped -- they cannot be joined to query_log.jsonl.

This script is read-only: it does NOT write to evals/golden_set.jsonl.

Usage:
    ./venv/Scripts/python.exe scripts/feedback_to_eval.py
"""

from __future__ import annotations

import json
import os
import sys
import uuid

sys.stdout.reconfigure(encoding="utf-8")

FEEDBACK_LOG = "feedback.jsonl"
QUERY_LOG = os.path.join("logs", "query_log.jsonl")


def _load_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def main() -> None:
    feedback_entries = _load_jsonl(FEEDBACK_LOG)
    query_log_entries = _load_jsonl(QUERY_LOG)
    query_log_by_id = {e["query_id"]: e for e in query_log_entries if "query_id" in e}

    legacy_skipped = 0
    negative_total = 0
    templates_printed = 0
    unmatched = 0

    for entry in feedback_entries:
        query_id = entry.get("query_id")
        if not query_id:
            legacy_skipped += 1
            continue

        if entry.get("rating") != "negative":
            continue

        negative_total += 1
        record = query_log_by_id.get(query_id)
        if record is None:
            unmatched += 1
            print(f"\n[no matching query_log.jsonl entry for query_id={query_id!r} -- skipping]")
            continue

        retrieved_chunk_ids = [
            c.get("chunk_id") for c in record.get("retrieved_chunks", []) if c.get("chunk_id")
        ]

        template = {
            "case_id": f"FB-{str(uuid.uuid4())[:8]}",
            "query": record.get("query", ""),
            "expected_chunk_ids": retrieved_chunk_ids,
            "expected_answer_contains": [],
            "expected_route": record.get("route", ""),
            "status": "known_gap",
            "gap_note": entry.get("notes", ""),
            "source": "feedback",
            "notes": "",
        }

        print(f"\n{'=' * 70}")
        print(f"# negative feedback at {entry.get('timestamp')}  (query_id={query_id})")
        print(f"# engineer note: {entry.get('notes') or '(none)'}")
        print("# TODO: prune expected_chunk_ids to the chunk(s) that SHOULD have")
        print("# been used, and fill expected_answer_contains from the note above.")
        print(json.dumps(template, ensure_ascii=False))
        templates_printed += 1

    print(f"\n{'=' * 70}")
    print("Summary:")
    print(f"  legacy entries skipped (no query_id): {legacy_skipped}")
    print(f"  negative-rated entries: {negative_total}")
    print(f"  templates printed: {templates_printed}")
    print(f"  unmatched (no query_log.jsonl record): {unmatched}")


if __name__ == "__main__":
    main()
