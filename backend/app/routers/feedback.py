from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from backend.app.dual_logging import log_feedback_both_schemas

router = APIRouter(tags=["feedback"])


class FeedbackRequest(BaseModel):
    query_id: str
    log_id: str
    rating: Literal["positive", "negative"]
    query: str
    response: str
    notes: str = ""


@router.post("/feedback")
def feedback(req: FeedbackRequest, ctx: RequestContext = Depends(get_request_context)) -> dict:
    log_feedback_both_schemas(
        query_id=req.query_id,
        log_id=req.log_id,
        rating=req.rating,
        query=req.query,
        response=req.response,
        notes=req.notes,
        user_id=ctx.user_id,
    )
    return {"status": "ok"}
