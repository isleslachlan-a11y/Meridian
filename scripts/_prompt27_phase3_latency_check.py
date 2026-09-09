"""Prompt 27 Phase 3 -- confirm first-token latency has not regressed vs the
Phase 1 per-route baseline (evals/phase1_latency_baseline.json).

Disposable dev validation harness. Reuses run_one() from
scripts/_prompt27_latency_baseline.py unmodified (same SSE parsing, same
leak assertion) but writes its samples to a SEPARATE output file rather than
merging into/overwriting the Phase 1 baseline -- Phase 3 needs to diff
against that baseline, not replace it.

Uses queries distinct from both the Phase 1 capture and any ad hoc Phase 2
testing in this session, since run_query()'s process-scoped cache
(agent/orchestrator.py _query_cache, keyed on mode:clean_query) would
otherwise return a false near-0ms sample for concise/agent on a repeated
query if the backend process has stayed up since then (fast_path/multi_doc
are not subject to this cache, but kept distinct anyway for uniformity).

Run with the backend already up:
    venv/Scripts/python.exe scripts/_prompt27_phase3_latency_check.py
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _prompt27_latency_baseline import run_one  # noqa: E402

PHASE1_BASELINE_PATH = Path("evals/phase1_latency_baseline.json")
PHASE3_OUTPUT_PATH = Path("evals/phase3_latency_check.json")

ROUTE_CASES = {
    "concise": {
        "mode": "concise",
        "force_route": "auto",
        "queries": [
            "What hot water return temperature does AS 3500.4 require?",
            "What is the standard pipe velocity limit under AS 3500.1?",
            "What does AS 1668.2 say about kitchen exhaust capture velocity?",
        ],
    },
    "fast_path": {
        "mode": "standard",
        "force_route": "fast_path",
        "queries": [
            "What stormwater method does AS 3500.3 use for rational flow calculation?",
            "What loading unit value does AS 3500.1 assign to a standard bath?",
            "What clause in AS 1668.4 covers the borrowed ventilation arrangement?",
        ],
    },
    "multi_doc": {
        "mode": "standard",
        "force_route": "multi_doc",
        "queries": [
            "What does AS 3500.2 require for grades on sanitary drains, and what does AS 1668.4 require for natural ventilation safety factors?",
            "What pipe velocity limit does AS 3500.1 set, and what hot water storage temperature does AS 3500.4 require?",
            "What carpark airflow method does AS 1668.2 use, and what stormwater method does AS 3500.3 use?",
        ],
    },
    "agent": {
        "mode": "standard",
        "force_route": "agent",
        "queries": [
            "Compare AS 1668.2 outdoor air requirements for a cinema versus a library reading room.",
            "Compare AS 1668.2 ventilation rates for a swimming pool hall versus a gymnasium.",
            "Compare the carpark ventilation method under AS 1668.2 with the office ventilation method.",
        ],
    },
}


def main() -> None:
    if not PHASE1_BASELINE_PATH.exists():
        print(f"No Phase 1 baseline found at {PHASE1_BASELINE_PATH} -- nothing to compare against.")
        sys.exit(1)
    phase1 = json.loads(PHASE1_BASELINE_PATH.read_text(encoding="utf-8"))["routes"]

    only_routes = set(sys.argv[1:]) or set(ROUTE_CASES)
    results: dict[str, dict] = {}
    any_regression = False

    for route_name, case in ROUTE_CASES.items():
        if route_name not in only_routes:
            continue
        print(f"\n=== {route_name} ===")
        first_token_samples = []
        elapsed_samples = []
        for i, query in enumerate(case["queries"]):
            payload = run_one(case, query)
            ft, el = payload["first_token_ms"], payload["elapsed_ms"]
            print(f"  sample {i + 1}: first_token_ms={ft:.0f} elapsed_ms={el:.0f} route={payload['route']}")
            if ft is not None:
                first_token_samples.append(ft)
            elapsed_samples.append(el)

        ft_median = statistics.median(first_token_samples) if first_token_samples else None
        el_median = statistics.median(elapsed_samples)
        results[route_name] = {
            "first_token_ms_median": ft_median,
            "first_token_ms_samples": first_token_samples,
            "elapsed_ms_median": el_median,
            "elapsed_ms_samples": elapsed_samples,
        }

        baseline_entry = phase1.get(route_name)
        if baseline_entry and ft_median is not None and baseline_entry.get("first_token_ms_median") is not None:
            baseline_ft = baseline_entry["first_token_ms_median"]
            delta_pct = (ft_median - baseline_ft) / baseline_ft * 100
            verdict = "REGRESSION" if delta_pct > 25 else "ok"
            if verdict == "REGRESSION":
                any_regression = True
            print(f"  -> first_token_ms median: {ft_median:.0f} vs Phase 1 baseline {baseline_ft:.0f} "
                  f"({delta_pct:+.0f}%) [{verdict}]")
        else:
            print(f"  -> first_token_ms median: {ft_median}, no comparable Phase 1 baseline entry")

    PHASE3_OUTPUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nWrote {PHASE3_OUTPUT_PATH}")
    print(f"\n{'REGRESSION DETECTED' if any_regression else 'No regression vs Phase 1 latency baseline (>25% threshold)'}")
    sys.exit(1 if any_regression else 0)


if __name__ == "__main__":
    main()
