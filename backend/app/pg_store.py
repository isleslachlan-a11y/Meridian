"""Postgres conversation + message persistence (Prompt 33 Phase 2).

One short-lived psycopg2 connection per call -- same pattern as entitlements.py
(keyword args so the password is never URL-encoded; sslmode=require enforced).

Public surface:

  assert_conversation_owner(conversation_id, tenant_id, user_id) -> None
      Called BEFORE streaming starts in the /query route handler so a cross-
      tenant OR non-owner conversation_id can fail with HTTP 403/404 while
      the response is still uncommitted. As of Conversation ownership and
      visibility (Phase 3), checks real ownership (created_by = user_id, or
      created_by IS NULL for a grandfathered row) -- not just tenant
      membership, which is all this function checked from Prompt 33 through
      Phase 2 of that later prompt, despite its name. Raises
      ConversationNotFoundError or ConversationAccessError.  Any Postgres
      connectivity failure propagates as-is and becomes HTTP 500 (same
      behaviour as entitlements.py).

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

  list_conversations(tenant_id, user_id, limit, offset) -> list[dict]
  list_conversations_by_project(tenant_id, project_id, user_id) -> list[dict]
  get_conversation_with_messages(conversation_id, tenant_id, user_id) -> dict | None
      Conversation ownership and visibility (Phase 4): all three now take
      user_id and apply the same three-way visibility rule as
      0017_conversations_visibility.sql's own RLS SELECT policies (owner,
      grandfathered null-created_by, or tenant-visible) at the application
      layer -- RLS itself is bypassed by this module's service-role
      connection, so this is what actually gates the real request path.
      get_conversation_with_messages() closes what was, before this phase,
      a genuinely open read path (tenant_id-only scoping let any tenant
      member read any conversation regardless of visibility). Every
      returned row also gains is_owner/author_display_name/author_initials
      -- see _attach_author_info().

  set_conversation_visibility(conversation_id, tenant_id, user_id, visibility) -> dict
      Owner-only (same permission rule as assert_conversation_owner()).
      Raises ConversationNotFoundError/ConversationAccessError identically;
      raises ValueError for any visibility value other than 'private' or
      'tenant'.
"""
from __future__ import annotations

import sys

import psycopg2.extras

from backend.app.profile_store import compute_initials, get_display_names
from db import get_connection


class ConversationNotFoundError(Exception):
    """conversation_id has no row in public.conversations."""


class ConversationAccessError(Exception):
    """conversation_id exists but belongs to a different tenant."""


