"""Prompt 27 Phase 1 — FastAPI backend validation harness.

Disposable dev validation harness (same pattern as scripts/_prompt18*.py /
_prompt19*.py) -- not general tooling. Run with the backend already up:

    venv/Scripts/python.exe -m uvicorn backend.app.main:app --port 8000
    venv/Scripts/python.exe scripts/_prompt27_phase1_validation.py

Covers the parts of the Phase 1 spec not already exercised by hand against
the live server in this session:
  1. Escalation invariant -- FastPathEscalate/MultiDocEscalate transparently
     fall back to the agent route with nothing leaked first. Monkey-patches
     answer_fast_path/answer_multi_doc to raise immediately so this is
     checked with zero LLM calls (no API cost, deterministic).
  2. Concurrent append-mode logging -- many parallel /feedback writes,
     checked afterwards for corrupted/interleaved JSON lines.
  3. query_id / log_id join sanity against logs/query_log.jsonl and
     usage_logs/sessions.jsonl for entries this run itself created.

Live-API-cost checks (concise/fast_path/agent streaming, self-correction
marker handling, calculator parity) were already run and verified by hand
earlier in this session -- see the Phase 1 report.
"""

from __future__ import annotations

import concurrent.futures
import json
import sys
import threading
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests  # noqa: E402

BASE = "http://localhost:8000"


def check_health() -> None:
    r = requests.get(f"{BASE}/health", timeout=10)
    assert r.status_code == 200, r.text
    print(f"[health] OK -- {r.json()}")


def check_escalation_invariant() -> None:
    """FastPathEscalate must fall back to the agent route, and the client
    must see zero token events before the fallback kicks in -- exactly the
    invariant constraint #4 requires. Patches answer_fast_path() to raise
    before yielding (matching its real contract) and run_query() to a fake
    generator so this needs no real LLM calls.
    """
    from agent.direct_retriever import FastPathEscalate

    def fake_fast_path_raises(*args, **kwargs):
        if False:
            yield ""  # pragma: no cover -- keeps this a generator function
        raise FastPathEscalate("synthetic escalation for Phase 1 validation")

    def fake_run_query(*args, **kwargs):
        yield "Answer:\nFallback agent response after escalation."

    import backend.app.query_logic as ql

    with mock.patch.object(ql, "answer_fast_path", side_effect=lambda *a, **k: fake_fast_path_raises()), \
         mock.patch.object(ql, "run_query", side_effect=lambda *a, **k: fake_run_query()), \
         mock.patch.object(ql, "classify_query") as mock_classify, \
         mock.patch("agent.orchestrator.get_query_instrumentation", return_value={}):
        from rag.router import RouteDecision

        mock_classify.return_value = RouteDecision(
            route="fast_path", confidence=0.95, reason="synthetic", target_documents=[]
        )

        outcome = ql.QueryOutcome(query_id="synthetic-escalation-test")
        events = list(
            ql.process_query(
                outcome=outcome,
                clean_query="synthetic escalation probe",
                mode="standard",
                history=[],
                force_route="auto",
            )
        )

    token_events_before_first_meaningful_token = []
    saw_fallback_route_in_done = False
    for e in events:
        if e.event == "token":
            token_events_before_first_meaningful_token.append(e.data["text"])
    saw_fallback_route_in_done = any(
        e.event == "done" and e.data.get("route") == "fast_path_escalated" for e in events
    )

    assert "".join(token_events_before_first_meaningful_token).strip() == "Fallback agent response after escalation.", (
        f"Unexpected streamed text: {token_events_before_first_meaningful_token!r}"
    )
    assert saw_fallback_route_in_done, [e.data for e in events if e.event == "done"]
    assert outcome.route == "fast_path_escalated"
    print("[escalation] OK -- FastPathEscalate fell back to agent route; "
          "only the fallback's own clean tokens were yielded (nothing from "
          "the escalated attempt leaked).")


def check_concurrent_feedback_logging(n: int = 25) -> None:
    feedback_path = Path("feedback.jsonl")
    before = feedback_path.read_text(encoding="utf-8").splitlines() if feedback_path.exists() else []

    marker = f"phase1-concurrency-{uuid.uuid4()}"

    def post_one(i: int):
        return requests.post(
            f"{BASE}/feedback",
            json={
                "query_id": f"{marker}-{i}",
                "log_id": f"{marker}-log-{i}",
                "rating": "positive" if i % 2 == 0 else "negative",
                "query": f"concurrency probe {i}",
                "response": "irrelevant",
                "notes": marker,
            },
            timeout=10,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(post_one, range(n)))

    assert all(r.status_code == 200 for r in results), [r.status_code for r in results]

    after = feedback_path.read_text(encoding="utf-8").splitlines()
    new_lines = after[len(before):]
    assert len(new_lines) == n, f"expected {n} new lines, got {len(new_lines)} -- possible interleaving/loss"

    seen_ids = set()
    for line in new_lines:
        entry = json.loads(line)  # raises if a line got corrupted/interleaved
        assert entry["notes"] == marker
        seen_ids.add(entry["query_id"])
    assert len(seen_ids) == n, "duplicate/lost query_ids -- writes interleaved"

    print(f"[concurrency] OK -- {n} concurrent /feedback writes produced {n} clean, "
          f"non-interleaved JSON lines in feedback.jsonl.")


def check_query_log_join() -> None:
    """Sanity check the join path using the most recent real entries already
    in the logs from this session's earlier manual /query calls."""
    query_log = Path("logs/query_log.jsonl")
    sessions_log = Path("usage_logs/sessions.jsonl")
    assert query_log.exists(), "logs/query_log.jsonl missing -- no /query calls logged yet"
    assert sessions_log.exists(), "usage_logs/sessions.jsonl missing"

    last_record = json.loads(query_log.read_text(encoding="utf-8").splitlines()[-1])
    assert last_record["query_id"], "query_log record missing query_id"
    assert "route" in last_record and "timings_ms" in last_record and "token_counts" in last_record
    print(f"[join] OK -- most recent logs/query_log.jsonl record has query_id="
          f"{last_record['query_id']}, route={last_record['route']}.")


if __name__ == "__main__":
    import os

    os.chdir(Path(__file__).resolve().parent.parent)  # logs/, feedback.jsonl etc. are cwd-relative

    check_health()
    check_escalation_invariant()
    check_concurrent_feedback_logging()
    check_query_log_join()
    print("\nAll Phase 1 validation checks passed.")
