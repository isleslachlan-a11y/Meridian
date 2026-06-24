"""Prompt 20 Step 2 (extended Prompt 25): golden-set regression eval harness.

Runs every case in evals/golden_set.jsonl through the REAL pipeline --
rag.router.classify_query() followed by answer_fast_path() (fast_path route,
FastPathEscalate falls back to run_query()), answer_multi_doc() (multi_doc
route, MultiDocEscalate falls back to run_query()), or run_query() (agent
route) -- scores retrieval_hit / answer_hit / route_match / latency per case,
and compares against evals/baseline.json for regressions.

For multi_doc cases specifically, retrieval_hit requires ALL expected_chunk_ids
to be present (not just any one) -- this is what verifies the per-document
floor actually surfaced chunks from every target document, not just whichever
one happened to score highest. fast_path/agent cases keep the original ANY
semantics (route_match is reported but does not gate pass/fail for them).

WARNING: this makes real Anthropic API calls (router Haiku call + Sonnet
synthesis) for every case. Has real cost -- don't run in a tight loop.

Usage:
    ./venv/Scripts/python.exe scripts/run_evals.py [--mode standard] [--force-agent]

Behaviour:
    - If evals/baseline.json does not exist, this run BECOMES the baseline
      (written, notice printed, exit 0).
    - Otherwise, each case's pass/fail is compared against the baseline:
        * baseline_pass case now failing -> printed as a REGRESSION,
          contributes to exit code 1.
        * known_gap case still failing    -> printed as "still failing
          (known gap)", no exit-code impact.
        * known_gap case now passing      -> printed as "GAP CLOSED --
          promote to baseline_pass", no exit-code impact (manual promotion).
    - Every run is written in full to evals/runs/{timestamp}.json regardless
      of outcome.

Exit codes:
    0 - no baseline_pass regressions
    1 - at least one baseline_pass case regressed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.direct_retriever import (
    FastPathEscalate,
    MultiDocEscalate,
    answer_fast_path,
    answer_multi_doc,
)
from agent.orchestrator import (
    STANDARD_CONFIG,
    get_query_instrumentation,
    reset_query_instrumentation,
    run_query,
    set_retrieval_mode,
)
from agent.prompts import GROUNDING_INSTRUCTION, RESPONSE_MODES
from rag.router import RouteDecision, classify_query

GOLDEN_SET_PATH = os.path.join("evals", "golden_set.jsonl")
BASELINE_PATH = os.path.join("evals", "baseline.json")
RUNS_DIR = os.path.join("evals", "runs")


def _build_full_query(query: str, mode: str) -> str:
    return f"{RESPONSE_MODES[mode]}\n{GROUNDING_INSTRUCTION}\nQuestion: {query}"


def extract_final_answer(raw_response: str) -> str:
    """Strip the ReAct reasoning trace, returning only the final Answer: block."""
    idx = raw_response.rfind("Answer:")
    if idx == -1:
        return raw_response.strip()
    return raw_response[idx + len("Answer:"):].strip()


def run_one(case: dict, mode: str = "standard", force_agent: bool = False) -> dict:
    """Run a single golden-set case through the real pipeline.

    Returns a dict with the synthesised response text, the actual route
    taken, route confidence/reason, per-query instrumentation, and latency.
    """
    set_retrieval_mode(mode)

    if force_agent:
        route_decision = RouteDecision(route="agent", confidence=1.0, reason="forced via --force-agent")
    else:
        route_decision = classify_query(case["query"], "")

    reset_query_instrumentation(STANDARD_CONFIG["model"])

    t0 = time.perf_counter()
    route = route_decision.route

    if route == "fast_path":
        try:
            raw_response = "".join(answer_fast_path(case["query"], route_decision, []))
            response = raw_response.strip()
        except FastPathEscalate:
            route = "fast_path_escalated"
            raw_response = "".join(run_query(
                full_query=_build_full_query(case["query"], mode),
                mode=mode,
                clean_query=case["query"],
                history=[],
            ))
            response = extract_final_answer(raw_response)
    elif route == "multi_doc":
        try:
            raw_response = "".join(answer_multi_doc(case["query"], route_decision, []))
            response = raw_response.strip()
        except MultiDocEscalate:
            route = "multi_doc_escalated"
            raw_response = "".join(run_query(
                full_query=_build_full_query(case["query"], mode),
                mode=mode,
                clean_query=case["query"],
                history=[],
            ))
            response = extract_final_answer(raw_response)
    else:
        raw_response = "".join(run_query(
            full_query=_build_full_query(case["query"], mode),
            mode=mode,
            clean_query=case["query"],
            history=[],
        ))
        response = extract_final_answer(raw_response)

    elapsed = time.perf_counter() - t0
    inst = get_query_instrumentation() or {}

    return {
        "response": response,
        "route": route,
        "route_confidence": route_decision.confidence,
        "route_reason": route_decision.reason,
        "instrumentation": inst,
        "elapsed_s": elapsed,
    }


def score_case(case: dict, result: dict) -> dict:
    """Score a run result against a golden-set case's expectations.

    For expected_route == "multi_doc", retrieval_hit requires ALL
    expected_chunk_ids to be present, not just any one -- this is the check
    that the per-document floor (_apply_per_document_floor in
    agent/direct_retriever.py) actually surfaced chunks from EVERY target
    document, rather than one document's chunks crowding out another's.
    fast_path/agent cases keep the original ANY semantics, since they only
    ever target a single retrieval round over content the router considered
    sufficient for one answer.
    """
    inst = result["instrumentation"]
    retrieved_ids = {c.get("chunk_id") for c in inst.get("retrieved_chunks", [])}
    if case.get("expected_route") == "multi_doc":
        retrieval_hit = all(cid in retrieved_ids for cid in case["expected_chunk_ids"])
    else:
        retrieval_hit = any(cid in retrieved_ids for cid in case["expected_chunk_ids"])

    response_lower = result["response"].lower()
    answer_hit = all(s.lower() in response_lower for s in case["expected_answer_contains"])

    route_match = result["route"] == case["expected_route"]

    return {
        "retrieval_hit": retrieval_hit,
        "answer_hit": answer_hit,
        "route_match": route_match,
        "latency_s": round(result["elapsed_s"], 2),
        # A case "passes" when both retrieval and answer expectations are
        # met. route_match is reported but does not gate pass/fail -- the
        # router's classification can shift slightly without affecting the
        # quality of the final answer.
        "passed": retrieval_hit and answer_hit,
    }


def _load_golden_set() -> list[dict]:
    cases = []
    with open(GOLDEN_SET_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                cases.append(json.loads(line))
    return cases


def _load_baseline() -> dict | None:
    if not os.path.exists(BASELINE_PATH):
        return None
    with open(BASELINE_PATH, encoding="utf-8") as f:
        return json.load(f)


def _write_baseline(cases: list[dict], results: list[dict]) -> None:
    baseline = {
        "created": datetime.now().isoformat(),
        "cases": {
            case["case_id"]: {
                "status": case["status"],
                "passed": result["scores"]["passed"],
                "retrieval_hit": result["scores"]["retrieval_hit"],
                "answer_hit": result["scores"]["answer_hit"],
                "route_match": result["scores"]["route_match"],
            }
            for case, result in zip(cases, results)
        },
    }
    with open(BASELINE_PATH, "w", encoding="utf-8") as f:
        json.dump(baseline, f, indent=2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", default="standard", choices=["concise", "standard", "detailed"],
                         help="Response mode to run cases under (default: standard)")
    parser.add_argument("--force-agent", action="store_true",
                         help="Bypass classify_query() and force route=agent for every case")
    args = parser.parse_args()

    cases = _load_golden_set()
    baseline = _load_baseline()

    run_results: list[dict] = []
    for case in cases:
        print(f"\n{'=' * 70}\n{case['case_id']}  [{case['status']}]\n{case['query']}\n{'=' * 70}")
        result = run_one(case, mode=args.mode, force_agent=args.force_agent)
        scores = score_case(case, result)

        print(f"route={result['route']} (expected {case['expected_route']}, "
              f"confidence={result['route_confidence']:.2f})")
        print(f"retrieval_hit={scores['retrieval_hit']}  answer_hit={scores['answer_hit']}  "
              f"route_match={scores['route_match']}  latency={scores['latency_s']:.1f}s")
        print(f"response: {result['response'][:200]!r}")

        run_results.append({
            "case_id": case["case_id"],
            "status": case["status"],
            "query": case["query"],
            "response": result["response"],
            "route": result["route"],
            "route_confidence": result["route_confidence"],
            "route_reason": result["route_reason"],
            "retrieved_chunk_ids": [
                c.get("chunk_id") for c in result["instrumentation"].get("retrieved_chunks", [])
            ],
            "scores": scores,
        })

    os.makedirs(RUNS_DIR, exist_ok=True)
    run_path = os.path.join(RUNS_DIR, f"{datetime.now().strftime('%Y%m%dT%H%M%S')}.json")
    with open(run_path, "w", encoding="utf-8") as f:
        json.dump(run_results, f, indent=2, ensure_ascii=False)
    print(f"\nFull run written to {run_path}")

    exit_code = 0

    if baseline is None:
        _write_baseline(cases, run_results)
        print(f"\nNo baseline found -- this run has become the new baseline ({BASELINE_PATH}).")
    else:
        print(f"\n{'=' * 70}\nRegression check vs {BASELINE_PATH}\n{'=' * 70}")
        baseline_cases = baseline.get("cases", {})
        for case, result in zip(cases, run_results):
            case_id = case["case_id"]
            status = case["status"]
            now_passed = result["scores"]["passed"]
            base_entry = baseline_cases.get(case_id)
            base_passed = base_entry["passed"] if base_entry else None

            if status == "baseline_pass":
                if base_passed and not now_passed:
                    print(f"  {case_id}: REGRESSION -- baseline_pass case is now FAILING")
                    exit_code = 1
                elif now_passed:
                    print(f"  {case_id}: pass")
                else:
                    print(f"  {case_id}: still failing (no prior baseline pass recorded)")
            elif status == "known_gap":
                if now_passed:
                    print(f"  {case_id}: GAP CLOSED -- promote to baseline_pass in golden_set.jsonl")
                else:
                    print(f"  {case_id}: still failing (known gap)")

            # route_guard cases assert the ROUTE itself, independent of
            # status/passed -- e.g. a deferral-chain query that must stay
            # "agent" to demonstrate the router's conservative bias (Prompt
            # 25). If a future classifier change starts routing it to a
            # shallower tier, this fires regardless of whether the shallower
            # tier's answer happens to still look correct.
            if case.get("route_guard") and not result["scores"]["route_match"]:
                print(
                    f"  {case_id}: REGRESSION -- route_guard case routed to "
                    f"'{result['route']}', expected '{case['expected_route']}'"
                )
                exit_code = 1

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
