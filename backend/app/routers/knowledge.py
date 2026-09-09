"""GET /knowledge/cards, GET /knowledge/facets -- Next.js Knowledge Hub read
path (Phase 3). Read-only over public.knowledge_cards; Streamlit remains the
sole write-path (see CLAUDE.md's "Knowledge Hub" section and
backend/app/knowledge_hub_store.py's module docstring for why this is a
separate implementation from utils/knowledge_cards.py's Streamlit contract).
Returns the real card shape only -- no invented fields.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from backend.app.context import RequestContext, get_request_context
from backend.app.knowledge_hub_store import get_facets, list_cards

router = APIRouter(tags=["knowledge"])


@router.get("/knowledge/cards")
def list_knowledge_cards(
    q: str = "",
    discipline: str = "",
    topic: str = "",
    tags: list[str] = Query(default=[]),
    pinned: bool | None = None,
    ai_generated: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: RequestContext = Depends(get_request_context),
) -> list[dict]:
    return list_cards(
        tenant_id=ctx.tenant_id,
        q=q,
        discipline=discipline or None,
        topic=topic or None,
        tags=tags or None,
        pinned=pinned,
        ai_generated=ai_generated,
        limit=limit,
        offset=offset,
    )


@router.get("/knowledge/facets")
def knowledge_facets(
    q: str = "",
    pinned: bool | None = None,
    ai_generated: bool | None = None,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    return get_facets(
        tenant_id=ctx.tenant_id,
        q=q,
        pinned=pinned,
        ai_generated=ai_generated,
    )
