"""Meridian — structured per-query logging.

Every query gets a query_id (uuid4) that downstream logs (router decisions,
feedback, ML training export) reference. Records are appended as JSON lines
to logs/query_log.jsonl.

Logging failures are written to stderr only and must never break the
user-facing response — see log_query().
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from persistence_failures import record_persistence_failure

LOG_PATH = os.path.join("logs", "query_log.jsonl")


def new_query_id() -> str:
    """Generate a fresh query_id. Call once per user query."""
    return str(uuid.uuid4())


def now_iso() -> str:
    """Current UTC time as an ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat()


def _default_timings() -> dict[str, Optional[float]]:
    return {
        "total": None,
        "retrieval": None,
        "agent_loop": None,
        "synthesis": None,
        "first_token": None,
    }


def _default_token_counts() -> dict[str, Optional[int]]:
    return {
        "input": None,
        "output": None,
        "cache_read": None,
        "cache_write": None,
    }


def compute_stage_timings_ms(stage_events: list[dict]) -> dict[str, float]:
    """Response animation (backed by real SSE stage events): sum the
    started/completed duration for each stage id across a single query's
    stage_events log (agent/stage_events.py's StageEvent, as recorded by
    query_logic.py). A stage like "retrieval" can occur multiple times in
    one query (once per ReAct iteration that calls a knowledge-base tool)
    -- this sums every occurrence, not just the first, so the logged
    number reflects total time actually spent in that stage, not one
    sample of it.

    An unmatched "started" with no following "completed"/"failed" (e.g. the
    stream was interrupted mid-stage) contributes nothing for that
    occurrence -- silently under-counting a genuinely incomplete stage is
    the correct, honest behaviour here, not an error: there is no real end
    timestamp to report.

    "failed" (Decision Retrieval's "decision_lookup" stage, the one stage
    with a defined failure mode -- see agent/stage_events.py) ends a
    pending "started" the same way "completed" does: a failure has a real,
    known end timestamp, so its duration is just as honest to report as a
    success's -- "how long did the lookup run before it failed" is real
    diagnostic signal, not a fabricated number.
    """
    totals: dict[str, float] = {}
    pending: dict[str, float] = {}
    for ev in stage_events:
        stage, transition, ts = ev.get("stage"), ev.get("transition"), ev.get("ts_ms")
        if stage is None or transition is None or ts is None:
            continue
        if transition == "started":
            pending[stage] = ts
        elif transition in ("completed", "failed") and stage in pending:
            totals[stage] = totals.get(stage, 0.0) + (ts - pending.pop(stage))
    return {k: round(v, 1) for k, v in totals.items()}


@dataclass
class QueryRecord:
    """One row of logs/query_log.jsonl — the per-query instrumentation record."""

    query_id: str = field(default_factory=new_query_id)
    timestamp: str = field(default_factory=now_iso)
    user_id: str = "lachlan"
    # tenant_id/corpus_id/binding_mode/corpus_watermark (Prompt 30 Phase 3) --
    # threaded from backend/app/context.py's RequestContext. tenant_id was
    # NOT previously logged here despite existing on the RequestContext
    # stub since Prompt 27 (see Prompt 30 Phase 0 survey) -- this is the
    # first time it actually reaches this record, not an extension of
    # existing threading.
    tenant_id: str = "default"
    corpus_id: str = "bse"
    binding_mode: str = "production"
    corpus_watermark: bool = False
    query: str = ""
    response: str = ""
    response_mode: str = ""
    route: str = "agent"
    route_confidence: Optional[float] = None
    route_reason: Optional[str] = None
    model_synthesis: str = ""
    # models.py registry key (e.g. "sonnet-4-6") for model_synthesis above --
    # added alongside the resolved model_id so a future env override (Phase 5)
    # is identifiable by its short key without having to reverse the full
    # literal against MODEL_REGISTRY by hand when reading this log.
    model_synthesis_key: str = ""
    # resolve_model(ModelRole.QUERY_CLASSIFIER, mode) -- only ever populated
    # when classify_query() actually ran for this query (route_decision was
    # non-None); None otherwise, e.g. concise mode or a sidebar/force_route
    # "agent" skip -- same "absent means it didn't run" convention as
    # stage_timings_ms above, not zero/empty-string-filled for a query that
    # never invoked the classifier at all.
    model_classifier: Optional[str] = None
    retrieved_chunks: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    agent_iterations: int = 0
    timings_ms: dict[str, Optional[float]] = field(default_factory=_default_timings)
    token_counts: dict[str, Optional[int]] = field(default_factory=_default_token_counts)
    # Response animation (backed by real SSE stage events): summed
    # duration per stage id (routing/retrieval/reranking/calculation/
    # synthesis), computed by compute_stage_timings_ms() from the query's
    # raw stage_events log. Absent keys mean that stage never ran for this
    # query (e.g. no "reranking" entry on a concise-mode query) -- never
    # zero-filled, so a missing stage stays honestly distinguishable from
    # a stage that ran in 0ms.
    stage_timings_ms: dict[str, float] = field(default_factory=dict)
    # Decision Retrieval -- every decision id surfaced across all four
    # buckets (synthesis/additional/earlier_edition/needs_review), not just
    # the ones that entered synthesis -- Phase 4's evals need the full
    # surfaced set, not only what the model saw. Always a list, never None
    # -- [] covers both "the lookup ran and found nothing" and "the lookup
    # never ran for this query at all" (concise mode -- a named, tracked
    # known gap, see CLAUDE.md -- out_of_scope, or no resolved clause
    # citations). Unlike model_classifier/stage_timings_ms, "ran but empty"
    # vs. "never ran" isn't independently meaningful here: whether decision
    # lookup applies to a given query is already fully determined by
    # route/response_mode on this same record, so collapsing both to []
    # loses no information a consumer of this field would otherwise need.
    decision_ids_surfaced: list[str] = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def log_query(record: QueryRecord) -> None:
    """Append a QueryRecord to logs/query_log.jsonl as one JSON line.

    Creates logs/ if it does not exist. Opens the file in append mode for
    this single write only — no held file handles. Any failure is reported
    to stderr and swallowed; this must never raise into the caller.
    """
    try:
        os.makedirs("logs", exist_ok=True)
        line = json.dumps(record.to_dict(), ensure_ascii=False)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception as exc:
        record_persistence_failure("query_logger.log_query", exc, query_id=record.query_id)


