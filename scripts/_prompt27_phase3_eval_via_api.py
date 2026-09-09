"""Prompt 27 Phase 3 -- golden-set eval harness run against the FastAPI path.

Disposable dev validation harness (same pattern as scripts/_prompt18*.py /
_prompt27_latency_baseline.py) -- not general tooling.

scripts/run_evals.py drives the golden set through the engine *in-process*
(agent.direct_retriever.answer_fast_path() etc. called directly). That
in-process path was never touched by the Prompt 27 migration. What Phase 3
needs to confirm is the NEW code path on top of it -- the FastAPI /query SSE
endpoint, the server-side Answer:/INSUFFICIENT_CONTEXT marker handling in
backend/app/query_logic.py, and the dual-logging write -- produces identical
retrieval/route/answer outcomes for the same golden-set cases.

Reuses score_case()/_load_golden_set()/_load_baseline() from run_evals.py
unmodified, so a case is scored by literally the same rule either way. The
one piece run_evals.py gets directly from instrumentation in-process that
this script cannot get over SSE (the /query response intentionally never
serialises full instrumentation onto the wire -- see query.py) is
retrieved_chunks; this script recovers it by reading the row
log_completed_query() already appended to logs/query_log.jsonl, joined on
the query_id the stream hands back. No backend code changes were made to
get this -- it was already there.

Run with the backend already up:

    venv/Scripts/python.exe -m uvicorn backend.app.main:app --port 8000
    venv/Scripts/python.exe scripts/_prompt27_phase3_eval_via_api.py [--mode standard]

Exit codes: 0 = no baseline_pass/route_guard regressions vs evals/baseline.json,
1 = at least one regression. Mirrors run_evals.py's exit-code contract exactly
so this can substitute for it in a regression gate.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import requests

sys.stdout.reconfigure(encoding="utf-8")
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

from run_evals import _load_baseline, _load_golden_set, score_case  # noqa: E402

BASE = "http://localhost:8000"
QUERY_LOG_PATH = os.path.join(REPO_ROOT, "logs", "query_log.jsonl")
LEAK_MARKERS = ("Thought:", "Action:", "Observation:", "INSUFFICIENT_CONTEXT")


def _retrieved_chunks_for(query_id: str) -> list[dict]:
    """Reads logs/query_log.jsonl backwards for the row matching query_id.

    log_completed_query() writes this row synchronously, before the SSE
    'done' event is yielded to the client (see routers/query.py) -- so by
    the time run_one() below has finished consuming the stream, the row is
    guaranteed to already be on disk.
    """
    if not os.path.exists(QUERY_LOG_PATH):
        return []
    with open(QUERY_LOG_PATH, encoding="utf-8") as f:
        lines = f.readlines()
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("query_id") == query_id:
            return record.get("retrieved_chunks", [])
    return []


def run_one(case: dict, mode: str) -> dict:
    t0 = time.perf_counter()
    resp = requests.post(
        f"{BASE}/query",
        json={"query": case["query"], "mode": mode, "force_route": "auto", "history": []},
        timeout=180,
        stream=True,
    )
    resp.raise_for_status()

    response_text = ""
    route = None
    route_confidence = None
    route_reason = None
    query_id = None
    leaked = []
    error = None
    event_name = None

    for raw_line in resp.iter_lines(decode_unicode=True):
        if raw_line is None or raw_line == "":
            continue
        if raw_line.startswith("event:"):
            event_name = raw_line.split(":", 1)[1].strip()
        elif raw_line.startswith("data:"):
            data = json.loads(raw_line.split(":", 1)[1].strip())
            if event_name == "query_id":
                query_id = data.get("query_id")
            elif event_name == "meta":
                route = data.get("route")
                route_confidence = data.get("route_confidence")
                route_reason = data.get("route_reason")
            elif event_name == "token":
                text = data.get("text", "")
                for marker in LEAK_MARKERS:
                    if marker in text:
                        leaked.append((marker, text))
                response_text += text
            elif event_name == "correction":
                response_text = data.get("text", "")
            elif event_name == "done":
                route = data.get("route")
                error = data.get("error")
            elif event_name == "error":
                error = data.get("message")

    elapsed = time.perf_counter() - t0
    inst = {"retrieved_chunks": _retrieved_chunks_for(query_id) if query_id else []}

    return {
        "response": response_text.strip(),
        "route": route,
        "route_confidence": route_confidence,
        "route_reason": route_reason,
        "instrumentation": inst,
        "elapsed_s": elapsed,
        "leaked": leaked,
        "error": error,
        "query_id": query_id,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", default="standard", choices=["concise", "standard", "detailed"])
    args = parser.parse_args()

    cases = _load_golden_set()
    baseline = _load_baseline()
    if baseline is None:
        print("No evals/baseline.json found -- Phase 3 requires comparing against an existing "
              "baseline, not creating one. Run scripts/run_evals.py first.")
        sys.exit(1)

    exit_code = 0
    any_leak = False
    run_results = []

    for case in cases:
        print(f"\n{'=' * 70}\n{case['case_id']}  [{case['status']}]\n{case['query']}\n{'=' * 70}")
        result = run_one(case, mode=args.mode)
        scores = score_case(case, result)

        print(f"route={result['route']} (expected {case['expected_route']}, "
              f"confidence={result['route_confidence']})")
        print(f"retrieval_hit={scores['retrieval_hit']}  answer_hit={scores['answer_hit']}  "
              f"route_match={scores['route_match']}  latency={scores['latency_s']:.1f}s")
        print(f"response: {result['response'][:200]!r}")
        if result["error"]:
            print(f"  !! error: {result['error']}")
        if result["leaked"]:
            any_leak = True
            print(f"  !! LEAK DETECTED: {result['leaked']}")

        run_results.append({"case": case, "result": result, "scores": scores})

    print(f"\n{'=' * 70}\nRegression check vs evals/baseline.json (FastAPI path)\n{'=' * 70}")
    baseline_cases = baseline.get("cases", {})
    for entry in run_results:
        case, result, scores = entry["case"], entry["result"], entry["scores"]
        case_id = case["case_id"]
        status = case["status"]
        now_passed = scores["passed"]
        base_entry = baseline_cases.get(case_id)
        base_passed = base_entry["passed"] if base_entry else None

        if status == "baseline_pass":
            if base_passed and not now_passed:
                print(f"  {case_id}: REGRESSION -- baseline_pass case is now FAILING via FastAPI path")
                exit_code = 1
            elif now_passed:
                print(f"  {case_id}: pass")
            else:
                print(f"  {case_id}: still failing (no prior baseline pass recorded)")
        elif status == "known_gap":
            print(f"  {case_id}: {'now passing (informational only)' if now_passed else 'still failing (known gap)'}")

        if case.get("route_guard") and not scores["route_match"]:
            print(f"  {case_id}: REGRESSION -- route_guard case routed to "
                  f"'{result['route']}', expected '{case['expected_route']}'")
            exit_code = 1

    if any_leak:
        print("\nREGRESSION -- ReAct/escalation marker leakage detected on at least one case.")
        exit_code = 1

    print(f"\nExit code: {exit_code}")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
