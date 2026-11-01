"""Version-aware decay -- Phase 2: the decay job itself.

Detects, deterministically, whether a firm decision's anchored clause
changed between two editions of the same standard, and reacts through
card_gate (never a direct status write). Additive: corpus_gate is never
touched, parsers are never touched, this module only reacts to a corpus
document's edition change after corpus_document_registry has already
recorded it -- it does not participate in that transition.

── Trigger mechanism (Phase 0's own Option B, confirmed) ───────────────────
There is no live "a document became production" event anywhere in this
codebase (Phase 0 found corpus status is a static manifest literal, and
corpus_documents structurally has no per-document status at all). The real,
existing moment an edition change happens is
_corpus_document_registry_phase2_reconcile.py's own reconcile() writing a
new is_current=true row for a standard_id that already had a different
current document_key -- that script now calls run_decay() directly,
in-process, right after committing the edition flip, once per (tenant, old,
new) pair. See that script's own updated docstring for the extension this
required (it previously had no mechanism to retire an old edition's
is_current flag at all -- a real, independent gap found while wiring this
in, not something version-aware decay itself needed to invent from nothing).

── LLM-never-computes ───────────────────────────────────────────────────────
Every comparison in this module is a deterministic string comparison
(_normalize_text() + equality) against real clause text pulled from
rag.indexer.resolve_clause_text(). No model call exists anywhere in this
file. An optional Haiku summary of a diff (Phase 3's own "Review surface"
feature) is a presentation-layer convenience generated AFTER a finding
already exists, never a second opinion on whether one exists.

── Idempotency -- the real mechanism, and why it's per-anchor, not just
   per-run ───────────────────────────────────────────────────────────────────
"Re-running produces no duplicate anchors, transitions, or findings" is
checked per anchor, not merely once at the top of a run, because each
per-decision action below is independently, immediately committed (see the
atomicity note on _process_candidate() for why) -- a run that fails partway
through has ALREADY durably applied every decision it got to before the
failure, so a retry (a NEW decay_runs row for the same pair) must skip
exactly the anchors a prior run for this pair already recorded a finding
for, not redo them. _already_processed() is that check, run before any
comparison or write for a given anchor. decay_runs_one_succeeded_per_pair
(0021's own partial unique index) is the coarser, structural backstop for
the common case (the same trigger firing twice after a prior SUCCESS) --
run_decay() checks for an existing succeeded run first and no-ops entirely
if one exists, which is the cheap, common-case short-circuit; the per-anchor
check is what makes a retry-after-FAILURE safe, which that index alone
cannot guarantee (it only prevents a second *succeeded* row, not a second
*attempt*). decision_record_anchors_unique_per_clause (0022, added while
building this) is the DB-level backstop underneath the per-anchor
carry-forward insert specifically.

── Atomicity -- reported, not assumed ──────────────────────────────────────
card_gate.transition()'s _conn testing seam must never be passed by a real
caller (Hard Constraint, see CLAUDE.md's "Decision Retrieval"/"Promotion
Gate" sections) -- so a single externally-held transaction spanning BOTH a
card_gate transition AND this module's own inserts is not available. Per-
decision atomicity (the prompt's own explicitly allowed alternative to
whole-run atomicity) is what's actually achievable, and is what's built:
  - "unchanged" (carry forward): one INSERT (new anchor) + one INSERT (the
    finding), in ONE transaction this module fully controls -- genuinely
    atomic, both commit or neither does.
  - "changed"/"missing" (flag): card_gate.transition() first (its own,
    separate, already-committed transaction) if the decision is currently
    canonical, THEN this module's own finding INSERT. If the transition
    succeeds but the finding insert then fails, the decision is correctly
    already flagged needs_review (the safety-critical action) but its
    diff/audit record would be missing -- an accepted, narrow gap, chosen
    deliberately over the reverse ordering (which would risk recording a
    finding for a transition that never actually happened). Named here, not
    silently assumed away.
A run-level exception always marks the run 'failed' with the error and
re-raises (fail loud) -- but per-decision work already committed before the
failure point is NOT and cannot be rolled back; "does not partially apply"
is satisfied at the level of "the run record honestly reports what it
actually got through", not by undoing already-durable per-decision changes.
"""
from __future__ import annotations

