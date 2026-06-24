"""Writes both pre-existing logging systems for one completed query, and
both feedback schemas for one feedback submission -- constraint #3 of the
Prompt 27 migration. Neither schema changes; this module only threads the
two independent ID systems (query_id / log_id) through from the FastAPI
request/response cycle instead of Streamlit session state.
"""

from __future__ import annotations

import datetime
import json
import os

from backend.app.query_logic import QueryOutcome
from utils.query_logger import QueryRecord, log_query
from utils.usage_logger import log_feedback_with_context, log_query_response

FEEDBACK_LOG = "feedback.jsonl"  # same path/schema as streamlit_app/pages/01_Standards_Specialist.py


def log_completed_query(
    outcome: QueryOutcome,
    clean_query: str,
    mode: str,
    user_id: str,
    session_id: str,
    project_info: dict | None,
) -> str:
    """Append to logs/query_log.jsonl (query_id-keyed) and usage_logs/sessions.jsonl
    (log_id-keyed). Returns the log_id so the caller can hand it back to the
    client for later /feedback calls -- query_id alone is not enough to
    satisfy log_feedback_with_context()'s schema.
    """
    inst = outcome.instrumentation or {}
    timings = inst.get("timings_ms") or {}

    record = QueryRecord(
        query_id=outcome.query_id,
        user_id=user_id,
        query=clean_query,
        response=outcome.display_response,
        response_mode=mode,
        route=outcome.route,
        route_confidence=outcome.route_confidence,
        route_reason=outcome.route_reason,
        model_synthesis=inst.get("model_synthesis", ""),
        retrieved_chunks=inst.get("retrieved_chunks", []),
        tool_calls=inst.get("tool_calls", []),
        agent_iterations=inst.get("agent_iterations", 0),
        timings_ms={
            "total": outcome.elapsed_ms,
            "retrieval": timings.get("retrieval"),
            "agent_loop": timings.get("agent_loop"),
            "synthesis": timings.get("synthesis"),
            "first_token": outcome.first_token_ms,
        },
        token_counts=inst.get("token_counts") or {
            "input": None, "output": None, "cache_read": None, "cache_write": None,
        },
        error=outcome.error,
    )
    log_query(record)

    retrieved_chunk_ids = [
        c.get("chunk_id") for c in inst.get("retrieved_chunks", []) if c.get("chunk_id")
    ]
    tools_called = [c.get("tool_name") for c in inst.get("tool_calls", []) if c.get("tool_name")]

    log_id = log_query_response(
        session_id=session_id,
        query=clean_query,
        full_query=outcome.full_query,
        response=outcome.display_response,
        response_mode=mode,
        elapsed_seconds=outcome.elapsed_ms / 1000.0,
        tools_called=tools_called,
        project_info=project_info,
        retrieved_chunk_ids=retrieved_chunk_ids,
    )
    return log_id


def log_feedback_both_schemas(
    query_id: str,
    log_id: str,
    rating: str,
    query: str,
    response: str,
    notes: str,
    user_id: str,
) -> None:
    """feedback.jsonl (query_id-keyed, schema matches log_feedback() in
    streamlit_app/pages/01_Standards_Specialist.py exactly) + usage_logs/sessions.jsonl
    (log_id-keyed, via the existing log_feedback_with_context())."""
    entry = {
        "timestamp": datetime.datetime.now().isoformat(),
        "query_id": query_id,
        "rating": rating,
        "notes": notes,
        "user_id": user_id,
    }
    with open(FEEDBACK_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

    log_feedback_with_context(log_id, rating, query, response, notes)
