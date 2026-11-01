"""Decision Retrieval -- deterministic lookup + ranking of canonical firm
decisions anchored to a query's own resolved clauses (Phase 1).

NAMING NOTE -- this module is named `decision_retrieval_store.py`, distinct
from `decision_record_store.py` (the CRUD/anchor-resolution module for
`decision_records` itself) and `precedent_store.py` (an unrelated table,
`public.decisions` -- see that module's own header for the collision
history). Same split this codebase already has elsewhere for one table,
two independently-focused implementations (e.g. `knowledge_hub_store.py`
vs. `utils/knowledge_cards.py`).

Additive, not a new retriever: this is a plain Postgres lookup keyed on
`(document_id, clause_id)` pairs the caller has ALREADY resolved via the
existing BM25/AutoMerging/cross-encoder pipeline (i.e. the same
`context_nodes` the `sources` SSE event is built from) -- it never touches
`corpus_gate`, the corpus index, or retrieval/reranking of any kind. Same
"separate, deterministic step keyed on resolved clauses, not a new
retriever" shape the originating prompt requires, and the same insertion
template the Firm Precedent Register (`precedent_store.py`) already
established in `query_logic.py` (Phase 2 wires the actual call site; this
module is the pure/DB-split lookup itself, unit-testable in isolation).

Connection construction lives in `db.py`. `lookup_canonical_decisions()` is
the one function on the standards-answer hot path. Same contract as
`precedent_store.lookup_precedents()`: this module does NOT swallow its own
errors -- a failure here propagates as a normal exception, loud in logs; the
CALLER (`query_logic.py`, Phase 2) is responsible for the non-blocking
try/except that keeps a lookup failure from ever failing the user's answer.

── Tenant scoping ──────────────────────────────────────────────────────────
Explicit `WHERE d.tenant_id = %s` at the query level, same as every other
lookup in this codebase. `decision_records`/`decision_record_anchors`
already carry real per-row RLS SELECT policies from the Decision Records
migration (`0018_decision_records.sql`) -- unchanged, still defense-in-depth
only, since this module (like every other store) connects with service-role
credentials that bypass RLS. No new migration, no new table: this feature
reads existing schema only.

── The current-edition definition, named once for
   prompt-version-aware-decay.md to reuse rather than reinvent ────────────
An anchor is on the CURRENT edition of its standard iff
`resolve_document(tenant_id, standard_id=<that anchor's own corpus_documents
row's standard_id>).edition == anchor.standard_version`. `resolve_document`
(`corpus_document_registry.py`) filters `WHERE is_current` server-side and
raises rather than ever returning a stale row, so this single equality check
is sufficient -- no separate `is_current` check is needed, it is satisfied
by construction. `_fetch_current_editions()` below resolves this once per
DISTINCT `standard_id` present in a candidate set (never once per row), and
treats an unresolvable standard (no registry row / no current edition yet --
a genuine, not-uncommon registry-population gap, not a malformed input) as
conservatively NOT current, logging loudly to stderr rather than raising --
a single standard's registry gap must not take down a lookup that also
matched other, resolvable standards.

── Pure vs. DB-touching split, per this feature's own "Pure and
   deterministic; unit-tested with fixtures" Phase 1 requirement ──────────
`_rank_key()`, `_group_candidate_rows()`, and `_classify_and_rank()` are
pure functions over plain dicts -- no DB, no I/O -- and are what
`tests/test_decision_retrieval.py` exercises directly with synthetic
fixtures. `_fetch_current_editions()` and `lookup_canonical_decisions()` are
the only two functions that touch Postgres.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

import psycopg2.extras

from backend.app.corpus_document_registry import (
    NoCurrentEditionError,
    UnknownStandardError,
    resolve_document,
)
from backend.app.profile_store import compute_initials, get_display_names
from db import get_connection

_CANDIDATE_COLUMNS = """
    d.id::text, d.tenant_id::text, d.project_id::text, d.question, d.decision,
    d.rationale, d.author_id::text, d.status, d.created_at,
    a.id::text AS anchor_id, a.clause_ref, a.standard_version,
    cd.document_key, cd.standard_id,
    p.client_id::text AS project_client_id,
    p.ncc_building_classes AS project_ncc_building_classes,
    p.climate_zone AS project_climate_zone,
    p.jurisdiction AS project_jurisdiction