import re
import sys

import psycopg2
import psycopg2.extras

import card_gate
from backend.app.corpus_document_registry import resolve_document
from db import get_connection
from rag.indexer import resolve_clause_text

_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_text(text: str) -> str:
    """Whitespace/formatting normalisation ONLY, per the originating
    prompt's own explicit scope -- collapse any run of whitespace
    (spaces/tabs/newlines) to a single space and strip the ends. Deliberately
    does NOT lowercase or strip punctuation: a genuine case or wording change
    in clause text is a real difference this feature exists to catch, not
    noise to normalise away. Pure, DB-free, directly unit-tested."""
    return _WHITESPACE_RE.sub(" ", text).strip()


def _compare(old_text: str, new_text: str | None) -> str:
    """Pure classification -- no I/O. new_text=None means the clause could
    not be resolved at all in the new edition ('missing', per the
    originating prompt's own explicit rule: a missing clause is treated as
    changed for transition purposes, but recorded under its own distinct
    outcome label -- see 0021_version_aware_decay.sql's
    decay_findings_new_text_null_iff_missing CHECK). Clause renumbering is
    never inferred -- if a clause moved to a different clause_id in the new
    edition, this function has no way to know and correctly reports
    'missing' for the old clause_id, per the originating prompt's own
    explicit instruction."""
    if new_text is None:
        return "missing"
    if _normalize_text(old_text) == _normalize_text(new_text):
        return "unchanged"
    return "changed"


def _already_processed(conn, old_doc_id: str, new_doc_id: str, anchor_id: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1 FROM public.decay_findings df
            JOIN public.decay_runs dr ON dr.id = df.decay_run_id
            WHERE df.old_anchor_id = %s
              AND dr.old_corpus_document_id = %s
              AND dr.new_corpus_document_id = %s
            LIMIT 1
            """,
            (anchor_id, old_doc_id, new_doc_id),
        )
        return cur.fetchone() is not None


def _fetch_candidates(conn, tenant_id: str, old_doc_id: str) -> list[dict]:
    """Every canonical-or-needs_review decision anchored to old_doc_id, for
    this tenant. needs_review decisions are included deliberately (per the
    originating prompt's own wording) -- not to re-flag them (there is no
    needs_review->needs_review edge in card_gate, and none is attempted),
    but so an approver reviewing an ALREADY-flagged decision for an unrelated
    reason also sees this clause's diff, if one exists."""
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT dra.id AS anchor_id, dra.decision_id, dra.clause_ref, dr.status
            FROM public.decision_record_anchors dra
            JOIN public.decision_records dr ON dr.id = dra.decision_id
            WHERE dra.corpus_document_id = %s
              AND dr.tenant_id = %s
              AND dr.status IN ('canonical', 'needs_review')
            """,
            (old_doc_id, tenant_id),
        )
        return [dict(r) for r in cur.fetchall()]


def _carry_forward(conn, *, decision_id: str, new_doc_id: str, clause_ref: str,
                    new_edition: str, run_id: str, old_anchor_id: str,
                    old_text: str, owns_connection: bool) -> None:
    """One transaction: the new anchor row (carried_forward=true) and the
    'unchanged' finding, together -- see this module's own header for why
    this pairing specifically is genuinely atomic where the 'flagged' path
    cannot be.

    owns_connection: whether THIS call may commit -- must be False whenever
    conn is a caller-supplied _conn (run_decay()'s own testing seam), or
    this function's own commit() would end the caller's entire transaction
    for real, destroying any SAVEPOINT it was relying on. This exact
    mistake, in this function's own first version (an unconditional
    conn.commit() at the end), is what caused
    _version_aware_decay_phase2_verify.py's rollback-only live verification
    to commit for real on its first run -- a genuine, permanent, incorrect
    card_gate transition on a real decision, and a real flip of
    AS/NZS 3500.1:2021's own is_current flag, both found and corrected by
    hand immediately (see that incident's own trail: decay_run
    5605ee31-3146-4064-839e-c43f73201ddb, and the corrective
    needs_review->canonical transition on decision 734bc3be-...). Phase 5's
    own CLAUDE.md section records this incident properly; never make this
    unconditional again regardless."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.decision_record_anchors
                (decision_id, corpus_document_id, clause_ref, standard_version, carried_forward)
            VALUES (%s, %s, %s, %s, true)
            """,
            (decision_id, new_doc_id, clause_ref, new_edition),
        )
        cur.execute(
            """
            INSERT INTO public.decay_findings
                (decay_run_id, decision_id, old_anchor_id, clause_ref, old_text, new_text, outcome)
            VALUES (%s, %s, %s, %s, %s, %s, 'unchanged')
            """,
            (run_id, decision_id, old_anchor_id, clause_ref, old_text, old_text),
        )
    if owns_connection:
        conn.commit()


def _record_finding(conn, *, run_id: str, decision_id: str, old_anchor_id: str,
                     clause_ref: str, old_text: str, new_text: str | None, outcome: str,
                     owns_connection: bool) -> None:
    """owns_connection: see _carry_forward()'s own docstring -- same rule,
    same incident, same reason."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.decay_findings
                (decay_run_id, decision_id, old_anchor_id, clause_ref, old_text, new_text, outcome)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (run_id, decision_id, old_anchor_id, clause_ref, old_text, new_text, outcome),
        )
    if owns_connection:
        conn.commit()


