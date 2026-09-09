"""Knowledge Hub (Next.js read path, Phase 3) -- tenant-scoped read + facet
queries over public.knowledge_cards.

NAMING NOTE -- read before touching. This is deliberately a SEPARATE module
from utils/knowledge_cards.py, not a reuse of its search_cards()/load_cards().
That module is Streamlit's write-path with a contract Phase 2 explicitly
preserved (see its own docstring); its search_cards() doesn't support the
filter set (topic/pinned/ai_generated) or pagination this read path needs,
and growing new parameters onto a function built for a different caller
risked exactly the kind of drift Phase 2 was told to avoid. Same underlying
table, two independent, focused read implementations -- the same split
precedent_store.py already has from the unrelated decisions_store.py.

Same short-lived-psycopg2-connection-per-call pattern as precedent_store.py
and pg_store.py. READ-ONLY: no INSERT/UPDATE/DELETE anywhere in this module.
Streamlit remains the sole write-path for Knowledge Hub cards (see
CLAUDE.md's "Knowledge Hub" section) -- this module must never grow a write
function without that being a deliberate, separately-authorised change.

Returns the REAL card shape only -- id, title, topic, discipline, tags,
summary, content, source, source_page, pinned, ai_generated, colour, icon,
created_at, updated_at. No invented fields (no is_firm_overlay, no status,
no clause_refs) -- that's a different, deferred architecture, see CLAUDE.md.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras

_SELECT_COLUMNS = """
    id::text, title, topic, discipline, tags, summary, content, source,
    source_page, pinned, ai_generated, colour, icon,
    created_at::text, updated_at::text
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


def _build_where(
    tenant_id: str,
    q: str | None,
    discipline: str | None,
    topic: str | None,
    tags: list[str] | None,
    pinned: bool | None,
    ai_generated: bool | None,
) -> tuple[str, list]:
    """Shared filter-clause builder for list_cards() and get_facets() --
    keeps the two queries scoping identically, so facet counts always
    reflect the same universe of rows the card list itself would return.

    Free-text `q` is matched via ILIKE across title/summary/content, plus an
    array-unnest ILIKE check against tags -- plain substring matching, NOT
    Postgres full-text search (no tsvector column on this table) and NOT the
    weighted title/tag/summary/content relevance scoring
    utils/knowledge_cards.py's search_cards() does for Streamlit. This is a
    new, independent read path (pagination + a wider filter set than
    search_cards() supports), so it re-implements substring matching
    directly in SQL rather than fetching everything and scoring in Python --
    simpler, and paginates naturally. See CLAUDE.md for the trade-off note.
    """
    clauses = ["tenant_id = %s"]
    params: list = [tenant_id]

    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(title ILIKE %s OR summary ILIKE %s OR content ILIKE %s "
            "OR EXISTS (SELECT 1 FROM unnest(tags) t WHERE t ILIKE %s))"
        )
        params += [like, like, like, like]
    if discipline:
        clauses.append("discipline = %s")
        params.append(discipline)
    if topic:
        clauses.append("topic = %s")
        params.append(topic)
    if tags:
        clauses.append("tags @> %s")
        params.append(list(tags))
    if pinned is not None:
        clauses.append("pinned = %s")
        params.append(pinned)
    if ai_generated is not None:
        clauses.append("ai_generated = %s")
        params.append(ai_generated)

    return " AND ".join(clauses), params


def list_cards(
    tenant_id: str,
    q: str = "",
    discipline: str | None = None,
    topic: str | None = None,
    tags: list[str] | None = None,
    pinned: bool | None = None,
    ai_generated: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Tenant-scoped, paginated card list. Default order: pinned first, then
    most-recently-updated -- a reasonable browse-grid default, not a
    reproduction of search_cards()'s relevance scoring (see module
    docstring for why this is an independent implementation).
    """
    where, params = _build_where(tenant_id, q, discipline, topic, tags, pinned, ai_generated)
    params += [limit, offset]
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                  FROM public.knowledge_cards
                 WHERE {where}
                 ORDER BY pinned DESC, updated_at DESC
                 LIMIT %s OFFSET %s
                """,
                params,
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_facets(
    tenant_id: str,
    q: str = "",
    pinned: bool | None = None,
    ai_generated: bool | None = None,
) -> dict:
    """Facet counts by discipline, topic, and tag, for the Phase 4 rail.

    Deliberately scoped by q/pinned/ai_generated ONLY -- never by
    discipline/topic/tags themselves. If a facet's own active selection
    narrowed its own count query, switching between options would look like
    everything-but-the-selected-one has zero cards (self-elimination) --
    the standard faceted-search pitfall. All three facet groups stay
    computed against the same non-facet-filtered universe, so every option
    in every group is always visible with an honest count.
    """
    where, params = _build_where(tenant_id, q, None, None, None, pinned, ai_generated)
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT discipline, count(*) AS n
                  FROM public.knowledge_cards
                 WHERE {where}
                 GROUP BY discipline
                 ORDER BY n DESC
                """,
                params,
            )
            by_discipline = {r["discipline"]: r["n"] for r in cur.fetchall()}

            cur.execute(
                f"""
                SELECT topic, count(*) AS n
                  FROM public.knowledge_cards
                 WHERE {where}
                 GROUP BY topic
                 ORDER BY n DESC
                """,
                params,
            )
            by_topic = {r["topic"]: r["n"] for r in cur.fetchall()}

            cur.execute(
                f"""
                SELECT tag, count(*) AS n
                  FROM public.knowledge_cards, unnest(tags) AS tag
                 WHERE {where}
                 GROUP BY tag
                 ORDER BY n DESC
                """,
                params,
            )
            by_tag = {r["tag"]: r["n"] for r in cur.fetchall()}
    finally:
        conn.close()

    return {"discipline": by_discipline, "topic": by_topic, "tag": by_tag}