"""


@dataclass
class DecisionLookupResult:
    """Four buckets, per the originating prompt's own design: `synthesis`
    (<=limit, canonical + current edition, ranked -- these enter the
    firm-precedent context block) and three side-panel-only sets that never
    enter synthesis: `additional` (canonical + current edition, beyond the
    cap), `earlier_edition` (canonical but anchored to a non-current
    edition), `needs_review` (flagged for re-review -- never synthesis,
    regardless of edition)."""

    synthesis: list[dict] = field(default_factory=list)
    additional: list[dict] = field(default_factory=list)
    earlier_edition: list[dict] = field(default_factory=list)
    needs_review: list[dict] = field(default_factory=list)

    def all_ids(self) -> list[str]:
        """Every decision id surfaced by this lookup, across all four
        buckets -- for query_log.jsonl (Phase 2 wires the actual logging;
        this is the one place that enumerates "everything surfaced")."""
        return [
            d["id"]
            for bucket in (self.synthesis, self.additional, self.earlier_edition, self.needs_review)
            for d in bucket
        ]


def _rank_key(decision: dict, ranking_context: dict | None) -> tuple:
    """Deterministic ranking key: same client > overlapping NCC building
    class > same climate zone > same jurisdiction > recency. Python tuple
    comparison is lexicographic, so this single tuple IS the priority
    chain -- True sorts after False, and a later `created_at` sorts after
    an earlier one, both exactly matching "higher priority wins, recency is
    the final tie-break." Sort with `reverse=True`.

    A decision with no `project_id` (or whose project has a null field)
    never matches any of the first four tiers -- it naturally falls to the
    bottom of each, ranked among its peers by recency only. No special-
    casing needed; the tuple comparison already produces this.
    """
    ctx = ranking_context or {}

    client_match = (
        decision.get("project_client_id") is not None
        and ctx.get("client_id") is not None
        and decision["project_client_id"] == ctx["client_id"]
    )

    project_classes = set(decision.get("project_ncc_building_classes") or [])
    ctx_classes = set(ctx.get("ncc_building_classes") or [])
    ncc_overlap = bool(project_classes & ctx_classes)

    climate_match = (
        decision.get("project_climate_zone") is not None
        and ctx.get("climate_zone") is not None
        and decision["project_climate_zone"] == ctx["climate_zone"]
    )

    jurisdiction_match = (
        decision.get("project_jurisdiction") is not None
        and ctx.get("jurisdiction") is not None
        and decision["project_jurisdiction"] == ctx["jurisdiction"]
    )

    return (client_match, ncc_overlap, climate_match, jurisdiction_match, decision["created_at"])


def _group_candidate_rows(rows: list[dict]) -> dict[str, dict]:
    """Groups the flat (decision x matching-anchor) SQL rows by decision id
    -- a decision can match the query via more than one of its own anchors
    (e.g. two different clauses the query resolved, both cited by the same
    decision). Decision-level fields are identical across a group's rows
    (taken from the first occurrence); anchor-level fields are collected
    into a list."""
    grouped: dict[str, dict] = {}
    for row in rows:
        did = row["id"]
        if did not in grouped:
            grouped[did] = {
                "id": row["id"],
                "tenant_id": row["tenant_id"],
                "project_id": row["project_id"],
                "question": row["question"],
                "decision": row["decision"],
                "rationale": row["rationale"],
                "author_id": row["author_id"],
                "status": row["status"],
                "created_at": row["created_at"],
                "project_client_id": row["project_client_id"],
                "project_ncc_building_classes": row["project_ncc_building_classes"],
                "project_climate_zone": row["project_climate_zone"],
                "project_jurisdiction": row["project_jurisdiction"],
                "anchors": [],
            }
        grouped[did]["anchors"].append({
            "anchor_id": row["anchor_id"],
            "document_id": row["document_key"],
            "clause_ref": row["clause_ref"],
            "standard_version": row["standard_version"],
            "standard_id": row["standard_id"],
        })
    return grouped


def _classify_and_rank(
    grouped: dict[str, dict],
    current_editions: dict[str, str],
    ranking_context: dict | None,
    limit: int,
) -> DecisionLookupResult:
    """Pure: buckets each grouped decision by status/edition, then ranks and
    caps the canonical+current set. `needs_review` is checked first and
    unconditionally excluded from the edition check -- a needs_review
    decision never enters synthesis regardless of which edition its anchors
    are on, per the originating prompt's own explicit rule."""
    result = DecisionLookupResult()
    canonical_current: list[dict] = []

    for decision in grouped.values():
        is_current = any(
            current_editions.get(a["standard_id"]) == a["standard_version"]
            for a in decision["anchors"]
        )

        if decision["status"] == "needs_review":
            result.needs_review.append(decision)
        elif decision["status"] == "canonical":
            if is_current:
                canonical_current.append(decision)
            else:
                result.earlier_edition.append(decision)
        # No other status can appear here -- the SQL WHERE clause in
        # lookup_canonical_decisions() only ever selects 'canonical' or
        # 'needs_review' rows. Not re-asserted here; that filter is the
        # real guard, this function trusts its caller's contract the same
        # way every other pure function in this codebase trusts a
        # pre-validated input shape.

    ranked = sorted(canonical_current, key=lambda d: _rank_key(d, ranking_context), reverse=True)
    result.synthesis = ranked[:limit]
    result.additional = ranked[limit:]
    return result


