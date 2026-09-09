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
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras


class ConversationNotFoundError(Exception):
    """conversation_id has no row in public.conversations."""


class ConversationAccessError(Exception):
    """conversation_id exists but belongs to a different tenant."""


def _connect():
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    db_host = "db." + urlparse(supabase_url).hostname
    return psycopg2.connect(
        host=db_host,
        port=5432,
        dbname="postgres",
        user="postgres",
        password=os.environ["SUPABASE_DATABASE_PASSWORD"],
        connect_timeout=5,
        sslmode="require",
    )


def assert_conversation_owner(conversation_id: str, tenant_id: str) -> None:
    """Verify conversation_id exists and belongs to tenant_id.

    Called before streaming starts so HTTP 403/404 can still be returned.
    Raises ConversationNotFoundError or ConversationAccessError (both loud).
    Postgres connectivity errors propagate unchanged (caller gets HTTP 500).
    """
    conn = _connect()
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
    created_at (datetime), updated_at (datetime).
    """
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, created_at, updated_at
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
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, created_at, updated_at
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
) -> str:
    """Create or reuse a conversation, then append both messages.

    If conversation_id is None, inserts a new conversations row (title is
    the first 120 chars of user_content, matching the flat-JSON store's
    convention in conversations_store.py).

    If conversation_id is provided, ownership was already verified by
    assert_conversation_owner() upfront -- no second ownership check here
    to avoid a redundant round-trip.

    Both messages are inserted in a single psycopg2 connection/transaction:
    user message first (chronological), then assistant message with payload.
    The trigger bumps conversations.updated_at on each INSERT automatically.

    Returns the conversation_id (str UUID).  Raises on any Postgres error --
    callers in dual_logging must wrap in try/except.
    """
    conn = _connect()
    try:
        with conn.cursor() as cur:
            if conversation_id is None:
                cur.execute(
                    """
                    INSERT INTO public.conversations (tenant_id, title)
                    VALUES (%s, %s)
                    RETURNING id::text
                    """,
                    (tenant_id, title[:120]),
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