def _process_candidate(conn, *, tenant_id: str, run_id: str, old_doc: dict, new_doc: dict,
                        candidate: dict, _conn=None) -> str:
    """Returns 'skipped' | 'unchanged' | 'flagged'. Raises on an unexpected,
    should-be-impossible condition (the old clause failing to resolve at
    all) or if card_gate.transition() itself raises -- both propagate to the
    caller, which marks the whole run failed. Fail loud, per this feature's
    own explicit working rule; never silently skip a candidate that looked
    wrong.

    _conn: forwarded to card_gate.transition() -- see run_decay()'s own
    docstring for what this seam is and the hard rule that no real caller
    ever passes it."""
    anchor_id = candidate["anchor_id"]
    decision_id = candidate["decision_id"]
    clause_ref = candidate["clause_ref"]
    decision_status = candidate["status"]

    if _already_processed(conn, old_doc["id"], new_doc["id"], anchor_id):
        return "skipped"

    old_text = resolve_clause_text(old_doc["document_key"], clause_ref)
    if old_text is None:
        raise RuntimeError(
            f"Old clause text not found for {old_doc['document_key']} Cl. {clause_ref} "
            f"(anchor {anchor_id}) -- should be impossible, this anchor was already resolved "
            f"once when it was created."
        )

    new_text = resolve_clause_text(new_doc["document_key"], clause_ref)
    outcome = _compare(old_text, new_text)

    if outcome == "unchanged":
        _carry_forward(
            conn, decision_id=decision_id, new_doc_id=new_doc["id"], clause_ref=clause_ref,
            new_edition=new_doc["edition"], run_id=run_id, old_anchor_id=anchor_id, old_text=old_text,
            owns_connection=_conn is None,
        )
        return "unchanged"

    if decision_status == "canonical":
        card_gate.transition(
            "decision", decision_id, "needs_review",
            tenant_id=tenant_id, actor_kind="system",
            note=(
                f"Version-aware decay: Cl. {clause_ref} is {outcome} between the "
                f"{old_doc['edition']} and {new_doc['edition']} editions of "
                f"{old_doc['standard_id']} -- see decay_run {run_id}."
            ),
            _conn=_conn,
        )
    _record_finding(
        conn, run_id=run_id, decision_id=decision_id, old_anchor_id=anchor_id,
        clause_ref=clause_ref, old_text=old_text, new_text=new_text, outcome=outcome,
        owns_connection=_conn is None,
    )
    return "flagged"