def _fetch_current_editions(tenant_id: str, standard_ids: set[str]) -> dict[str, str]:
    """One resolve_document() call per DISTINCT standard_id in the candidate
    set (never once per row/anchor). An unresolvable standard_id (no
    registry row, or rows exist but none is_current -- a genuine registry-
    population gap, not a malformed input) is logged loudly to stderr and
    simply absent from the returned dict -- _classify_and_rank() then
    correctly treats every anchor against that standard as not-current
    (conservative default), rather than this whole lookup raising over one
    standard's incomplete registry state."""
    editions: dict[str, str] = {}
    for standard_id in standard_ids:
        try:
            doc = resolve_document(tenant_id, standard_id=standard_id)
            editions[standard_id] = doc["edition"]
        except (UnknownStandardError, NoCurrentEditionError) as exc:
            print(
                f"[decision_retrieval_store] no current edition resolvable for "
                f"standard_id={standard_id!r} tenant_id={tenant_id!r}: {exc}. Anchors against "
                f"this standard are treated as not-current for this lookup.",
                file=sys.stderr,
            )
    return editions


def lookup_canonical_decisions(
    tenant_id: str,
    resolved_clauses: list[tuple[str, str]],
    ranking_context: dict | None = None,
    limit: int = 3,
    _conn=None,
) -> DecisionLookupResult:
    """resolved_clauses: a list of (document_id, clause_id) pairs the caller
    has already resolved via the existing retrieval pipeline -- this
    function performs no retrieval and no corpus access of its own, same
    posture as precedent_store.lookup_precedents().

    ranking_context: an optional plain dict -- {"client_id", "ncc_building_
    classes", "climate_zone", "jurisdiction"} -- the CURRENT query's own
    project attributes, resolved by the caller (routers/query.py, via
    get_project()) BEFORE this function is ever called. This function never
    re-queries public.projects for the current query's own context; it only
    joins to public.projects for each CANDIDATE decision's own project (to
    compare against ranking_context), which is a completely different,
    ordinary SQL join, not a second resolution of the caller's context.

    Returns a DecisionLookupResult with up to `limit` decisions in
    .synthesis and the rest split across the three side-panel-only buckets.
    Never raises on "no matches" (returns an all-empty result) -- only
    raises on a genuine DB/connection failure, which the caller must catch.

    _conn: testing-only seam, same contract as card_gate.transition()'s own
    -- never pass this from a real caller. This function is read-only (no
    commit either way), so the only thing the seam changes is which
    connection/transaction the SELECT runs against -- letting a test insert
    fixture decision_records/decision_record_anchors rows (both
    permanent/undeletable tables) on the same connection and roll the whole
    thing back afterward, so this function can be proven against real
    fixtures with zero permanent rows left behind.
    """
    if not resolved_clauses:
        return DecisionLookupResult()

    pairs_sql = ", ".join(["(%s, %s)"] * len(resolved_clauses))
    params: list[str] = [tenant_id]
    for document_id, clause_id in resolved_clauses:
        params.extend([document_id, clause_id])

    owns_connection = _conn is None
    conn = _conn if _conn is not None else get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT {_CANDIDATE_COLUMNS}
                  FROM public.decision_records d
                  JOIN public.decision_record_anchors a ON a.decision_id = d.id
                  JOIN public.corpus_documents cd ON cd.id = a.corpus_document_id
                  LEFT JOIN public.projects p ON p.id = d.project_id
                 WHERE d.tenant_id = %s
                   AND d.status IN ('canonical', 'needs_review')
                   AND (cd.document_key, a.clause_ref) IN ({pairs_sql})
                """,
                params,
            )
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        if owns_connection:
            conn.close()

    if not rows:
        return DecisionLookupResult()

    standard_ids = {r["standard_id"] for r in rows}
    current_editions = _fetch_current_editions(tenant_id, standard_ids)

    grouped = _group_candidate_rows(rows)
    return _classify_and_rank(grouped, current_editions, ranking_context, limit)


# ── SSE payload assembly (Phase 3) ──────────────────────────────────────────

def _fetch_approver_ids(decision_ids: list[str]) -> dict[str, str]:
    """Most recent reviewed->canonical card_transitions.actor_id per decision
    id -- "the approver" for a canonical card, per the Promotion Gate's own
    status machine (that edge requires can_approve). A decision that has
    cycled needs_review->canonical more than once is intentionally resolved
    to its LATEST approval, not its first -- that is the one presently in
    force. Decisions with no such transition (should not happen for a
    genuinely 'canonical' row, but this function is also called for
    needs_review rows in the side panel, which may have none) are simply
    absent from the returned dict."""
    if not decision_ids:
        return {}
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (card_id) card_id::text, actor_id::text
                  FROM public.card_transitions
                 WHERE card_kind = 'decision'
                   AND card_id = ANY(%s::uuid[])
                   AND from_status = 'reviewed'
                   AND to_status = 'canonical'
                 ORDER BY card_id, created_at DESC
                """,
                (decision_ids,),
            )
            return {r["card_id"]: r["actor_id"] for r in cur.fetchall() if r["actor_id"]}
    finally:
        conn.close()


