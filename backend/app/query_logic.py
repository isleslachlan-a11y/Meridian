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
from agent.orchestrator import get_query_instrumentation, run_query, set_retrieval_mode
from agent.preprocessor import detect_query_context
from agent.prompts import GROUNDING_INSTRUCTION, RESPONSE_MODES
from agent.response_extraction import extract_final_answer
from rag.router import RouteDecision, classify_query

Message = dict  # {"role": "user" | "assistant", "content": str}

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

    if project_name:
        ref = project_name
        if project_number:
            ref += f" ({project_number})"
        parts.append(f"Project: {ref}.")
    if building_class != "Not specified":
        parts.append(f"Building class: {building_class}.")
    if disciplines:
        parts.append(f"Disciplines: {', '.join(disciplines)}.")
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
    route_decision = classify_query(clean_query, history_summary)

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
    the final answer. FastPathEscalate/MultiDocEscalate are allowed to
    propagate to the caller (nothing is yielded here before they would raise,
    by the underlying generators' own contract)."""
    for token in gen:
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

    try:
        for token in run_query(full_query=full_query, mode=mode, clean_query=clean_query, history=history):
            outcome.full_response += token

            if not marker_found:
                idx = outcome.full_response.find("Answer:")
                if idx != -1:
                    marker_found = True
                    yielded_len = idx + len("Answer:")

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


def process_query(
    outcome: QueryOutcome,
    clean_query: str,
    mode: Literal["concise", "standard", "detailed"],
    history: list[Message],
    force_route: str = "auto",
    project_info: dict | None = None,
) -> Generator[SSEEvent, None, None]:
    """Drives one query end-to-end and yields SSEEvents for the SSE router to
    forward. The caller creates ``outcome = QueryOutcome(query_id=...)`` and
    passes it in; this function mutates it in place as it streams, so the
    caller can read the final route/response/instrumentation straight off
    that same object once the generator is exhausted -- one outcome object
    per request/call, so concurrent requests never share mutable state.
    """
    start_time = time.perf_counter()

    full_query, context, trimmed_history = _build_full_query(clean_query, mode, history, project_info)
    outcome.full_query = full_query
    outcome.detected_standards = context["detected_standards"]

    set_retrieval_mode(mode)

    route, confidence, reason, route_decision = _resolve_route(
        mode, clean_query, trimmed_history, force_route
    )
    outcome.route = route
    outcome.route_confidence = confidence
    outcome.route_reason = reason

    yield SSEEvent(
        "meta",
        {
            "route": route,
            "route_confidence": confidence,
            "route_reason": reason,
            "detected_standards": outcome.detected_standards,
        },
    )

    if route == "fast_path":
        try:
            yield from _stream_direct(
                answer_fast_path(clean_query, route_decision, history), outcome, start_time
            )
        except FastPathEscalate as exc:
            outcome.route = "fast_path_escalated"
            outcome.route_reason = f"escalated: {exc}"
            outcome.full_response = ""
            yield from _stream_agent_or_concise(full_query, mode, clean_query, history, outcome, start_time)
    elif route == "multi_doc":
        try:
            yield from _stream_direct(
                answer_multi_doc(clean_query, route_decision, history), outcome, start_time
            )
        except MultiDocEscalate as exc:
            outcome.route = "multi_doc_escalated"
            outcome.route_reason = f"escalated: {exc}"
            outcome.full_response = ""
            yield from _stream_agent_or_concise(full_query, mode, clean_query, history, outcome, start_time)
    else:
        yield from _stream_agent_or_concise(full_query, mode, clean_query, history, outcome, start_time)

    outcome.elapsed_ms = (time.perf_counter() - start_time) * 1000

    outcome.instrumentation = get_query_instrumentation() or {}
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
