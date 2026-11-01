"""Decision records -- clause-anchored firm decisions (Phase 2: API/store).

Named `decision_record_store.py`/`decision_records` throughout, deliberately
NOT `decisions_store.py`/`decisions` -- `public.decisions` (Firm Precedent
Register, precedent_store.py/routers/precedents.py) and `decisions.json`
(decisions_store.py, project-scoped decision-capture) both already exist and
already reserve those names; see 0018_decision_records.sql's own header for
the full collision history. This module touches neither.

Public surface:

  resolve_anchor(tenant_id, document_id, clause_ref) -> dict
      THE tenant-safety-critical function in this module -- see its own
      docstring for the ordering precondition. Raises
      corpus_document_registry.UnknownDocumentError/UnknownStandardError or
      this module's own UnresolvedClauseError; never returns a partial/best-
      effort result.

  create_decision_record(...) -> dict
      Resolves every submitted anchor FIRST (all-or-nothing -- a single
      unresolved anchor fails the whole request, no partial creation), then
      inserts the decision_records row and its decision_record_anchors rows
      in ONE psycopg2 transaction. This single-transaction shape is not
      optional -- see 0018's own Phase 1 verification notes: a two-separate-
      REST-calls client (decision insert, then anchor insert) cannot satisfy
      the anchor-based admissibility path at all, since PostgREST commits
      each call as its own transaction and the deferred admissibility
      trigger would reject the anchor-less decision row before a second call
      could ever attach one.

  get_decision_record(tenant_id, decision_id, user_id) -> dict | None
  list_decision_records(tenant_id, user_id, *, project_id=, document_id=,
                         clause_ref=, limit=, offset=) -> list[dict]
      Tenant-scoped only -- decision_records has no owner/visibility axis
      the way conversations does; every tenant member reads every decision.
      Both attach is_author (bool, author_id == user_id) per row, for the
      frontend's own "can I edit this" decision -- mirrors
      pg_store._attach_author_info()'s is_owner field, a deliberately
      similar shape for a similar question on a different table.

  update_decision_record_content(decision_id, tenant_id, user_id, ...) -> dict
      Author-only, candidate-only -- raises DecisionRecordNotFoundError /
      DecisionRecordAccessError. Belt-and-braces: the DB's own
      decision_records_content_immutable_after_candidate trigger and
      decision_records_author_update_while_candidate RLS policy enforce the
      same rule independently; this is the courtesy 4xx layer, not the real
      authority, same "app-layer validation is a courtesy, the DB constraint
      is what actually can't be bypassed" convention as projects_store.py.

  list_review_queue(tenant_id, user_id) -> list[dict]
      Promotion gate, Phase 3 -- the caller's actionable cards (candidate if
      can_review, reviewed/needs_review if can_approve), each with anchors
      and author_display_name/author_initials attached. Empty list for a
      caller with neither capability -- never an error.
"""

from __future__ import annotations

import psycopg2.extras

from backend.app.corpus_document_registry import (
    NoCurrentEditionError,
    UnknownDocumentError,
    UnknownStandardError,
    resolve_document,
)
from backend.app.profile_store import compute_initials, get_display_names
from db import get_connection
from rag.indexer import resolve_clause

_DECISION_COLUMNS = """
    id::text, tenant_id::text, project_id::text, question, decision, rationale,
    author_id::text, trust_tier, source_origin, status, source_kind,
    source_ref::text, drafted_by_model, superseded_by::text, created_at
"""

_ANCHOR_COLUMNS = """
    a.id::text, a.decision_id::text, a.corpus_document_id::text,
    cd.document_key AS document_id, a.clause_ref, a.standard_version, a.created_at
"""


class DecisionRecordNotFoundError(Exception):
    """decision_id has no row in public.decision_records for this tenant."""


class DecisionRecordAccessError(Exception):
    """decision_id exists, but the caller may not write to it -- either not
    the author, or the record has left 'candidate'."""


class UnresolvedClauseError(Exception):
    """document_id resolved against the tenant's corpus_documents registry,
    but rag.indexer.resolve_clause() found no matching clause in the
    indexed corpus. Distinct from UnknownDocumentError (the DOCUMENT itself
    isn't registered for this tenant) -- this is "the document is real, the
    clause within it isn't found"."""