def run_decay(tenant_id: str, old_document_key: str, new_document_key: str, *, _conn=None) -> dict:
    """Entry point -- called by _corpus_document_registry_phase2_reconcile.py
    once per (tenant, old, new) pair, right after that script's own edition
    flip commits. Returns the final decay_runs row as a dict.

    Raises ValueError before creating any row if old/new don't share a
    standard_id (a genuine caller error, not a data condition this job
    should ever silently tolerate).

    _conn is a TESTING SEAM ONLY -- never pass this from a real caller, same
    rule and same reason as card_gate.transition()'s own _conn (see that
    function's docstring): decision_records/card_transitions/decay_findings
    are all permanent, so a normal test run of this real function would
    otherwise leave permanent rows (and a real, committed card_gate
    transition) behind on every run. When given, this function and every
    helper it calls (including the inner card_gate.transition() call) use
    THAT connection and never commit or close it -- the caller owns
    transaction control entirely, typically a SAVEPOINT/ROLLBACK TO
    SAVEPOINT wrapping a real end-to-end call to this real function."""
    old_doc = resolve_document(tenant_id, document_key=old_document_key, _conn=_conn)
    new_doc = resolve_document(tenant_id, document_key=new_document_key, _conn=_conn)
    if old_doc["standard_id"] != new_doc["standard_id"]:
        raise ValueError(
            f"run_decay() called with documents from different standards: "
            f"{old_document_key!r} (standard_id={old_doc['standard_id']!r}) vs. "
            f"{new_document_key!r} (standard_id={new_doc['standard_id']!r})."
        )

    owns_connection = _conn is None
    conn = _conn if _conn is not None else get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM public.decay_runs WHERE tenant_id=%s AND old_corpus_document_id=%s "
                "AND new_corpus_document_id=%s AND status='succeeded'",
                (tenant_id, old_doc["id"], new_doc["id"]),
            )
            if cur.fetchone():
                print(
                    f"[version_decay] a succeeded run already exists for tenant={tenant_id} "
                    f"{old_document_key!r} -> {new_document_key!r} -- no-op.",
                    file=sys.stderr,
                )
                return {"status": "succeeded", "no_op": True}

        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "INSERT INTO public.decay_runs (tenant_id, old_corpus_document_id, "
                "new_corpus_document_id, status) VALUES (%s, %s, %s, 'running') RETURNING id",
                (tenant_id, old_doc["id"], new_doc["id"]),
            )
            run_id = str(cur.fetchone()["id"])
        if owns_connection:
            conn.commit()

        checked = unchanged = flagged = 0
        try:
            candidates = _fetch_candidates(conn, tenant_id, old_doc["id"])
            for candidate in candidates:
                result = _process_candidate(
                    conn, tenant_id=tenant_id, run_id=run_id, old_doc=old_doc, new_doc=new_doc,
                    candidate=candidate, _conn=_conn,
                )
                if result == "skipped":
                    continue
                checked += 1
                if result == "unchanged":
                    unchanged += 1
                else:
                    flagged += 1
        except Exception as exc:
            # _finish_run() always raises when reraise is given -- it never
            # returns in this branch; this call's own non-return is correct,
            # not a bug.
            _finish_run(tenant_id, run_id, status="failed", checked=checked, unchanged=unchanged,
                        flagged=flagged, error=str(exc), conn=conn, owns_connection=owns_connection,
                        reraise=exc)

        return _finish_run(tenant_id, run_id, status="succeeded", checked=checked, unchanged=unchanged,
                            flagged=flagged, error=None, conn=conn, owns_connection=owns_connection)
    finally:
        if owns_connection:
            conn.close()


def _finish_run(tenant_id: str, run_id: str, *, status: str, checked: int, unchanged: int,
                 flagged: int, error: str | None, conn, owns_connection: bool,
                 reraise: Exception | None = None) -> dict:
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            "UPDATE public.decay_runs SET status=%s, finished_at=now(), decisions_checked=%s, "
            "unchanged=%s, flagged=%s, error=%s WHERE id=%s AND tenant_id=%s "
            "RETURNING id::text, status, decisions_checked, unchanged, flagged, error",
            (status, checked, unchanged, flagged, error, run_id, tenant_id),
        )
        row = dict(cur.fetchone())
    if owns_connection:
        conn.commit()
    print(f"[version_decay] run {run_id} finished: {row}", file=sys.stderr)
    if reraise is not None:
        raise reraise
    return row