def assert_conversation_owner(conversation_id: str, tenant_id: str, user_id: str) -> None:
    """Verify conversation_id exists, belongs to tenant_id, AND that the
    caller (user_id) either created it or it is tenant-owned (created_by
    IS NULL -- a grandfathered, pre-attribution row -- see
    0016_conversations_ownership.sql). Tenant membership alone is no longer
    sufficient (Conversation ownership and visibility, Phase 3) -- this is
    the one sanctioned behaviour change on a currently-open path: this
    function's name has claimed to check ownership since it was written,
    but only ever checked tenant membership until now. Confirmed via a full
    caller audit before this change: routers/query.py's POST /query handler
    is the ONLY real call site in this codebase.

    This applies to every conversation regardless of visibility -- a
    tenant-visible thread being read-only to non-owners requires this write
    gate to tighten, not merely a new read gate added beside the old,
    fully-open one.

    Called before streaming starts so HTTP 403/404 can still be returned.
    Raises ConversationNotFoundError (no such conversation) or
    ConversationAccessError (wrong tenant, OR right tenant but caller is
    neither the owner nor the row is tenant-owned) -- both loud, both the
    same two exception types as before; the caller's existing 404/403
    mapping needs no change for either failure mode.
    Postgres connectivity errors propagate unchanged (caller gets HTTP 500).
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT tenant_id, created_by FROM public.conversations WHERE id = %s",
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
    created_by = row["created_by"]
    if created_by is not None and str(created_by) != str(user_id):
        raise ConversationAccessError(
            f"conversation_id {conversation_id!r} is owned by a different user -- "
            f"tenant membership alone is not sufficient to write to it."
        )


def _attach_author_info(rows: list[dict], user_id: str) -> list[dict]:
    """Mutate each row in place (each already carries a created_by (str|None)
    key from its own SELECT) to add the three fields every read path of
    Conversation ownership and visibility (Phase 4) needs:

      is_owner            -- whether user_id may write to / change the
                              visibility of this row: True when
                              created_by is NULL (a grandfathered,
                              pre-attribution row any tenant member may
                              act on) or created_by == user_id. Mirrors
                              assert_conversation_owner()'s own permission
                              rule exactly -- the read-side "can I write to
                              this" signal and the write gate must never
                              drift apart.
      author_display_name -- resolved via profile_store.get_display_names()
                              from auth.users.raw_user_meta_data; None for a
                              row with no recorded author. Never a
                              fabricated fallback (e.g. derived from email)
                              -- "threads with no recorded author display as
                              unattributed" is this feature's own explicit
                              rule.
      author_initials     -- profile_store.compute_initials() of the above;
                              None under the same condition.

    One batched get_display_names() call for every distinct created_by in
    the row set, not one call per row.
    """
    distinct_ids = sorted({r["created_by"] for r in rows if r["created_by"] is not None})
    names = get_display_names(distinct_ids) if distinct_ids else {}
    for r in rows:
        created_by = r["created_by"]
        r["is_owner"] = created_by is None or str(created_by) == str(user_id)
        display_name = names.get(created_by) if created_by is not None else None
        r["author_display_name"] = display_name
        r["author_initials"] = compute_initials(display_name)
    return rows


def list_conversations(
    tenant_id: str,
    user_id: str,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Return conversation summaries visible to user_id within tenant_id,
    newest-first.

    Conversation ownership and visibility (Phase 4): the WHERE clause now
    applies the same three-way visibility rule as
    0017_conversations_visibility.sql's own conversations_visibility_select
    RLS policy (RLS itself is defense-in-depth only -- this application-
    layer copy is what actually gates the real request path, since this
    module's connection uses the service-role, which bypasses RLS
    entirely) -- a row is returned when user_id owns it (created_by =
    user_id), it is a grandfathered pre-attribution row (created_by IS
    NULL), or it is explicitly tenant-visible (visibility = 'tenant').
    Previously this scoped by tenant_id alone, matching the era before
    ownership/visibility existed as concepts at all.

    Each dict has keys: id (str), title, primary_standard (str|None),
    project_id (str|None), created_by (str|None), visibility
    ('private'|'tenant'), is_owner (bool), author_display_name (str|None),
    author_initials (str|None), created_at (datetime), updated_at
    (datetime). project_id (Workspace project reconciliation, Phase 3) is
    null for every conversation today -- nothing sets it yet (Phase 4's
    job); reading it now is what lets the sidebar group by project ahead of
    anything actually populating it.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, project_id::text,
                       created_by::text, visibility, created_at, updated_at
                  FROM public.conversations
                 WHERE tenant_id = %s
                   AND (created_by = %s OR created_by IS NULL OR visibility = 'tenant')
                 ORDER BY updated_at DESC
                 LIMIT %s OFFSET %s
                """,
                (tenant_id, user_id, limit, offset),
            )
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return _attach_author_info(rows, user_id)


