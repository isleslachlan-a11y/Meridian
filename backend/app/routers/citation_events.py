"""POST /citation-click — citation-click viewer outcome telemetry (Prompt N).

Fire-and-forget endpoint: the client emits one record per citation click from
WorkspaceConversation.tsx once the resolve outcome (ok / no_position /
not_in_sources) is known. The record is appended to logs/query_log.jsonl under
type="citation_click", linked to the originating query via query_id.

Always returns 200 {ok: true}. Never propagates logging failures to the
client — a telemetry write must never interrupt the citation-click UX.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from utils.query_logger import log_citation_click

router = APIRouter(tags=["citation-events"])


class CitationClickBody(BaseModel):
    query_id: str
    document_id: str
    clause_id: str
    outcome: Literal["ok", "no_position", "not_in_sources"]


@router.post("/citation-click")
def post_citation_click(
    body: CitationClickBody,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    log_citation_click(
        query_id=body.query_id,
        document_id=body.document_id,
        clause_id=body.clause_id,
        outcome=body.outcome,
        user_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
    )
    return {"ok": True}
