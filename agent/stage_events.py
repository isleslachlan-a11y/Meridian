"""Response animation (backed by real SSE stage events): the shared,
engine-side stage-event primitive.

A tiny, dependency-free module (no FastAPI/SSE imports — agent/ must stay
importable from Streamlit too) so `agent/orchestrator.py`, `agent/
direct_retriever.py`, and `backend/app/query_logic.py` can all reference the
same enum and dataclass without a circular import (query_logic.py already
imports from agent/*, so this module must not import backend/*).

STAGE_IDS is the explicit, closed enumeration this prompt requires. Every
stage identifier that reaches a client MUST come from this set — fail loud,
not a silent passthrough, on anything else. See StageEvent.__post_init__.

This module observes the pipeline; it does not decide anything about it.
Nothing here changes retrieval configuration, reranking, agent control
flow, or corpus_gate — see CLAUDE.md's "Answer Surface Animation" section
for the full stage-by-stage reasoning (which stages are real, which are
conditional, and why citation resolution and corpus_gate resolution are
deliberately NOT represented here).
"""

from __future__ import annotations

from dataclasses import dataclass

# Closed enumeration -- Phase 0's traced, real pipeline stages only. Adding
# a new stage identifier means adding it here first, deliberately, not
# discovering it as a side effect of a typo passing validation.
STAGE_IDS = frozenset({"routing", "retrieval", "reranking", "calculation", "synthesis"})
TRANSITIONS = frozenset({"started", "completed"})


@dataclass(frozen=True)
class StageEvent:
    """One real pipeline-stage transition, interleaved with response tokens
    in the same generator/queue a route's engine function already yields
    through. Consumers (query_logic.py) distinguish this from a plain `str`
    token via isinstance() and translate it into an SSEEvent("stage", ...)
    -- the token event's own shape is completely untouched by this type
    existing.

    ts_ms is caller-supplied (perf_counter()-derived, milliseconds since the
    query started) rather than computed here, so every stage event across a
    single query shares exactly one clock/start-point with
    outcome.elapsed_ms/first_token_ms in query_logic.py, instead of each
    call site picking its own reference.
    """

    stage: str
    transition: str
    ts_ms: float

    def __post_init__(self) -> None:
        # Fail loud at emission time, per Phase 1 requirement #2 -- an
        # unrecognised stage/transition must never silently reach the SSE
        # client as if it were a real, known stage.
        if self.stage not in STAGE_IDS:
            raise ValueError(f"Unrecognised stage identifier {self.stage!r}. Valid: {sorted(STAGE_IDS)}")
        if self.transition not in TRANSITIONS:
            raise ValueError(f"Unrecognised transition {self.transition!r}. Valid: {sorted(TRANSITIONS)}")