def list_conversations_by_project(tenant_id: str, project_id: str, user_id: str) -> list[dict]:
    """Same shape as list_conversations(), scoped to one project -- for the
    project page. Scoped by BOTH tenant_id and project_id, not project_id
    alone -- project_id is a plain nullable FK, not itself a tenant
    boundary.

    No additional visibility filter is applied here -- persist_query()'s
    own CREATE-path rule makes every project-attached conversation
    visibility='tenant' unconditionally (a private thread can never carry a
    project_id in the first place), so every row already belongs to this
    tenant-wide surface. user_id is used only to compute is_owner/author
    fields via _attach_author_info(), matching list_conversations()'s
    shape for ProjectHistoryPanel.tsx's consumption.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, project_id::text,
                       created_by::text, visibility, created_at, updated_at
                  FROM public.conversations
                 WHERE tenant_id = %s AND project_id = %s
                 ORDER BY updated_at DESC
                """,
                (tenant_id, project_id),
            )
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return _attach_author_info(rows, user_id)


def get_conversation_with_messages(
    conversation_id: str,
    tenant_id: str,
    user_id: str,
) -> dict | None:
    """Return a conversation + its messages, or None if not found / wrong
    tenant / not visible to user_id.

    Conversation ownership and visibility (Phase 4): the WHERE clause now
    ALSO enforces the three-way visibility rule (owner, grandfathered
    null-created_by, or tenant-visible), not just tenant_id -- this closes
    a real open read path. Before this change, GET /conversations/{id}
    scoped by tenant_id alone, so any tenant member could read ANY
    conversation's full message content regardless of visibility, the
    moment ownership/visibility existed as concepts at all -- 'tenant-
    visible threads are read-only to non-owners' presupposes non-owners can
    read them; it does not mean everyone can read everything. A row
    invisible to user_id is indistinguishable from a missing row here (both
    return None -> the route's existing 404), same not-leaking-UUID-
    existence posture the original docstring already established for the
    cross-tenant case.

    The returned dict has conversation fields (including created_by,
    visibility, is_owner, author_display_name, author_initials -- see
    _attach_author_info()) plus:
      messages: list[dict]  -- chronological (created_at ASC); each dict has
                               id (str), role, content, payload (dict), created_at
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, title, primary_standard, project_id::text,
                       created_by::text, visibility, created_at, updated_at
                  FROM public.conversations
                 WHERE id = %s AND tenant_id = %s
                   AND (created_by = %s OR created_by IS NULL OR visibility = 'tenant')
                """,
                (conversation_id, tenant_id, user_id),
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

    return _attach_author_info([conv], user_id)[0]


