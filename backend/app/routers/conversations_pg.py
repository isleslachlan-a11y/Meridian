"""GET /conversations and GET /conversations/{conversation_id} --
Prompt 33 Phase 3. Postgres-backed, tenant-scoped conversation reads.

Distinct from routers/conversations.py (Prompt 29 flat-JSON project-scoped
messages at /projects/{id}/messages) -- different URL space, different
storage backend, different ownership model (tenant vs. project).

Ownership is always enforced in SQL (WHERE tenant_id = ctx.tenant_id) so
cross-tenant reads are structurally impossible, not just application-checked.
"""

from __future__ import annotations

from datetime import datetime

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


# ── Endpoints ──────────────────────────────────────────────────────────────────


@router.get("", response_model=list[ConversationSummary])
def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: RequestContext = Depends(get_request_context),
) -> list[dict]:
    """List conversations for the authenticated tenant, newest-first.

    Results are ordered by updated_at DESC (bumped on every new message by the
    database trigger).  Use limit/offset for simple pagination.
    """
    return pg_store.list_conversations(
        tenant_id=ctx.tenant_id,
        limit=limit,
        offset=offset,
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: str,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    """Fetch a single conversation with all messages in chronological order.

    Returns 404 for both unknown IDs and cross-tenant IDs -- not revealing
    whether a UUID exists to callers from other tenants.
    """
    conv = pg_store.get_conversation_with_messages(
        conversation_id=conversation_id,
        tenant_id=ctx.tenant_id,
    )
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv
