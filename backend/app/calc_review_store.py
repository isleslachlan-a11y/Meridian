"""Review Capture -- Postgres store for public.calc_reviews (Phase 2).

Connection construction lives in db.py (the single Postgres connection
factory), same as every other store module.

"Snapshot" = a specific, finalized public.calc_chains row (see
0020_calc_reviews.sql's own header, and CLAUDE.md's "Review Capture"
section) -- calc_reviews.snapshot_id is a plain calc_chains.id. Every
validation the DB trigger (calc_reviews_validate_insert) enforces
structurally is ALSO checked here first, with distinct exception types, for
the same "app-layer validation is a courtesy for a clean 4xx, the DB
constraint/trigger is what actually can't be bypassed" reason this codebase
uses everywhere else (see decision_record_store.py's AdmissibilityError for
the identical pattern against a deferred constraint trigger). In normal
operation the DB trigger is never actually reached -- these checks catch
everything first.

can_review/can_approve are ALWAYS re-resolved live from public.app_users
inside the function that needs them -- never trusted from the caller or
cached -- same convention card_gate.transition() already established for
the Promotion Gate.

promote_review() is the one function in this module that spans two logical
writes (a new decision_records row, via the EXISTING decision_record_store.
create_decision_record(), plus setting calc_reviews.promoted_decision_id) in
TWO separate connections/transactions, not one -- create_decision_record()
is reused as a black box, per this feature's own spec ("creates a decision
via the EXISTING decision API"), and does not accept an external connection
(unlike card_gate.transition()'s deliberate, testing-only `_conn` seam,
which its own docstring says must never be used by a real caller -- reusing
that pattern for a real production call site would violate the exact
convention it exists to establish). The concurrent-double-promote risk this
split could otherwise create is closed by SELECT ... FOR UPDATE on the
calc_reviews row FIRST: a second concurrent promote_review() call on the
SAME review blocks on that lock until the first transaction commits, then
sees promoted_decision_id already set and raises immediately, BEFORE ever
calling create_decision_record() a second time. The final guarded UPDATE
(... WHERE promoted_decision_id IS NULL) is belt-and-braces on top of the
lock, not the primary defence.
"""

from __future__ import annotations

import psycopg2.extras

from backend.app.decision_record_store import create_decision_record
from backend.app.profile_store import compute_initials, get_display_names
from db import get_connection

_REVIEW_COLUMNS = """
    id::text, tenant_id::text, snapshot_id::text, step_ref::text, reviewer_id::text,
    verdict, comment, promoted_decision_id::text, created_at
"""


class SnapshotNotFoundError(Exception):
    """snapshot_id has no calc_chains row, or belongs to a different tenant
    -- treated identically (404, not 403) so a caller can't distinguish
    "not found" from "not yours", same posture GET /decision-records/{id}
    already established."""


class SnapshotNotFinalizedError(Exception):
    """snapshot_id's calc_chains row exists but status != 'finalized' --
    reviewing a draft is meaningless, since any further edit to it silently
    forks a new chain id and orphans the review's implicit content
    guarantee."""


class StepNotFoundError(Exception):
    """step_ref has no calc_steps row at all."""


class StepNotInSnapshotError(Exception):
    """step_ref exists, but belongs to a different chain than snapshot_id."""


class InsufficientCapabilityError(Exception):
    """The caller's public.app_users row for this tenant has can_review =
    false (or no row at all)."""


class ReviewNotFoundError(Exception):
    """review_id has no calc_reviews row, or belongs to a different tenant."""


class ReviewNotPromotableError(Exception):
    """The review has comment = NULL (a bare 'accept') -- "this is a firm
    position" presupposes a real position was stated in text. Mirrors the
    DB's own calc_reviews_promotion_requires_comment CHECK."""


class ReviewAlreadyPromotedError(Exception):
    """promoted_decision_id is already set -- promotion is not idempotent,
    same "twice is a caller error, not a no-op" posture as calc_chains'
    own finalize_chain()/ChainAlreadyFinalizedError."""


