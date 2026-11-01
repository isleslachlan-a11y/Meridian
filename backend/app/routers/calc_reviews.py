"""POST/GET /calc-snapshots/{id}/reviews, POST /calc-reviews/{id}/draft-decision,
POST /calc-reviews/{id}/promote -- Review Capture (Phase 2). Additive: does
not touch POST /chains/*, POST /calculators/*, or POST /decision-records
directly (promote reuses decision_record_store.create_decision_record() as
a black box, per this feature's own spec -- see calc_review_store.py's
module docstring for why that's two transactions, not one, and how the
double-promote race is closed anyway).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from backend.app import calc_review_store as store
from backend.app.calc_chain_store import ChainNotFoundError, get_chain_with_steps
from backend.app.context import RequestContext, get_request_context
from backend.app.corpus_document_registry import (
    NoCurrentEditionError,
    UnknownDocumentError,
    UnknownStandardError,
)
from backend.app.decision_record_store import AdmissibilityError, MissingSourceRefError, UnresolvedClauseError
from services.calc_review_drafting import DraftGenerationError, draft_decision_text

router = APIRouter(tags=["calc_reviews"])


# ── Request/response models ─────────────────────────────────────────────────


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: str
    comment: str | None = None
    step_ref: str | None = None


class ReviewOut(BaseModel):
    id: str
    tenant_id: str
    snapshot_id: str
    step_ref: str | None
    reviewer_id: str | None
    verdict: str
    comment: str | None
    promoted_decision_id: str | None
    created_at: datetime
    reviewer_display_name: str | None = None
    reviewer_initials: str | None = None


class DraftDecisionOut(BaseModel):
    question: str
    decision: str
    rationale: str


class AnchorSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    clause_id: str


class PromoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str
    decision: str
    rationale: str
    anchors: list[AnchorSelection] = []
    drafted_by_model: bool = False


# ── Shared error mapping ────────────────────────────────────────────────────


def _require_can_review(ctx: RequestContext) -> None:
    caps = store.get_reviewer_capabilities(ctx.tenant_id, ctx.user_id)
    if not caps["can_review"]:
        raise HTTPException(status_code=403, detail="reviewer must hold can_review")


_SNAPSHOT_ERRORS = {
    store.SnapshotNotFoundError: 404,
    store.SnapshotNotFinalizedError: 422,
    store.StepNotFoundError: 422,
    store.StepNotInSnapshotError: 422,
    store.InsufficientCapabilityError: 403,
}

_PROMOTE_ERRORS = {
    store.ReviewNotFoundError: 404,
    store.ReviewNotPromotableError: 422,
    store.ReviewAlreadyPromotedError: 409,
    store.InvalidAnchorSelectionError: 422,
    AdmissibilityError: 422,
    MissingSourceRefError: 422,
    UnresolvedClauseError: 422,
    UnknownDocumentError: 422,
    UnknownStandardError: 422,
    NoCurrentEditionError: 422,
}


def _map_error(exc: Exception, table: dict[type, int]) -> HTTPException | None:
    for exc_type, status in table.items():
        if isinstance(exc, exc_type):
            return HTTPException(status_code=status, detail=str(exc))
    return None


# ── Endpoints ────────────────────────────────────────────────────────────────


@router.post("/calc-snapshots/{snapshot_id}/reviews", status_code=201, response_model=ReviewOut)
def create_review_route(
    snapshot_id: str, req: ReviewCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    try:
        return store.create_review(
            tenant_id=ctx.tenant_id,
            reviewer_id=ctx.user_id,
            snapshot_id=snapshot_id,
            verdict=req.verdict,
            comment=req.comment,
            step_ref=req.step_ref,
        )
    except Exception as exc:
        mapped = _map_error(exc, _SNAPSHOT_ERRORS)
        if mapped is not None:
            raise mapped
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/calc-snapshots/{snapshot_id}/reviews", response_model=list[ReviewOut])
def list_reviews_route(
    snapshot_id: str, ctx: RequestContext = Depends(get_request_context)
) -> list[dict]:
    return store.list_reviews(ctx.tenant_id, snapshot_id)


@router.post("/calc-reviews/{review_id}/draft-decision", response_model=DraftDecisionOut)
def draft_decision_route(
    review_id: str, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    """Returns a draft only -- nothing is stored. Gated on can_review (same
    capability as creating a review), since drafting is a reviewer action
    tied to a specific review the caller must be entitled to act on."""
    _require_can_review(ctx)

    review = store.get_review(ctx.tenant_id, review_id)
    if review is None:
        raise HTTPException(status_code=404, detail="review not found")
    if review["comment"] is None:
        raise HTTPException(
            status_code=422,
            detail="review has no comment (verdict='accept' with no text) -- nothing to draft from",
        )

    try:
        chain_with_steps = get_chain_with_steps(review["snapshot_id"], ctx.tenant_id)
    except ChainNotFoundError:
        raise HTTPException(status_code=404, detail="snapshot not found")

    try:
        draft = draft_decision_text(review["comment"], chain_with_steps)
    except DraftGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return {"question": draft.question, "decision": draft.decision, "rationale": draft.rationale}


@router.post("/calc-reviews/{review_id}/promote", status_code=201)
def promote_review_route(
    review_id: str, req: PromoteRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    _require_can_review(ctx)

    try:
        return store.promote_review(
            tenant_id=ctx.tenant_id,
            review_id=review_id,
            promoted_by=ctx.user_id,
            question=req.question,
            decision=req.decision,
            rationale=req.rationale,
            selected_anchors=[a.model_dump() for a in req.anchors],
            drafted_by_model=req.drafted_by_model,
        )
    except Exception as exc:
        mapped = _map_error(exc, _PROMOTE_ERRORS)
        if mapped is not None:
            raise mapped
        raise HTTPException(status_code=422, detail=str(exc))
