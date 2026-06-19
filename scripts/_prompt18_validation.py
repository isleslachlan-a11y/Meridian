"""Ad-hoc validation for Prompt 18 (instrumentation, streaming markers, prompt caching).

Drives agent.orchestrator.run_query() directly (no Streamlit) for a handful of
representative queries, mirroring what pages/01_Standards_Specialist.py does:
  - generate a query_id
  - drain run_query(), tracking first-token time and the 'Answer:' marker
  - read get_query_instrumentation() afterwards
  - assemble + write a QueryRecord via utils.query_logger.log_query()

Then runs scripts/timing_report.py and prints its output.

Run: ./venv/Scripts/python.exe scripts/_prompt18_validation.py
"""

from __future__ import annotations

import subprocess
import sys
import time

from agent.orchestrator import _MODE_CONFIGS, get_query_instrumentation, run_query
from utils.query_logger import QueryRecord, log_query, new_query_id

HEDGE_SIGNALS = [
    "not confirmed in retrieved context", "not from indexed documents",
    "general engineering knowledge", "general knowledge",
    "not found in the indexed", "could not be retrieved",
    "verify in current edition", "ref — verify", "[ref —",
]


def extract_final_answer(raw_response: str) -> str:
    marker = "Answer:"
    positions = []
    start = 0
    while True:
        idx = raw_response.find(marker, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + len(marker)
    if not positions:
        return raw_response.strip()
    if len(positions) == 1:
        return raw_response[positions[0] + len(marker):].strip()
    last_idx = positions[-1]
    last_block = raw_response[last_idx + len(marker):].strip()
    if any(s.lower() in last_block.lower() for s in HEDGE_SIGNALS):
        prev_idx = positions[-2]
        prev_block = raw_response[prev_idx + len(marker):last_idx].strip()
        thought_idx = prev_block.find("\nThought:")
        if thought_idx != -1:
            prev_block = prev_block[:thought_idx].strip()
        return prev_block
    return last_block


def run_and_log(label: str, query: str, mode: str) -> None:
    print(f"\n{'=' * 70}\n{label}  [{mode}]\n{query}\n{'=' * 70}")

    query_id = new_query_id()
    full_response = ""
    first_token_time: float | None = None
    marker_found = mode == "concise"
    yielded_len = 0
    streamed_text = ""

    t0 = time.perf_counter()
    for token in run_query(full_query=query, mode=mode, clean_query=query, history=[]):
        full_response += token
        if not marker_found and "Answer:" in full_response:
            marker_found = True
            yielded_len = full_response.find("Answer:") + len("Answer:")
        if marker_found and len(full_response) > yielded_len:
            chunk = full_response[yielded_len:]
            yielded_len = len(full_response)
            if first_token_time is None:
                first_token_time = time.perf_counter()
            streamed_text += chunk
    elapsed = time.perf_counter() - t0

    if streamed_text:
        corrected = extract_final_answer(full_response)
        display_response = corrected if corrected.strip() != streamed_text.strip() else streamed_text.strip()
        if corrected.strip() != streamed_text.strip():
            print("[hedge-correction fired] streamed != corrected")
    else:
        display_response = extract_final_answer(full_response)

    query_error = None
    stripped = full_response.lstrip()
    for prefix in ("Agent initialisation failed:", "Error during agent query:", "Error (concise path):"):
        if stripped.startswith(prefix):
            query_error = stripped
            break

    inst = get_query_instrumentation() or {}
    inst_timings = inst.get("timings_ms", {})

    print(f"elapsed={elapsed * 1000:.1f}ms  "
          f"first_token={(first_token_time - t0) * 1000 if first_token_time else None}")
    print(f"full_response length: {len(full_response)} chars; "
          f"display_response length: {len(display_response)} chars")
    print(f"display_response preview: {display_response[:300]!r}")
    print(f"agent_iterations: {inst.get('agent_iterations')}")
    print(f"timings_ms: {inst_timings}")
    print(f"token_counts: {inst.get('token_counts')}")
    print(f"tool_calls: {inst.get('tool_calls')}")
    chunks = inst.get("retrieved_chunks", [])
    print(f"retrieved_chunks: {len(chunks)}")
    for c in chunks[:5]:
        print(f"  - {c}")
    print(f"model_synthesis: {inst.get('model_synthesis')}")
    print(f"query_error: {query_error}")

    log_query(QueryRecord(
        query_id=query_id,
        query=query,
        response=display_response,
        response_mode=mode,
        model_synthesis=inst.get("model_synthesis", ""),
        retrieved_chunks=chunks,
        tool_calls=inst.get("tool_calls", []),
        agent_iterations=inst.get("agent_iterations", 0),
        timings_ms={
            "total": elapsed * 1000,
            "retrieval": inst_timings.get("retrieval"),
            "agent_loop": inst_timings.get("agent_loop"),
            "synthesis": inst_timings.get("synthesis"),
            "first_token": (first_token_time - t0) * 1000 if first_token_time else None,
        },
        token_counts=inst.get("token_counts") or {
            "input": None, "output": None, "cache_read": None, "cache_write": None,
        },
        error=query_error,
    ))


def main() -> None:
    run_and_log(
        "Q1 - Simple AS 1668.2 lookup",
        "What ventilation rate does AS 1668.2 require for an open plan office?",
        "standard",
    )
    run_and_log(
        "Q2 - NCC state-schedule query",
        "For a Class 2 building in NSW, what does the NCC require for smoke alarms, "
        "including any NSW-specific variations?",
        "standard",
    )
    run_and_log(
        "Q3 - Cross-document query",
        "For a commercial kitchen, what are the hot water storage temperature "
        "requirements and the minimum exhaust ventilation rate?",
        "standard",
    )

    # ── Forced exception: temporarily point concise at a bad model name ──────
    print(f"\n{'=' * 70}\nQ4 - Forced exception (bad model name, concise)\n{'=' * 70}")
    original_model = _MODE_CONFIGS["concise"]["model"]
    _MODE_CONFIGS["concise"]["model"] = "claude-bad-model-xyz"
    try:
        run_and_log(
            "Q4 - Forced exception",
            "What is the minimum residual pressure at the furthest outlet under AS 3500.1?",
            "concise",
        )
    finally:
        _MODE_CONFIGS["concise"]["model"] = original_model

    print(f"\n{'=' * 70}\ntiming_report.py output\n{'=' * 70}")
    result = subprocess.run(
        [sys.executable, "scripts/timing_report.py"],
        capture_output=True, text=True,
    )
    print(result.stdout)
    if result.stderr:
        print("STDERR:", result.stderr)


if __name__ == "__main__":
    main()
