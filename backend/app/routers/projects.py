"""GET/POST /projects, GET/PATCH /projects/{id} -- Prompt 29 Phase 1,
repointed at Postgres by the Workspace project reconciliation (Phase 3/4).

Route paths and request/response shapes are unchanged from the original
flat-JSON implementation on purpose -- this repoints the same surface at
backend/app/projects_store.py's new Postgres-backed functions rather than
adding a parallel one; see that module's own docstring and CLAUDE.md's
"Workspace Project Reconciliation" section. Does not touch query/feedback/
calculator logic or the RAG/agent engine.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.app.calc_chain_store import list_chains_by_project
from backend.app.context import RequestContext, get_request_context
from backend.app.pg_store import list_conversations_by_project
from backend.app.projects_store import (
    UnrecognisedEnumValueError,
    create_project,
    get_project,
    list_projects as store_list_projects,
    update_project,
)
from pydantic import BaseModel

router = APIRouter(tags=["projects"])


class ProjectCreate(BaseModel):
    name: str
    client: str = ""
    discipline: str = "both"
    jurisdiction: str = ""
    building_classification: str = ""
    location: str = ""
    notes: str = ""
    job_number: str = ""


class ProjectUpdate(BaseModel):
    name: str | None = None
    client: str | None = None
    discipline: str | None = None
    jurisdiction: str | None = None
    building_classification: str | None = None
    location: str | None = None
    notes: str | None = None
    job_number: str | None = None
    climate_zone: str | None = None
    status: str | None = None


@router.get("/projects")
def list_projects_route(ctx: RequestContext = Depends(get_request_context)) -> list[dict]:
    return store_list_projects(ctx.tenant_id)


@router.post("/projects")
def create_project_route(
    req: ProjectCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    if not req.name.strip():
        raise HTTPException(status_code=422, detail="name is required")
    try:
        return create_project(req.model_dump(), tenant_id=ctx.tenant_id)
    except UnrecognisedEnumValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/projects/{project_id}")
def get_project_route(
    project_id: str, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    project = get_project(project_id)
    if project is None or project.get("tenant_id") != ctx.tenant_id:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.patch("/projects/{project_id}")
def update_project_route(
    project_id: str, req: ProjectUpdate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    existing = get_project(project_id)
    if existing is None or existing.get("tenant_id") != ctx.tenant_id:
        raise HTTPException(status_code=404, detail="Project not found")
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    try:
        updated = update_project(project_id, updates)
    except UnrecognisedEnumValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return updated


def _require_owned_project(project_id: str, tenant_id: str) -> dict:
    project = get_project(project_id)
    if project is None or project.get("tenant_id") != tenant_id:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.get("/projects/{project_id}/conversations")
def list_project_conversations_route(
    project_id: str, ctx: RequestContext = Depends(get_request_context)
) -> list[dict]:
    """Conversations attached to this project (public.conversations.project_id)
    -- distinct from GET /projects/{id}/decisions and /projects/{id}/messages,
    which are the older project-scoped flat-JSON stores. See CLAUDE.md's
    "Conversation Persistence" section for why these are separate.

    Every project-attached conversation is visibility='tenant' by
    construction (see pg_store.persist_query()'s create-path rule), so
    every tenant member sees the same list here -- user_id is passed only
    to resolve is_owner/author_display_name/author_initials per row."""
    _require_owned_project(project_id, ctx.tenant_id)
    return list_conversations_by_project(ctx.tenant_id, project_id, ctx.user_id)


@router.get("/projects/{project_id}/calc-chains")
def list_project_calc_chains_route(
    project_id: str, ctx: RequestContext = Depends(get_request_context)
) -> list[dict]:
    """Calculation-chain (calc_snapshot) summaries attached to this project."""
    _require_owned_project(project_id, ctx.tenant_id)
    return list_chains_by_project(ctx.tenant_id, project_id)