def build_decisions_payload(decisions_surfaced: dict[str, dict]) -> dict[str, list[dict]]:
    """Turn the accumulated decisions_surfaced instrumentation dict (agent/
    orchestrator.py's own bucket-keyed collector) into the four-bucket,
    JSON-safe shape the "decisions" SSE event carries. Never re-runs the
    lookup itself -- purely a presentation-layer pass over what Phase 1/2's
    lookup already decided, the same "sources built from already-computed
    instrumentation, no independent re-derivation" posture build_sources_
    payload() already established for clause citations.

    Resolves author_display_name/author_initials (decision_records.
    author_id) and approver_display_name/approver_initials (the most
    recent reviewed->canonical card_transitions.actor_id) in two batched
    queries -- never one round trip per decision. created_at is converted
    to an ISO string here (not at the SQL layer, where it stays a native
    datetime for _rank_key()'s own correct native comparison -- see this
    module's header) specifically because THIS is the point data starts
    flowing toward a JSON SSE payload.
    """
    decisions = list(decisions_surfaced.values())
    if not decisions:
        return {"synthesis": [], "additional": [], "earlier_edition": [], "needs_review": []}

    author_ids = sorted({d["author_id"] for d in decisions if d.get("author_id")})
    author_names = get_display_names(author_ids) if author_ids else {}

    decision_ids = [d["id"] for d in decisions]
    approver_ids = _fetch_approver_ids(decision_ids)
    approver_names = get_display_names(list(set(approver_ids.values()))) if approver_ids else {}

    payload: dict[str, list[dict]] = {"synthesis": [], "additional": [], "earlier_edition": [], "needs_review": []}
    for d in decisions:
        author_id = d.get("author_id")
        author_name = author_names.get(author_id) if author_id else None
        approver_id = approver_ids.get(d["id"])
        approver_name = approver_names.get(approver_id) if approver_id else None

        created_at = d.get("created_at")
        created_at_iso = created_at.isoformat() if hasattr(created_at, "isoformat") else created_at

        item = {
            "id": d["id"],
            "project_id": d.get("project_id"),
            "question": d["question"],
            "decision": d["decision"],
            "rationale": d["rationale"],
            "status": d["status"],
            "created_at": created_at_iso,
            "author_display_name": author_name,
            "author_initials": compute_initials(author_name),
            "approver_display_name": approver_name,
            "approver_initials": compute_initials(approver_name),
            "anchors": [
                {
                    "document_id": a["document_id"],
                    "clause_ref": a["clause_ref"],
                    "standard_version": a["standard_version"],
                }
                for a in d.get("anchors", [])
            ],
        }
        payload[d["bucket"]].append(item)

    return payload
