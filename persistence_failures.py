"""Shared fix for the "silent write-path swallow" defect found across
`query_log.jsonl`, `sessions.jsonl`, `logs/corpus_denials.jsonl`, and the
Postgres conversation/message store.

## The incident this closes

A broken Postgres connection recipe took out both the read path
(`GET /conversations`, which threw and surfaced a visible 500) and the
write path (`persist_query()`, called after every completed query). Only
the read path said so. The write path's own `try/except` caught the
identical failure and printed it to stderr — not leveled, not counted, not
visible to the user — so queries silently stopped saving with nothing to
notice until the read-path symptom got reported separately. See
`CLAUDE.md`'s Postgres Connections section for the connection-factory fix
itself; this module is the separate, necessary second half: making the
*consequence* of a persistence failure loud, independent of what causes it.

## The rule

**The `try/except` on a write path stays. The silence goes.** A caught
exception that persists/logs data must never just be swallowed or printed
to stdout noise — it must route through `record_persistence_failure()`
here: logged at real `ERROR` level (`logging`, not a bare `print()`),
counted per-operation so a single blip is distinguishable from a sustained
outage without reading logs line by line (`GET /health` exposes the
counts), and carrying enough identifying detail (`query_id`, `tenant_id`,
etc.) to locate the lost record afterward.

**"Must not fail the user's request" and "must not be visible" are
different requirements — only the first one holds.** The answer already
streamed; a persistence failure must never turn into an error response.
But the user must still be able to tell, quietly, that this specific
conversation did not save — see `frontend/components/Chat.tsx`'s handling
of a `null` `conversation_id`/`log_id` in the `"done"` SSE event, which is
already the signal a persistence attempt failed; this module is what makes
that signal reliably fire and be logged/counted at the same time.

Lives at the repo root, not under `backend/app/`, for the same reason
`db.py` does: it's imported by both `backend/app/*.py` (the FastAPI layer)
and `utils/query_logger.py` (shared with the Streamlit pages, which have
no dependency on `backend/` at all).
"""

from __future__ import annotations

import logging
import threading

_logger = logging.getLogger("meridian.persistence")

_lock = threading.Lock()
_failure_counts: dict[str, int] = {}


def record_persistence_failure(operation: str, exc: Exception, **context: object) -> None:
    """Log a caught write-path exception at ERROR level and increment that
    operation's failure counter. Call this from inside the existing
    `except` block instead of a bare `print()`/`pass` — never instead of
    catching the exception; the catch itself is correct and must stay.

    operation: a short, STABLE identifier every call site for the same
        operation always uses verbatim (e.g. "pg_store.persist_query") --
        counts fragment silently if two call sites for the same thing use
        different strings.
    exc: the real caught exception -- logged with its type name and
        message, not just `str(exc)` alone, so "what kind of failure" is
        visible without needing a full traceback.
    context: identifying detail to locate the lost record -- e.g.
        query_id=..., tenant_id=..., conversation_id=.... Every keyword
        passed here appears in the log line.
    """
    with _lock:
        _failure_counts[operation] = _failure_counts.get(operation, 0) + 1
        count = _failure_counts[operation]

    ctx_str = " ".join(f"{k}={v!r}" for k, v in context.items())
    _logger.error(
        "%s failed (failure #%d for this operation since process startup): %s: %s%s",
        operation,
        count,
        type(exc).__name__,
        exc,
        f" ({ctx_str})" if ctx_str else "",
    )


def get_persistence_failure_counts() -> dict[str, int]:
    """Snapshot of failure counts per operation, since process startup.

    Resets on restart -- deliberately not a durable historical ledger (see
    this module's own docstring): the question this answers is "is this
    happening right now," which `GET /health` exposes so a sustained
    failure rate is distinguishable from a single blip without reading
    logs line by line.
    """
    with _lock:
        return dict(_failure_counts)
