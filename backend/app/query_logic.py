"""Server-side port of streamlit_app/pages/01_Standards_Specialist.py's
``_process_prompt()`` query-handling logic.

This module owns the three-marker streaming/escalation buffering described in
the Prompt 27 migration plan (constraint #4): it is the one place where the
agent route's live ``Answer:`` marker stripping, the fast_path/multi_doc
``INSUFFICIENT_CONTEXT`` escalation fallback, and the post-hoc rfind/hedge
correction all happen -- so that only clean answer tokens are ever handed to
the SSE router. Engine code (agent/, rag/) is called, never modified.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import Generator, Iterable, Literal

from agent.direct_retriever import (
    FastPathEscalate,
    MultiDocEscalate,
    answer_fast_path,
    answer_multi_doc,
)
from agent.memory import build_context_window, extract_topics, should_summarise
from agent.orchestrator import (
    get_query_instrumentation,
    reset_query_instrumentation,
    run_query,
    set_decision_lookup_context,
    set_retrieval_mode,
)
from agent.stage_events import StageEvent
from agent.preprocessor import detect_query_context
from agent.prompts import GROUNDING_INSTRUCTION, RESPONSE_MODES
from agent.response_extraction import extract_final_answer
from models import ModelRole, resolve_model
from rag.router import RouteDecision, classify_query

Message = dict  # {"role": "user" | "assistant", "content": str}

# Fixed redirect for route == "out_of_scope" (rag/router.py). Product copy,
# not an error string -- delivered as a normal "token" SSE event so the
# client renders it identically to any other answer (no separate error
# state). classify_query() is the SOLE authority on this decision; nothing
# here re-derives or second-guesses scope from retrieval/BM25/vector score.
OUT_OF_SCOPE_REDIRECT = (
    "Meridian answers questions about Australian building services "
    "standards, compliance, and your project work — that one sits outside "
    "what I cover. Try me on a clause lookup, a calculation, or a "
    "compliance question."
)

# A second occurrence of any of these after streaming has begun means the
# ReAct agent has started a new Thought/Action/Observation/Answer cycle --
# i.e. it is self-correcting. See _stream_agent_or_concise().
#
# Deliberately bare (no required leading "\n"): each ReAct step is typically
# a *separate* LLM streaming call, so "Thought:" can be the very first token
# of a new call's delta with no newline glued on by the previous call's
# trailing text -- confirmed empirically (a live test leaked a bare
# "Thought" token because the "\nThought:" form never matched). "Action:"
# is still safe to bare-match: legitimate prose uses "Actions:" (plural,
# e.g. "Key Actions:"), which does not contain the substring "Action:".
_REACT_CYCLE_MARKERS = ("Thought:", "Action:", "Observation:")
# Longest marker length - withhold this many trailing characters while
# streaming so a marker word split across two deltas (e.g. "Thought" then
# ":") can never be yielded half-formed. See _stream_agent_or_concise().
_MARKER_HOLDBACK = max(len(m) for m in _REACT_CYCLE_MARKERS)


@dataclass
class SSEEvent:
    event: str
    data: dict


@dataclass
class QueryOutcome:
    """Mutable result populated as process_query() streams, read by the
    caller (the /query route handler) once the generator is exhausted --
    needed for the dual-logging write that happens after streaming ends.
    """

    query_id: str = ""
    route: str = "agent"
    route_confidence: float | None = None
    route_reason: str | None = None
    # resolve_model(ModelRole.QUERY_CLASSIFIER, mode) -- set only when
    # classify_query() actually ran (route_decision is non-None below), else
    # left None. Same "absent means it didn't happen" convention route_reason/
    # route_confidence already use for a skipped classifier call.
    model_classifier: str | None = None
    full_query: str = ""
    full_response: str = ""
    display_response: str = ""
    detected_standards: list[str] = field(default_factory=list)
    error: str | None = None
    first_token_ms: float | None = None
    elapsed_ms: float = 0.0
    instrumentation: dict = field(default_factory=dict)


def _build_context_prefix(project_info: dict | None) -> str:
    """Mirror of streamlit_app/pages/01_Standards_Specialist.py's
    _build_context_prefix() -- plain-text project metadata prefix, no engine
    logic. Only non-empty / non-default fields are included.
    """
    if not project_info:
        return ""
    parts: list[str] = []
    project_name = (project_info.get("project_name") or "").strip()
    project_number = (project_info.get("project_number") or "").strip()
    building_class = project_info.get("building_class") or "Not specified"
    disciplines = project_info.get("disciplines") or []
    location = (project_info.get("location") or "").strip()
    jurisdiction = (project_info.get("jurisdiction") or "").strip()

    if project_name:
        ref = project_name
        if project_number:
            ref += f" ({project_number})"
        parts.append(f"Project: {ref}.")
    if building_class != "Not specified":
        parts.append(f"Building class: {building_class}.")
    if disciplines:
        parts.append(f"Disciplines: {', '.join(disciplines)}.")
    if jurisdiction:
        # Prompt-only hint for the LLM's own reasoning -- does NOT feed
        # agent/state_detector.py's detect_state(), which scans the
        # clean_query text, not this prefix (that's a deeper retrieval-side
        # integration than Phase 2 scope; the LLM still benefits from seeing
        # the project's jurisdiction stated plainly).
        parts.append(f"Jurisdiction: {jurisdiction}.")
    if location:
        parts.append(f"Location: {location}.")

    return (" ".join(parts) + "\n\n") if parts else ""


def _build_full_query(
    clean_query: str,
    mode: str,
    history: list[Message],
    project_info: dict | None,
) -> tuple[str, dict, list[Message]]:
    """Replicates the page's full_query assembly exactly: context prefix +
    mode instruction + grounding + routing hint + summarised history +
    question. Returns (full_query, detect_query_context() result, trimmed
    history to use for routing/topic extraction).
    """
    context = detect_query_context(clean_query)
    context_prefix = _build_context_prefix(project_info)

    trimmed_history = build_context_window(history) if should_summarise(history) else history

    history_context = ""
    if len(trimmed_history) > 2:
        history_context = "Previous exchanges in this session:\n"
        for m in trimmed_history[:-2]:
            role = "Engineer" if m["role"] == "user" else "Meridian"
            history_context += f"{role}: {m['content'][:200]}\n"
        history_context += "\nCurrent question:\n"

    routing_hint = context["routing_hint"]
    routing_line = f"{routing_hint}\n" if routing_hint else ""
    mode_instruction = RESPONSE_MODES[mode]

    full_query = (
        f"{context_prefix}"
        f"{mode_instruction}\n"
        f"{GROUNDING_INSTRUCTION}\n"
        f"{routing_line}"
        f"{history_context}"
        f"Question: {clean_query}"
    )
    return full_query, context, trimmed_history


def _resolve_route(
    mode: str,
    clean_query: str,
    history: list[Message],
    force_route: str,
) -> tuple[str, float | None, str | None, RouteDecision | None]:
    """Mirrors the page's routing block exactly (lines 621-646 of
    streamlit_app/pages/01_Standards_Specialist.py): concise never routes;
    standard/detailed call classify_query() unless force_route == "agent"
    (classifier skipped entirely) or force_route is fast_path/multi_doc
    (classifier still runs, for target_documents, but the route is overridden).
    """
    if mode == "concise":
        return "concise", None, None, None

    if force_route == "agent":
        return "agent", None, "forced via sidebar toggle", None

    history_topics = extract_topics(history)
    history_summary = "; ".join(history_topics[-3:])
    route_decision = classify_query(clean_query, history_summary, mode=mode)

    if force_route == "auto":
        return route_decision.route, route_decision.confidence, route_decision.reason, route_decision

    route_reason = (
        f"forced via sidebar toggle (classifier said "
        f"{route_decision.route}: {route_decision.reason})"
    )
    return force_route, route_decision.confidence, route_reason, route_decision


def _stream_direct(
    gen: Iterable[str],
    outcome: QueryOutcome,
    start_time: float,
) -> Generator[SSEEvent, None, None]:
    """fast_path / multi_doc: no marker to strip -- the generator's output IS
    the final answer.

    Response animation: the underlying generator (answer_fast_path()/
    answer_multi_doc()) now also yields StageEvent objects at real
    retrieval/reranking/synthesis transitions, interleaved with str tokens
    -- translated to SSEEvent("stage", ...) here, never accumulated into
    outcome.full_response or counted as a first token.

    FastPathEscalate/MultiDocEscalate can now be raised AFTER one or more
    stage events have already been yielded (retrieval/reranking really did
    happen before the escalation-triggering check further down in those
    functions) -- but still before any TEXT token, which is the invariant
    that actually matters for a clean, flicker-free fallback to the agent
    path. See answer_fast_path()'s own updated docstring."""
    for item in gen:
        if isinstance(item, StageEvent):
            yield SSEEvent("stage", {"stage": item.stage, "transition": item.transition, "ts_ms": item.ts_ms})
            continue
        token = item
        outcome.full_response += token
        if outcome.first_token_ms is None:
            outcome.first_token_ms = (time.perf_counter() - start_time) * 1000
        yield SSEEvent("token", {"text": token})
    outcome.display_response = outcome.full_response.strip()


