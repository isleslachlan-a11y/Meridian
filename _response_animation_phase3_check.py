"""Response animation (backed by real SSE stage events) -- Phase 3
structural verification. No Anthropic API calls: exercises the real
StageEvent primitive and the real query_logic.py consumer functions
(_stream_direct / _stream_agent_or_concise) against synthetic generators
that stand in for answer_fast_path()/run_query(), so the actual
translation-to-SSEEvent logic is proven without paying for real retrieval
or synthesis.

Disposable verification harness -- same convention as
scripts/_prompt18*.py / _prompt19*.py / root-level _promptN_*.py files.
Run: python _response_animation_phase3_check.py
"""
from __future__ import annotations

import sys

from unittest.mock import patch

from agent.stage_events import StageEvent
import backend.app.query_logic as query_logic
from backend.app.query_logic import QueryOutcome, _stream_agent_or_concise, _stream_direct

failures: list[str] = []


def check(label: str, cond: bool) -> None:
    status = "OK" if cond else "FAIL"
    print(f"  [{status}] {label}")
    if not cond:
        failures.append(label)


# ── 1. StageEvent fail-loud on emission ─────────────────────────────────────
print("1. StageEvent fail-loud construction")
try:
    StageEvent("routing", "started", 0.0)
    check("valid stage/transition constructs cleanly", True)
except Exception as exc:
    check(f"valid stage/transition constructs cleanly (raised {exc})", False)

try:
    StageEvent("not_a_real_stage", "started", 0.0)
    check("unrecognised stage raises at construction", False)
except ValueError:
    check("unrecognised stage raises at construction", True)

try:
    StageEvent("routing", "not_a_real_transition", 0.0)
    check("unrecognised transition raises at construction", False)
except ValueError:
    check("unrecognised transition raises at construction", True)


# ── 2. _stream_direct: fast_path/multi_doc consumer ─────────────────────────
print("\n2. _stream_direct (fast_path/multi_doc route) -- stage/token separation")


def synthetic_fast_path_gen():
    # Mirrors answer_fast_path()'s real interleaving order exactly.
    yield StageEvent("retrieval", "started", 0.0)
    yield StageEvent("retrieval", "completed", 5.0)
    yield StageEvent("reranking", "started", 5.0)
    yield StageEvent("reranking", "completed", 12.0)
    yield StageEvent("synthesis", "started", 12.0)
    yield "The answer "
    yield "is 50 kPa "
    yield "[AS 3500.1 Cl. 3.3.2]."
    yield StageEvent("synthesis", "completed", 40.0)


outcome = QueryOutcome(query_id="test-fast-path")
events = list(_stream_direct(synthetic_fast_path_gen(), outcome, start_time=0.0))
stage_events = [e for e in events if e.event == "stage"]
token_events = [e for e in events if e.event == "token"]

check("6 stage events emitted (retrieval x2, reranking x2, synthesis x2)", len(stage_events) == 6)
check(
    "stage events in real transition order",
    [e.data["stage"] for e in stage_events]
    == ["retrieval", "retrieval", "reranking", "reranking", "synthesis", "synthesis"],
)
check(
    "stage transitions correct, including synthesis 'completed' arriving AFTER all tokens",
    [e.data["transition"] for e in stage_events]
    == ["started", "completed", "started", "completed", "started", "completed"],
)
check(
    "synthesis 'completed' stage event is the LAST event overall (after every token)",
    events[-1].event == "stage" and events[-1].data == {"stage": "synthesis", "transition": "completed", "ts_ms": 40.0},
)
check("3 token events emitted, none containing stage data", len(token_events) == 3)
check(
    "outcome.full_response built ONLY from string tokens, never stage events",
    outcome.full_response == "The answer is 50 kPa [AS 3500.1 Cl. 3.3.2].",
)
check("outcome.display_response stripped correctly", outcome.display_response == "The answer is 50 kPa [AS 3500.1 Cl. 3.3.2]." )
check("first_token_ms set from the first TEXT token, not a stage event", outcome.first_token_ms is not None)


# ── 3. _stream_direct: conditional stage (no reranking) never fabricated ────
print("\n3. Conditional stage: a route that never reranks emits no reranking event")


def synthetic_concise_style_gen():
    yield StageEvent("retrieval", "started", 0.0)
    yield StageEvent("retrieval", "completed", 3.0)
    # No reranking -- concise mode never reranks (see Phase 0 finding).
    yield StageEvent("synthesis", "started", 3.0)
    yield "Answer text."
    yield StageEvent("synthesis", "completed", 10.0)


outcome2 = QueryOutcome(query_id="test-concise")
events2 = list(_stream_direct(synthetic_concise_style_gen(), outcome2, start_time=0.0))
stages2 = {e.data["stage"] for e in events2 if e.event == "stage"}
check("no 'reranking' stage event present when the route never reranks", "reranking" not in stages2)
check("'retrieval' and 'synthesis' still present", stages2 == {"retrieval", "synthesis"})


# ── 4. Escalation: stage events may precede FastPathEscalate, tokens never do
print("\n4. FastPathEscalate after stage events, before any token (clean fallback invariant)")


class _FakeEscalate(Exception):
    pass


def synthetic_escalating_gen():
    yield StageEvent("retrieval", "started", 0.0)
    yield StageEvent("retrieval", "completed", 5.0)
    yield StageEvent("reranking", "started", 5.0)
    yield StageEvent("reranking", "completed", 8.0)
    raise _FakeEscalate("No relevant context retrieved")


outcome3 = QueryOutcome(query_id="test-escalate")
try:
    events3 = list(_stream_direct(synthetic_escalating_gen(), outcome3, start_time=0.0))
    check("escalation raised through _stream_direct", False)