class AdmissibilityError(Exception):
    """Courtesy app-layer check mirroring
    enforce_decision_record_admissibility() -- a decision with neither a
    project_id nor any anchor. The DB's own deferred constraint trigger is
    the real authority; this exists only to produce a clean 422 without a
    round trip to Postgres first."""


class MissingSourceRefError(Exception):
    """Courtesy app-layer check mirroring
    decision_records_source_ref_required_unless_manual -- source_kind is
    not 'manual' but source_ref is None. The DB's own CHECK constraint is
    the real authority; this exists only to produce a clean 422 instead of
    a raw CheckViolation surfacing as an unhandled 500."""


def resolve_anchor(tenant_id: str, document_id: str, clause_ref: str) -> dict:
    """Resolve one (document_id, clause_ref) anchor candidate.

    MUST call resolve_document() BEFORE resolve_clause(), in that order,
    always -- this is a stated precondition, not an incidental
    implementation detail. rag.indexer.resolve_clause()'s own
    _custom_node_cache is process-global, not tenant-scoped (there is
    currently exactly one corpus materialization shared by every tenant --
    see CLAUDE.md's "Calculation Chain" section). Tenant isolation for this
    entire operation is REAL only because resolve_document(tenant_id,
    document_key=...) is genuinely tenant-scoped and raises
    UnknownDocumentError for a document the caller's tenant registry doesn't
    know about, BEFORE resolve_clause() -- which cannot itself tell one
    tenant's documents from another's -- is ever reached. Reversing this
    order would silently reopen cross-tenant clause resolution with no test
    failing until someone specifically re-checked it -- see
    tests/test_decision_records.py's
    test_resolve_anchor_rejects_cross_tenant_document_before_calling_resolve_clause
    for the regression guard.

    Admissibility bar: PAGE required, bbox OPTIONAL (deliberately diverging
    from a literal "no-position citations cannot be anchors" reading --
    confirmed at Phase 0, matching calc_steps_normative_requires_binding's
    own precedent: a resolved-but-no-bbox clause, e.g. a table-only clause,
    is a legitimate anchor). resolve_clause() returning a dict at all (page
    present, bbox possibly None) is "resolved"; returning None is
    "unresolved" and raises UnresolvedClauseError -- there is no third,
    "no-position-therefore-rejected" state here.

    Returns {corpus_document_id, clause_ref, standard_version, page, bbox}.
    standard_version is corpus_documents.edition, read from the SAME
    resolve_document() call above -- a snapshot at anchoring time, per
    0018's own migration header (never a live join-through later).

    Raises UnknownDocumentError / UnknownStandardError / NoCurrentEditionError
    (from corpus_document_registry, not re-wrapped) or UnresolvedClauseError.
    """
    doc = resolve_document(tenant_id, document_key=document_id)

    resolved = resolve_clause(document_id, clause_ref)
    if resolved is None:
        raise UnresolvedClauseError(
            f"{document_id!r} Cl. {clause_ref!r} could not be resolved against "
            f"the indexed corpus -- not a valid decision anchor."
        )

    return {
        "corpus_document_id": doc["id"],
        "clause_ref": clause_ref,
        "standard_version": doc["edition"],
        "page": resolved["page"],
        "bbox": resolved["bbox"],
    }


def _row_to_decision(row: dict, user_id: str) -> dict:
    d = dict(row)
    d["is_author"] = d["author_id"] is not None and str(d["author_id"]) == str(user_id)
    return d


