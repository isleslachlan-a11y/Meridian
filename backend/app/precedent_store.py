"""Firm Precedent Register (demo-tier) -- tenant-scoped lookup + CRUD for
public.decisions.

NAMING NOTE -- read before touching: this module is intentionally named
precedent_store.py, NOT decisions_store.py, because that name is already
taken by an unrelated, pre-existing project-scoped decision-capture feature
(flat-JSON decisions.json, GET/POST /projects/{id}/decisions, GET
/decisions/{id} -- Prompt 29 D4). The two are conceptually unrelated: that
one is a per-project "tag this answer as a notable call" log; this one is a
tenant-wide firm precedent library, independent of any project or
conversation. See CLAUDE.md's "Firm Precedent Register" section for the full
note. Do not merge or rename either module into the other.

Same short-lived-psycopg2-connection-per-call pattern as pg_store.py /
entitlements.py. Every function here is either read-only or a plain insert --
nothing touches corpus_gate, the corpus manifest, or any binding mode, because
precedent is tenant data, never corpus content.

lookup_precedents() is the one function on the standards-answer hot path.
Callers (backend/app/query_logic.py) MUST wrap it in a try/except and emit
nothing on any failure -- see CLAUDE.md's "additive + non-blocking" hard
constraint. This module itself does not swallow its own errors; that is
deliberately the caller's responsibility, so a failure here is still loud in
logs (propagates as a normal exception) while staying silent in the UI.
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras


class InvalidClauseRefError(Exception):
    """A clause_ref does not match the required '{document_id}::{clause_id}' format."""


# "{document_id}::{clause_id}", both sides non-empty -- same "X::Y" joining
# convention already used for NCC state-schedule clause_ids elsewhere in the
# corpus (e.g. "NSW::F6D6"). Format-only: never checked for existence against
# the corpus (this is tenant data, never corpus content).
_CLAUSE_REF_RE = re.compile(r"^[^:]+::[^:]+$")

_SELECT_COLUMNS = """
    id::text, project_name, building_type, jurisdiction,
    decision_date::text, clause_refs, decision_statement, rationale,
    equipment_spec, author, status, superseded_by::text, created_at::text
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


def lookup_precedents(clause_refs: list[str], tenant_id: str, limit: int = 5) -> list[dict]:
    """Clause-ID exact join first (array overlap against clause_refs, GIN-
    indexed); keyword fallback over decision_statement ONLY if zero clause
    matches. "Non-superseded" means superseded_by IS NULL -- independent of
    the status column, see CLAUDE.md.

    clause_refs here are plain strings the caller has already resolved from
    its own retrieval (e.g. "{document_id}::{clause_id}" pairs built from the
    same context_nodes the "sources" SSE event uses) -- this function does
    no retrieval and no corpus access of its own.
    """
    if not clause_refs:
        return []
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                  FROM public.decisions
                 WHERE tenant_id = %s
                   AND superseded_by IS NULL
                   AND clause_refs && %s
                 ORDER BY decision_date DESC
                 LIMIT %s
                """,
                (tenant_id, clause_refs, limit),
            )
            rows = [dict(r) for r in cur.fetchall()]
            if rows:
                return rows

            # Keyword fallback -- derive the document/standard identifier
            # portion of each clause_ref (before "::") and ILIKE-match it
            # against decision_statement ONLY, never the whole row.
            keywords = sorted({ref.split("::", 1)[0] for ref in clause_refs if "::" in ref})
            if not keywords:
                return []
            conditions = " OR ".join(["decision_statement ILIKE %s"] * len(keywords))
            params = [tenant_id] + [f"%{kw}%" for kw in keywords] + [limit]
            cur.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                  FROM public.decisions
                 WHERE tenant_id = %s
                   AND superseded_by IS NULL
                   AND ({conditions})
                 ORDER BY decision_date DESC
                 LIMIT %s
                """,
                params,
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def search_precedents(
    tenant_id: str,
    q: str = "",
    building_type: str = "",
    jurisdiction: str = "",
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """GET /decisions -- the standalone register view. Plain ILIKE substring
    search across project_name/decision_statement/rationale when q is given;
    building_type/jurisdiction are exact-match filters. Demo-tier: no
    full-text index, no relevance ranking -- see CLAUDE.md.
    """
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            clauses = ["tenant_id = %s"]
            params: list = [tenant_id]
            if q.strip():
                clauses.append(
                    "(project_name ILIKE %s OR decision_statement ILIKE %s OR rationale ILIKE %s)"
                )
                like = f"%{q.strip()}%"
                params += [like, like, like]
            if building_type.strip():
                clauses.append("building_type = %s")
                params.append(building_type.strip())
            if jurisdiction.strip():
                clauses.append("jurisdiction = %s")
                params.append(jurisdiction.strip())
            where = " AND ".join(clauses)
            params += [limit, offset]
            cur.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                  FROM public.decisions
                 WHERE {where}
                 ORDER BY decision_date DESC
                 LIMIT %s OFFSET %s
                """,
                params,
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def validate_clause_ref_format(ref: str) -> None:
    """Format-only check -- never an existence check against the corpus.
    Precedent is tenant data; the corpus is never consulted here."""
    if not _CLAUSE_REF_RE.match(ref.strip()):
        raise InvalidClauseRefError(
            f"clause_ref {ref!r} must be in '{{document_id}}::{{clause_id}}' format"
        )


def create_precedent(fields: dict, tenant_id: str) -> dict:
    """POST /decisions -- manual entry. Forces status='demo' unconditionally
    (the SQL literal below never reads fields.get('status') at all) -- there
    is no verification workflow in this prompt, so 'verified' is never
    mintable through this function. clause_refs are format-checked only.
    """
    clause_refs = fields.get("clause_refs") or []
    for ref in clause_refs:
        validate_clause_ref_format(ref)

    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                INSERT INTO public.decisions
                    (tenant_id, project_name, building_type, jurisdiction,
                     decision_date, clause_refs, decision_statement, rationale,
                     equipment_spec, author, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'demo')
                RETURNING {_SELECT_COLUMNS}
                """,
                (
                    tenant_id,
                    fields["project_name"],
                    fields["building_type"],
                    fields["jurisdiction"],
                    fields["decision_date"],
                    clause_refs,
                    fields["decision_statement"],
                    fields["rationale"],
                    fields.get("equipment_spec"),
                    fields["author"],
                ),
            )
            row = dict(cur.fetchone())
        conn.commit()
        return row
    finally:
        conn.close()
