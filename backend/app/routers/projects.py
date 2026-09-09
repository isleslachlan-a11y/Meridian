"""GET/POST /projects, GET/PATCH /projects/{id} -- Prompt 29 Phase 1.

Fully additive: new router, new Pydantic models, new flat-JSON store
(backend/app/projects_store.py). Does not touch query/feedback/calculator
logic or the RAG/agent engine.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.app.context import RequestContext, get_request_context
from backend.app.projects_store import create_project, get_project, load_projects, update_project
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


class ProjectUpdate(BaseModel):
    name: str | None = None
    client: str | None = None
    discipline: str | None = None
    jurisdiction: str | None = None
    building_classification: str | None = None
    location: str | None = None
    notes: str | None = None


@router.get("/projects")
def list_projects(ctx: RequestContext = Depends(get_request_context)) -> list[dict]:
    return [p for p in load_projects() if p.get("tenant_id") == ctx.tenant_id]


@router.post("/projects")
def create_project_route(
    req: ProjectCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    if not req.name.strip():
        raise HTTPException(status_code=422, detail="name is required")
    return create_project(req.model_dump(), tenant_id=ctx.tenant_id)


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
    updated = update_project(project_id, updates)
    if updated is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return updated
