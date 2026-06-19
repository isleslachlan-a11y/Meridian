"""Prompt 19 (v2) end-to-end validation harness.

Mirrors the routing logic in pages/01_Standards_Specialist.py._process_prompt():
classify_query() -> answer_fast_path() (with FastPathEscalate -> run_query()
fallback) or run_query() directly for the agent route. Each query is logged via
utils.query_logger so scripts/routing_report.py can summarise the run.

Covers: 5 SIMPLE (expected fast_path), 3 COMPLEX (expected agent), 2 BORDERLINE,
plus 1 forced-fast_path escalation test (query with no indexed coverage).

Run: ./venv/Scripts/python.exe -m scripts._prompt19_validation
"""

from __future__ import annotations

import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

from agent.direct_retriever import FastPathEscalate, answer_fast_path
from agent.orchestrator import get_query_instrumentation, run_query, set_retrieval_mode
from rag.router import RouteDecision, classify_query
from utils.query_logger import QueryRecord, log_query, new_query_id


def extract_final_answer(raw_response: str) -> str:
    idx = raw_response.rfind("Answer:")
    if idx == -1:
        return raw_response.strip()
    return raw_response[idx + len("Answer:"):].strip()


def run_one(label: str, query: str, mode: str = "standard", forced_route: RouteDecision | None = None) -> None:
    print(f"\n{'=' * 70}\n{label}  [{mode}]\n{query}\n{'=' * 70}")
    set_retrieval_mode(mode)

    if forced_route is not None:
        route_decision = forced_route
    else:
        route_decision = classify_query(query, "")

    route = route_decision.route
    print(f"route={route} confidence={route_decision.confidence:.2f} "
          f"target_documents={route_decision.target_documents}")
    print(f"reason: {route_decision.reason}")

    full_response = ""
    t0 = time.perf_counter()

    if route == "fast_path":
        try:
            for token in answer_fast_path(query, route_decision, []):
                full_response += token
        except FastPathEscalate as exc:
            print(f"[escalated] {exc}")
            route = "fast_path_escalated"
            full_response = ""
            for token in run_query(full_query=query, mode=mode, clean_query=query, history=[]):
                full_response += token
    else:
        for token in run_query(full_query=query, mode=mode, clean_query=query, history=[]):
            full_response += token

    elapsed = time.perf_counter() - t0

    if route in ("agent", "fast_path_escalated"):
        answer = extract_final_answer(full_response)
    else:
        answer = full_response.strip()

    inst = get_query_instrumentation() or {}
    inst_timings = inst.get("timings_ms", {})
    print(f"elapsed={elapsed * 1000:.1f}ms  agent_iterations={inst.get('agent_iterations')}")
    print(f"token_counts: {inst.get('token_counts')}")
    print(f"answer ({len(answer.split())} words): {answer[:200]!r}")

    log_query(QueryRecord(
        query_id=new_query_id(),
        query=query,
        response=answer,
        response_mode=mode,
        route=route,
        route_confidence=route_decision.confidence,
        route_reason=route_decision.reason,
        model_synthesis=inst.get("model_synthesis", ""),
        retrieved_chunks=inst.get("retrieved_chunks", []),
        tool_calls=inst.get("tool_calls", []),
        agent_iterations=inst.get("agent_iterations", 0),
        timings_ms={
            "total": elapsed * 1000,
            "retrieval": inst_timings.get("retrieval"),
            "agent_loop": inst_timings.get("agent_loop"),
            "synthesis": inst_timings.get("synthesis"),
            "first_token": inst_timings.get("first_token"),
        },
        token_counts=inst.get("token_counts") or {
            "input": None, "output": None, "cache_read": None, "cache_write": None,
        },
    ))


SIMPLE_QUERIES = [
    ("S1", "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?"),
    ("S2", "What ventilation rate does AS 1668.2 require for an open plan office?"),
    ("S3", "What does AS/NZS 3500.4 require for hot water storage temperature?"),
    ("S4", "What is the minimum air change rate required for a carpark under AS 1668.2?"),
    ("S5", "What is the maximum outlet temperature for a thermostatic mixing valve under AS 3500.4?"),
]

COMPLEX_QUERIES = [
    ("C1", "Compare the outdoor air requirements of AS 1668.2 with the CIBSE Guide A recommendations for an office."),
    ("C2", "Size a copper cold water pipe for 12 private WCs and 12 basins, then confirm the velocity complies with AS 3500.1."),
    ("C3", "For a commercial kitchen, what are the hot water storage temperature requirements and the minimum exhaust ventilation rate?"),
]

BORDERLINE_QUERIES = [
    ("B1", "For a Class 2 building in NSW, what does the NCC require for smoke alarms, including any NSW-specific variations?"),
    ("B2", "What does AS 1668.2 require for ventilation in a Class 2 building, and are there any NSW NCC variations I should check?"),
]


def main() -> None:
    for label, q in SIMPLE_QUERIES:
        run_one(label, q)
    for label, q in COMPLEX_QUERIES:
        run_one(label, q)
    for label, q in BORDERLINE_QUERIES:
        run_one(label, q)

    # Escalation test — force fast_path on a query with no indexed coverage
    # (electrical wiring rules are not in Meridian's knowledge base), verify
    # FastPathEscalate fires before any token is yielded and run_query()
    # picks up the answer transparently.
    forced = RouteDecision(
        route="fast_path", confidence=0.95,
        reason="forced for escalation test", target_documents=[],
    )
    run_one(
        "E1 (forced fast_path, expect escalation)",
        "What are the minimum cable sizing requirements for a 3-phase submain under AS/NZS 3000?",
        forced_route=forced,
    )


if __name__ == "__main__":
    main()
