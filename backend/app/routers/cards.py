"""POST /cards/{kind}/{card_id}/transition, GET /cards/{kind}/{card_id}/transitions,
GET /review-queue -- Promotion gate (Phase 3).

Thin: every real decision (capabilities, same-card separation, note
requirements, the status machine itself) is made by card_gate.transition()
-- this router's only job is authenticating the caller, hardcoding
actor_kind='user' (a client can NEVER claim to be the 'system' actor -- see
below), and mapping card_gate's exception hierarchy onto HTTP status codes.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

import card_gate
from backend.app import decision_record_store
from backend.app.context import RequestContext, get_request_context

router = APIRouter(tags=["cards"])


class CardTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to_status: str
    note: str | None = None
    # Required for, and only for, to_status='superseded' -- card_gate.py
    # itself enforces this; the 422 either way comes from there.
    successor_card_id: str | None = None


class TransitionHistoryItem(BaseModel):
    id: str
    tenant_id: str
    card_kind: str
    card_id: str
    from_status: str
    to_status: str
    actor_kind: str
    actor_id: str | None
    note: str | None
    created_at: datetime


def _map_card_gate_error(exc: card_gate.CardGateError) -> HTTPException:
    """One place mapping every card_gate exception to an HTTP status --
    never duplicated per route. 404 for "doesn't exist", 403 for "exists but
    you may not do this", 422 for every other value/rule violation."""
    if isinstance(exc, card_gate.CardNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (card_gate.InsufficientCapabilityError, card_gate.SameCardSeparationError)):
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


@router.post("/cards/{kind}/{card_id}/transition")
def transition_card_route(
    kind: str,
    card_id: str,
    req: CardTransitionRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    """actor_kind is ALWAYS 'user' here, hardcoded, never read from the
    request body -- accepting a client-supplied actor_kind would let any
    authenticated caller claim to be the 'system' actor and skip every
    capability check card_gate.py enforces for that edge
    (canonical -> needs_review). The only real 'system' actor today would
    be a future decay prompt's own service-role-driven process calling
    card_gate.transition() directly in-process, never through this HTTP
    endpoint.
    """
    try:
        return card_gate.transition(
            kind,
            card_id,
            req.to_status,
            tenant_id=ctx.tenant_id,
            actor_kind="user",
            actor_user_id=ctx.user_id,
            note=req.note,
            successor_card_id=req.successor_card_id,
        )
    except card_gate.CardGateError as exc:
        raise _map_card_gate_error(exc)


@router.get("/cards/{kind}/{card_id}/transitions", response_model=list[TransitionHistoryItem])
def get_card_transition_history_route(
    kind: str, card_id: str, ctx: RequestContext = Depends(get_request_context)
) -> list[dict]:
    try:
        return card_gate.get_transition_history(kind, card_id, ctx.tenant_id)
    except card_gate.CardGateError as exc:
        raise _map_card_gate_error(exc)


@router.get("/review-queue")
def get_review_queue_route(ctx: RequestContext = Depends(get_request_context)) -> list[dict]:
    """The caller's own actionable decision_records -- see
    decision_record_store.list_review_queue()'s own docstring for exactly
    which statuses that means for a given capability combination. Returns
    [] for a caller with neither can_review nor can_approve; never an error
    -- "nothing for you to act on right now" is a normal state, not a
    permission failure."""
    return decision_record_store.list_review_queue(ctx.tenant_id, ctx.user_id)