def _stream_agent_or_concise(
    full_query: str,
    mode: str,
    clean_query: str,
    history: list[Message],
    outcome: QueryOutcome,
    start_time: float,
) -> Generator[SSEEvent, None, None]:
    """Live port of _stream_answer() (streamlit_app/pages/01_Standards_Specialist.py
    lines 663-736): buffers run_query()'s raw ReAct trace server-side and only
    yields tokens once the (first) 'Answer:' marker has been seen -- concise
    mode has no marker and streams from the first token. After the generator
    completes, re-runs the more careful rfind+hedge extraction
    (extract_final_answer) against the full buffered text and, if it picked a
    different (self-corrected) answer than what was already streamed, emits
    one 'correction' event so the client can replace the displayed text --
    exactly mirroring the page's placeholder.markdown() replace at lines 826-831.

    Unlike the page's live _stream_answer() (which only ever looks for the
    *first* 'Answer:' and then forwards everything after it verbatim), this
    version also watches the already-marker-found tail for a second ReAct
    cycle starting (a self-correction: '\\nThought:' / '\\nAction:' /
    '\\nObservation:' appearing after streaming has begun). The instant one
    is seen, forwarding stops for the rest of the run -- nothing past that
    point is yielded as a token, so no raw trace ever reaches the client --
    and the corrected final answer is delivered as a single 'correction'
    event once the generator completes. This closes a real gap relative to
    constraint #4: a manual test against the live agent route showed the
    page's plain first-marker approach does let literal 'Thought'/'Answer:'
    text leak mid-stream on self-correction, only papered over client-side
    by Streamlit repainting the placeholder afterwards -- not possible (or
    acceptable) for an append-only SSE stream.
    """
    # Concise mode bypasses the ReAct agent entirely (_run_concise_direct():
    # single Haiku call, no tool loop) -- it can never emit a Thought:/
    # Action:/Observation: cycle, so it gets the original eager, no-holdback
    # behaviour (and doesn't pay the small holdback latency for a risk that
    # doesn't apply to it).
    expect_react_cycles = mode != "concise"
    marker_found = not expect_react_cycles
    yielded_len = 0
    streamed_text = ""
    correction_mode = False

    def _next_safe_chunk(final: bool) -> tuple[int, str | None, bool]:
        """Returns (new_yielded_len, chunk_or_None, cycle_started).

        A ReAct cycle marker can arrive split across multiple streamed
        deltas (e.g. one delta is literally just "Thought", the colon
        arrives in the next) -- yielding eagerly up to the current end of
        full_response would leak the bare word before the colon completes
        it into a real marker. So during streaming (final=False) the last
        _MARKER_HOLDBACK characters are always withheld, in case they're
        the start of a marker still being typed out. Once the underlying
        generator is exhausted (final=True) nothing more can arrive, so the
        held-back tail is safe to flush after one last marker check.
        """
        if not expect_react_cycles:
            return len(outcome.full_response), (outcome.full_response[yielded_len:] or None), False
        cycle_idx = -1
        for cycle_marker in _REACT_CYCLE_MARKERS:
            i = outcome.full_response.find(cycle_marker, yielded_len)
            if i != -1 and (cycle_idx == -1 or i < cycle_idx):
                cycle_idx = i
        if cycle_idx != -1:
            return cycle_idx, (outcome.full_response[yielded_len:cycle_idx] or None), True
        if final:
            return len(outcome.full_response), (outcome.full_response[yielded_len:] or None), False
        safe_end = len(outcome.full_response) - _MARKER_HOLDBACK
        if safe_end > yielded_len:
            return safe_end, outcome.full_response[yielded_len:safe_end], False
        return yielded_len, None, False

    # Response animation: True only when THIS function is the one that
    # detected the Answer: marker and emitted "synthesis started" itself
    # (the agent route, expect_react_cycles=True) -- gates whether it must
    # also emit "synthesis completed" once the generator is exhausted.
    # Concise mode's synthesis start/completed events are recorded inside
    # _run_concise_direct() and simply passed through below untouched, so
    # this function must not emit a second, redundant pair for it.
    emitted_synthesis_start_here = False

    try:
        for item in run_query(full_query=full_query, mode=mode, clean_query=clean_query, history=history):
            if isinstance(item, StageEvent):
                yield SSEEvent("stage", {"stage": item.stage, "transition": item.transition, "ts_ms": item.ts_ms})
                continue
            token = item
            outcome.full_response += token

            if not marker_found:
                idx = outcome.full_response.find("Answer:")
                if idx != -1:
                    marker_found = True
                    yielded_len = idx + len("Answer:")
                    if expect_react_cycles:
                        # The Answer: marker is exactly the boundary
                        # query_logic.py already uses to distinguish ReAct
                        # reasoning/tool-calling from the real answer --
                        # reused here rather than re-derived, so no engine
                        # change was needed to observe this transition.
                        emitted_synthesis_start_here = True
                        yield SSEEvent(
                            "stage",
                            {"stage": "synthesis", "transition": "started", "ts_ms": (time.perf_counter() - start_time) * 1000},
                        )

            if correction_mode or not marker_found:
                continue

            yielded_len, chunk, cycle_started = _next_safe_chunk(final=False)
            if cycle_started:
                correction_mode = True
            if chunk:
                streamed_text += chunk
                if outcome.first_token_ms is None:
                    outcome.first_token_ms = (time.perf_counter() - start_time) * 1000
                yield SSEEvent("token", {"text": chunk})
    except Exception as exc:
        outcome.error = str(exc)
        if streamed_text:
            err_chunk = f"\n\n⚠ An error occurred: {exc}"
            outcome.full_response += err_chunk
            streamed_text += err_chunk
            yield SSEEvent("token", {"text": err_chunk})
        else:
            yield SSEEvent("error", {"message": str(exc)})
        outcome.display_response = streamed_text.strip()
        return

    # Generator exhausted normally -- flush whatever safe text was held
    # back by the holdback margin (re-checked once more; no more data is
    # coming, so a partial-marker-looking tail here is just ordinary text).
    if marker_found and not correction_mode:
        yielded_len, chunk, cycle_started = _next_safe_chunk(final=True)
        if cycle_started:
            correction_mode = True
        if chunk:
            streamed_text += chunk
            yield SSEEvent("token", {"text": chunk})

    if emitted_synthesis_start_here:
        yield SSEEvent(
            "stage",
            {"stage": "synthesis", "transition": "completed", "ts_ms": (time.perf_counter() - start_time) * 1000},
        )

    if streamed_text == "":
        # No 'Answer:' marker ever seen (shouldn't happen outside errors, but
        # mirrors the page's fallback at lines 817-821).
        outcome.display_response = extract_final_answer(outcome.full_response)
        yield SSEEvent("token", {"text": outcome.display_response})
    else:
        corrected = extract_final_answer(outcome.full_response)
        if corrected.strip() != streamed_text.strip():
            outcome.display_response = corrected
            yield SSEEvent("correction", {"text": corrected})
        else:
            outcome.display_response = streamed_text.strip()


