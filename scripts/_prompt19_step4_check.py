"""Ad-hoc Step 4 check for Prompt 19 (v2) — synthesis length / token-count comparison.

Drives agent.orchestrator.run_query() directly (no Streamlit, no router) for the
single query used as the "before" baseline in scripts/_prompt18_validation.py
(NCC state-schedule query, standard mode, 3 iterations). Prints token_counts so
the "after" output-token figure can be compared against the pre-edit baseline of
6420 (input 5139).

Run: ./venv/Scripts/python.exe scripts/_prompt19_step4_check.py
"""

from __future__ import annotations

import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

from agent.orchestrator import get_query_instrumentation, run_query

QUERY = (
    "For a Class 2 building in NSW, what does the NCC require for smoke alarms, "
    "including any NSW-specific variations?"
)


def main() -> None:
    full_response = ""
    t0 = time.perf_counter()
    for token in run_query(full_query=QUERY, mode="standard", clean_query=QUERY, history=[]):
        full_response += token
    elapsed = time.perf_counter() - t0

    answer = full_response
    idx = full_response.rfind("Answer:")
    if idx != -1:
        answer = full_response[idx + len("Answer:"):].strip()

    inst = get_query_instrumentation() or {}

    print(f"elapsed={elapsed * 1000:.1f}ms")
    print(f"agent_iterations: {inst.get('agent_iterations')}")
    print(f"token_counts: {inst.get('token_counts')}")
    print(f"answer word count: {len(answer.split())}")
    print(f"answer line count: {len(answer.splitlines())}")
    print("--- answer ---")
    print(answer)


if __name__ == "__main__":
    main()
