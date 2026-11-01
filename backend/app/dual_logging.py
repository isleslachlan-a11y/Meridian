"""Writes both pre-existing logging systems for one completed query, and
both feedback schemas for one feedback submission -- constraint #3 of the
Prompt 27 migration. Neither schema changes; this module only threads the
two independent ID systems (query_id / log_id) through from the FastAPI
request/response cycle instead of Streamlit session state.

Prompt 33 Phase 2: log_completed_query() now also persists both messages to
Postgres via pg_store.persist_query().  The Postgres write is wrapped in a
try/except so a DB blip after streaming ends never surfaces to the client --
file logs (query_log.jsonl / sessions.jsonl) are always written first and
always succeed independently.  Returns (log_id, conversation_id | None).
"""

from __future__ import annotations

import datetime
import json

from backend.app.query_logic import QueryOutcome, build_sources_payload
from persistence_failures import record_persistence_failure
from utils.query_logger import QueryRecord, compute_stage_timings_ms, log_query
from utils.usage_logger import log_feedback_with_context, log_query_response

FEEDBACK_LOG = "feedback.jsonl"  # same path/schema as streamlit_app/pages/01_Standards_Specialist.py


def log_completed_query(
    outcome: QueryOutcome,
    clean_query: str,
    mode: str,
    user_id: str,
    session_id: str,
    project_info: dict | None,
    tenant_id: str = "default",
    corpus_id: str = "bse",
    binding_mode: str = "production",
    corpus_watermark: bool = False,
    conversation_id: str | None = None,
    project_id: str | None = None,
) -> tuple[str | None, str | None]:
    """Append to logs/query_log.jsonl and usage_logs/sessions.jsonl, then
    persist both messages to Postgres.

    Returns (log_id, conversation_id). Both are nullable: log_id is None if
    the sessions-log write (log_query_response()) failed; conversation_id is
    None if the Postgres write failed. Neither failure raises -- both are
    routed through persistence_failures.record_persistence_failure() (logged,
    counted, never surfaced as a query error) since query_log.jsonl has
    already been written by this point via log_query() above, which is
    unconditional and always attempted first.

    tenant_id/corpus_id/binding_mode/corpus_watermark (Prompt 30 Phase 3)
    come from the caller's RequestContext -- defaults only exist so this
    signature still works when called without a context (e.g. Streamlit pages,
    which never call log_completed_query directly, but for defensiveness).

    user_id is relayed to pg_store.persist_query() as created_by (Conversation
    ownership and visibility) -- CREATE-path only, same posture as project_id.
    A genuinely new conversation is rejected by Postgres
    (conversations_created_by_guard, 0016_conversations_ownership.sql) if
    user_id is ever empty/None here -- this function does not itself guard
    against that, the DB trigger is the actual enforcement.

    project_id (Workspace project reconciliation Phase 4) is relayed
    straight through to pg_store.persist_query() -- CREATE-path only, same
    as that function's own contract -- and nowhere else in this function.
    It is never read by QueryRecord/query_log.jsonl, never touches
    outcome.full_query, and is not passed to anything upstream of this
    call (routers/query.py never threads it into process_query()) -- see
    tests/test_project_id_inertness.py for the structural guarantee that
    it can never reach retrieval/routing/LLM code.
    """
    inst = outcome.instrumentation or {}
    timings = inst.get("timings_ms") or {}

    record = QueryRecord(
        query_id=outcome.query_id,
        user_id=user_id,
        tenant_id=tenant_id,
        corpus_id=corpus_id,
        binding_mode=binding_mode,
        corpus_watermark=corpus_watermark,
        query=clean_query,
        response=outcome.display_response,
        response_mode=mode,
        route=outcome.route,
        route_confidence=outcome.route_confidence,
        route_reason=outcome.route_reason,
        model_classifier=outcome.model_classifier,
        model_synthesis=inst.get("model_synthesis", ""),
        model_synthesis_key=inst.get("model_synthesis_key", ""),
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
        stage_timings_ms=compute_stage_timings_ms(inst.get("stage_events") or []),
        decision_ids_surfaced=list((inst.get("decisions_surfaced") or {}).keys()),
        error=outcome.error,
    )
    log_query(record)

    retrieved_chunk_ids = [
        c.get("chunk_id") for c in inst.get("retrieved_chunks", []) if c.get("chunk_id")
    ]
    tools_called = [c.get("tool_name") for c in inst.get("tool_calls", []) if c.get("tool_name")]

    # log_query_response() has no internal try/except of its own (unlike
    # log_query() above) -- it must not be allowed to propagate uncaught,
    # since the caller (routers/query.py) is already past the "done" event
    # for the file-log write and would otherwise mis-surface a background
    # logging hiccup as a full query failure to a user who already has
    # their answer. log_id is therefore genuinely nullable now, same as
    # conversation_id below -- callers must not assume it is always set.
    log_id: str | None = None
    try:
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
    except Exception as exc:
        record_persistence_failure(
            "usage_logger.log_query_response", exc,
            query_id=outcome.query_id, session_id=session_id,
        )

    # Postgres persistence -- must come after file logs so a DB failure never
    # prevents query_log.jsonl / sessions.jsonl writes.  Swallowed here; the
    # client already received "done" before this runs.
    resolved_conv_id: str | None = None
    try:
        from backend.app import pg_store  # local import avoids circular dep at module load
        payload = {
            "sources": build_sources_payload(inst),
            "calculations": inst.get("calculations", []),
            "route": outcome.route,
            "route_confidence": outcome.route_confidence,
            "detected_standards": outcome.detected_standards,
            "binding_mode": binding_mode,
            "corpus_watermark": corpus_watermark,
            "query_id": outcome.query_id,
        }
        resolved_conv_id = pg_store.persist_query(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            title=clean_query[:120],
            user_content=clean_query,
            assistant_content=outcome.display_response,
            payload=payload,
            project_id=project_id,
            created_by=user_id,
        )
    except Exception as exc:
        record_persistence_failure(
            "pg_store.persist_query", exc,
            query_id=outcome.query_id, tenant_id=tenant_id,
            conversation_id=conversation_id,
        )

    return log_id, resolved_conv_id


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