class InvalidAnchorSelectionError(Exception):
    """A selected anchor (document_id, clause_id) pair does not match any
    of snapshot_id's own resolved (trust_tier='normative') input steps --
    never trust a client-supplied anchor pair directly; it must be pinned
    against the snapshot's own real, already-resolved citations."""


def _row_to_review(row: dict) -> dict:
    return dict(row)


def _require_can_review(cur, tenant_id: str, user_id: str) -> None:
    cur.execute(
        "SELECT can_review FROM public.app_users WHERE user_id = %s AND tenant_id = %s",
        (user_id, tenant_id),
    )
    cap_row = cur.fetchone()
    if cap_row is None or not cap_row["can_review"]:
        raise InsufficientCapabilityError(
            "reviewer must hold can_review to act on a calc-chain review"
        )


def get_reviewer_capabilities(tenant_id: str, user_id: str) -> dict:
    """Live, uncached read of the caller's can_review/can_approve -- for
    router-level gates on the draft-decision and promote endpoints (both of
    which need this check independently of create_review()'s own internal
    one, since neither goes through create_review()). No row for this
    tenant -> both False, never an error; "no capabilities" is a normal
    state, same posture list_review_queue() already established."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT can_review, can_approve FROM public.app_users "
                "WHERE user_id = %s AND tenant_id = %s",
                (user_id, tenant_id),
            )
            row = cur.fetchone()
            return dict(row) if row is not None else {"can_review": False, "can_approve": False}
    finally:
        conn.close()


def _require_finalized_snapshot(cur, snapshot_id: str, tenant_id: str) -> None:
    cur.execute(
        "SELECT status FROM public.calc_chains WHERE id = %s AND tenant_id = %s",
        (snapshot_id, tenant_id),
    )
    row = cur.fetchone()
    if row is None:
        raise SnapshotNotFoundError(f"snapshot_id {snapshot_id!r} not found")
    if row["status"] != "finalized":
        raise SnapshotNotFinalizedError(
            f"snapshot_id {snapshot_id!r} is not finalized (status={row['status']!r}) -- "
            f"reviewing a draft chain is not permitted."
        )


def _require_step_in_snapshot(cur, step_ref: str, snapshot_id: str) -> None:
    cur.execute("SELECT chain_id::text FROM public.calc_steps WHERE id = %s", (step_ref,))
    row = cur.fetchone()
    if row is None:
        raise StepNotFoundError(f"step_ref {step_ref!r} not found")
    if row["chain_id"] != snapshot_id:
        raise StepNotInSnapshotError(
            f"step_ref {step_ref!r} belongs to chain {row['chain_id']!r}, not snapshot_id {snapshot_id!r}"
        )


def create_review(
    tenant_id: str,
    reviewer_id: str,
    snapshot_id: str,
    verdict: str,
    comment: str | None = None,
    step_ref: str | None = None,
    _conn=None,
) -> dict:
    """verdict in {'accept', 'request_changes', 'comment'} -- an unrecognised
    value is left to the DB CHECK (calc_reviews_verdict_check) to reject; a
    plain client-input-shape error like this doesn't need its own app-layer
    courtesy exception, matching decision_record_store's own posture toward
    its narrower CHECKs.

    _conn: testing-only seam, mirrors card_gate.transition()'s own _conn
    parameter -- never pass this from a real caller. When given, this
    function uses the caller's connection and does NOT commit or close it,
    letting tests/test_calc_reviews_live.py wrap a call to this REAL
    function inside its own SAVEPOINT/ROLLBACK, proving genuine capability/
    finalized-snapshot/step-ownership validation against live Postgres
    without ever committing permanent data (calc_reviews rows are
    append-only and undeletable once real -- see 0020_calc_reviews.sql).
    """
    owns_connection = _conn is None
    conn = _conn if _conn is not None else get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            _require_can_review(cur, tenant_id, reviewer_id)
            _require_finalized_snapshot(cur, snapshot_id, tenant_id)
            if step_ref is not None:
                _require_step_in_snapshot(cur, step_ref, snapshot_id)

            cur.execute(
                f"""
                INSERT INTO public.calc_reviews
                    (tenant_id, snapshot_id, step_ref, reviewer_id, verdict, comment)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING {_REVIEW_COLUMNS}
                """,
                (tenant_id, snapshot_id, step_ref, reviewer_id, verdict, comment),
            )
            row = dict(cur.fetchone())
        if owns_connection:
            conn.commit()
        return _row_to_review(row)
    finally:
        if owns_connection:
            conn.close()


def list_reviews(tenant_id: str, snapshot_id: str) -> list[dict]:
    """Full review history for one snapshot, oldest first -- any tenant
    member may read (no capability gate on reading, matching
    calc_reviews_tenant_select's own RLS shape). Each row carries
    reviewer_display_name/reviewer_initials, batch-resolved (never one query
    per row), same pattern decision_record_store.list_review_queue()
    already established for author_display_name/author_initials."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_REVIEW_COLUMNS} FROM public.calc_reviews "
                f"WHERE snapshot_id = %s AND tenant_id = %s ORDER BY created_at ASC",
                (snapshot_id, tenant_id),
            )
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    distinct_reviewer_ids = sorted({r["reviewer_id"] for r in rows if r["reviewer_id"] is not None})
    names = get_display_names(distinct_reviewer_ids) if distinct_reviewer_ids else {}

    result = []
    for r in rows:
        d = _row_to_review(r)
        display_name = names.get(r["reviewer_id"]) if r["reviewer_id"] is not None else None
        d["reviewer_display_name"] = display_name
        d["reviewer_initials"] = compute_initials(display_name)
        result.append(d)
    return result


