"""Prompt 25 — live validation harness for the multi_doc route.

Disposable, root-level validation script (same pattern as the existing
_prompt19c_*.py / _prompt19d_*.py harnesses) — not part of the application,
safe to delete once the Prompt 25 rollout is merged.

Runs each validation query through the REAL pipeline (rag.router.classify_query()
followed by answer_multi_doc() / answer_fast_path() / run_query() per the
classified route) and prints: route, confidence, target_documents, latency to
first token, total latency, and the per-document breakdown of retrieved_chunks
(to verify the per-document floor actually populated every target document).

Has real Anthropic API cost — run once, not in a loop.
"""

from __future__ import annotations

import json
import time
from collections import Counter

import config  # noqa: F401 -- triggers .env load as a side effect

from agent.direct_retriever import FastPathEscalate, MultiDocEscalate, answer_fast_path, answer_multi_doc
from agent.orchestrator import (
    STANDARD_CONFIG,
    get_query_instrumentation,
    reset_query_instrumentation,
    run_query,
    set_retrieval_mode,
)
from agent.prompts import GROUNDING_INSTRUCTION, RESPONSE_MODES
from rag.router import RouteDecision, classify_query

MULTI_DOC_QUERIES = [
    "Compare the outdoor-air requirement in AS 1668.2 with the equivalent requirement in the NCC for the same space type.",
    "What does AS 1668.2 and AS 1668.4 each say about ventilation arrangements for a Class 2 building -- mechanical vs natural?",
    "What does AS 1668.2, AS 3500.1, and the NCC each require regarding mechanical services penetrations through fire-rated construction?",
    "What grade does AS/NZS 3500.2 require for sanitary drainage pipes, and separately what residual pressure does AS/NZS 3500.1 require at the furthest fixture?",
    "What does AS/NZS 3500.4 require for hot water storage temperature, and separately what does the NCC require for accessible sanitary facilities?",
]

DEFERRAL_CHAIN_QUERY = "What does AS 3500.4 defer to for TMV outlet temperature, and what does that say?"
BORDERLINE_QUERY = "AS 1668.2 and the NCC both deal with carpark ventilation -- which one actually governs, and how do I reconcile them if they conflict?"

REGRESSION_FAST_PATH_QUERIES = [
    "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?",
    "What face velocity does AS 1668.2 require for the capture device of a commercial kitchen exhaust hood?",
    "What does AS/NZS 3500.4 require for hot water storage temperature?",
]

REGRESSION_AGENT_QUERY = (
    "Size a copper cold water pipe for 12 private WCs and 12 basins, "
    "then confirm the velocity complies with AS 3500.1."
)


def _build_full_query(query: str, mode: str = "standard") -> str:
    return f"{RESPONSE_MODES[mode]}\n{GROUNDING_INSTRUCTION}\nQuestion: {query}"


def _per_document_breakdown(inst: dict) -> Counter:
    return Counter(c.get("source_doc", "unknown") for c in inst.get("retrieved_chunks", []))


def run_one(query: str, mode: str = "standard") -> dict:
    set_retrieval_mode(mode)
    route_decision = classify_query(query, "")
    reset_query_instrumentation(STANDARD_CONFIG["model"])

    t0 = time.perf_counter()
    first_token_t: float | None = None
    route = route_decision.route
    escalated = False

    def _drain(gen):
        nonlocal first_token_t
        out = []
        for tok in gen:
            if first_token_t is None:
                first_token_t = time.perf_counter()
            out.append(tok)
        return "".join(out)

    try:
        if route == "fast_path":
            response = _drain(answer_fast_path(query, route_decision, [])).strip()
        elif route == "multi_doc":
            response = _drain(answer_multi_doc(query, route_decision, [])).strip()
        else:
            response = _drain(run_query(
                full_query=_build_full_query(query, mode), mode=mode,
                clean_query=query, history=[],
            )).strip()
    except (FastPathEscalate, MultiDocEscalate) as exc:
        escalated = True
        route = f"{route}_escalated"
        response = _drain(run_query(
            full_query=_build_full_query(query, mode), mode=mode,
            clean_query=query, history=[],
        )).strip()

    total_s = time.perf_counter() - t0
    first_token_s = (first_token_t - t0) if first_token_t else None
    inst = get_query_instrumentation() or {}

    return {
        "query": query,
        "route": route,
        "escalated": escalated,
        "confidence": route_decision.confidence,
        "target_documents": route_decision.target_documents,
        "route_reason": route_decision.reason,
        "first_token_s": round(first_token_s, 1) if first_token_s else None,
        "total_s": round(total_s, 1),
        "per_document_chunks": dict(_per_document_breakdown(inst)),
        "response_preview": response[:220],
    }


def main() -> None:
    results = {}

    print("=" * 70)
    print("PART 1 -- multi_doc candidate queries")
    print("=" * 70)
    multi_doc_results = []
    for q in MULTI_DOC_QUERIES:
        r = run_one(q)
        multi_doc_results.append(r)
        print(f"\nQuery: {q}")
        print(f"  route={r['route']} confidence={r['confidence']:.2f} "
              f"target_documents={r['target_documents']}")
        print(f"  reason={r['route_reason']}")
        print(f"  first_token={r['first_token_s']}s  total={r['total_s']}s")
        print(f"  per_document_chunks={r['per_document_chunks']}")
        print(f"  response: {r['response_preview']!r}")
    results["multi_doc_candidates"] = multi_doc_results

    print("\n" + "=" * 70)
    print("PART 2 -- deferral-chain query (must stay agent)")
    print("=" * 70)
    r = run_one(DEFERRAL_CHAIN_QUERY)
    results["deferral_chain"] = r
    print(f"route={r['route']} confidence={r['confidence']:.2f} reason={r['route_reason']}")
    print(f"response: {r['response_preview']!r}")

    print("\n" + "=" * 70)
    print("PART 3 -- borderline query (conservative bias -> agent)")
    print("=" * 70)
    r = run_one(BORDERLINE_QUERY)
    results["borderline"] = r
    print(f"route={r['route']} confidence={r['confidence']:.2f} reason={r['route_reason']}")
    print(f"response: {r['response_preview']!r}")

    print("\n" + "=" * 70)
    print("PART 4 -- regression: previously-fast_path queries")
    print("=" * 70)
    fp_results = []
    for q in REGRESSION_FAST_PATH_QUERIES:
        r = run_one(q)
        fp_results.append(r)
        print(f"\nQuery: {q}")
        print(f"  route={r['route']} confidence={r['confidence']:.2f} total={r['total_s']}s")
    results["fast_path_regression"] = fp_results

    print("\n" + "=" * 70)
    print("PART 5 -- regression: known multi-hop agent query")
    print("=" * 70)
    r = run_one(REGRESSION_AGENT_QUERY)
    results["agent_regression"] = r
    print(f"route={r['route']} confidence={r['confidence']:.2f} total={r['total_s']}s")

    with open("_prompt25_validation_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print("\nFull results written to _prompt25_validation_results.json")


if __name__ == "__main__":
    main()
