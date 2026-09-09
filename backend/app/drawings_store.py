"""Postgres-backed Drawing Library data access (Drawing Library Phase B).

One short-lived psycopg2 connection per call -- same pattern as pg_store.py /
entitlements.py. Tenant-axis only: every query is scoped by tenant_id and
this module has no concept of corpus_id/binding_mode/watermark at all --
see CLAUDE.md's Drawing Library prohibitions.

Connection host: entitlements.py/pg_store.py's direct db.{ref}.supabase.co
host is AAAA-only and doesn't resolve from every dev environment (no working
IPv6 stack -- confirmed while building Phase A, see _drawings_phaseA_apply.py).
This module defaults to the session-mode pooler host discovered there
(aws-1-ap-northeast-1, this project's actual pooler region) and honours a
SUPABASE_POOLER_HOST override, rather than hardcoding the same host that
failed to resolve locally. If your deployment environment has working IPv6,
the direct host works equally well -- swap PGHOST_MODE below if so.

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

import os
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras

_SELECT_COLUMNS = """
    id::text, tenant_id::text, tier, validation_status, discipline,
    drawing_no, revision, title, project, drawn_by, checked_by, approved_by,
    drawing_date, referenced_standards, superseded_edition, note, source_ref,
    created_at
"""


def _connect():
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    ref = urlparse(supabase_url).hostname.split(".")[0]
    host = os.environ.get("SUPABASE_POOLER_HOST", "aws-1-ap-northeast-1.pooler.supabase.com")
    return psycopg2.connect(
        host=host,
        port=5432,
        dbname="postgres",
        user=f"postgres.{ref}",
        password=os.environ["SUPABASE_DATABASE_PASSWORD"],
        connect_timeout=5,
        sslmode="require",
    )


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

    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_drawing(drawing_id: str, tenant_id: str) -> dict | None:
    conn = _connect()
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