def set_conversation_visibility(
    conversation_id: str,
    tenant_id: str,
    user_id: str,
    visibility: str,
) -> dict:
    """Owner-only visibility change (Conversation ownership and visibility,
    Phase 4 -- 'Only the owner changes visibility').

    Reuses assert_conversation_owner()'s exact permission rule (created_by
    = user_id, OR created_by IS NULL for a grandfathered row any tenant
    member may act on) rather than re-deriving it, so the write gate and
    the visibility gate can never independently drift apart. Raises
    ConversationNotFoundError / ConversationAccessError under the same
    conditions as that function -- callers map both to 404/403 identically.

    visibility must be exactly 'private' or 'tenant'; anything else raises
    ValueError, no coercion -- same "no silent fallback" posture as
    profile_store.set_user_discipline()'s own enum validation. There is no
    parameter to also change project_id here -- attaching/detaching a
    project is a separate action that must never implicitly change
    visibility, per this feature's own explicit rule ("Attaching a private
    thread to a project does not change its visibility").

    Returns the updated conversation dict, same shape as
    get_conversation_with_messages() minus "messages".
    """
    if visibility not in ("private", "tenant"):
        raise ValueError(
            f"Unrecognised visibility {visibility!r}. Valid values: 'private', 'tenant'."
        )

    assert_conversation_owner(conversation_id, tenant_id, user_id)

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                UPDATE public.conversations
                   SET visibility = %s
                 WHERE id = %s
             RETURNING id::text, title, primary_standard, project_id::text,
                       created_by::text, visibility, created_at, updated_at
                """,
                (visibility, conversation_id),
            )
            row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()

    return _attach_author_info([dict(row)], user_id)[0]


def persist_query(
    tenant_id: str,
    conversation_id: str | None,
    title: str,
    user_content: str,
    assistant_content: str,
    payload: dict,
    project_id: str | None = None,
    created_by: str | None = None,
) -> str:
    """Create or reuse a conversation, then append both messages.

    If conversation_id is None, inserts a new conversations row (title is
    the first 120 chars of user_content, matching the flat-JSON store's
    convention in conversations_store.py). project_id (Workspace project
    reconciliation) and created_by (Conversation ownership and visibility)
    are both only ever used on the CREATE path, same "set at insert"
    posture as calc_chains.project_id -- an existing conversation's project
    association or owner is never changed by this function.

    created_by is ctx.user_id, threaded from routers/query.py. It is
    REQUIRED for a genuinely new conversation -- the
    conversations_created_by_guard trigger (0016_conversations_ownership.sql)
    rejects an INSERT with created_by IS NULL, structurally, regardless of
    what this function itself does or doesn't validate. Passing None here
    for a new conversation is a caller bug that surfaces as a loud
    CheckViolation-equivalent RaiseException from Postgres, not a silently
    accepted null owner.

    visibility (Conversation ownership and visibility, Phase 2) is computed
    HERE, server-side, from project_id alone -- 'tenant' when a project is
    attached, 'private' otherwise -- never accepted as a parameter, and
    never taken from the client. There is deliberately no way to call this
    function with an explicit visibility override; the project-attachment
    rule is the only rule, applied at the one place a new conversation is
    ever created.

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
                visibility = "tenant" if project_id else "private"
                cur.execute(
                    """
                    INSERT INTO public.conversations (tenant_id, title, project_id, created_by, visibility)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id::text
                    """,
                    (tenant_id, title[:120], project_id, created_by, visibility),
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
    real tenant_id (any one row from public.tenants) and a real user_id (any
    one member of that tenant, from public.app_users), inside a
    ROLLBACK-only transaction -- so it exercises the conversations_created_by_
    guard trigger (0016_conversations_ownership.sql) and the visibility
    CHECK constraint (0017_conversations_visibility.sql) for real, the same
    way it already exercises messages_bump_conversation, not merely that a
    connection can be opened. A broken trigger/constraint/grant raises
    synchronously, inside the same INSERT statement that fires it, and that
    exception propagates here same as any other.

    Conversation ownership and visibility (Phase 4): this INSERT gained
    created_by/visibility columns the same day persist_query()'s own did --
    found live, at boot, the first time this function ran after that
    migration landed (0016's trigger correctly rejected the old two-column
    INSERT shape here, since created_by IS NULL is never a valid INSERT
    target). Fixed by reproducing persist_query()'s real CREATE-path shape
    exactly: project_id=NULL, a real created_by, visibility='private'
    (matching persist_query()'s own "no project_id -> private" rule).

    If public.tenants has no rows at all, OR the chosen tenant has no
    public.app_users member to attribute the boot-check conversation to --
    both genuinely fresh-install states, not a broken persistence path --
    this logs and returns rather than raising. Any other failure (missing
    table, missing/broken trigger, insufficient grant, schema drift) raises
    uncaught -- same "halt at boot, not at the first real request"
    behaviour as check_connection().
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
                "SELECT user_id FROM public.app_users WHERE tenant_id = %s LIMIT 1",
                (tenant_id,),
            )
            user_row = cur.fetchone()
            if user_row is None:
                print(
                    "[pg_store] persistence path check skipped -- "
                    "chosen tenant has no public.app_users member to "
                    "attribute the boot-check conversation to",
                    file=sys.stderr,
                )
                return
            created_by = user_row[0]

            cur.execute(
                """
                INSERT INTO public.conversations
                    (tenant_id, title, project_id, created_by, visibility)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (tenant_id, "__meridian_boot_check__", None, created_by, "private"),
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
