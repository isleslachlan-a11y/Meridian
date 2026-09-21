"""Project-scoped conversation history storage (Prompt 29 Phase 4).

Mirrors projects_store.py/decisions_store.py's flat-JSON-array pattern.
conversation_messages.json holds real query/response content and must never
be committed -- see .gitignore. Only settled messages are persisted (a
message still streaming when the tab closes is simply never written) --
the client posts each message once it reaches a final state, not per token.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

MESSAGES_FILE = "conversation_messages.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_messages() -> list[dict]:
    if not os.path.isfile(MESSAGES_FILE):
        return []
    try:
        with open(MESSAGES_FILE, encoding="utf-8") as f:
            messages = json.load(f)
        if not isinstance(messages, list):
            return []
    except (json.JSONDecodeError, OSError):
        return []
    return messages


def save_messages(messages: list[dict]) -> None:
    with open(MESSAGES_FILE, "w", encoding="utf-8") as f:
        json.dump(messages, f, indent=2, ensure_ascii=False)


def list_messages_for_project(project_id: str, tenant_id: str) -> list[dict]:
    """Chronological (oldest first) -- a conversation reads top to bottom,
    unlike the recency-first ordering projects_store.py/decisions_store.py
    use for their list views."""
    messages = [
        m for m in load_messages()
        if m.get("project_id") == project_id and m.get("tenant_id") == tenant_id
    ]
    return sorted(messages, key=lambda m: m.get("created_at", ""))


def create_message(fields: dict, tenant_id: str) -> dict:
    messages = load_messages()
    message = {
        "id": str(uuid.uuid4()),
        "project_id": fields["project_id"],
        "role": fields["role"],
        "content": fields.get("content", ""),
        "query_id": fields.get("query_id") or "",
        "log_id": fields.get("log_id") or "",
        "route": fields.get("route") or "",
        "detected_standards": fields.get("detected_standards") or [],
        "is_calculation_request": bool(fields.get("is_calculation_request", False)),
        "sources": fields.get("sources") or [],
        "calculations": fields.get("calculations") or [],
        "corpus_watermark": bool(fields.get("corpus_watermark", False)),
        "tenant_id": tenant_id,
        "created_at": _now_iso(),
    }
    messages.append(message)
    save_messages(messages)
    return message
