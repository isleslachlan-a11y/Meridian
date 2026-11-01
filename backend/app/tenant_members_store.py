"""Tenant member capability management -- Promotion gate, Phase 4.

Phase 0 of this feature found no admin portal and no "list tenant members"
endpoint anywhere in this codebase -- this module and its router are the
first tenant-scoped member-management surface here. Deliberately separate
from entitlements.py (that module resolves corpus/binding entitlement, a
different concern -- same "one concern per module" split precedent.py/
knowledge_hub_store.py etc. already established throughout this codebase).

Public surface:

  list_tenant_members(tenant_id) -> list[dict]
      Every public.app_users row for this tenant, with display_name/initials
      batch-resolved via profile_store (never fabricated -- a member with no
      full_name/name set shows as unattributed, same convention
      pg_store._attach_author_info() already established).

  set_member_capabilities(tenant_id, user_id, *, can_review=None, can_approve=None) -> dict
      Updates only the capability fields that are not None -- a caller
      passing only can_review leaves can_approve untouched. Raises
      MemberNotFoundError if user_id is not a member of tenant_id (never
      silently no-ops, never allows setting capabilities on a user outside
      the caller's own tenant).
"""

from __future__ import annotations

import psycopg2.extras

from backend.app.profile_store import compute_initials, get_display_names
from db import get_connection

_MEMBER_COLUMNS = "user_id::text, tenant_id::text, role, can_review, can_approve, created_at"


class MemberNotFoundError(Exception):
    """user_id has no public.app_users row for this tenant."""


def _attach_names(rows: list[dict]) -> list[dict]:
    user_ids = [r["user_id"] for r in rows]
    names = get_display_names(user_ids) if user_ids else {}
    for r in rows:
        display_name = names.get(r["user_id"])
        r["display_name"] = display_name
        r["initials"] = compute_initials(display_name)
    return rows


def list_tenant_members(tenant_id: str) -> list[dict]:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_MEMBER_COLUMNS} FROM public.app_users "
                f"WHERE tenant_id = %s ORDER BY created_at ASC",
                (tenant_id,),
            )
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    return _attach_names(rows)


def set_member_capabilities(
    tenant_id: str,
    user_id: str,
    *,
    can_review: bool | None = None,
    can_approve: bool | None = None,
) -> dict:
    updates: dict[str, bool] = {}
    if can_review is not None:
        updates["can_review"] = can_review
    if can_approve is not None:
        updates["can_approve"] = can_approve

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            if updates:
                set_clause = ", ".join(f"{k} = %s" for k in updates)
                cur.execute(
                    f"UPDATE public.app_users SET {set_clause} "
                    f"WHERE user_id = %s AND tenant_id = %s RETURNING {_MEMBER_COLUMNS}",
                    (*updates.values(), user_id, tenant_id),
                )
                row = cur.fetchone()
                if row is None:
                    raise MemberNotFoundError(
                        f"user_id {user_id!r} is not a member of tenant {tenant_id!r}."
                    )
                conn.commit()
            else:
                cur.execute(
                    f"SELECT {_MEMBER_COLUMNS} FROM public.app_users "
                    f"WHERE user_id = %s AND tenant_id = %s",
                    (user_id, tenant_id),
                )
                row = cur.fetchone()
                if row is None:
                    raise MemberNotFoundError(
                        f"user_id {user_id!r} is not a member of tenant {tenant_id!r}."
                    )
            result = dict(row)
    finally:
        conn.close()

    return _attach_names([result])[0]
