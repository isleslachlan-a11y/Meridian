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
import sys
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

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


@dataclass
class QueryRecord:
    """One row of logs/query_log.jsonl — the per-query instrumentation record."""

    query_id: str = field(default_factory=new_query_id)
    timestamp: str = field(default_factory=now_iso)
    user_id: str = "lachlan"
    query: str = ""
    response: str = ""
    response_mode: str = ""
    route: str = "agent"
    route_confidence: Optional[float] = None
    route_reason: Optional[str] = None
    model_synthesis: str = ""
    retrieved_chunks: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    agent_iterations: int = 0
    timings_ms: dict[str, Optional[float]] = field(default_factory=_default_timings)
    token_counts: dict[str, Optional[int]] = field(default_factory=_default_token_counts)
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
        print(f"[query_logger] failed to write query log: {exc}", file=sys.stderr)
