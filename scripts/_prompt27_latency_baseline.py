"""Prompt 27 Phase 1 -- per-route latency baseline capture (constraint #5).

Disposable dev validation harness (same pattern as scripts/_prompt18*.py) --
not general tooling. Run with the backend already up:

    venv/Scripts/python.exe -m uvicorn backend.app.main:app --port 8000
    venv/Scripts/python.exe scripts/_prompt27_latency_baseline.py

Forces each route deterministically (mode="concise" for concise; force_route
for fast_path/multi_doc/agent on a standard-mode query) and runs N samples
per route, recording first_token_ms/elapsed_ms from each "done" SSE event.
Writes the median of each into evals/phase1_latency_baseline.json -- the
Phase 3 regression bar constraint #5 asks for, captured per-route rather
than as a single magic number.

Also asserts zero ReAct-marker leakage (Thought:/Action:/Observation:) on
every sample -- the multi_doc route specifically has only been verified by
code reading until this script runs it live for the first time.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE = "http://localhost:8000"
LEAK_MARKERS = ("Thought:", "Action:", "Observation:")

ROUTE_CASES = {
    "concise": {
        "mode": "concise",
        "force_route": "auto",
        "queries": [
            "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?",
            "What is the maximum outlet temperature for a TMV in a general residential bathroom?",
            "What pipe velocity limit applies under AS 3500.1?",
        ],
    },
    "fast_path": {
        "mode": "standard",
        "force_route": "fast_path",
        "queries": [
            "What face velocity does AS 1668.2 require for the capture device of a commercial kitchen exhaust hood?",
            "What is the minimum effective outdoor airflow rate in AS 1668.2 Table A1?",
            "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?",
        ],
    },
    "multi_doc": {
        "mode": "standard",
        "force_route": "multi_doc",
        "queries": [
            "What outdoor air ventilation rate does AS 1668.2 require for an office, and what hot water storage delivery temperature does AS 3500.4 require?",
            "What does AS 1668.4 require for natural ventilation openings, and what does AS 3500.2 require for sanitary drainage grades?",
            "What carpark ventilation rate does AS 1668.2 require, and what method does AS 3500.3 use for stormwater flow?",
        ],
    },
    "agent": {
        "mode": "standard",
        "force_route": "agent",
        "queries": [
            "Compare the outdoor air requirements for a hospital ward versus a hospital waiting room under AS 1668.2.",
            "How does the AS 1668.2 ventilation rate for a commercial kitchen compare to a restaurant dining area?",
            "Compare the outdoor air requirements for a gym versus a classroom under AS 1668.2.",
        ],
    },
}


def run_one(case: dict, query: str) -> dict:
    # NB: run_query()'s process-scoped cache (agent/orchestrator.py _query_cache)
    # is keyed on (mode, clean_query) -- repeating the exact same query on the
    # concise/agent routes (anything that goes through run_query()) would hit
    # that cache on samples 2+ and report a ~0ms cached response instead of a
    # real one. fast_path/multi_doc aren't subject to it (answer_fast_path()/
    # answer_multi_doc() never check it), but using distinct queries
    # everywhere keeps this uniform and gives a more honest median regardless.
    resp = requests.post(
        f"{BASE}/query",
        json={"query": query, "mode": case["mode"], "force_route": case["force_route"]},
        timeout=180,
        stream=True,
    )
    resp.raise_for_status()

    done_payload = None
    leaked = []
    event_name = None
    for raw_line in resp.iter_lines(decode_unicode=True):
        if raw_line is None or raw_line == "":
            continue
        if raw_line.startswith("event:"):
            event_name = raw_line.split(":", 1)[1].strip()
        elif raw_line.startswith("data:"):
            data = json.loads(raw_line.split(":", 1)[1].strip())
            if event_name == "token":
                text = data.get("text", "")
                for marker in LEAK_MARKERS:
                    if marker in text:
                        leaked.append(text)
            elif event_name == "done":
                done_payload = data

    assert done_payload is not None, "stream never sent a 'done' event"
    assert not leaked, f"leaked ReAct marker text in token stream: {leaked!r}"
    assert done_payload["route"].startswith(case["force_route"]) or case["force_route"] == "auto", (
        f"expected route starting with {case['force_route']!r}, got {done_payload['route']!r}"
    )
    return done_payload


def main() -> None:
    import sys

    only_routes = set(sys.argv[1:]) or set(ROUTE_CASES)
    out_path = Path("evals/phase1_latency_baseline.json")
    existing = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    results: dict[str, dict] = existing.get("routes", {})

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

        results[route_name] = {
            "samples": len(case["queries"]),
            "first_token_ms_median": statistics.median(first_token_samples) if first_token_samples else None,
            "first_token_ms_samples": first_token_samples,
            "elapsed_ms_median": statistics.median(elapsed_samples),
            "elapsed_ms_samples": elapsed_samples,
        }
        print(f"  -> median first_token_ms={results[route_name]['first_token_ms_median']}, "
              f"median elapsed_ms={results[route_name]['elapsed_ms_median']:.0f}")

    out = {
        "captured": datetime.now(timezone.utc).isoformat(),
        "note": (
            "Phase 1 FastAPI backend per-route latency baseline (constraint #5 of the "
            "Prompt 27 migration). Each route forced deterministically via mode/force_route "
            "on backend.app.main:app (uvicorn, warm_up() already run -- indexes loaded, "
            "standard agent built). Phase 3 cutover must not regress vs these medians. "
            "Captured via scripts/_prompt27_latency_baseline.py."
        ),
        "routes": results,
    }
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
