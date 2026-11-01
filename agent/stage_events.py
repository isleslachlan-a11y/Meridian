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
#
# "decision_lookup" (Decision Retrieval, Phase 3) -- a real, traced
# pipeline transition, same bar every other stage here meets: the firm-
# precedent lookup that runs inside answer_fast_path()/answer_multi_doc()
# right before the synthesis call, per agent/orchestrator.py's
# _inject_decision_precedent_context(). Conditional, like "reranking" and
# "calculation" above it -- present only on fast_path/multi_doc (never
# concise, never a query with no resolved clauses to key off); folded into
# the agent route's own "retrieval" tool-call timing rather than emitted
# separately there, matching "reranking"'s own precedent for the identical
# reason (make_knowledge_tool()'s search_fn has no separately observable
# boundary to emit a second stage event from inside one synchronous tool
# call).
STAGE_IDS = frozenset({"routing", "retrieval", "reranking", "decision_lookup", "calculation", "synthesis"})

# "failed" (Decision Retrieval, Phase 3) -- the one stage in this whole
# scaffolding that can genuinely fail without failing the query around it:
# a decision lookup failure must never fail the user's answer (additive,
# non-binding by construction -- see CLAUDE.md's "Decision Retrieval"
# section), but per explicit instruction it must be LOUD, not silently
# indistinguishable from a stage that simply never ran. "failed" is
# deliberately scoped to "decision_lookup" only today (see StageEvent.
# __post_init__'s own cross-check below) -- no other stage in this
# codebase has a defined failure mode of its own yet; widening this to
# every stage is a separate, future decision, not assumed here.
TRANSITIONS = frozenset({"started", "completed", "failed"})

# Stages allowed to use the "failed" transition -- deliberately a narrower
# set than STAGE_IDS itself, checked independently in __post_init__ below,
# so a future stage can't silently start emitting "failed" just because the
# transition value exists in TRANSITIONS.
_FAILURE_CAPABLE_STAGES = frozenset({"decision_lookup"})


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
        if self.transition == "failed" and self.stage not in _FAILURE_CAPABLE_STAGES:
            raise ValueError(
                f"Stage {self.stage!r} does not support the 'failed' transition. "
                f"Failure-capable stages: {sorted(_FAILURE_CAPABLE_STAGES)}."
            )
