"""GET /api/drawings/search, GET /api/drawings/{id} -- Drawing Library Phase B.

Fully additive: new router, new Postgres-backed store (drawings_store.py).
Plain request/response -- no streaming, no SSE.

Architectural invariants (see CLAUDE.md prohibitions -- do not violate):
  - Drawings are tenant-axis only. Tenant is resolved via the existing
    get_request_context() dependency (same one query.py/projects.py/
    decisions.py use) -- no parallel tenant-resolution path, and this file
    never imports corpus_gate directly.
  - This router does not import or call the ReAct agent, the standards
    retriever, corpus_gate, or the SSE marker/Answer pipeline. Isolation is
    checked mechanically by _drawings_phaseB_isolation_check.py.
  - Metadata search only (drawings_store.search_drawings uses Postgres FTS) --
    no embedding/vector retrieval is wired here or ever should be.
  - Every response record explicitly includes tier and validation_status --
    the frontend must never have to infer verification from omission.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from backend.app.context import RequestContext, get_request_context
from backend.app.drawings_store import get_drawing, search_drawings

router = APIRouter(prefix="/api/drawings", tags=["drawings"])

Tier = Literal["standard_detail", "project_precedent"]
Discipline = Literal["hydraulic", "mechanical"]


@router.get("/search")
def search_drawings_route(
    q: str = "",
    tier: Tier | None = None,
    discipline: Discipline | None = None,
    limit: int = 50,
    offset: int = 0,
    ctx: RequestContext = Depends(get_request_context),
) -> list[dict]:
    # tier/discipline are Literal-typed above, so FastAPI/Pydantic already
    # returns 422 on an unrecognised value before this body ever runs --
    # satisfies "unknown filter value -> 422, not silently ignored".
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 200")
    if offset < 0:
        raise HTTPException(status_code=422, detail="offset must be >= 0")
    return search_drawings(
        tenant_id=ctx.tenant_id,
        q=q,
        tier=tier,
        discipline=discipline,
        limit=limit,
        offset=offset,
    )


@router.get("/{drawing_id}")
def get_drawing_route(
    drawing_id: str, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    drawing = get_drawing(drawing_id, ctx.tenant_id)
    if drawing is None:
        raise HTTPException(status_code=404, detail="Drawing not found")
    return drawing
