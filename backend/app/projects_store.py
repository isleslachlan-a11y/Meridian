"""Engineering-project data model and storage.

Workspace project reconciliation: Postgres-backed
(public.projects/public.clients, supabase/migrations/0013_projects_clients.sql),
replacing the original flat-JSON store (projects.json, archived by
_project_reconciliation_phase2_migrate.py to a timestamped backup, never
deleted). See CLAUDE.md's "Workspace Project Reconciliation" section --
projects.json is retired; reintroducing a second project store anywhere is
an architectural violation, not a style choice.

get_project(project_id) keeps its EXACT original signature and contract (no
tenant_id argument, returns a dict or None) on purpose --
backend/app/routers/conversations.py and decisions.py both call it directly
and check `.get("tenant_id")` themselves; preserving this contract means
neither of those two files needed to change at all for this reconciliation.

DISCIPLINES/JURISDICTIONS/BUILDING_CLASSIFICATIONS are unchanged in name and
value from the original flat-JSON module -- also the literal values
0013_projects_clients.sql's own CHECK constraints encode (a migration can't
import a Python module, so the two are hand-kept in sync; if these ever
diverge, the CHECK constraints are the actual authority, this module's own
validation is a courtesy for a clear 422 instead of a raw CheckViolation).

Client handling: the API/UI still accept a free-text `client` name, not a
client_id picker -- no such UI exists yet (out of this reconciliation's
scope, see CLAUDE.md). find_or_create_client_cur() (backend/app/client_store.py) resolves that name to a
real clients row transparently, mirroring
_project_reconciliation_phase2_migrate.py's own migration-time logic
exactly (find-by-name-within-tenant, else insert).

Response shape carries both the real new columns (client_id,
ncc_building_classes, job_number, climate_zone, status) and two
backward-compatible convenience fields the existing frontend components
already render (client_name, building_classification derived from
ncc_building_classes[0]) -- so ProjectRail.tsx/ProjectCreateForm.tsx/
ProjectContextForm.tsx need no field-level redesign, only their data source
changes from flat-JSON to this module.
"""

from __future__ import annotations

from typing import Optional

import psycopg2.extras

from backend.app.client_store import find_or_create_client_cur
from db import get_connection

DISCIPLINES = ["hydraulic", "mechanical", "both"]
JURISDICTIONS = ["QLD", "NSW", "VIC", "SA", "WA", "TAS", "NT", "ACT"]
BUILDING_CLASSIFICATIONS = [
    "1a", "1b", "2", "3", "4", "5", "6", "7a", "7b", "8", "9a", "9b", "9c",
    "10a", "10b", "10c",
]
CLIMATE_ZONES = ["1", "2", "3", "4", "5", "6", "7", "8"]
STATUSES = ["active", "archived"]

_PROJECT_COLUMNS = """
    p.id::text, p.tenant_id::text, p.name, p.job_number, p.client_id::text,
    p.discipline, p.notes, p.location, p.ncc_building_classes, p.climate_zone,
    p.jurisdiction, p.status, p.created_by::text, p.created_at::text, p.updated_at::text,
    c.name AS client_name
"""
_FROM_JOIN = "FROM public.projects p LEFT JOIN public.clients c ON c.id = p.client_id"


class UnrecognisedEnumValueError(Exception):
    """A project field value is not in its confirmed enum -- fail loud, no
    silent default or coercion."""


def _to_response(row: dict) -> dict:
    row = dict(row)
    classes = row.get("ncc_building_classes") or []
    row["building_classification"] = classes[0] if classes else ""
    row["client"] = row.get("client_name") or ""
    return row


def _validate_fields(fields: dict) -> tuple[str | None, list[str], str | None]:
    """Returns (jurisdiction, ncc_building_classes, discipline-if-present)
    after validating each against its confirmed enum. Raises
    UnrecognisedEnumValueError on anything not recognised -- fail loud, no
    defaults."""
    jurisdiction = fields.get("jurisdiction") or None
    if jurisdiction is not None and jurisdiction not in JURISDICTIONS:
        raise UnrecognisedEnumValueError(f"jurisdiction {jurisdiction!r} is not recognised")

    building_classification = fields.get("building_classification") or ""
    ncc_building_classes = [building_classification] if building_classification else []
    for bc in ncc_building_classes:
        if bc not in BUILDING_CLASSIFICATIONS:
            raise UnrecognisedEnumValueError(f"building class {bc!r} is not recognised")

    return jurisdiction, ncc_building_classes