def create_decision_record(
    tenant_id: str,
    author_id: str,
    question: str,
    decision: str,
    rationale: str,
    project_id: str | None = None,
    source_kind: str = "manual",
    source_ref: str | None = None,
    drafted_by_model: bool = False,
    anchors: list[dict] | None = None,
) -> dict:
    """anchors: list of {"document_id": str, "clause_ref": str}. Every one is
    resolved via resolve_anchor() BEFORE any database write -- a single
    unresolved anchor fails the whole call, nothing is persisted (no partial
    creation, no rollback needed since nothing was written yet).

    Raises AdmissibilityError before any resolution/DB work if neither
    project_id nor at least one anchor was submitted at all -- the DB's own
    deferred trigger would also catch this, but only after a real INSERT.
    """
    anchors = anchors or []
    if project_id is None and not anchors:
        raise AdmissibilityError(
            "A decision record needs a project_id or at least one clause anchor."
        )
    if source_kind != "manual" and source_ref is None:
        raise MissingSourceRefError(
            f"source_kind={source_kind!r} requires source_ref -- provenance is lost otherwise."
        )

    resolved_anchors = [
        resolve_anchor(tenant_id, a["document_id"], a["clause_ref"]) for a in anchors
    ]

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                INSERT INTO public.decision_records
                    (tenant_id, project_id, question, decision, rationale,
                     author_id, source_kind, source_ref, drafted_by_model)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {_DECISION_COLUMNS}
                """,
                (
                    tenant_id, project_id, question, decision, rationale,
                    author_id, source_kind, source_ref, drafted_by_model,
                ),
            )
            decision_row = dict(cur.fetchone())

            for a in resolved_anchors:
                cur.execute(
                    """
                    INSERT INTO public.decision_record_anchors
                        (decision_id, corpus_document_id, clause_ref, standard_version)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (decision_row["id"], a["corpus_document_id"], a["clause_ref"], a["standard_version"]),
                )
        conn.commit()
    finally:
        conn.close()

    decision_row["anchors"] = [
        {
            "document_id": orig["document_id"],
            "clause_ref": resolved["clause_ref"],
            "standard_version": resolved["standard_version"],
        }
        for orig, resolved in zip(anchors, resolved_anchors)
    ]
    return _row_to_decision(decision_row, author_id)


def get_decision_record(tenant_id: str, decision_id: str, user_id: str) -> dict | None:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_DECISION_COLUMNS} FROM public.decision_records "
                f"WHERE id = %s AND tenant_id = %s",
                (decision_id, tenant_id),
            )
            row = cur.fetchone()
            if row is None:
                return None
            decision_row = dict(row)

            cur.execute(
                f"""
                SELECT {_ANCHOR_COLUMNS}
                  FROM public.decision_record_anchors a
                  JOIN public.corpus_documents cd ON cd.id = a.corpus_document_id
                 WHERE a.decision_id = %s
                 ORDER BY a.created_at ASC
                """,
                (decision_id,),
            )
            decision_row["anchors"] = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return _row_to_decision(decision_row, user_id)


