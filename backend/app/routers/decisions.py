"""POST/GET /projects/{project_id}/decisions, GET /decisions/{id} -- Prompt 29
Phase 3 (D4: capture AND retrieval/search of saved decisions).

Fully additive: new router, new Pydantic models, new flat-JSON store
(backend/app/decisions_store.py). Does not touch query/feedback/calculator
logic or the RAG/agent engine -- search here is plain substring matching
over a project's own decisions, not a RAG capability.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from backend.app.decisions_store import create_decision, get_decision, list_decisions_for_project
from backend.app.projects_store import get_project

router = APIRouter(tags=["decisions"])


class DecisionCreate(BaseModel):
    title: str
    rationale: str
    query_id: str = ""
    citations: list[str] = []


def _require_project(project_id: str, tenant_id: str) -> None:
    project = get_project(project_id)
    if project is None or project.get("tenant_id") != tenant_id:
        raise HTTPException(status_code=404, detail="Project not found")


@router.get("/projects/{project_id}/decisions")
def list_decisions(
    project_id: str, q: str = "", ctx: RequestContext = Depends(get_request_context)
) -> list[dict]:
    _require_project(project_id, ctx.tenant_id)
    return list_decisions_for_project(project_id, ctx.tenant_id, query=q)


@router.post("/projects/{project_id}/decisions")
def create_decision_route(
    project_id: str, req: DecisionCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    _require_project(project_id, ctx.tenant_id)
    if not req.title.strip() or not req.rationale.strip():
        raise HTTPException(status_code=422, detail="title and rationale are required")
    fields = req.model_dump()
    fields["project_id"] = project_id
    return create_decision(fields, tenant_id=ctx.tenant_id)


@router.get("/decisions/{decision_id}")
def get_decision_route(
    decision_id: str, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    decision = get_decision(decision_id)
    if decision is None or decision.get("tenant_id") != ctx.tenant_id:
        raise HTTPException(status_code=404, detail="Decision not found")
    return decision
