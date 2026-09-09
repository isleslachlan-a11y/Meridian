"""Decision-capture data model and storage (Prompt 29 D4 -- capture AND
retrieval/search of saved decisions, per Lachlan's explicit choice to build
both now rather than capture-only).

Mirrors backend/app/projects_store.py's flat-JSON-array pattern exactly.
decisions.json holds real engineering-judgement records and must never be
committed -- see .gitignore.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

DECISIONS_FILE = "decisions.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_decisions() -> list[dict]:
    """Load all decisions from DECISIONS_FILE. Returns [] if file does not exist."""
    if not os.path.isfile(DECISIONS_FILE):
        return []
    try:
        with open(DECISIONS_FILE, encoding="utf-8") as f:
            decisions = json.load(f)
        if not isinstance(decisions, list):
            return []
    except (json.JSONDecodeError, OSError):
        return []
    return sorted(decisions, key=lambda d: d.get("created_at", ""), reverse=True)


def save_decisions(decisions: list[dict]) -> None:
    """Write the full decisions list to DECISIONS_FILE."""
    with open(DECISIONS_FILE, "w", encoding="utf-8") as f:
        json.dump(decisions, f, indent=2, ensure_ascii=False)


def get_decision(decision_id: str) -> Optional[dict]:
    for decision in load_decisions():
        if decision.get("id") == decision_id:
            return decision
    return None


def list_decisions_for_project(project_id: str, tenant_id: str, query: str = "") -> list[dict]:
    """Decisions for one project, optionally filtered by a simple
    case-insensitive substring match over title + rationale (D4's "retrieval
    of saved decisions"). Not semantic search -- this is plain-text recall
    over a project's own decision log, not a RAG capability, so it does not
    touch rag/agent at all.
    """
    decisions = [
        d for d in load_decisions()
        if d.get("project_id") == project_id and d.get("tenant_id") == tenant_id
    ]
    q = query.lower().strip()
    if not q:
        return decisions
    return [
        d for d in decisions
        if q in d.get("title", "").lower() or q in d.get("rationale", "").lower()
    ]


def create_decision(fields: dict, tenant_id: str) -> dict:
    decisions = load_decisions()
    now = _now_iso()
    decision = {
        "id": str(uuid.uuid4()),
        "project_id": fields["project_id"],
        "query_id": fields.get("query_id") or "",
        "title": fields.get("title", "").strip(),
        "rationale": fields.get("rationale", "").strip(),
        "citations": fields.get("citations") or [],
        "tenant_id": tenant_id,
        "created_at": now,
    }
    decisions.append(decision)
    save_decisions(decisions)
    return decision