except _FakeEscalate:
    check("escalation still propagates through _stream_direct (yield from can re-raise)", True)
check("outcome.full_response is empty -- no text was ever yielded before escalation", outcome3.full_response == "")


# ── 5. _stream_agent_or_concise: agent route -- synthesis boundary reuses the
#      existing Answer: marker detection, retrieval/calculation stage events
#      pass through untouched regardless of marker state ─────────────────────
print("\n5. _stream_agent_or_concise (agent route) -- ReAct trace suppressed, stages pass through")


def synthetic_react_gen():
    # Retrieval stage arrives WHILE still inside ReAct reasoning (before the
    # Answer: marker) -- must still reach the client as a "stage" event, not
    # be buffered/suppressed the way raw ReAct trace text is.
    yield "Thought: I should search the standards.\n"
    yield StageEvent("retrieval", "started", 1.0)
    yield StageEvent("retrieval", "completed", 4.0)
    yield "Action: standards_knowledge_base\nObservation: found it.\n"
    yield "Thought: Now I can answer.\n"
    yield "Answer: The residual pressure "
    yield "must be at least 50 kPa "
    yield "[AS 3500.1 Cl. 3.3.2]."


outcome4 = QueryOutcome(query_id="test-agent")
# _stream_agent_or_concise() calls agent.orchestrator.run_query() ITSELF --
# it takes no generator parameter, so the real ReActAgent (real Anthropic
# API calls) must be patched out at the name query_logic.py actually calls
# through, or this test would silently make a real, billed API call.
with patch.object(query_logic, "run_query", return_value=synthetic_react_gen()):
    events4 = list(
        _stream_agent_or_concise(
            full_query="q", mode="standard", clean_query="q", history=[], outcome=outcome4, start_time=0.0
        )
    )
stage_events4 = [e for e in events4 if e.event == "stage"]
token_events4 = [e for e in events4 if e.event == "token"]
stage_ids4 = [e.data["stage"] for e in stage_events4]

check("retrieval stage events (from mid-ReAct) reached the client", "retrieval" in stage_ids4)
check(
    "synthesis 'started' was synthesised at the Answer: marker (no engine change needed)",
    "synthesis" in stage_ids4 and stage_events4[[e.data["stage"] for e in stage_events4].index("synthesis")].data["transition"] == "started",
)
check("synthesis 'completed' emitted once the generator was exhausted", stage_ids4.count("synthesis") == 2)
check(
    "no raw ReAct trace ('Thought:'/'Action:'/'Observation:') leaked into any token event",
    not any(
        marker in t.data["text"]
        for t in token_events4
        for marker in ("Thought:", "Action:", "Observation:")
    ),
)
reconstructed = "".join(t.data["text"] for t in token_events4)
check(
    "only the real answer text (post 'Answer:') reached the client",
    reconstructed.strip() == "The residual pressure must be at least 50 kPa [AS 3500.1 Cl. 3.3.2].",
)


# ── 6. Concise mode: no synthetic synthesis event double-fired ─────────────
print("\n6. _stream_agent_or_concise (concise mode) -- no double synthesis stage pair")


def synthetic_concise_via_run_query_gen():
    # As run_query() would yield for mode="concise": _run_concise_direct()'s
    # own stage events pass straight through, no Answer: marker involved.
    yield StageEvent("retrieval", "started", 0.0)
    yield StageEvent("retrieval", "completed", 2.0)
    yield StageEvent("synthesis", "started", 2.0)
    yield "Concise answer."
    yield StageEvent("synthesis", "completed", 5.0)


outcome5 = QueryOutcome(query_id="test-concise-agentfn")
with patch.object(query_logic, "run_query", return_value=synthetic_concise_via_run_query_gen()):
    events5 = list(
        _stream_agent_or_concise(
            full_query="q", mode="concise", clean_query="q", history=[], outcome=outcome5, start_time=0.0
        )
    )
stage_ids5 = [e.data["stage"] for e in events5 if e.event == "stage"]
check(
    "exactly one synthesis-started and one synthesis-completed (passthrough only, no duplicate)",
    stage_ids5.count("synthesis") == 2,
)


# ── 7. compute_stage_timings_ms -- per-stage latency logging ────────────────
print("\n7. compute_stage_timings_ms() -- summed duration across repeated stage occurrences")

from utils.query_logger import compute_stage_timings_ms

synthetic_events = [
    {"stage": "retrieval", "transition": "started", "ts_ms": 0.0},
    {"stage": "retrieval", "transition": "completed", "ts_ms": 100.0},
    {"stage": "calculation", "transition": "started", "ts_ms": 100.0},
    {"stage": "calculation", "transition": "completed", "ts_ms": 150.0},
    {"stage": "retrieval", "transition": "started", "ts_ms": 150.0},  # 2nd ReAct iteration
    {"stage": "retrieval", "transition": "completed", "ts_ms": 220.0},
    {"stage": "synthesis", "transition": "started", "ts_ms": 220.0},
    {"stage": "synthesis", "transition": "completed", "ts_ms": 500.0},
]
timings = compute_stage_timings_ms(synthetic_events)
check("retrieval summed across BOTH occurrences (100 + 70 = 170ms)", timings.get("retrieval") == 170.0)
check("calculation = 50ms", timings.get("calculation") == 50.0)
check("synthesis = 280ms", timings.get("synthesis") == 280.0)
check("no 'reranking' key present -- never zero-filled for a stage that didn't run", "reranking" not in timings)


print(f"\n{'-' * 60}")
if failures:
    print(f"FAILED -- {len(failures)} check(s):")
    for f in failures:
        print(f"  x {f}")
    sys.exit(1)
print("All structural checks passed (zero Anthropic API calls made).")