_MAX_SOURCES = 12


def _build_precedent_clause_refs(sources: list[dict]) -> list[str]:
    """Derive "{document_id}::{clause_id}" precedent lookup keys from the
    SAME sources list already computed for the "sources" SSE event -- reuses
    exactly what retrieval already resolved for this answer, no independent
    re-extraction and no extra retrieval call.
    """
    refs: list[str] = []
    for s in sources:
        document_id = s.get("document_id")
        clause_id = s.get("clause_id")
        if document_id and clause_id:
            refs.append(f"{document_id}::{clause_id}")
    return refs


def build_sources_payload(instrumentation: dict) -> list[dict]:
    """Build the client-facing "sources" list (Prompt 29 Phase 2) from the
    "context_nodes" instrumentation key (agent/orchestrator.py
    _record_context_nodes()) -- the exact final chunk set that informed the
    synthesized answer, not the raw retrieval hits. Deduped by clause_id
    (falling back to chunk_id for chunks with no clause_id, e.g. generic
    chunks), highest score wins, sorted by score descending, capped at
    _MAX_SOURCES so the panel stays scannable.
    """
    nodes = instrumentation.get("context_nodes") or []
    deduped: dict[str, dict] = {}
    for n in nodes:
        key = n.get("clause_id") or n.get("chunk_id") or str(id(n))
        existing = deduped.get(key)
        score = n.get("score") if n.get("score") is not None else -1.0
        existing_score = existing.get("score") if existing and existing.get("score") is not None else -1.0
        if existing is None or score > existing_score:
            deduped[key] = n
    ordered = sorted(
        deduped.values(),
        key=lambda n: n.get("score") if n.get("score") is not None else -1.0,
        reverse=True,
    )
    return ordered[:_MAX_SOURCES]


