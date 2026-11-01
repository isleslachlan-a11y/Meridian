"""GET /conversations, GET /conversations/{conversation_id}, and PATCH
/conversations/{conversation_id}/visibility -- Prompt 33 Phase 3, extended by
Conversation ownership and visibility Phase 4.

Distinct from routers/conversations.py (Prompt 29 flat-JSON project-scoped
messages at /projects/{id}/messages) -- different URL space, different
storage backend, different ownership model (tenant vs. project).

Ownership/visibility is always enforced in SQL inside pg_store.py's own
functions (tenant_id AND the three-way owner/grandfathered/tenant-visible
rule), so a cross-tenant read or a non-visible-to-this-caller read is
structurally impossible here, not just application-checked in this router.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.app import pg_store
from backend.app.context import RequestContext, get_request_context

router = APIRouter(prefix="/conversations", tags=["conversations-pg"])


# ── Response models ────────────────────────────────────────────────────────────


class ConversationSummary(BaseModel):
    id: str
    title: str
    primary_standard: str | None
    # Workspace project reconciliation (Phase 3) -- read here for the first
    # time on this router (pg_store.list_conversations() has always
    # returned it; this model previously just dropped it silently).
    project_id: str | None
    # Conversation ownership and visibility (Phase 4).
    created_by: str | None
    visibility: Literal["private", "tenant"]
    # Whether THIS caller may write to / change the visibility of this
    # thread -- mirrors pg_store.assert_conversation_owner()'s own
    # permission rule (True for the real owner, and for a grandfathered
    # created_by-IS-NULL row any tenant member may act on).
    is_owner: bool
    # Both None for a thread with no recorded author -- never a fabricated
    # fallback. See pg_store._attach_author_info().
    author_display_name: str | None
    author_initials: str | None
    created_at: datetime
    updated_at: datetime


class MessageRecord(BaseModel):
    id: str
    role: str
    content: str
    payload: dict
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[MessageRecord]


class VisibilityUpdate(BaseModel):
    visibility: Literal["private", "tenant"]


# ── Endpoints ──────────────────────────────────────────────────────────────────


@router.get("", response_model=list[ConversationSummary])
def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: RequestContext = Depends(get_request_context),
) -> list[dict]:
    """List conversations visible to the authenticated caller, newest-first.

    Conversation ownership and visibility (Phase 4): this is no longer
    "every conversation in the tenant" -- it is the caller's own threads
    (any visibility) plus every tenant-visible thread from other owners
    plus any grandfathered (created_by IS NULL) thread. See
    pg_store.list_conversations()'s own docstring for the exact rule.

    Results are ordered by updated_at DESC (bumped on every new message by the
    database trigger).  Use limit/offset for simple pagination.
    """
    return pg_store.list_conversations(
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        limit=limit,
        offset=offset,
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: str,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    """Fetch a single conversation with all messages in chronological order.

    Returns 404 for an unknown ID, a cross-tenant ID, AND a same-tenant
    private conversation belonging to a different owner (Phase 4 closed
    this last case -- previously any tenant member could read any
    conversation via this endpoint) -- none of the three is distinguished
    from another, so a caller can't infer a private UUID's existence.
    """
    conv = pg_store.get_conversation_with_messages(
        conversation_id=conversation_id,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
    )
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@router.patch("/{conversation_id}/visibility", response_model=ConversationSummary)
def update_conversation_visibility(
    conversation_id: str,
    req: VisibilityUpdate,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    """Owner-only. Changes visibility alone -- never touches project
    attachment ("attaching a private thread to a project does not change
    its visibility" is this feature's own explicit rule, so there is no
    project_id parameter here to conflate the two actions).
    """
    try:
        return pg_store.set_conversation_visibility(
            conversation_id=conversation_id,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            visibility=req.visibility,
        )
    except pg_store.ConversationNotFoundError:
        raise HTTPException(status_code=404, detail="conversation not found")
    except pg_store.ConversationAccessError:
        raise HTTPException(
            status_code=403,
            detail="only the conversation's owner can change its visibility",
        )
