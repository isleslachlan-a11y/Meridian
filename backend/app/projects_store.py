"""Engineering-project data model and storage (Prompt 29 D2/D5).

Mirrors utils/knowledge_cards.py's flat-JSON-array pattern exactly -- load the
whole file, mutate the list, write the whole file back. No database. Unlike
knowledge_cards.json (committed seed content), projects.json holds real
client/project data and must never be committed -- see .gitignore.

Every record carries tenant_id from the RequestContext stub (always
"default" today -- see backend/app/context.py) so filtering by tenant is a
one-line change later without a storage rewrite.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

PROJECTS_FILE = "projects.json"

DISCIPLINES = ["hydraulic", "mechanical", "both"]

JURISDICTIONS = ["QLD", "NSW", "VIC", "SA", "WA", "TAS", "NT", "ACT"]

BUILDING_CLASSIFICATIONS = [
    "1a", "1b", "2", "3", "4", "5", "6", "7a", "7b", "8", "9a", "9b", "9c",
    "10a", "10b", "10c",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_projects() -> list[dict]:
    """Load all projects from PROJECTS_FILE. Returns [] if file does not exist.

    Sort order: updated_at descending (most recently touched first).
    """
    if not os.path.isfile(PROJECTS_FILE):
        return []
    try:
        with open(PROJECTS_FILE, encoding="utf-8") as f:
            projects = json.load(f)
        if not isinstance(projects, list):
            return []
    except (json.JSONDecodeError, OSError):
        return []

    return sorted(projects, key=lambda p: p.get("updated_at", ""), reverse=True)


def save_projects(projects: list[dict]) -> None:
    """Write the full projects list to PROJECTS_FILE."""
    with open(PROJECTS_FILE, "w", encoding="utf-8") as f:
        json.dump(projects, f, indent=2, ensure_ascii=False)


def get_project(project_id: str) -> Optional[dict]:
    """Return the project with matching id, or None."""
    for project in load_projects():
        if project.get("id") == project_id:
            return project
    return None


def create_project(fields: dict, tenant_id: str) -> dict:
    """Create a new project. Generates id and timestamps; fields not supplied
    default to empty/"Not specified" so the UI never has to special-case a
    missing key."""
    projects = load_projects()

    now = _now_iso()
    project = {
        "id": str(uuid.uuid4()),
        "name": fields.get("name", "").strip(),
        "client": fields.get("client", "").strip(),
        "discipline": fields.get("discipline") or "both",
        "jurisdiction": fields.get("jurisdiction") or "",
        "building_classification": fields.get("building_classification") or "",
        "location": fields.get("location", "").strip(),
        "notes": fields.get("notes", "").strip(),
        "tenant_id": tenant_id,
        "created_at": now,
        "updated_at": now,
    }

    projects.append(project)
    save_projects(projects)
    return project


def update_project(project_id: str, updates: dict) -> Optional[dict]:
    """Apply updates to a project by id. Returns the updated project or None
    if not found. id/created_at/tenant_id are never overwritten by updates."""
    projects = load_projects()
    for i, project in enumerate(projects):
        if project.get("id") == project_id:
            safe_updates = {
                k: v for k, v in updates.items()
                if k not in ("id", "created_at", "tenant_id")
            }
            projects[i] = {**project, **safe_updates, "updated_at": _now_iso()}
            save_projects(projects)
            return projects[i]
    return None
