"""GET/POST /decisions -- Firm Precedent Register (demo-tier).

Route paths are bare "/decisions" per this feature's own spec. This does NOT
collide with the pre-existing GET /decisions/{decision_id} (a different,
unrelated project-scoped decision-capture feature, see decisions.py) at the
FastAPI routing level -- different path shapes -- but the two are easy to
confuse by name alone. See CLAUDE.md's "Firm Precedent Register" section
and precedent_store.py's module docstring before assuming which "decisions"
concept a given piece of code means.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from backend.app.precedent_store import (
    InvalidClauseRefError,
    create_precedent,
    search_precedents,
)

router = APIRouter(tags=["precedents"])


class PrecedentCreate(BaseModel):
    project_name: str
    building_type: str
    jurisdiction: str
    decision_date: str  # "YYYY-MM-DD"
    clause_refs: list[str] = []
    decision_statement: str
    rationale: str
    equipment_spec: str | None = None
    author: str
    # Accepted (so a client that echoes the read shape back doesn't 422) but
    # always ignored -- status is unconditionally forced to 'demo' server-side
    # in precedent_store.create_precedent(). There is no verification
    # workflow in this prompt; 'verified' is never mintable via this endpoint.
    status: str | None = None


@router.get("/decisions")
def list_precedents(
    q: str = "",
    building_type: str = "",
    jurisdiction: str = "",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: RequestContext = Depends(get_request_context),
) -> list[dict]:
    return search_precedents(
        tenant_id=ctx.tenant_id,
        q=q,
        building_type=building_type,
        jurisdiction=jurisdiction,
        limit=limit,
        offset=offset,
    )


@router.post("/decisions", status_code=201)
def create_precedent_route(
    req: PrecedentCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    required = [
        req.project_name, req.building_type, req.jurisdiction,
        req.decision_date, req.decision_statement, req.rationale, req.author,
    ]
    if any(not f.strip() for f in required):
        raise HTTPException(status_code=422, detail="All required fields must be non-empty")
    try:
        return create_precedent(req.model_dump(exclude={"status"}), tenant_id=ctx.tenant_id)
    except InvalidClauseRefError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
