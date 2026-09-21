"""Structured denial log for auth and entitlement failures (Prompt 32 Phase 3).

Appends to logs/corpus_denials.jsonl — same append-only JSONL convention as
query_log.jsonl and feedback.jsonl. The function never raises: a logging
failure must never mask the underlying auth/entitlement error that triggered it.
A logging failure is still routed through persistence_failures.record_persistence_failure()
rather than silently swallowed -- see that module's docstring.

Fields per record:
  timestamp    ISO-8601 UTC timestamp
  reason       short slug: authentication_failed / unknown_tenant /
               entitlement_denied / corpus_binding_denied
  error_message the exception's str() — full technical detail for ops
  user_id      Supabase sub claim; None when auth failed before resolving it
  tenant_id    Postgres tenant_id; None when user_id has no tenant row
  corpus_id    the requested corpus_id
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Optional

from persistence_failures import record_persistence_failure

_DENIAL_LOG_PATH = os.path.join("logs", "corpus_denials.jsonl")


def log_denial(
    *,
    reason: str,
    error_message: str,
    user_id: Optional[str] = None,
    tenant_id: Optional[str] = None,
    corpus_id: Optional[str] = None,
) -> None:
    """Append one denial record to logs/corpus_denials.jsonl. Never raises."""
    try:
        os.makedirs("logs", exist_ok=True)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "reason": reason,
            "error_message": error_message,
            "user_id": user_id,
            "tenant_id": tenant_id,
            "corpus_id": corpus_id,
        }
        with open(_DENIAL_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
    except Exception as exc:
        record_persistence_failure(
            "denial_logging.log_denial", exc,
            reason=reason, user_id=user_id, tenant_id=tenant_id,
        )
