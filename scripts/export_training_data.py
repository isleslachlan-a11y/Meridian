"""Prompt 20 Step 4: export ML-ready JSONL files to training_data/.

Does NOT train anything -- pure export of what has accumulated so far in
feedback.jsonl, logs/query_log.jsonl, and evals/golden_set.jsonl into the
shapes a future fine-tuning pass would consume. training_data/ is already
gitignored (see meridian/CLAUDE.md hard constraints).

Outputs:
  training_data/retrieval_pairs.jsonl
    Weak positives: query_log.jsonl entries with a matching "positive"
    feedback.jsonl entry (joined on query_id) -> one
    {query, chunk_id, source: "feedback_positive"} row per retrieved chunk.
    Strong positives: every evals/golden_set.jsonl case -> one
    {query, chunk_id, source: "golden_set"} row per expected_chunk_id.

  training_data/router_examples.jsonl
    {query, final_route} from logs/query_log.jsonl, where final_route is
    "agent" when route == "fast_path_escalated" (the query should have
    routed to the agent in the first place), else final_route == route.

Usage:
    ./venv/Scripts/python.exe scripts/export_training_data.py
"""

from __future__ import annotations

import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

FEEDBACK_LOG = "feedback.jsonl"
QUERY_LOG = os.path.join("logs", "query_log.jsonl")
GOLDEN_SET = os.path.join("evals", "golden_set.jsonl")
OUT_DIR = "training_data"

RETRIEVAL_PAIRS_MIN = 500
ROUTER_EXAMPLES_MIN = 300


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


def _write_jsonl(path: str, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def export_retrieval_pairs(query_log_entries: list[dict], feedback_entries: list[dict],
                             golden_set: list[dict]) -> list[dict]:
    positive_query_ids = {
        e["query_id"] for e in feedback_entries
        if e.get("query_id") and e.get("rating") == "positive"
    }
    query_log_by_id = {e["query_id"]: e for e in query_log_entries if "query_id" in e}

    pairs: list[dict] = []

    for query_id in positive_query_ids:
        record = query_log_by_id.get(query_id)
        if record is None:
            continue
        for chunk in record.get("retrieved_chunks", []):
            chunk_id = chunk.get("chunk_id")
            if not chunk_id:
                continue
            pairs.append({
                "query": record.get("query", ""),
                "chunk_id": chunk_id,
                "source": "feedback_positive",
            })

    for case in golden_set:
        for chunk_id in case.get("expected_chunk_ids", []):
            pairs.append({
                "query": case.get("query", ""),
                "chunk_id": chunk_id,
                "source": "golden_set",
            })

    return pairs


def export_router_examples(query_log_entries: list[dict]) -> list[dict]:
    examples: list[dict] = []
    for e in query_log_entries:
        route = e.get("route", "")
        final_route = "agent" if route == "fast_path_escalated" else route
        examples.append({
            "query": e.get("query", ""),
            "final_route": final_route,
        })
    return examples


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)

    query_log_entries = _load_jsonl(QUERY_LOG)
    feedback_entries = _load_jsonl(FEEDBACK_LOG)
    golden_set = _load_jsonl(GOLDEN_SET)

    pairs = export_retrieval_pairs(query_log_entries, feedback_entries, golden_set)
    pairs_path = os.path.join(OUT_DIR, "retrieval_pairs.jsonl")
    _write_jsonl(pairs_path, pairs)
    print(f"Wrote {len(pairs)} rows to {pairs_path}")
    if len(pairs) < RETRIEVAL_PAIRS_MIN:
        print(f"  -> ~{RETRIEVAL_PAIRS_MIN}+ pairs recommended before embedding "
              f"fine-tuning is useful (currently {len(pairs)}).")

    router_examples = export_router_examples(query_log_entries)
    router_path = os.path.join(OUT_DIR, "router_examples.jsonl")
    _write_jsonl(router_path, router_examples)
    print(f"Wrote {len(router_examples)} rows to {router_path}")
    if len(router_examples) < ROUTER_EXAMPLES_MIN:
        print(f"  -> ~{ROUTER_EXAMPLES_MIN}+ examples recommended for a router "
              f"classifier (currently {len(router_examples)}).")


if __name__ == "__main__":
    main()
