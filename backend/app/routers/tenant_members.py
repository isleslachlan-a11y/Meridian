"""GET /me/tenant-members, PATCH /me/tenant-members/{user_id} -- Promotion
gate, Phase 4. Admin-only (ctx.role == 'admin'), same gate
SubmissionUploadForm.tsx's backend counterpart (document_intake.py's
POST /document-submissions) already uses for its own tenant-admin action --
matching this codebase's one existing precedent for a role-gated tenant
action rather than inventing a new gating convention.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from backend.app import tenant_members_store as store
from backend.app.context import RequestContext, get_request_context

router = APIRouter(tags=["tenant_members"])


class TenantMemberOut(BaseModel):
    user_id: str
    tenant_id: str
    role: str
    can_review: bool
    can_approve: bool
    display_name: str | None
    initials: str | None


class CapabilityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    can_review: bool | None = None
    can_approve: bool | None = None


def _require_admin(ctx: RequestContext) -> None:
    if ctx.role != "admin":
        raise HTTPException(status_code=403, detail="tenant admin role required")


@router.get("/me/tenant-members", response_model=list[TenantMemberOut])
def list_tenant_members_route(ctx: RequestContext = Depends(get_request_context)) -> list[dict]:
    _require_admin(ctx)
    return store.list_tenant_members(ctx.tenant_id)


@router.patch("/me/tenant-members/{user_id}", response_model=TenantMemberOut)
def set_tenant_member_capabilities_route(
    user_id: str, req: CapabilityUpdate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    _require_admin(ctx)
    try:
        return store.set_member_capabilities(
            ctx.tenant_id, user_id, can_review=req.can_review, can_approve=req.can_approve
        )
    except store.MemberNotFoundError:
        raise HTTPException(status_code=404, detail="tenant member not found")
