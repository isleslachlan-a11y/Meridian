"""
Meridian -- Standards Specialist page.
Primary product page: RAG-powered chat interface backed by the LlamaIndex ReActAgent.

Architecture:
  - Agent is built once on first load and cached in st.session_state.agent.
  - Chat history lives in st.session_state.messages as [{"role", "content"}] dicts.
  - Sidebar project context is prepended to every agent query as a plain-text
    prefix; only the clean user prompt is stored in message history.
  - Suggested questions are rendered when the conversation is empty. Clicking
    one writes the text into st.session_state.pending_prompt and triggers
    st.rerun() so it flows through the normal chat-input path.
"""

from __future__ import annotations

import datetime
import json
import os
import time

import streamlit as st

from agent.direct_retriever import (
    FastPathEscalate,
    MultiDocEscalate,
    answer_fast_path,
    answer_multi_doc,
)
from agent.memory import (
    build_context_window,
    extract_all_citations,
    extract_topics,
    should_summarise,
)
from agent.orchestrator import get_query_instrumentation, run_query, set_retrieval_mode, warm_up
from agent.preprocessor import detect_query_context, preprocess_query
from agent.prompts import GROUNDING_INSTRUCTION, RESPONSE_MODE_LABELS, RESPONSE_MODES
from agent.response_cache import ResponseCache
from agent.response_extraction import extract_final_answer
from models import ModelRole, resolve_model
from rag.router import classify_query
from utils.export import generate_calculation_note
from utils.query_logger import QueryRecord, log_query, new_query_id
from utils.usage_logger import (
    end_session,
    log_correction,
    log_feedback_with_context,
    log_query_response,
    start_session,
)

st.set_page_config(
    page_title="Standards Specialist -- Meridian",
    page_icon="§",
    layout="wide",
)

# ── Suggested questions ───────────────────────────────────────────────────────

_SUGGESTED_QUESTIONS: list[str] = [
    "What ventilation rate does AS 1668.2 require for an open plan office?",
    "Is a TMV required on all hot water outlets under NCC?",
    "What are the backflow prevention requirements for a commercial kitchen?",
    "Size a copper pipe for 12 private WCs and 12 basins",
    "What does AS/NZS 3666 require for cooling tower water treatment?",
    "What is the maximum temperature differential for natural ventilation per AS 1668.4?",
]

_DISCLAIMER = (
    "All outputs must be verified by the responsible engineer. "
    "Clause references require validation against current standard editions."
)

RESPONSE_DISCLAIMER = """
---
⚠ *Preliminary reference only. All clause numbers, table references and calculated \
values must be verified against the current adopted edition of the relevant standard \
before use in design documentation. This output does not constitute professional \
engineering advice.*
"""

FEEDBACK_LOG = "feedback.jsonl"

NCC_2025_ADOPTION_DATE = datetime.date(2026, 5, 1)


# extract_final_answer() moved to agent/response_extraction.py (Prompt 27)
# so the FastAPI backend can share the exact same Answer:-block extraction
# and hedge-detection logic without duplicating it or importing this page.


NCC_WARNING_DISMISSED_KEY = "ncc_warning_dismissed"


# ── Feedback logging ──────────────────────────────────────────────────────────

def log_feedback(query_id: str, rating: str, notes: str = "") -> None:
    """Append one feedback entry to the JSONL feedback log.

    Schema: {timestamp, query_id, rating, notes, user_id}. query_id links
    this entry to the corresponding record in logs/query_log.jsonl.
    """
    entry = {
        "timestamp": datetime.datetime.now().isoformat(),
        "query_id": query_id,
        "rating": rating,
        "notes": notes,
        "user_id": "lachlan",
    }
    with open(FEEDBACK_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

# ── Session state ─────────────────────────────────────────────────────────────

def _init_session_state() -> None:
    """Initialise all session state keys on first page load."""
    # Pre-warm index cache and standard agent on first visit to this page.
    if "warmed_up" not in st.session_state:
        st.session_state.warmed_up = True
        warm_up()

    defaults: dict = {
        "messages": [],
        "agent": None,
        "agent_ready": False,
        "agent_error": None,        # str | None -- holds last build error message
        "pending_prompt": None,     # str | None -- set by suggestion buttons
        "streaming": False,         # bool -- True while a stream is in progress
        NCC_WARNING_DISMISSED_KEY: False,
        "response_mode": "standard",
        "force_route": "auto",      # "auto" | "fast_path" | "multi_doc" | "agent"
        "session_id": None,         # usage_logger session ID
        "query_log_ids": [],        # list of log_ids for this session
        "current_log_id": None,     # log_id for the most recent query
        "current_query_id": None,   # query_logger query_id for the most recent query
        "correction_form_open": False,
        "correction_target_log_id": None,
        "correction_target_query": "",
        "correction_target_response": "",
        "feedback_note_open": False,
        "feedback_note_log_id": None,
        "feedback_note_query": "",
        "feedback_note_response": "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value

    # Session-scoped LRU response cache — initialised separately so it's always a
    # live ResponseCache instance rather than a plain value in the defaults dict.
    if "response_cache" not in st.session_state:
        st.session_state.response_cache = ResponseCache(max_size=100)


# ── Agent initialisation ──────────────────────────────────────────────────────

def _build_agent_if_needed() -> None:
    """Build the ReActAgent on first call and cache it in session state.

    Uses a spinner so the user sees feedback during the 10-30 second startup.
    Errors (missing API key, import errors) are caught and stored in
    st.session_state.agent_error for display in the sidebar status panel.
    """
    if st.session_state.agent_ready:
        return

    with st.spinner("Loading knowledge base and initialising agent..."):
        try:
            from agent.orchestrator import build_agent
            current_mode = st.session_state.get("response_mode", "standard")
            st.session_state.agent = build_agent(mode=current_mode)
            st.session_state.agent_ready = True
            st.session_state.agent_error = None
            if st.session_state.session_id is None:
                project_info = {
                    "project_name":   st.session_state.get("project_name", ""),
                    "project_number": st.session_state.get("project_number", ""),
                    "building_class": st.session_state.get("building_class", ""),
                    "discipline":     st.session_state.get("disciplines", []),
                    "location":       st.session_state.get("location", ""),
                }
                st.session_state.session_id = start_session(project_info)
        except EnvironmentError as exc:
            st.session_state.agent_error = str(exc)
            st.session_state.agent_ready = False
        except Exception as exc:
            st.session_state.agent_error = (
                f"Agent failed to initialise: {exc}. "
                "Check that ANTHROPIC_API_KEY is set and dependencies are installed."
            )
            st.session_state.agent_ready = False


# ── Context prefix ────────────────────────────────────────────────────────────

def _build_context_prefix(
    project_name: str,
    project_number: str,
    building_class: str,
    disciplines: list[str],
    location: str,
) -> str:
    """Build a plain-text context prefix to prepend to every agent query.

    Only non-empty / non-default fields are included so the prefix stays
    concise. An empty string is returned when no fields are filled.
    """
    parts: list[str] = []

    if project_name.strip():
        ref = project_name.strip()
        if project_number.strip():
            ref += f" ({project_number.strip()})"
        parts.append(f"Project: {ref}.")

    if building_class != "Not specified":
        parts.append(f"Building class: {building_class}.")

    if disciplines:
        parts.append(f"Discipline: {', '.join(disciplines)}.")

    if location.strip():
        parts.append(f"Location/climate zone: {location.strip()}.")

    return " ".join(parts) + (" " if parts else "")


# ── Knowledge base status ─────────────────────────────────────────────────────

def _kb_status_rows() -> list[tuple[str, bool]]:
    """Return (label, is_loaded) pairs for each knowledge base category.

    An index is considered loaded if its persist directory exists and contains
    at least one non-hidden file. This mirrors the logic in rag/indexer.py
    build_or_load_index() fast-path check.
    """
    try:
        from rag.indexer import CATEGORIES
    except Exception:
        return [("standards", False), ("design_guides", False), ("firm_knowledge", False)]

    rows: list[tuple[str, bool]] = []
    for category, (_docs_dir, index_dir) in CATEGORIES.items():
        loaded = os.path.isdir(index_dir) and any(
            f for f in os.listdir(index_dir) if not f.startswith(".")
        )
        label = category.replace("_", " ").title()
        rows.append((label, loaded))
    return rows


# ── Sidebar ───────────────────────────────────────────────────────────────────

def _render_sidebar() -> tuple[str, str, str, list[str], str]:
    """Render the sidebar and return the five project-context field values."""
    with st.sidebar:
        st.markdown("### Project Context")

        project_name = st.text_input(
            "Project Name",
            placeholder="e.g. 25 Smith St Mixed Use",
            key="project_name",
        )
        project_number = st.text_input(
            "Project Number",
            placeholder="e.g. 2024-0142",
            key="project_number",
        )
        st.text_input(
            "Prepared By",
            placeholder="e.g. J. Smith",
            key="prepared_by",
        )
        building_class = st.selectbox(
            "Building Class",
            options=[
                "Not specified",
                "Class 1", "Class 2", "Class 3", "Class 4",
                "Class 5", "Class 6", "Class 7", "Class 8",
                "Class 9a", "Class 9b", "Class 9c", "Class 10",
            ],
            key="building_class",
        )
        disciplines = st.multiselect(
            "Discipline",
            options=["Hydraulic", "Mechanical (HVAC)", "Fire Services", "Electrical", "Structural"],
            key="disciplines",
        )
        location = st.text_input(
            "Location / Climate Zone",
            placeholder="e.g. Brisbane, Climate Zone 2",
            key="location",
        )

        st.divider()

        # ── Response mode ─────────────────────────────────────────────────────
        st.subheader("Response Mode")
        st.radio(
            "Response Mode",
            options=["concise", "standard", "detailed"],
            index=1,
            format_func=lambda k: RESPONSE_MODE_LABELS[k],
            key="response_mode",
            help=(
                "Concise: one paragraph max. "
                "Standard: proportionate detail. "
                "Detailed: full working and clause depth."
            ),
            label_visibility="collapsed",
        )

        with st.expander("⚙ Developer options"):
            st.selectbox(
                "Force route",
                options=["auto", "fast_path", "multi_doc", "agent"],
                format_func=lambda r: {
                    "auto": "Auto (router decides)",
                    "fast_path": "Force fast_path",
                    "multi_doc": "Force multi_doc",
                    "agent": "Force agent",
                }[r],
                key="force_route",
                help=(
                    "Override the query router's route for standard/detailed "
                    "mode, for A/B comparison of the same query across tiers. "
                    "The classifier still runs (except when forcing agent) so "
                    "target_documents are populated; only the chosen route is "
                    "overridden. Concise mode is unaffected."
                ),
            )

        st.divider()

        # ── Knowledge base status ─────────────────────────────────────────────
        st.markdown("### Knowledge Base")

        if st.session_state.agent_error:
            st.error(st.session_state.agent_error, icon="⚠️")
        elif st.session_state.agent_ready:
            st.success("Agent ready", icon="✅")
        else:
            st.info("Initialising...", icon="⏳")

        for label, loaded in _kb_status_rows():
            if loaded:
                st.markdown(
                    f'<span style="color:#22c55e">&#10003; {label}</span>',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f'<span style="color:#9ca3af">&#9675; {label} — no documents</span>',
                    unsafe_allow_html=True,
                )

        st.divider()

        # ── Controls ──────────────────────────────────────────────────────────
        if st.button("Clear Conversation", use_container_width=True):
            if st.session_state.session_id:
                end_session(
                    st.session_state.session_id,
                    len(st.session_state.query_log_ids),
                )
            project_info = {
                "project_name":   st.session_state.get("project_name", ""),
                "building_class": st.session_state.get("building_class", ""),
                "discipline":     st.session_state.get("disciplines", []),
            }
            st.session_state.session_id = start_session(project_info)
            st.session_state.query_log_ids = []
            st.session_state.current_log_id = None
            st.session_state.messages = []
            st.rerun()

        _rc = st.session_state.get("response_cache")
        if _rc and len(_rc) > 0:
            if st.button(
                f"Clear response cache ({len(_rc)})",
                use_container_width=True,
            ):
                _rc.clear()
                st.toast("Response cache cleared.")

        st.divider()

        # ── Export ────────────────────────────────────────────────────────────
        if st.session_state.messages:
            if st.button("📄 Export as Calculation Note", use_container_width=True):
                project_info = {
                    "project_name":   st.session_state.get("project_name", ""),
                    "project_number": st.session_state.get("project_number", ""),
                    "prepared_by":    st.session_state.get("prepared_by", ""),
                    "building_class": st.session_state.get("building_class", "Not specified"),
                    "discipline":     ", ".join(st.session_state.get("disciplines", [])),
                    "location":       st.session_state.get("location", ""),
                    "date":           datetime.date.today().strftime("%d/%m/%Y"),
                }
                note = generate_calculation_note(st.session_state.messages, project_info)
                st.download_button(
                    label="\u2b07 Download .txt",
                    data=note,
                    file_name=f"meridian_note_{datetime.date.today().strftime('%Y%m%d')}.txt",
                    mime="text/plain",
                    key="download_note",
                )
        else:
            st.caption("Start a conversation to enable export.")

        # ── Session summary ───────────────────────────────────────────────────
        if st.session_state.messages and should_summarise(st.session_state.messages):
            with st.expander("Session Summary"):
                topics = extract_topics(st.session_state.messages)
                citations = extract_all_citations(st.session_state.messages)
                st.write("**Topics covered:**")
                for t in topics:
                    st.write(f"• {t}")
                if citations:
                    st.write("**References cited:**")
                    for c in citations:
                        st.write(f"• {c}")

        st.caption(_DISCLAIMER)

    return project_name, project_number, building_class, disciplines, location


# ── Suggested questions ───────────────────────────────────────────────────────

def _render_suggested_questions() -> None:
    """Render a 2-column grid of suggested question buttons.

    Clicking a button writes the question text to
    st.session_state.pending_prompt and calls st.rerun() so the main loop
    processes it exactly like a typed chat input submission.
    """
    st.markdown("#### Try asking:")
    cols = st.columns(2)
    for i, question in enumerate(_SUGGESTED_QUESTIONS):
        col = cols[i % 2]
        with col:
            if st.button(question, key=f"suggest_{i}", use_container_width=True):
                st.session_state.pending_prompt = question
                st.rerun()


# ── Chat processing ───────────────────────────────────────────────────────────

def _session_cache_model_identity(mode: str) -> str:
    """Return a composite model identity string for the session cache key.

    The session cache is checked BEFORE the router decides fast_path/
    multi_doc/agent for standard/detailed modes (see the .get() call site
    below), so at check time it isn't yet known which synthesis role will
    actually produce the response. Rather than guess, this combines every
    role that could plausibly produce a response for this mode
    (DIRECT_RETRIEVAL_SYNTHESIS for fast_path/multi_doc, REACT_SYNTHESIS for
    the agent route and for concise) into one identity string. Any override
    (models.py's Phase 5 env mechanism) that changes what EITHER role would
    resolve to for this mode invalidates every cache entry for it -- a
    conservative, correct choice: a cache hit must never be served under a
    model identity that didn't actually produce it, even at the cost of
    over-invalidating when only the unused role changed.
    """
    react_model = resolve_model(ModelRole.REACT_SYNTHESIS, mode)
    if mode == "concise":
        return react_model
    direct_model = resolve_model(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, mode)
    return f"{direct_model}+{react_model}"


def _process_prompt(prompt: str, context_prefix: str) -> None:
    """Handle one user turn: stream the agent reply token-by-token into the UI.

    The clean ``prompt`` (without injected instructions) is stored in message
    history and displayed in the chat. The full query with mode and grounding
    instructions is what the agent actually receives.

    Args:
        prompt: The user's question exactly as typed / clicked.
        context_prefix: Project-context string prepended to the agent query.
    """
    # Guard: block new submissions while a stream is in progress
    if st.session_state.get("streaming", False):
        st.warning("Please wait for the current response to complete.")
        st.stop()

    # Display and store the user message immediately
    with st.chat_message("user"):
        st.markdown(prompt)
    st.session_state.messages.append({"role": "user", "content": prompt})

    # Guard: agent not ready
    if not st.session_state.agent_ready or st.session_state.agent is None:
        error_msg = (
            st.session_state.agent_error
            or "The agent is not ready yet. Please wait for initialisation to complete."
        )
        with st.chat_message("assistant"):
            st.error(error_msg)
        st.session_state.messages.append({"role": "assistant", "content": f"Error: {error_msg}"})
        return

    # Detect standards references and show indicator (does not affect chat history)
    context = detect_query_context(prompt)
    if context["detected_standards"]:
        st.caption(f"Detected: {', '.join(context['detected_standards'])}")

    # Trim history if the conversation is long
    if should_summarise(st.session_state.messages):
        trimmed_history = build_context_window(st.session_state.messages)
        st.caption("↑ Earlier conversation summarised to save context")
    else:
        trimmed_history = st.session_state.messages

    # Build history context string from trimmed messages, excluding the
    # current (just-appended) user message and the one before it
    history_context = ""
    if len(trimmed_history) > 2:
        history_context = "Previous exchanges in this session:\n"
        for m in trimmed_history[:-2]:  # Exclude current exchange
            role = "Engineer" if m["role"] == "user" else "Meridian"
            history_context += f"{role}: {m['content'][:200]}\n"
        history_context += "\nCurrent question:\n"

    # Build full query: context prefix + mode + grounding + history + question
    # Routing hint comes from the detect_query_context call already made above
    routing_hint = context["routing_hint"]
    routing_line = f"{routing_hint}\n" if routing_hint else ""
    current_mode = st.session_state.get("response_mode", "standard")
    mode_instruction = RESPONSE_MODES[current_mode]
    full_query = (
        f"{context_prefix}"
        f"{mode_instruction}\n"
        f"{GROUNDING_INSTRUCTION}\n"
        f"{routing_line}"
        f"{history_context}"
        f"Question: {prompt}"
    )

    # Set the retrieval pipeline before calling the agent
    set_retrieval_mode(current_mode)

    full_response = ""
    display_response = ""
    st.session_state.streaming = True
    st.session_state.current_query_id = new_query_id()

    # Routing defaults — concise mode never enters the router; standard/detailed
    # default to "agent" and are only narrowed to "fast_path" / "multi_doc" /
    # "cached" below.
    route = "concise" if current_mode == "concise" else "agent"
    route_confidence: float | None = None
    route_reason: str | None = None
    route_decision = None

    with st.chat_message("assistant"):
        # Session-scoped LRU cache check — fast dedup within one session
        _session_cache: ResponseCache = st.session_state.response_cache
        _cache_model_identity = _session_cache_model_identity(current_mode)
        cached = _session_cache.get(prompt, current_mode, _cache_model_identity)
        query_start = time.perf_counter()
        query_error: str | None = None
        first_token_time: float | None = None
        inst: dict | None = None

        if cached is not None:
            full_response = cached
            display_response = extract_final_answer(full_response)
            st.markdown(display_response)
            st.session_state.streaming = False
            first_token_time = query_start
            route = "cached"
            route_reason = "session cache hit"

        else:
            # ── Query routing (standard/detailed only) ─────────────────────
            # Concise mode keeps its existing dedicated fast path
            # (_run_concise_direct) and is never routed here.
            if current_mode in ("standard", "detailed"):
                forced = st.session_state.get("force_route", "auto")
                if forced == "agent":
                    # Skip the classifier entirely when forcing agent — saves
                    # the router API call, same as the old force_agent_route
                    # behaviour. target_documents are irrelevant to the agent.
                    route = "agent"
                    route_reason = "forced via sidebar toggle"
                else:
                    history_topics = extract_topics(st.session_state.messages[:-1])
                    history_summary = "; ".join(history_topics[-3:])
                    route_decision = classify_query(prompt, history_summary, mode=current_mode)
                    route_confidence = route_decision.confidence
                    if forced == "auto":
                        route = route_decision.route
                        route_reason = route_decision.reason
                    else:
                        # forced == "fast_path" or "multi_doc": still run the
                        # classifier (for target_documents) but override the
                        # route itself — lets a developer A/B the SAME query
                        # across tiers without losing document detection.
                        route = forced
                        route_reason = (
                            f"forced via sidebar toggle (classifier said "
                            f"{route_decision.route}: {route_decision.reason})"
                        )

            if current_mode == "concise":
                _initial_label = "Searching..."
            elif route == "fast_path":
                _initial_label = "Quick lookup"
            elif route == "multi_doc":
                _initial_label = "Cross-referencing documents"
            else:
                _initial_label = "Researching in depth"
            status = st.status(_initial_label, expanded=False)

            _detected = context["detected_standards"]
            _std_label = _detected[0] if _detected else ""
            _tool_calls = 0
            _answer_phase = False

            def _stream_answer():
                """Drain run_query(), updating the status trace, and yield only
                the text after the 'Answer:' marker (concise mode has no
                marker, so its output streams from the first token).
                """
                nonlocal full_response, _tool_calls, _answer_phase
                nonlocal first_token_time, query_error

                marker_found = current_mode == "concise"
                yielded_len = 0

                try:
                    for token in run_query(
                        full_query=full_query,
                        mode=current_mode,
                        clean_query=prompt,
                        history=st.session_state.messages,
                    ):
                        full_response += token

                        if current_mode != "concise":
                            if _tool_calls == 0 and "\nAction:" in full_response:
                                _tool_calls = 1
                                status.update(
                                    label=(
                                        f"Searching {_std_label}..."
                                        if _std_label
                                        else "Searching the standards library..."
                                    ),
                                    state="running",
                                )

                            elif (
                                _tool_calls == 1
                                and full_response.count("\nAction:") >= 2
                            ):
                                _tool_calls = 2
                                status.update(
                                    label="Cross-checking related clauses...",
                                    state="running",
                                )

                            elif (
                                not _answer_phase
                                and _tool_calls > 0
                                and "Answer:" in full_response
                            ):
                                _answer_phase = True
                                status.update(
                                    label="Preparing response...", state="running"
                                )

                        if not marker_found:
                            idx = full_response.find("Answer:")
                            if idx != -1:
                                marker_found = True
                                yielded_len = idx + len("Answer:")

                        if marker_found and len(full_response) > yielded_len:
                            chunk = full_response[yielded_len:]
                            yielded_len = len(full_response)
                            if first_token_time is None:
                                first_token_time = time.perf_counter()
                            yield chunk

                    status.update(label="Done", state="complete")

                except Exception as exc:
                    query_error = str(exc)
                    status.update(label="Error", state="error")
                    if marker_found:
                        err_chunk = f"\n\n⚠ An error occurred: {exc}"
                        full_response += err_chunk
                        yield err_chunk

            def _stream_fast_path_answer():
                """Stream answer_fast_path() directly — no 'Answer:' marker to
                strip, since the fast path's output IS the final answer.

                FastPathEscalate is raised by answer_fast_path() before any
                token is yielded, so it is allowed to propagate out of this
                generator (and out of st.write_stream) for the caller to catch
                and fall back to _stream_answer().
                """
                nonlocal full_response, first_token_time, query_error

                for token in answer_fast_path(
                    prompt, route_decision, st.session_state.messages[:-1], mode=current_mode
                ):
                    full_response += token
                    if first_token_time is None:
                        first_token_time = time.perf_counter()
                    yield token

                status.update(label="Done", state="complete")

            def _stream_multi_doc_answer():
                """Stream answer_multi_doc() directly — same no-marker contract
                as _stream_fast_path_answer(). MultiDocEscalate is raised by
                answer_multi_doc() before any token is yielded, so it is
                allowed to propagate out of this generator (and out of
                st.write_stream) for the caller to catch and fall back to
                _stream_answer().
                """
                nonlocal full_response, first_token_time, query_error

                for token in answer_multi_doc(
                    prompt, route_decision, st.session_state.messages[:-1], mode=current_mode
                ):
                    full_response += token
                    if first_token_time is None:
                        first_token_time = time.perf_counter()
                    yield token

                status.update(label="Done", state="complete")

            try:
                placeholder = st.empty()

                if route == "fast_path":
                    try:
                        with placeholder.container():
                            streamed_text = st.write_stream(_stream_fast_path_answer())
                    except FastPathEscalate as exc:
                        route = "fast_path_escalated"
                        route_reason = f"escalated: {exc}"
                        full_response = ""
                        placeholder.empty()
                        status.update(
                            label="Escalating to detailed analysis...",
                            state="running",
                        )
                        with placeholder.container():
                            streamed_text = st.write_stream(_stream_answer())
                elif route == "multi_doc":
                    try:
                        with placeholder.container():
                            streamed_text = st.write_stream(_stream_multi_doc_answer())
                    except MultiDocEscalate as exc:
                        route = "multi_doc_escalated"
                        route_reason = f"escalated: {exc}"
                        full_response = ""
                        placeholder.empty()
                        status.update(
                            label="Escalating to deep search...",
                            state="running",
                        )
                        with placeholder.container():
                            streamed_text = st.write_stream(_stream_answer())
                else:
                    with placeholder.container():
                        streamed_text = st.write_stream(_stream_answer())

                if query_error is not None and streamed_text == "":
                    placeholder.empty()
                    with placeholder.container():
                        display_response = f"An error occurred: {query_error}"
                        st.error(display_response)
                elif streamed_text == "":
                    # No 'Answer:' marker ever seen — fall back to the
                    # extract_final_answer logic on the buffered full text.
                    display_response = extract_final_answer(full_response)
                    placeholder.markdown(display_response)
                else:
                    # Re-run hedge detection on the full buffered text. If it
                    # picks a different (corrected) answer than what was
                    # streamed, replace the displayed text.
                    corrected = extract_final_answer(full_response)
                    if corrected.strip() != streamed_text.strip():
                        display_response = corrected
                        placeholder.markdown(display_response)
                    else:
                        display_response = streamed_text.strip()

                # Detect known error text yielded as plain tokens (no raised
                # exception — run_query() converts its internal errors to text).
                if query_error is None:
                    _stripped = full_response.lstrip()
                    for _prefix in (
                        "Agent initialisation failed:",
                        "Error during agent query:",
                        "Error (concise path):",
                    ):
                        if _stripped.startswith(_prefix):
                            query_error = _stripped
                            break

                # Timeout text is appended after a normal-looking partial
                # response, not at the start — check separately.
                if query_error is None and "⚠ Response timed out" in full_response:
                    query_error = "Response timed out (see logs/timeout.log)"

                if query_error is None and full_response:
                    _session_cache.set(
                        prompt, current_mode, _cache_model_identity, full_response
                    )

            except Exception as exc:
                query_error = str(exc)
                display_response = f"An error occurred: {exc}"
                st.error(display_response)
                status.update(label="Error", state="error")

            finally:
                st.session_state.streaming = False

            inst = get_query_instrumentation()

        elapsed = time.perf_counter() - query_start
        st.caption(f"Response time: {elapsed:.1f}s")

        # ── Structured per-query log (foundation for routing/feedback loops) ──
        _inst = inst or {}
        _inst_timings = _inst.get("timings_ms", {})
        log_query(QueryRecord(
            query_id=st.session_state.current_query_id,
            query=prompt,
            response=display_response,
            response_mode=current_mode,
            route=route,
            route_confidence=route_confidence,
            route_reason=route_reason,
            # route_decision is non-None iff classify_query() actually ran
            # for this turn (see the routing block above) -- mirrors
            # backend/app/query_logic.py's identical convention so a skipped
            # classifier call is never misreported as having resolved one.
            model_classifier=(
                resolve_model(ModelRole.QUERY_CLASSIFIER, current_mode)
                if route_decision is not None else None
            ),
            model_synthesis=_inst.get("model_synthesis", ""),
            model_synthesis_key=_inst.get("model_synthesis_key", ""),
            retrieved_chunks=_inst.get("retrieved_chunks", []),
            tool_calls=_inst.get("tool_calls", []),
            agent_iterations=_inst.get("agent_iterations", 0),
            timings_ms={
                "total": elapsed * 1000,
                "retrieval": _inst_timings.get("retrieval"),
                "agent_loop": _inst_timings.get("agent_loop"),
                "synthesis": _inst_timings.get("synthesis"),
                "first_token": (
                    (first_token_time - query_start) * 1000
                    if first_token_time is not None
                    else None
                ),
            },
            token_counts=_inst.get("token_counts") or {
                "input": None, "output": None, "cache_read": None, "cache_write": None,
            },
            error=query_error,
        ))

        # ── Log query-response for training data collection ───────────────────
        if st.session_state.session_id:
            log_id = log_query_response(
                session_id=st.session_state.session_id,
                query=prompt,
                full_query=full_query,
                response=display_response,
                response_mode=current_mode,
                elapsed_seconds=elapsed,
                tools_called=[],
                project_info={
                    "project_name":   st.session_state.get("project_name", ""),
                    "building_class": st.session_state.get("building_class", ""),
                    "discipline":     st.session_state.get("disciplines", []),
                },
            )
            st.session_state.query_log_ids.append(log_id)
            st.session_state.current_log_id = log_id
        else:
            log_id = None

        # ── Disclaimer ────────────────────────────────────────────────────────
        # Rendered immediately after streaming ends, inside the same chat
        # message block, before the message is stored in session state.
        st.markdown(RESPONSE_DISCLAIMER)

        # ── Feedback buttons ──────────────────────────────────────────────────
        # Key uses current message count so it never collides with history
        # loop buttons (which use pos_hist_{i} / neg_hist_{i}).
        msg_index = len(st.session_state.messages)
        col1, col2, col3, col4 = st.columns([1, 1, 2, 6])
        with col1:
            if st.button("👍", key=f"pos_live_{msg_index}", help="Accurate response"):
                log_feedback(st.session_state.current_query_id, "positive")
                if log_id:
                    log_feedback_with_context(log_id, "positive", prompt, display_response)
                st.toast("Thanks for the feedback!", icon="✅")
        with col2:
            if st.button("👎", key=f"neg_live_{msg_index}", help="Inaccurate or unhelpful"):
                st.session_state.feedback_note_open = True
                st.session_state.feedback_note_log_id = log_id
                st.session_state.feedback_note_query = prompt
                st.session_state.feedback_note_response = display_response
                st.rerun()
        with col3:
            if st.button("✏ Correct", key=f"corr_live_{msg_index}", help="Add a correction"):
                st.session_state.correction_form_open = True
                st.session_state.correction_target_log_id = log_id
                st.session_state.correction_target_query = prompt
                st.session_state.correction_target_response = display_response
                st.rerun()

    # Store AFTER live rendering so the disclaimer and buttons fire first.
    # Stored content includes the disclaimer for consistent history display.
    full_response_with_disclaimer = display_response + "\n\n" + RESPONSE_DISCLAIMER
    st.session_state.messages.append({
        "role": "assistant",
        "content": full_response_with_disclaimer,
    })


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    _init_session_state()

    # Build agent before rendering anything that depends on it
    _build_agent_if_needed()

    # Sidebar (must be called before main area so context values are available)
    project_name, project_number, building_class, disciplines, location = _render_sidebar()

    # ── Page header ───────────────────────────────────────────────────────────
    st.title("§ Standards Specialist")
    st.caption("NCC · AS/NZS Standards · CIBSE · BSRIA · AIRAH")

    # ── NCC currency warning ──────────────────────────────────────────────────
    today = datetime.date.today()
    if (today >= NCC_2025_ADOPTION_DATE
            and not st.session_state.get(NCC_WARNING_DISMISSED_KEY, False)):
        with st.warning("", icon="⚠"):
            col1, col2 = st.columns([9, 1])
            with col1:
                st.markdown(
                    "**NCC 2025 Adoption:** States and territories may adopt "
                    "NCC 2025 from 1 May 2026. Verify your indexed NCC documents "
                    "match the edition adopted in the relevant jurisdiction."
                )
            with col2:
                if st.button(
                    "✕",
                    key="dismiss_ncc_warning",
                    help="Dismiss for this session",
                ):
                    st.session_state[NCC_WARNING_DISMISSED_KEY] = True
                    st.rerun()
    elif today < NCC_2025_ADOPTION_DATE:
        days_until = (NCC_2025_ADOPTION_DATE - today).days
        if days_until <= 30:
            st.info(
                f"NCC 2025 adoption window opens in {days_until} days "
                "(1 May 2026). Begin updating indexed NCC documents."
            )

    # ── Conversation history ──────────────────────────────────────────────────
    # Feedback buttons are shown only on the last assistant message to avoid
    # cluttering older exchanges. On the current run they are rendered live
    # inside _process_prompt; on subsequent runs they appear here via history.
    last_assistant_idx = max(
        (i for i, m in enumerate(st.session_state.messages) if m["role"] == "assistant"),
        default=None,
    )

    for i, message in enumerate(st.session_state.messages):
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

            # Feedback buttons — only on the last historical assistant reply
            if message["role"] == "assistant" and i == last_assistant_idx:
                preceding = next(
                    (m["content"] for m in reversed(st.session_state.messages[:i])
                     if m["role"] == "user"), ""
                )
                hist_log_id = st.session_state.get("current_log_id")
                col1, col2, col3, col4 = st.columns([1, 1, 2, 6])
                with col1:
                    if st.button("👍", key=f"pos_hist_{i}", help="Accurate response"):
                        log_feedback(st.session_state.current_query_id, "positive")
                        if hist_log_id:
                            log_feedback_with_context(
                                hist_log_id, "positive", preceding, message["content"]
                            )
                        st.toast("Thanks for the feedback!", icon="✅")
                with col2:
                    if st.button("👎", key=f"neg_hist_{i}", help="Inaccurate or unhelpful"):
                        st.session_state.feedback_note_open = True
                        st.session_state.feedback_note_log_id = hist_log_id
                        st.session_state.feedback_note_query = preceding
                        st.session_state.feedback_note_response = message["content"]
                        st.rerun()
                with col3:
                    if st.button("✏ Correct", key=f"corr_hist_{i}", help="Add a correction"):
                        st.session_state.correction_form_open = True
                        st.session_state.correction_target_log_id = hist_log_id
                        st.session_state.correction_target_query = preceding
                        st.session_state.correction_target_response = message["content"]
                        st.rerun()

    # ── Feedback note form ────────────────────────────────────────────────────
    # Rendered from session state so it persists across the rerun triggered by
    # the 👎 button (live or history). Always records a "negative" entry —
    # either with the typed note (Submit) or empty (Dismiss).
    if st.session_state.feedback_note_open:
        st.divider()
        with st.container(border=True):
            st.markdown("**👎 What went wrong? (optional)**")
            with st.form("feedback_note_form", clear_on_submit=True):
                note = st.text_input("Add a note (optional)", label_visibility="collapsed",
                                      placeholder="Add a note (optional)")
                col_submit, col_dismiss = st.columns([1, 1])
                with col_submit:
                    submitted = st.form_submit_button("Submit", type="primary")
                with col_dismiss:
                    dismissed = st.form_submit_button("Dismiss")

                if submitted or dismissed:
                    note_text = note.strip() if submitted else ""
                    log_feedback(st.session_state.current_query_id, "negative", note_text)
                    if st.session_state.feedback_note_log_id:
                        log_feedback_with_context(
                            st.session_state.feedback_note_log_id,
                            "negative",
                            st.session_state.feedback_note_query,
                            st.session_state.feedback_note_response,
                            note_text,
                        )
                    st.session_state.feedback_note_open = False
                    st.session_state.feedback_note_log_id = None
                    st.session_state.feedback_note_query = ""
                    st.session_state.feedback_note_response = ""
                    st.toast("Logged. This helps improve accuracy.", icon="✅")
                    st.rerun()

    # ── Correction form ───────────────────────────────────────────────────────
    # Rendered from session state so it persists across reruns triggered by
    # dropdown selection or text-area input inside the form.
    if st.session_state.correction_form_open:
        st.divider()
        st.subheader("✏ Submit Correction")
        target_query = st.session_state.correction_target_query
        st.caption(
            f"Query: {target_query[:120]}{'...' if len(target_query) > 120 else ''}"
        )

        with st.form("correction_form", clear_on_submit=True):
            correction_type = st.selectbox(
                "What was wrong?",
                options=[
                    "wrong_clause",
                    "wrong_value",
                    "missing_context",
                    "wrong_standard",
                    "calculation_error",
                    "other",
                ],
                format_func=lambda x: {
                    "wrong_clause":      "Wrong clause number cited",
                    "wrong_value":       "Wrong value or limit stated",
                    "missing_context":   "Important context missing",
                    "wrong_standard":    "Referenced wrong standard",
                    "calculation_error": "Calculation error",
                    "other":             "Other",
                }[x],
            )
            correction_text = st.text_area(
                "Correct information",
                placeholder=(
                    "Enter the correct clause reference, value, or explanation. "
                    "Be specific — this is used to improve future responses."
                ),
                height=120,
            )
            col_submit, col_cancel = st.columns([1, 1])
            with col_submit:
                submitted = st.form_submit_button("Save Correction", type="primary")
            with col_cancel:
                cancelled = st.form_submit_button("Cancel")

            if submitted:
                if correction_text.strip():
                    log_correction(
                        log_id=st.session_state.correction_target_log_id,
                        original_query=st.session_state.correction_target_query,
                        original_response=st.session_state.correction_target_response,
                        correction_text=correction_text.strip(),
                        correction_type=correction_type,
                    )
                    st.session_state.correction_form_open = False
                    st.session_state.correction_target_log_id = None
                    st.success(
                        "Correction saved. Thank you — this helps improve future responses."
                    )
                    st.rerun()
                else:
                    st.warning("Please enter the correction text before saving.")

            if cancelled:
                st.session_state.correction_form_open = False
                st.session_state.correction_target_log_id = None
                st.rerun()

    # ── Suggested questions (empty state only) ────────────────────────────────
    if not st.session_state.messages:
        _render_suggested_questions()

    # ── Chat input ────────────────────────────────────────────────────────────
    # Check for a pending prompt from a suggestion button first, then from the
    # chat_input widget. Using a single resolution point avoids double-processing.

    typed_prompt: str | None = st.chat_input(
        "Ask a compliance question or request a calculation...",
        key="chat_input",
    )

    _mode_meta = {
        "concise":  ("⚡ Concise", "fast — ~2-5s"),
        "standard": ("◈ Standard", "balanced — ~30-60s"),
        "detailed": ("§ Detailed", "thorough — ~60-120s"),
    }
    _label, _speed = _mode_meta[st.session_state.get("response_mode", "standard")]
    st.caption(f"{_label} · {_speed}")

    # Resolve which prompt to process this run (suggestion takes priority if set)
    pending = st.session_state.pop("pending_prompt", None)
    active_prompt: str | None = pending or typed_prompt

    if active_prompt:
        context_prefix = _build_context_prefix(
            project_name, project_number, building_class, disciplines, location
        )
        _process_prompt(active_prompt, context_prefix)


main()