def list_decision_records(
    tenant_id: str,
    user_id: str,
    *,
    project_id: str | None = None,
    document_id: str | None = None,
    clause_ref: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """document_id/clause_ref filter via a join through decision_record_anchors
    -- document_id is matched against corpus_documents.document_key (the
    same parser document_id string every other citation uses), not
    corpus_document_id directly, so callers never need to know the internal
    uuid. Both must be given together to filter by clause (clause_ref alone,
    with no document_id, is ambiguous across documents and is rejected by
    the router, not this function)."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            where = ["d.tenant_id = %s"]
            params: list = [tenant_id]

            if project_id is not None:
                where.append("d.project_id = %s")
                params.append(project_id)

            join = ""
            if document_id is not None:
                join = (
                    "JOIN public.decision_record_anchors a ON a.decision_id = d.id "
                    "JOIN public.corpus_documents cd ON cd.id = a.corpus_document_id"
                )
                where.append("cd.document_key = %s")
                params.append(document_id)
                if clause_ref is not None:
                    where.append("a.clause_ref = %s")
                    params.append(clause_ref)

            params.extend([limit, offset])
            cur.execute(
                f"""
                SELECT DISTINCT
                    d.id::text, d.tenant_id::text, d.project_id::text, d.question,
                    d.decision, d.rationale, d.author_id::text, d.trust_tier,
                    d.source_origin, d.status, d.source_kind, d.source_ref::text,
                    d.drafted_by_model, d.superseded_by::text, d.created_at
                  FROM public.decision_records d
                  {join}
                 WHERE {" AND ".join(where)}
                 ORDER BY d.created_at DESC
                 LIMIT %s OFFSET %s
                """,
                params,
            )
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return [_row_to_decision(r, user_id) for r in rows]


def update_decision_record_content(
    decision_id: str,
    tenant_id: str,
    user_id: str,
    *,
    question: str | None = None,
    decision: str | None = None,
    rationale: str | None = None,
) -> dict:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT author_id::text, status FROM public.decision_records "
                "WHERE id = %s AND tenant_id = %s",
                (decision_id, tenant_id),
            )
            row = cur.fetchone()
            if row is None:
                raise DecisionRecordNotFoundError(f"decision_id {decision_id!r} not found")
            if row["author_id"] != str(user_id):
                raise DecisionRecordAccessError(
                    f"decision_id {decision_id!r} may only be edited by its author"
                )
            if row["status"] != "candidate":
                raise DecisionRecordAccessError(
                    f"decision_id {decision_id!r} is no longer a candidate -- "
                    f"question/decision/rationale can never be edited once promoted."
                )

            updates = {}
            if question is not None:
                updates["question"] = question
            if decision is not None:
                updates["decision"] = decision
            if rationale is not None:
                updates["rationale"] = rationale
            if not updates:
                cur.execute(
                    f"SELECT {_DECISION_COLUMNS} FROM public.decision_records WHERE id = %s",
                    (decision_id,),
                )
                return _row_to_decision(dict(cur.fetchone()), user_id)

            set_clause = ", ".join(f"{k} = %s" for k in updates)
            cur.execute(
                f"UPDATE public.decision_records SET {set_clause} WHERE id = %s "
                f"RETURNING {_DECISION_COLUMNS}",
                (*updates.values(), decision_id),
            )
            updated = dict(cur.fetchone())
        conn.commit()
    finally:
        conn.close()

    return _row_to_decision(updated, user_id)


def list_review_queue(tenant_id: str, user_id: str) -> list[dict]:
    """The caller's actionable decision_records, tenant-scoped: 'candidate'
    rows if the caller has can_review, 'reviewed'/'needs_review' rows if the
    caller has can_approve (both capabilities: the union of all three
    statuses -- a real, intended case, not a bug, per Phase 0's confirmed
    "one user may hold both, just not on the same card" model). A caller
    with neither capability, or no public.app_users row at all for this
    tenant, gets an empty list -- never an error; "no actionable cards for
    you" is a completely normal state.

    Only queries decision_records -- calc_snapshot has no real rows to
    query yet (see card_gate.py's own module docstring); a second real card
    kind would need this generalised into a per-kind dispatch, same as
    card_gate.transition()'s own _CARD_KIND_TABLE_MAP.

    Each row carries its full anchors (fetched in one batched second query,
    not one query per row) PLUS author_display_name/author_initials
    (batch-resolved via profile_store.get_display_names(), same pattern
    pg_store._attach_author_info() already established for conversations) --
    Phase 4's review queue UI shows both without a per-card follow-up fetch.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT can_review, can_approve FROM public.app_users "
                "WHERE user_id = %s AND tenant_id = %s",
                (user_id, tenant_id),
            )
            cap_row = cur.fetchone()
            if cap_row is None:
                return []

            statuses: list[str] = []
            if cap_row["can_review"]:
                statuses.append("candidate")
            if cap_row["can_approve"]:
                statuses.extend(["reviewed", "needs_review"])
            if not statuses:
                return []

            cur.execute(
                f"SELECT {_DECISION_COLUMNS} FROM public.decision_records "
                f"WHERE tenant_id = %s AND status = ANY(%s) "
                f"ORDER BY created_at ASC",
                (tenant_id, statuses),
            )
            rows = [dict(r) for r in cur.fetchall()]
            if not rows:
                return []

            # decision_ids are Python str (from _DECISION_COLUMNS' id::text) --
            # a.decision_id is a real uuid column, and Postgres has no
            # uuid = text operator, so the array parameter must be cast
            # explicitly (::uuid[]) rather than left to infer as text[].
            # Caught live: this exact query 500'd against a real decision
            # with a real anchor before this cast was added.
            decision_ids = [r["id"] for r in rows]
            cur.execute(
                f"""
                SELECT {_ANCHOR_COLUMNS}
                  FROM public.decision_record_anchors a
                  JOIN public.corpus_documents cd ON cd.id = a.corpus_document_id
                 WHERE a.decision_id = ANY(%s::uuid[])
                 ORDER BY a.created_at ASC
                """,
                (decision_ids,),
            )
            anchors_by_decision: dict[str, list[dict]] = {did: [] for did in decision_ids}
            for a in cur.fetchall():
                anchors_by_decision[a["decision_id"]].append(dict(a))
    finally:
        conn.close()

    distinct_author_ids = sorted({r["author_id"] for r in rows if r["author_id"] is not None})
    names = get_display_names(distinct_author_ids) if distinct_author_ids else {}

    result = []
    for r in rows:
        d = _row_to_decision(r, user_id)
        d["anchors"] = anchors_by_decision.get(d["id"], [])
        display_name = names.get(r["author_id"]) if r["author_id"] is not None else None
        d["author_display_name"] = display_name
        d["author_initials"] = compute_initials(display_name)
        result.append(d)
    return result
