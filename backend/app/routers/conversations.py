"""GET/POST /projects/{project_id}/messages -- Prompt 29 Phase 4 (project-
scoped conversation history). Fully additive: new router, new Pydantic
models, new flat-JSON store (backend/app/conversations_store.py). Does not
touch /query, query_logic.py's streaming/SSE behaviour, or the RAG/agent
engine -- the client posts each settled message after the fact, same
append-only pattern as feedback.jsonl.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from backend.app.conversations_store import create_message, list_messages_for_project
from backend.app.projects_store import get_project

router = APIRouter(tags=["conversations"])


class MessageCreate(BaseModel):
    role: str
    content: str
    query_id: str = ""
    log_id: str = ""
    route: str = ""
    detected_standards: list[str] = []
    is_calculation_request: bool = False
    sources: list[dict] = []
    calculations: list[dict] = []
    # Answer-scoped corpus trust signal -- see conversations_store.py's
    # create_message() and CLAUDE.md's "Answer Surface Chrome" (Signal A).
    corpus_watermark: bool = False


@router.get("/projects/{project_id}/messages")
def list_messages(
    project_id: str, ctx: RequestContext = Depends(get_request_context)
) -> list[dict]:
    project = get_project(project_id)
    if project is None or project.get("tenant_id") != ctx.tenant_id:
        raise HTTPException(status_code=404, detail="Project not found")
    return list_messages_for_project(project_id, ctx.tenant_id)


@router.post("/projects/{project_id}/messages")
def create_message_route(
    project_id: str, req: MessageCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    project = get_project(project_id)
    if project is None or project.get("tenant_id") != ctx.tenant_id:
        raise HTTPException(status_code=404, detail="Project not found")
    if req.role not in ("user", "assistant"):
        raise HTTPException(status_code=422, detail="role must be 'user' or 'assistant'")
    fields = req.model_dump()
    fields["project_id"] = project_id
    return create_message(fields, tenant_id=ctx.tenant_id)