def list_projects(tenant_id: str) -> list[dict]:
    """Tenant-scoped, newest-updated first."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_PROJECT_COLUMNS} {_FROM_JOIN} WHERE p.tenant_id = %s ORDER BY p.updated_at DESC",
                (tenant_id,),
            )
            return [_to_response(dict(r)) for r in cur.fetchall()]
    finally:
        conn.close()


def get_project(project_id: str) -> Optional[dict]:
    """Unchanged signature/contract from the flat-JSON original -- see
    module docstring. No tenant filter here; callers check
    result.get("tenant_id") themselves, same as before."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"SELECT {_PROJECT_COLUMNS} {_FROM_JOIN} WHERE p.id = %s", (project_id,))
            row = cur.fetchone()
            return _to_response(dict(row)) if row else None
    finally:
        conn.close()


def create_project(fields: dict, tenant_id: str) -> dict:
    name = (fields.get("name") or "").strip()
    if not name:
        raise ValueError("name is required")

    discipline = fields.get("discipline") or "both"
    if discipline not in DISCIPLINES:
        raise UnrecognisedEnumValueError(f"discipline {discipline!r} is not recognised")

    jurisdiction, ncc_building_classes = _validate_fields(fields)
    notes = (fields.get("notes") or "").strip()
    location = (fields.get("location") or "").strip() or None
    client_raw = (fields.get("client") or "").strip()

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            client_id = find_or_create_client_cur(cur, tenant_id, client_raw) if client_raw else None
            cur.execute(
                """
                INSERT INTO public.projects
                    (tenant_id, name, client_id, discipline, notes, location,
                     ncc_building_classes, jurisdiction)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id::text
                """,
                (tenant_id, name, client_id, discipline, notes, location,
                 ncc_building_classes, jurisdiction),
            )
            new_id = cur.fetchone()["id"]
        conn.commit()
    finally:
        conn.close()

    return get_project(new_id)


def update_project(project_id: str, updates: dict) -> Optional[dict]:
    """Apply updates to a project by id. Returns the updated project or None
    if not found. id/created_at/tenant_id are never overwritten by updates
    -- same guarantee the flat-JSON original made."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT tenant_id::text FROM public.projects WHERE id = %s", (project_id,))
            existing = cur.fetchone()
            if existing is None:
                return None
            tenant_id = existing["tenant_id"]

            set_clauses = ["updated_at = now()"]
            params: list = []

            if "name" in updates:
                name = (updates["name"] or "").strip()
                if not name:
                    raise ValueError("name cannot be blank")
                set_clauses.append("name = %s")
                params.append(name)

            if "discipline" in updates:
                discipline = updates["discipline"] or "both"
                if discipline not in DISCIPLINES:
                    raise UnrecognisedEnumValueError(f"discipline {discipline!r} is not recognised")
                set_clauses.append("discipline = %s")
                params.append(discipline)

            if "jurisdiction" in updates:
                jurisdiction = updates["jurisdiction"] or None
                if jurisdiction is not None and jurisdiction not in JURISDICTIONS:
                    raise UnrecognisedEnumValueError(f"jurisdiction {jurisdiction!r} is not recognised")
                set_clauses.append("jurisdiction = %s")
                params.append(jurisdiction)

            if "building_classification" in updates:
                bc = updates["building_classification"] or ""
                classes = [bc] if bc else []
                for c in classes:
                    if c not in BUILDING_CLASSIFICATIONS:
                        raise UnrecognisedEnumValueError(f"building class {c!r} is not recognised")
                set_clauses.append("ncc_building_classes = %s")
                params.append(classes)

            if "climate_zone" in updates:
                cz = updates["climate_zone"] or None
                if cz is not None and cz not in CLIMATE_ZONES:
                    raise UnrecognisedEnumValueError(f"climate_zone {cz!r} is not recognised")
                set_clauses.append("climate_zone = %s")
                params.append(cz)

            if "status" in updates:
                status = updates["status"] or "active"
                if status not in STATUSES:
                    raise UnrecognisedEnumValueError(f"status {status!r} is not recognised")
                set_clauses.append("status = %s")
                params.append(status)

            if "job_number" in updates:
                set_clauses.append("job_number = %s")
                params.append((updates["job_number"] or "").strip() or None)

            if "location" in updates:
                set_clauses.append("location = %s")
                params.append((updates["location"] or "").strip() or None)

            if "notes" in updates:
                set_clauses.append("notes = %s")
                params.append((updates["notes"] or "").strip())

            if "client" in updates:
                client_id = find_or_create_client_cur(cur, tenant_id, (updates["client"] or "").strip())
                set_clauses.append("client_id = %s")
                params.append(client_id)

            params.append(project_id)
            cur.execute(
                f"UPDATE public.projects SET {', '.join(set_clauses)} WHERE id = %s",
                params,
            )
        conn.commit()
    finally:
        conn.close()

    return get_project(project_id)
