"""POST/GET /decision-records, GET/PATCH /decision-records/{id} -- Decision
records (Phase 2). Named `/decision-records` throughout, deliberately NOT
`/decisions` -- see decision_record_store.py's own module docstring and
0018_decision_records.sql's header for the full collision history with the
Firm Precedent Register (public.decisions, GET/POST /decisions) and the
project-scoped decision-capture feature (GET /decisions/{id}). Neither is
touched by this router.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from backend.app import decision_record_store as store
from backend.app.context import RequestContext, get_request_context
from backend.app.corpus_document_registry import (
    NoCurrentEditionError,
    UnknownDocumentError,
    UnknownStandardError,
)
from backend.app.projects_store import get_project

router = APIRouter(tags=["decision_records"])


# ── Request models ──────────────────────────────────────────────────────────


class AnchorInput(BaseModel):
    # extra="forbid" -- a client-supplied standard_version must be REJECTED,
    # not silently ignored, per this feature's own explicit rule ("pins
    # standard_version from the registry server-side... a client-supplied
    # version is rejected"). Same posture document_submissions already
    # established for trust_tier/origin_marker.
    model_config = ConfigDict(extra="forbid")
    document_id: str
    clause_ref: str


class DecisionRecordCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str | None = None
    question: str
    decision: str
    rationale: str
    source_kind: Literal["manual", "chat_answer", "review_comment", "calc_snapshot"] = "manual"
    source_ref: str | None = None
    drafted_by_model: bool = False
    anchors: list[AnchorInput] = []


class DecisionRecordUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str | None = None
    decision: str | None = None
    rationale: str | None = None


# ── Response models ──────────────────────────────────────────────────────────


class AnchorOut(BaseModel):
    id: str
    decision_id: str
    corpus_document_id: str
    document_id: str
    clause_ref: str
    standard_version: str
    created_at: datetime


class DecisionRecordSummary(BaseModel):
    id: str
    tenant_id: str
    project_id: str | None
    question: str
    decision: str
    rationale: str
    author_id: str | None
    trust_tier: str
    source_origin: str
    status: str
    source_kind: str
    source_ref: str | None
    drafted_by_model: bool
    superseded_by: str | None
    created_at: datetime
    # Whether THIS caller is the author -- drives the frontend's "can I
    # edit" decision, same shape as pg_store's is_owner for conversations.
    is_author: bool


class DecisionRecordDetail(DecisionRecordSummary):
    anchors: list[dict] = []


# ── Endpoints ──────────────────────────────────────────────────────────────


def _require_owned_project(project_id: str, tenant_id: str) -> None:
    project = get_project(project_id)
    if project is None or project.get("tenant_id") != tenant_id:
        raise HTTPException(status_code=404, detail="project not found")


def _anchor_resolution_error_detail(exc: Exception) -> str:
    return str(exc)


@router.post("/decision-records", status_code=201, response_model=DecisionRecordDetail)
def create_decision_record_route(
    req: DecisionRecordCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    if req.project_id is not None:
        _require_owned_project(req.project_id, ctx.tenant_id)

    try:
        return store.create_decision_record(
            tenant_id=ctx.tenant_id,
            author_id=ctx.user_id,
            question=req.question,
            decision=req.decision,
            rationale=req.rationale,
            project_id=req.project_id,
            source_kind=req.source_kind,
            source_ref=req.source_ref,
            drafted_by_model=req.drafted_by_model,
            anchors=[a.model_dump() for a in req.anchors],
        )
    except (store.AdmissibilityError, store.MissingSourceRefError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except (
        UnknownDocumentError,
        UnknownStandardError,
        NoCurrentEditionError,
        store.UnresolvedClauseError,
    ) as exc:
        raise HTTPException(status_code=422, detail=_anchor_resolution_error_detail(exc))


@router.get("/decision-records/{decision_id}", response_model=DecisionRecordDetail)
def get_decision_record_route(
    decision_id: str, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    result = store.get_decision_record(ctx.tenant_id, decision_id, ctx.user_id)
    if result is None:
        raise HTTPException(status_code=404, detail="decision record not found")
    return result


@router.get("/decision-records", response_model=list[DecisionRecordSummary])
def list_decision_records_route(
    project_id: str | None = Query(default=None),
    document_id: str | None = Query(default=None),
    clause_ref: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: RequestContext = Depends(get_request_context),
) -> list[dict]:
    if clause_ref is not None and document_id is None:
        raise HTTPException(
            status_code=422, detail="clause_ref requires document_id (a clause alone is ambiguous)"
        )
    if project_id is not None:
        _require_owned_project(project_id, ctx.tenant_id)
    return store.list_decision_records(
        ctx.tenant_id, ctx.user_id,
        project_id=project_id, document_id=document_id, clause_ref=clause_ref,
        limit=limit, offset=offset,
    )


@router.patch("/decision-records/{decision_id}", response_model=DecisionRecordDetail)
def update_decision_record_route(
    decision_id: str, req: DecisionRecordUpdate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    try:
        updated = store.update_decision_record_content(
            decision_id, ctx.tenant_id, ctx.user_id,
            question=req.question, decision=req.decision, rationale=req.rationale,
        )
    except store.DecisionRecordNotFoundError:
        raise HTTPException(status_code=404, detail="decision record not found")
    except store.DecisionRecordAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    # PATCH's own response has no anchors join (nothing about anchors
    # changed) -- fetch the full detail shape for a consistent response body.
    full = store.get_decision_record(ctx.tenant_id, decision_id, ctx.user_id)
    return full if full is not None else updated
