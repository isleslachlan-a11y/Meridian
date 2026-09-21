"""Postgres-backed Drawing Library data access (Drawing Library Phase B).

One short-lived connection per call, via backend/app/db.py's single
connection factory -- see that module's docstring for why every Postgres-
backed store in this codebase imports from it rather than constructing its
own connection. Tenant-axis only: every query is scoped by tenant_id and
this module has no concept of corpus_id/binding_mode/watermark at all --
see CLAUDE.md's Drawing Library prohibitions.

Public surface:

  search_drawings(tenant_id, q, tier, discipline, limit, offset) -> list[dict]
      Metadata search only (Postgres full-text over search_vec) -- no
      embedding/vector retrieval, ever (architectural invariant #3).

  get_drawing(drawing_id, tenant_id) -> dict | None
      Ownership enforced in SQL (WHERE id = ? AND tenant_id = ?), so a
      wrong-tenant lookup is indistinguishable from a missing row -- callers
      raise 404 in both cases, never 403, matching pg_store.py's
      get_conversation_with_messages() convention (avoids leaking UUID
      existence across tenants).
"""
from __future__ import annotations

import psycopg2.extras

from db import get_connection

_SELECT_COLUMNS = """
    id::text, tenant_id::text, tier, validation_status, discipline,
    drawing_no, revision, title, project, drawn_by, checked_by, approved_by,
    drawing_date, referenced_standards, superseded_edition, note, source_ref,
    created_at
"""


def search_drawings(
    tenant_id: str,
    q: str = "",
    tier: str | None = None,
    discipline: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Tenant-scoped metadata search. Ranked by ts_rank when q is given,
    otherwise newest-first. tier/discipline are expected to already be
    validated (Literal-typed) by the router before reaching here."""
    conditions = ["tenant_id = %(tenant_id)s"]
    params: dict = {"tenant_id": tenant_id, "limit": limit, "offset": offset}

    if tier:
        conditions.append("tier = %(tier)s")
        params["tier"] = tier
    if discipline:
        conditions.append("discipline = %(discipline)s")
        params["discipline"] = discipline

    order_clause = "ORDER BY created_at DESC"
    if q:
        conditions.append("search_vec @@ websearch_to_tsquery('english', %(q)s)")
        params["q"] = q
        order_clause = "ORDER BY ts_rank(search_vec, websearch_to_tsquery('english', %(q)s)) DESC"

    sql = f"""
        SELECT {_SELECT_COLUMNS}
          FROM public.drawings
         WHERE {' AND '.join(conditions)}
         {order_clause}
         LIMIT %(limit)s OFFSET %(offset)s
    """

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_drawing(drawing_id: str, tenant_id: str) -> dict | None:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                  FROM public.drawings
                 WHERE id = %s AND tenant_id = %s
                """,
                (drawing_id, tenant_id),
            )
            row = cur.fetchone()
            return dict(row) if row is not None else None
    finally:
        conn.close()