def log_calc_extract(
    query_id: str,
    turn_text: str,
    calculator_id: str | None,
    confidence: float,
    fields: list[dict],
    requires_confirmation: bool,
    extractable: bool,
    missing_required: list[str],
    ambiguous: list[dict],
    user_id: str = "lachlan",
    tenant_id: str = "default",
    corpus_id: str = "bse",
) -> None:
    """Append a calc_extract record to logs/query_log.jsonl.

    Follows the same never-raise contract as log_query(). Records are threaded
    to execute records via query_id.
    """
    try:
        os.makedirs("logs", exist_ok=True)
        record = {
            "type": "calc_extract",
            "query_id": query_id,
            "timestamp": now_iso(),
            "user_id": user_id,
            "tenant_id": tenant_id,
            "corpus_id": corpus_id,
            "turn_text": turn_text,
            "calculator_id": calculator_id,
            "confidence": confidence,
            "fields": fields,
            "requires_confirmation": requires_confirmation,
            "extractable": extractable,
            "missing_required": missing_required,
            "ambiguous": ambiguous,
        }
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        record_persistence_failure("query_logger.log_calc_extract", exc, query_id=query_id)


def log_calc_execute(
    query_id: str,
    calculator_id: str,
    confirmed_inputs_raw: dict,
    fn_defaults: dict,
    result_summary: dict,
    warnings: list,
    user_id: str = "lachlan",
    tenant_id: str = "default",
    corpus_id: str = "bse",
) -> None:
    """Append a calc_execute record to logs/query_log.jsonl.

    Computes which defaulted fields the caller confirmed (value unchanged from
    fn default) vs overwrote (value changed), making silent-default risk
    auditable after the fact. confirmed_inputs_raw uses the same {value, unit}
    format the client sends — normalised values are not logged here (they are
    deterministic from the raw values and can be recomputed).

    Follows the same never-raise contract as log_query().
    """
    try:
        os.makedirs("logs", exist_ok=True)

        # Determine which fn-default fields were confirmed vs overwritten.
        # For dimensional fields confirmed_inputs_raw carries {value, unit};
        # compare by the numeric value only (converting to float where needed).
        confirmed_unchanged: list[str] = []
        overwritten: list[str] = []
        for name, default_val in fn_defaults.items():
            if name not in confirmed_inputs_raw:
                continue
            client_val = confirmed_inputs_raw[name]
            # Dimensional field — extract scalar for comparison
            if isinstance(client_val, dict) and "value" in client_val:
                client_scalar = float(client_val["value"])
            else:
                client_scalar = client_val
            if isinstance(default_val, (int, float)):
                (confirmed_unchanged if float(default_val) == float(client_scalar)
                 else overwritten).append(name)
            else:
                (confirmed_unchanged if default_val == client_val
                 else overwritten).append(name)

        record = {
            "type": "calc_execute",
            "query_id": query_id,
            "timestamp": now_iso(),
            "user_id": user_id,
            "tenant_id": tenant_id,
            "corpus_id": corpus_id,
            "calculator_id": calculator_id,
            "confirmed_inputs_raw": confirmed_inputs_raw,
            "defaulted_fields_confirmed": confirmed_unchanged,
            "defaulted_fields_overwritten": overwritten,
            "result_summary": result_summary,
            "warnings": warnings,
        }
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        record_persistence_failure("query_logger.log_calc_execute", exc, query_id=query_id)


def log_citation_click(
    query_id: str,
    document_id: str,
    clause_id: str,
    outcome: str,
    user_id: str = "lachlan",
    tenant_id: str = "default",
) -> None:
    """Append a citation-click telemetry record to logs/query_log.jsonl.

    Lighter than QueryRecord — shares the same JSONL file and query_id
    thread but uses type="citation_click" so downstream scripts can skip
    or aggregate it separately.  outcome ∈ {ok, no_position, not_in_sources}.

    Follows the same never-raise contract as log_query().
    """
    try:
        os.makedirs("logs", exist_ok=True)
        record = {
            "type": "citation_click",
            "query_id": query_id,
            "timestamp": now_iso(),
            "user_id": user_id,
            "tenant_id": tenant_id,
            "document_id": document_id,
            "clause_id": clause_id,
            "outcome": outcome,
        }
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        record_persistence_failure("query_logger.log_citation_click", exc, query_id=query_id)
