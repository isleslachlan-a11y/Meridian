"""Postgres conversation + message persistence (Prompt 33 Phase 2).

One short-lived psycopg2 connection per call -- same pattern as entitlements.py
(keyword args so the password is never URL-encoded; sslmode=require enforced).

Public surface:

  assert_conversation_owner(conversation_id, tenant_id) -> None
      Called BEFORE streaming starts in the /query route handler so a cross-
      tenant conversation_id can fail with HTTP 403/404 while the response is
      still uncommitted.  Raises ConversationNotFoundError or
      ConversationAccessError.  Any Postgres connectivity failure propagates
      as-is and becomes HTTP 500 (same behaviour as entitlements.py).

  persist_query(tenant_id, conversation_id, title,
                user_content, assistant_content, payload) -> str
      Called AFTER streaming ends, from dual_logging.log_completed_query().
      Creates a new conversation row if conversation_id is None, then inserts
      the user message followed by the assistant message in a single
      transaction.  The AFTER INSERT trigger on public.messages bumps
      conversations.updated_at automatically for both inserts.
      Returns the conversation_id (str UUID).
      Callers MUST wrap this in try/except -- a Postgres failure here must
      never surface to the client (streaming already ended).

  check_persistence_path() -> None
      Silent failure audit Phase 3: boot-time proof that the write path
      persist_query() actually depends on -- public.conversations,
      public.messages, the messages_bump_conversation trigger, and this
      role's INSERT grants on both tables -- is genuinely usable, not just
      that a connection can be opened. Complements db.py's check_connection()
      (a bare SELECT 1, proving connectivity/auth/pooler routing only; see
      that function's own docstring). Call this from backend/app/main.py's
      lifespan(), right after check_connection(). Raises uncaught on any
      real failure -- same "halt at boot" behaviour as check_connection().
"""
from __future__ import annotations

import sys

import psycopg2.extras

from db import get_connection


class ConversationNotFoundError(Exception):
    """conversation_id has no row in public.conversations."""


class ConversationAccessError(Exception):
    """conversation_id exists but belongs to a different tenant."""


def assert_conversation_owner(conversation_id: str, tenant_id: str) -> None:
    """Verify conversation_id exists and belongs to tenant_id.

    Called before streaming starts so HTTP 403/404 can still be returned.
    Raises ConversationNotFoundError or ConversationAccessError (both loud).
    Postgres connectivity errors propagate unchanged (caller gets HTTP 500).
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT tenant_id FROM public.conversations WHERE id = %s",
                (conversation_id,),
            )
            row = cur.fetchone()
    finally:
        conn.close()

    if row is None:
        raise ConversationNotFoundError(
            f"conversation_id {conversation_id!r} not found"
        )
    if str(row["tenant_id"]) != str(tenant_id):
        raise ConversationAccessError(
            f"conversation_id {conversation_id!r} belongs to a different tenant"
        )


def list_conversations(
    tenant_id: str,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Return conversation summaries for the tenant, newest-first.

    Each dict has keys: id (str), title, primary_standard (str|None),
    project_id (str|None), created_at (datetime), updated_at (datetime).
    project_id (Workspace project reconciliation, Phase 3) is null for
    every conversation today -- nothing sets it yet (Phase 4's job); reading
    it now is what lets the sidebar group by project ahead of anything
    actually populating it.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, project_id::text, created_at, updated_at
                  FROM public.conversations
                 WHERE tenant_id = %s
                 ORDER BY updated_at DESC
                 LIMIT %s OFFSET %s
                """,
                (tenant_id, limit, offset),
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def list_conversations_by_project(tenant_id: str, project_id: str) -> list[dict]:
    """Same shape as list_conversations(), scoped to one project -- for the
    project page. Scoped by BOTH tenant_id and project_id, not project_id
    alone -- project_id is a plain nullable FK, not itself a tenant
    boundary."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, project_id::text, created_at, updated_at
                  FROM public.conversations
                 WHERE tenant_id = %s AND project_id = %s
                 ORDER BY updated_at DESC
                """,
                (tenant_id, project_id),
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_conversation_with_messages(
    conversation_id: str,
    tenant_id: str,
) -> dict | None:
    """Return a conversation + its messages, or None if not found / wrong tenant.

    Ownership is enforced in SQL (WHERE id = ? AND tenant_id = ?) so a wrong-
    tenant lookup is indistinguishable from a missing conversation -- callers
    raise 404 in both cases, never 403, to avoid leaking UUID existence.

    The returned dict has conversation fields plus:
      messages: list[dict]  -- chronological (created_at ASC); each dict has
                               id (str), role, content, payload (dict), created_at
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, project_id::text, created_at, updated_at
                  FROM public.conversations
                 WHERE id = %s AND tenant_id = %s
                """,
                (conversation_id, tenant_id),
            )
            row = cur.fetchone()
            if row is None:
                return None
            conv = dict(row)

            cur.execute(
                """
                SELECT id::text, role, content, payload, created_at
                  FROM public.messages
                 WHERE conversation_id = %s
                 ORDER BY created_at ASC
                """,
                (conversation_id,),
            )
            conv["messages"] = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return conv


