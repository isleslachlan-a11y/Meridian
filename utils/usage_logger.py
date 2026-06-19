"""
Meridian usage logger.

Every query-response pair logged here is a future training example.
Captures full context — storage is cheap, missing data cannot be reconstructed.

Log files (in USAGE_LOG_DIR):
  sessions.jsonl         — all events: session_start, query_response,
                           feedback, session_end
  retrieved_chunks.jsonl — retrieved chunks per query (linked by log_id)
  corrections.jsonl      — engineer corrections (linked by log_id)
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import uuid
from typing import Optional

USAGE_LOG_DIR = "usage_logs"
USAGE_LOG_FILE = os.path.join(USAGE_LOG_DIR, "sessions.jsonl")
RETRIEVED_CHUNKS_LOG = os.path.join(USAGE_LOG_DIR, "retrieved_chunks.jsonl")
CORRECTIONS_LOG = os.path.join(USAGE_LOG_DIR, "corrections.jsonl")

_CITATION_RE = re.compile(r'\[([^\]]+Cl[.\s]\d+[\d.]*)\]', re.IGNORECASE)
_STANDARDS_RE = re.compile(
    r'\b(AS[\s/][\w.\-]+|NCC\s*(?:Vol\s*\d+)?|CIBSE\s+\w+|BSRIA\s+BG\s*\d+|AIRAH\s+DA\d+|AS/NZS\s+[\w.\-]+)',
    re.IGNORECASE,
)

os.makedirs(USAGE_LOG_DIR, exist_ok=True)


def _now() -> str:
    return datetime.datetime.now().isoformat()


def _append(path: str, obj: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj) + "\n")


# ── Session management ────────────────────────────────────────────────────────

def start_session(project_info: dict) -> str:
    """Create a new session ID and log session_start. Returns the session_id."""
    session_id = str(uuid.uuid4())
    _append(USAGE_LOG_FILE, {
        "event": "session_start",
        "session_id": session_id,
        "timestamp": _now(),
        "project_info": project_info,
        "app_version": "1.0",
    })
    return session_id


def end_session(session_id: str, query_count: int) -> None:
    """Log session_end with summary stats."""
    _append(USAGE_LOG_FILE, {
        "event": "session_end",
        "session_id": session_id,
        "timestamp": _now(),
        "query_count": query_count,
    })


# ── Query-response logging ────────────────────────────────────────────────────

def log_query_response(
    session_id: str,
    query: str,
    full_query: str,
    response: str,
    response_mode: str,
    elapsed_seconds: float,
    tools_called: Optional[list[str]] = None,
    project_info: Optional[dict] = None,
    retrieved_chunk_ids: Optional[list[str]] = None,
) -> str:
    """Log a complete query-response pair. Returns a log_id."""
    log_id = str(uuid.uuid4())

    try:
        from agent.preprocessor import detect_query_context
        detected = detect_query_context(query).get("detected_standards", [])
    except Exception:
        detected = list({m.group(0) for m in _STANDARDS_RE.finditer(query)})

    _append(USAGE_LOG_FILE, {
        "event": "query_response",
        "log_id": log_id,
        "session_id": session_id,
        "timestamp": _now(),
        "query": query,
        "full_query": full_query,
        "response": response,
        "response_mode": response_mode,
        "elapsed_seconds": round(elapsed_seconds, 2),
        "tools_called": tools_called or [],
        "project_info": project_info or {},
        "query_hash": hashlib.md5(query.lower().encode()).hexdigest(),
        "response_length": len(response),
        "has_citation": bool(_CITATION_RE.search(response)),
        "detected_standards": detected,
        "retrieved_chunk_ids": retrieved_chunk_ids or [],
    })
    return log_id


# ── Retrieved chunks logging ──────────────────────────────────────────────────

def log_retrieved_chunks(log_id: str, chunks: list[dict]) -> None:
    """Log chunks retrieved for a query (linked to query_response via log_id).

    Each chunk dict should contain: node_id, text (first 500 chars), score,
    source_file, standard, page_number, was_merged.
    """
    _append(RETRIEVED_CHUNKS_LOG, {
        "log_id": log_id,
        "timestamp": _now(),
        "chunks": chunks,
    })


# ── Feedback logging ──────────────────────────────────────────────────────────

def log_feedback_with_context(
    log_id: str,
    rating: str,
    query: str,
    response: str,
    notes: str = "",
) -> None:
    """Log feedback linked to a specific query-response record in sessions.jsonl.

    feedback.jsonl is written separately by pages/01_Standards_Specialist.py's
    log_feedback(), keyed by query_id (see logs/query_log.jsonl).
    """
    _append(USAGE_LOG_FILE, {
        "event": "feedback",
        "log_id": log_id,
        "timestamp": _now(),
        "rating": rating,
        "query": query,
        "response": response,
        "notes": notes,
    })


# ── Correction logging ────────────────────────────────────────────────────────

def log_correction(
    log_id: str,
    original_query: str,
    original_response: str,
    correction_text: str,
    correction_type: str,
) -> None:
    """Log an engineer correction against a query-response pair.

    correction_type: "wrong_clause" | "wrong_value" | "missing_context" |
                     "wrong_standard" | "calculation_error" | "other"
    """
    _append(CORRECTIONS_LOG, {
        "event": "correction",
        "log_id": log_id,
        "timestamp": _now(),
        "original_query": original_query,
        "original_response": original_response,
        "correction_text": correction_text,
        "correction_type": correction_type,
    })


# ── Usage statistics ──────────────────────────────────────────────────────────

def get_usage_stats() -> dict:
    """Read USAGE_LOG_FILE and return summary statistics."""
    if not os.path.exists(USAGE_LOG_FILE):
        return _empty_stats()

    sessions: set[str] = set()
    queries: list[dict] = []
    feedback: list[dict] = []
    timestamps: list[str] = []
    response_times: list[float] = []
    mode_counts: dict[str, int] = {}
    discipline_counts: dict[str, int] = {}
    standard_counts: dict[str, int] = {}
    citation_count = 0

    with open(USAGE_LOG_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            event = entry.get("event", "")
            ts = entry.get("timestamp", "")
            if ts:
                timestamps.append(ts)

            if event == "session_start":
                sessions.add(entry.get("session_id", ""))

            elif event == "query_response":
                queries.append(entry)
                elapsed = entry.get("elapsed_seconds", 0)
                if elapsed:
                    response_times.append(elapsed)
                mode = entry.get("response_mode", "unknown")
                mode_counts[mode] = mode_counts.get(mode, 0) + 1
                for std in entry.get("detected_standards", []):
                    std_clean = std.strip()
                    standard_counts[std_clean] = standard_counts.get(std_clean, 0) + 1
                if entry.get("has_citation"):
                    citation_count += 1
                pinfo = entry.get("project_info") or {}
                for disc in pinfo.get("discipline", []):
                    discipline_counts[disc] = discipline_counts.get(disc, 0) + 1

            elif event == "feedback":
                feedback.append(entry)

    positive = sum(1 for e in feedback if e.get("rating") == "positive")
    negative = len(feedback) - positive
    total_q = len(queries)
    feedback_rate = round(len(feedback) / total_q * 100, 1) if total_q else 0.0
    avg_rt = round(sum(response_times) / len(response_times), 1) if response_times else 0.0

    correction_count = 0
    if os.path.exists(CORRECTIONS_LOG):
        with open(CORRECTIONS_LOG, encoding="utf-8") as f:
            correction_count = sum(1 for line in f if line.strip())

    top_standards = sorted(standard_counts, key=standard_counts.__getitem__, reverse=True)[:10]

    date_range: dict = {}
    if timestamps:
        timestamps_sorted = sorted(timestamps)
        first = timestamps_sorted[0]
        last = timestamps_sorted[-1]
        try:
            d0 = datetime.datetime.fromisoformat(first).date()
            d1 = datetime.datetime.fromisoformat(last).date()
            days = (d1 - d0).days + 1
        except ValueError:
            days = 0
        date_range = {"first": first, "last": last, "days": days}

    return {
        "total_queries": total_q,
        "total_sessions": len(sessions),
        "positive_feedback": positive,
        "negative_feedback": negative,
        "feedback_rate": feedback_rate,
        "avg_response_time": avg_rt,
        "queries_by_mode": mode_counts,
        "queries_by_discipline": discipline_counts,
        "most_queried_standards": top_standards,
        "queries_with_citations": citation_count,
        "correction_count": correction_count,
        "date_range": date_range,
    }


def _empty_stats() -> dict:
    return {
        "total_queries": 0,
        "total_sessions": 0,
        "positive_feedback": 0,
        "negative_feedback": 0,
        "feedback_rate": 0.0,
        "avg_response_time": 0.0,
        "queries_by_mode": {},
        "queries_by_discipline": {},
        "most_queried_standards": [],
        "queries_with_citations": 0,
        "correction_count": 0,
        "date_range": {},
    }