def process_query(
    outcome: QueryOutcome,
    clean_query: str,
    # Same three permitted values as routers/query.py's ResponseMode/
    # DEFAULT_MODE -- duplicated here, not imported, since routers/query.py
    # already imports THIS module (importing back would be circular). No
    # required-vs-default distinction to name here: this parameter has no
    # default of its own -- the caller (routers/query.py) already resolved
    # DEFAULT_MODE before reaching this function, so `mode` arriving here
    # is always already a concrete, validated value.
    mode: Literal["concise", "standard", "detailed"],
    history: list[Message],
    force_route: str = "auto",
    project_info: dict | None = None,
    binding: object | None = None,
    tenant_id: str | None = None,
    corpus_watermark: bool = False,
    decision_ranking_context: dict | None = None,
) -> Generator[SSEEvent, None, None]:
    """Drives one query end-to-end and yields SSEEvents for the SSE router to
    forward. The caller creates ``outcome = QueryOutcome(query_id=...)`` and
    passes it in; this function mutates it in place as it streams, so the
    caller can read the final route/response/instrumentation straight off
    that same object once the generator is exhausted -- one outcome object
    per request/call, so concurrent requests never share mutable state.

    tenant_id (optional -- callers without one, e.g. Streamlit, simply never
    get a "precedent" event) gates the Firm Precedent Register lookup that
    runs after the answer is finalised, alongside the "sources"/"calculation"
    events and before "done". This is additive and non-blocking by
    construction: the entire lookup is wrapped in one try/except that emits
    nothing on any failure (logged to stderr only) -- see CLAUDE.md's
    "additive + non-blocking" hard constraint. Nothing above this point in
    the function is touched by tenant_id at all.

    corpus_watermark is the caller's already-resolved corpus_gate.bind_corpus()
    output (RequestContext.corpus_watermark) -- this function does not call
    bind_corpus() itself, only relays the decision into the "meta" event so
    the frontend has a real, per-answer trust signal. Previously this value
    was logged (dual_logging.py) but never actually reached the client during
    a live stream -- see CLAUDE.md's "Answer Surface Chrome" section, Signal
    A, for the gap this closes and why it must never be hover-gated or
    dismissible once rendered.

    decision_ranking_context (Decision Retrieval): the CURRENT query's own
    project attributes (client_id/ncc_building_classes/climate_zone/
    jurisdiction), already resolved by routers/query.py via get_project() --
    this function never re-queries or extends what it does with it. Passed
    straight through to agent.orchestrator.set_decision_lookup_context()
    (alongside tenant_id) BEFORE dispatching to answer_fast_path()/
    answer_multi_doc()/run_query() -- never as an argument to any of those
    three, the same module-global-context-then-call pattern set_retrieval_
    mode()/_current_mode already use, for the identical reason (those
    functions are entry points into a route whose actual synthesis-context-
    building happens several calls deeper, inside code that cannot receive
    a new parameter without changing every intermediate signature). See
    tests/test_project_id_inertness.py's TestDecisionRankingContextNever
    ReachesRetrievalRoutingOrSynthesis and CLAUDE.md's "Decision Retrieval"
    section for the full boundary this maintains: project data may reach
    ONLY the decision-lookup injection point inside direct_retriever.py/
    orchestrator.py, never retrieval, reranking, routing, or the synthesis
    of normative content itself.
    """
    start_time = time.perf_counter()

    full_query, context, trimmed_history = _build_full_query(clean_query, mode, history, project_info)
    outcome.full_query = full_query
    outcome.detected_standards = context["detected_standards"]

    set_retrieval_mode(mode)
    set_decision_lookup_context(tenant_id, decision_ranking_context)

    # Response animation: "routing" (classify_query()'s real Haiku call) is
    # the one stage that happens before any engine call resets the shared
    # instrumentation dict (reset_query_instrumentation() runs inside
    # answer_fast_path()/run_query(), both called AFTER routing already
    # resolved) -- so it's timed and emitted directly here rather than via
    # the module-global stage_events mechanism the other stages use, and
    # captured into _pre_engine_stage_events so it survives that later
    # reset for query_log.jsonl's per-stage latency (merged back in below,
    # once outcome.instrumentation is set).
    #
    # Mirrors _resolve_route()'s own skip condition exactly -- concise mode
    # and a sidebar-forced "agent" route both skip classify_query()
    # entirely, so no "routing" stage may be emitted for either (Phase 1
    # requirement #3: conditional stages emit only when they actually run).
    _pre_engine_stage_events: list[dict] = []
    _routing_will_run = mode != "concise" and force_route != "agent"
    if _routing_will_run:
        _rt_ms = (time.perf_counter() - start_time) * 1000
        _pre_engine_stage_events.append({"stage": "routing", "transition": "started", "ts_ms": _rt_ms})
        yield SSEEvent("stage", {"stage": "routing", "transition": "started", "ts_ms": _rt_ms})

    route, confidence, reason, route_decision = _resolve_route(
        mode, clean_query, trimmed_history, force_route
    )
    outcome.route = route
    outcome.route_confidence = confidence
    outcome.route_reason = reason
    # route_decision is non-None iff classify_query() actually ran (see
    # _resolve_route()'s own skip conditions above) -- mirror that exactly
    # rather than unconditionally resolving, since QUERY_CLASSIFIER is a
    # FIXED role and would otherwise report a model that never actually
    # classified this query.
    outcome.model_classifier = (
        resolve_model(ModelRole.QUERY_CLASSIFIER, mode) if route_decision is not None else None
    )

    if _routing_will_run:
        _rt_ms = (time.perf_counter() - start_time) * 1000
        _pre_engine_stage_events.append({"stage": "routing", "transition": "completed", "ts_ms": _rt_ms})
        yield SSEEvent("stage", {"stage": "routing", "transition": "completed", "ts_ms": _rt_ms})

    yield SSEEvent(
        "meta",
        {
            "route": route,
            "route_confidence": confidence,
            "route_reason": reason,
            "detected_standards": outcome.detected_standards,
            "is_calculation_request": context["is_calculation_request"],
            "corpus_watermark": corpus_watermark,
        },
    )

    if route == "out_of_scope":
        # Scope gate short-circuit -- classify_query() (rag/router.py) is the
        # sole authority on this decision, evaluated above BEFORE this point.
        # No retrieval, no agent/LLM call: nothing below this branch runs.
        # reset_query_instrumentation() is required, not optional -- without
        # it, get_query_instrumentation() at the bottom of this function
        # would return whatever a PRIOR query on this process left behind
        # (module-level global, never reset except by run_query()/
        # answer_fast_path()/answer_multi_doc(), none of which this branch
        # calls), leaking a stale response's sources/calculations into this
        # one's "sources"/"calculation" SSE events.
        reset_query_instrumentation(model="none", model_key="none")
        outcome.full_response = OUT_OF_SCOPE_REDIRECT
        outcome.display_response = OUT_OF_SCOPE_REDIRECT
        if outcome.first_token_ms is None:
            outcome.first_token_ms = (time.perf_counter() - start_time) * 1000
        yield SSEEvent("token", {"text": OUT_OF_SCOPE_REDIRECT})
    elif route == "fast_path":
        try:
            yield from _stream_direct(
                answer_fast_path(clean_query, route_decision, history, mode=mode), outcome, start_time
            )
        except FastPathEscalate as exc:
            outcome.route = "fast_path_escalated"
            outcome.route_reason = f"escalated: {exc}"
            outcome.full_response = ""
            yield from _stream_agent_or_concise(full_query, mode, clean_query, history, outcome, start_time)
    elif route == "multi_doc":
        try:
            yield from _stream_direct(
                answer_multi_doc(clean_query, route_decision, history, mode=mode), outcome, start_time
            )
        except MultiDocEscalate as exc:
            outcome.route = "multi_doc_escalated"
            outcome.route_reason = f"escalated: {exc}"
            outcome.full_response = ""
            yield from _stream_agent_or_concise(full_query, mode, clean_query, history, outcome, start_time)
    elif route == "calc_imperative":
        # Lazy imports — these are only needed on the calc path.
        from corpus_gate import BindingMode, bind_corpus as _bind_corpus  # noqa: PLC0415
        from services.calc_extraction import extract as _calc_extract  # noqa: PLC0415

        # Resolve binding — callers without a RequestContext (e.g. Streamlit)
        # pass nothing; we default to BSE production, matching the existing
        # single-tenant behaviour on that path.
        effective_binding = binding if binding is not None else _bind_corpus("bse", BindingMode.PRODUCTION)

        recent_hist = [
            {"role": m["role"], "content": m["content"]}
            for m in trimmed_history[-3:]
        ]
        extraction = _calc_extract(
            turn_text=clean_query,
            recent_history=recent_hist,
            binding=effective_binding,
            mode=mode,
        )

        if extraction.calculator_id is None:
            # No matching calculator — fall through to the standards agent so
            # the user gets an answer rather than silence.
            outcome.route = "calc_imperative_fallback"
            outcome.route_reason = "no calculator matched — falling back to standards retrieval"
            yield from _stream_agent_or_concise(full_query, mode, clean_query, history, outcome, start_time)
        else:
            # Build a deterministic acknowledgment from the extraction result
            # so no extra LLM call is needed on this path.
            try:
                from calculators.registry import get_spec  # noqa: PLC0415
                _spec = get_spec(extraction.calculator_id)
                display_name = _spec.display_name or extraction.calculator_id
            except Exception:
                display_name = extraction.calculator_id

            if not extraction.extractable:
                missing_str = ", ".join(extraction.missing_required)
                ack = (
                    f"To run the {display_name} calculation I still need: "
                    f"{missing_str}. Please provide these values."
                )
            elif extraction.requires_confirmation:
                ack = (
                    f"I've extracted the inputs for the {display_name} calculation. "
                    "A few values are using defaults — please review and confirm below."
                )
            else:
                ack = (
                    f"Inputs for the {display_name} calculation look complete. "
                    "Review below and confirm to run it."
                )

            outcome.full_response = ack
            outcome.display_response = ack
            if outcome.first_token_ms is None:
                outcome.first_token_ms = (time.perf_counter() - start_time) * 1000
            yield SSEEvent("token", {"text": ack})
            # Emit the full extraction result for the frontend confirmation quiz.
            # The frontend POSTs confirmed inputs to /calculators/execute — no
            # execution happens here (prohibited: exec comes after user confirms).
            yield SSEEvent("calc_extraction", {"extraction": extraction.to_dict()})

    elif route == "calc_advisory":
        # Run the normal standards path first — advisory turns get a retrieval
        # answer. Use fast_path when the router named a target document; fall
        # back to agent otherwise or on FastPathEscalate.
        if route_decision and route_decision.target_documents:
            try:
                yield from _stream_direct(
                    answer_fast_path(clean_query, route_decision, history, mode=mode),
                    outcome,
                    start_time,
                )
            except FastPathEscalate as exc:
                outcome.route_reason = f"advisory escalated: {exc}"
                outcome.full_response = ""
                yield from _stream_agent_or_concise(
                    full_query, mode, clean_query, history, outcome, start_time
                )
        else:
            yield from _stream_agent_or_concise(
                full_query, mode, clean_query, history, outcome, start_time
            )
        # Inert calc offer — no extraction is run here.  The frontend renders a
        # "Would you like me to calculate this?" affordance; if the user accepts,
        # the frontend calls POST /calculators/extract with turn_text.
        yield SSEEvent("calc_offer", {"suggest_calculation": True, "turn_text": clean_query})
    else:
        yield from _stream_agent_or_concise(full_query, mode, clean_query, history, outcome, start_time)

    outcome.elapsed_ms = (time.perf_counter() - start_time) * 1000

    outcome.instrumentation = get_query_instrumentation() or {}
    # Merge the "routing" stage timing captured above -- BEFORE the engine
    # call's own reset_query_instrumentation() wiped the shared dict --
    # back into it, so query_log.jsonl's per-stage latency (dual_logging.py)
    # sees routing alongside retrieval/reranking/calculation/synthesis
    # rather than silently losing it.
    outcome.instrumentation.setdefault("stage_events", [])
    outcome.instrumentation["stage_events"] = _pre_engine_stage_events + outcome.instrumentation["stage_events"]
    sources_payload = build_sources_payload(outcome.instrumentation)
    yield SSEEvent("sources", {"sources": sources_payload})
    yield SSEEvent("calculation", {"calculations": outcome.instrumentation.get("calculations", [])})

    # Decision Retrieval -- "decisions" event, carrying the four-bucket
    # payload (synthesis/additional/earlier_edition/needs_review) built
    # from decisions_surfaced instrumentation (populated by agent/
    # orchestrator.py's _inject_decision_precedent_context() during
    # synthesis, Phase 2). Emitted only when something was actually
    # surfaced -- never an empty-shell event for the common case where no
    # decisions matched. Own try/except with an inline json.dumps() round-
    # trip BEFORE yielding, same defensive shape the Firm Precedent
    # Register block below already established (a non-JSON-safe field here
    # must never escape this block and take "done" down with it -- that
    # exact failure mode was hit and fixed once already for precedent
    # rows' created_at, see that block's own comment).
    if outcome.instrumentation.get("decisions_surfaced"):
        try:
            import json as _json  # noqa: PLC0415

            from backend.app.decision_retrieval_store import build_decisions_payload  # noqa: PLC0415

            decisions_payload = build_decisions_payload(outcome.instrumentation["decisions_surfaced"])
            event_data = {"decisions": decisions_payload}
            _json.dumps(event_data)
            yield SSEEvent("decisions", event_data)
        except Exception as exc:
            print(
                f"[decision_retrieval] building the 'decisions' SSE payload failed for "
                f"query_id={outcome.query_id!r}: {exc}. Answer proceeds unaffected -- no "
                f"'decisions' event emitted this turn.",
                file=sys.stderr,
            )

    # Decision Retrieval -- anti-laundering structural check. Runs against
    # the FULL, already-finalised answer text (same timing as
    # build_sources_payload() above) -- never before the answer is complete,
    # never altering it either way. A heuristic, not ground truth (see
    # agent/normative_claim_check.py's own docstring) -- flagged sentences
    # are recorded for Phase 4's golden-set false-positive-rate reporting
    # and logged loudly when non-empty, never auto-rewritten, never
    # withheld from the client, never a reason to fail the query.
    if outcome.instrumentation.get("decisions_surfaced"):
        try:
            from agent.normative_claim_check import check_decision_only_normative_claims  # noqa: PLC0415

            flagged = check_decision_only_normative_claims(outcome.display_response or "")
            outcome.instrumentation["normative_claim_flags"] = [
                {"sentence": f.sentence, "decision_ids": f.decision_ids} for f in flagged
            ]
            if flagged:
                print(
                    f"[decision_retrieval] normative-claim check flagged {len(flagged)} "
                    f"sentence(s) for query_id={outcome.query_id!r} supported only by a "
                    f"decision citation: {[f.sentence for f in flagged]}",
                    file=sys.stderr,
                )
        except Exception as exc:
            print(
                f"[decision_retrieval] normative-claim check itself failed for "
                f"query_id={outcome.query_id!r}: {exc}. Answer proceeds unaffected.",
                file=sys.stderr,
            )

    # Firm Precedent Register (demo-tier) -- additive, non-blocking. Emitted
    # as its own event, after the answer stream and "sources"/"calculation"
    # have already gone out, never injected into the token stream (would
    # interfere with the Answer-marker buffering / ReAct trace suppression
    # in _stream_agent_or_concise() above). ANY failure here -- import error,
    # Postgres connectivity, malformed data -- is caught, logged loudly to
    # stderr, and produces NO event at all. The standards answer above this
    # point has already been fully streamed and is provably unaffected.
    if tenant_id:
        try:
            import json as _json  # noqa: PLC0415

            from backend.app.precedent_store import lookup_precedents  # noqa: PLC0415

            clause_refs = _build_precedent_clause_refs(sources_payload)
            precedents = lookup_precedents(clause_refs, tenant_id) if clause_refs else []
            if precedents:
                event_data = {"precedents": precedents}
                # Round-trip through json.dumps() HERE, inside this try block,
                # rather than trusting the shared SSE-formatting layer
                # downstream (backend/app/sse.py's format_sse(), which also
                # formats "done" in the same caller loop) to catch a bad
                # payload shape. A live test caught exactly this: a raw
                # datetime value from Postgres was JSON-serializable-looking
                # but wasn't, the resulting exception escaped this function
                # entirely (it happened one stack frame up, at the format_sse()
                # call site in query.py), and "done" never fired at all --
                # the opposite of "fail loud in logs, fail silent in UI". This
                # line guarantees any future non-serializable field in a
                # precedent row is caught HERE, so "done" is unconditionally
                # unaffected no matter what this block does.
                _json.dumps(event_data)
                yield SSEEvent("precedent", event_data)
        except Exception as exc:  # noqa: BLE001 -- non-blocking by design, see CLAUDE.md
            print(f"[precedent_store] lookup failed (non-blocking): {exc}", file=sys.stderr)

    yield SSEEvent(
        "done",
        {
            "query_id": outcome.query_id,
            "route": outcome.route,
            "elapsed_ms": outcome.elapsed_ms,
            "first_token_ms": outcome.first_token_ms,
            "error": outcome.error,
        },
    )