def persist_query(
    tenant_id: str,
    conversation_id: str | None,
    title: str,
    user_content: str,
    assistant_content: str,
    payload: dict,
    project_id: str | None = None,
) -> str:
    """Create or reuse a conversation, then append both messages.

    If conversation_id is None, inserts a new conversations row (title is
    the first 120 chars of user_content, matching the flat-JSON store's
    convention in conversations_store.py). project_id (Workspace project
    reconciliation) is only ever used on the CREATE path, same "set at
    insert" posture as calc_chains.project_id -- an existing conversation's
    project association is never changed by this function. No caller passes
    a real value yet (Phase 3 adds the column and the read side only;
    threading a real project_id through the /query request flow is Phase 4).

    If conversation_id is provided, ownership was already verified by
    assert_conversation_owner() upfront -- no second ownership check here
    to avoid a redundant round-trip.

    Both messages are inserted in a single psycopg2 connection/transaction:
    user message first (chronological), then assistant message with payload.
    The trigger bumps conversations.updated_at on each INSERT automatically.

    Returns the conversation_id (str UUID).  Raises on any Postgres error --
    callers in dual_logging must wrap in try/except.
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if conversation_id is None:
                cur.execute(
                    """
                    INSERT INTO public.conversations (tenant_id, title, project_id)
                    VALUES (%s, %s, %s)
                    RETURNING id::text
                    """,
                    (tenant_id, title[:120], project_id),
                )
                conversation_id = cur.fetchone()[0]

            # User message (empty payload by schema convention)
            cur.execute(
                """
                INSERT INTO public.messages (conversation_id, role, content)
                VALUES (%s, 'user', %s)
                """,
                (conversation_id, user_content),
            )

            # Assistant message with full structured payload
            cur.execute(
                """
                INSERT INTO public.messages (conversation_id, role, content, payload)
                VALUES (%s, 'assistant', %s, %s)
                """,
                (conversation_id, assistant_content, psycopg2.extras.Json(payload)),
            )

        conn.commit()
    finally:
        conn.close()

    return conversation_id


def check_persistence_path() -> None:
    """Prove the write path persist_query() depends on is actually usable --
    table existence, column shapes, this role's INSERT grants, the
    messages_bump_conversation trigger, and the tenant_id FK -- not merely
    that a connection can be opened (db.py's check_connection() already
    proves that, with a bare SELECT 1 that never touches these tables).

    Runs the exact same three-INSERT shape persist_query() uses, against a
    real tenant_id (any one row from public.tenants), inside a
    ROLLBACK-only transaction -- so it exercises the trigger for real (a
    broken trigger function raises synchronously, inside the same INSERT
    statement that fires it, and that exception propagates here same as
    any other) while leaving zero trace in the real tables.

    If public.tenants has no rows at all -- a genuinely fresh install with
    no tenant onboarded yet -- there is nothing to test against and that is
    not a broken persistence path, so this logs and returns rather than
    raising. Any other failure (missing table, missing/broken trigger,
    insufficient grant, schema drift) raises uncaught -- same "halt at
    boot, not at the first real request" behaviour as check_connection().
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT tenant_id FROM public.tenants LIMIT 1")
            row = cur.fetchone()
            if row is None:
                print(
                    "[pg_store] persistence path check skipped -- "
                    "public.tenants has no rows yet",
                    file=sys.stderr,
                )
                return
            tenant_id = row[0]

            cur.execute(
                """
                INSERT INTO public.conversations (tenant_id, title)
                VALUES (%s, %s)
                RETURNING id
                """,
                (tenant_id, "__meridian_boot_check__"),
            )
            conversation_id = cur.fetchone()[0]

            cur.execute(
                """
                INSERT INTO public.messages (conversation_id, role, content)
                VALUES (%s, 'user', %s)
                """,
                (conversation_id, "boot check"),
            )
            cur.execute(
                """
                INSERT INTO public.messages (conversation_id, role, content, payload)
                VALUES (%s, 'assistant', %s, %s)
                """,
                (conversation_id, "boot check", psycopg2.extras.Json({"boot_check": True})),
            )
    finally:
        # Always rollback, never commit -- this function's entire point is
        # to prove the write path works without ever actually writing.
        conn.rollback()
        conn.close()
    print("[pg_store] persistence path check passed", file=sys.stderr)