def get_review(tenant_id: str, review_id: str) -> dict | None:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_REVIEW_COLUMNS} FROM public.calc_reviews WHERE id = %s AND tenant_id = %s",
                (review_id, tenant_id),
            )
            row = cur.fetchone()
            return _row_to_review(dict(row)) if row is not None else None
    finally:
        conn.close()


def get_review_snapshot(tenant_id: str, review_id: str) -> dict | None:
    """The review's snapshot_id -- used by the draft-decision endpoint to
    load the chain-with-steps context (via calc_chain_store.
    get_chain_with_steps()) without duplicating that query here."""
    review = get_review(tenant_id, review_id)
    return review["snapshot_id"] if review is not None else None


def promote_review(
    tenant_id: str,
    review_id: str,
    promoted_by: str,
    question: str,
    decision: str,
    rationale: str,
    selected_anchors: list[dict] | None = None,
    drafted_by_model: bool = False,
    _conn=None,
) -> dict:
    """_conn: testing-only seam, same contract as create_review()'s own --
    never pass this from a real caller. IMPORTANT caveat specific to this
    function: create_decision_record() (called below) always opens and
    commits its OWN separate connection, regardless of _conn -- passing
    _conn here only makes THIS function's own reads/lock/final UPDATE
    rollback-safe. A test using _conn must therefore only exercise the
    validation paths that raise BEFORE create_decision_record() is reached
    (ReviewNotFoundError/ReviewNotPromotableError/ReviewAlreadyPromotedError/
    InvalidAnchorSelectionError) to stay genuinely zero-footprint -- the
    happy path (a real decision actually created) is proven live via HTTP
    instead (see _calc_reviews_phase2_live_http_check.py), the same
    established split card_gate's own Phase 2/Phase 5 live suites already
    use for an identical reason.

    selected_anchors: list of {"document_id": str, "clause_id": str} --
    each MUST match one of snapshot_id's own resolved (trust_tier=
    'normative') input steps, checked server-side (InvalidAnchorSelectionError
    otherwise); never trusted verbatim from the client. Converted to
    decision_record_store's own {"document_id", "clause_ref"} anchor shape
    (clause_id here == clause_ref there -- same value, different column name
    on the two sides) before calling create_decision_record(), which
    re-resolves each one for real via resolve_anchor() -- this function does
    not shortcut that resolution, only restricts the CANDIDATE set a caller
    may submit.

    project_id is read from the snapshot's own calc_chains row, server-side
    -- never accepted from the caller.

    source_kind='review_comment', source_ref=review_id -- the pre-reserved
    decision_records.source_kind slot for exactly this feature (see
    0018_decision_records.sql's own comment: "a future review-comment id").

    Raises ReviewNotFoundError / ReviewNotPromotableError (comment is None)
    / ReviewAlreadyPromotedError / InvalidAnchorSelectionError, or
    whatever create_decision_record() itself raises (AdmissibilityError,
    MissingSourceRefError, UnresolvedClauseError, etc. -- not re-wrapped).
    """
    selected_anchors = selected_anchors or []

    owns_connection = _conn is None
    conn = _conn if _conn is not None else get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            # Lock the review row FIRST -- this is what serializes a genuine
            # concurrent double-promote (see this module's own docstring).
            cur.execute(
                "SELECT id::text, tenant_id::text, snapshot_id::text, comment, "
                "promoted_decision_id::text FROM public.calc_reviews "
                "WHERE id = %s AND tenant_id = %s FOR UPDATE",
                (review_id, tenant_id),
            )
            review = cur.fetchone()
            if review is None:
                raise ReviewNotFoundError(f"review_id {review_id!r} not found")
            if review["comment"] is None:
                raise ReviewNotPromotableError(
                    f"review_id {review_id!r} has no comment (verdict='accept' with no "
                    f"text) -- nothing to promote."
                )
            if review["promoted_decision_id"] is not None:
                raise ReviewAlreadyPromotedError(
                    f"review_id {review_id!r} was already promoted to decision "
                    f"{review['promoted_decision_id']!r}."
                )

            cur.execute(
                "SELECT project_id::text FROM public.calc_chains WHERE id = %s",
                (review["snapshot_id"],),
            )
            chain_row = cur.fetchone()
            project_id = chain_row["project_id"] if chain_row is not None else None

            cur.execute(
                "SELECT document_id, clause_id FROM public.calc_steps "
                "WHERE chain_id = %s AND step_type = 'input' AND trust_tier = 'normative'",
                (review["snapshot_id"],),
            )
            valid_pairs = {(r["document_id"], r["clause_id"]) for r in cur.fetchall()}

            for a in selected_anchors:
                pair = (a["document_id"], a["clause_id"])
                if pair not in valid_pairs:
                    raise InvalidAnchorSelectionError(
                        f"({a['document_id']!r}, {a['clause_id']!r}) is not one of "
                        f"snapshot_id {review['snapshot_id']!r}'s own resolved input-step citations."
                    )

            anchors_for_decision = [
                {"document_id": a["document_id"], "clause_ref": a["clause_id"]}
                for a in selected_anchors
            ]

            # create_decision_record() opens and commits its OWN connection
            # -- deliberately not folded into this transaction, see this
            # module's own docstring. If it raises, the FOR UPDATE lock we
            # hold is released on conn.close() (finally, below) without
            # ever touching calc_reviews.
            new_decision = create_decision_record(
                tenant_id=tenant_id,
                author_id=promoted_by,
                question=question,
                decision=decision,
                rationale=rationale,
                project_id=project_id,
                source_kind="review_comment",
                source_ref=review_id,
                drafted_by_model=drafted_by_model,
                anchors=anchors_for_decision,
            )

            cur.execute(
                "UPDATE public.calc_reviews SET promoted_decision_id = %s "
                "WHERE id = %s AND tenant_id = %s AND promoted_decision_id IS NULL "
                f"RETURNING {_REVIEW_COLUMNS}",
                (new_decision["id"], review_id, tenant_id),
            )
            updated = cur.fetchone()
            if updated is None:
                # Belt-and-braces: the FOR UPDATE lock above should make
                # this unreachable in practice (a genuinely concurrent
                # second call blocks until we commit, then sees
                # promoted_decision_id already set and raises above,
                # before ever reaching create_decision_record()). Surfaced
                # loudly, never silently swallowed, if it's ever hit.
                raise ReviewAlreadyPromotedError(
                    f"review_id {review_id!r} was promoted concurrently."
                )
            updated = dict(updated)
        if owns_connection:
            conn.commit()
    finally:
        if owns_connection:
            conn.close()

    updated["decision"] = new_decision
    return updated
