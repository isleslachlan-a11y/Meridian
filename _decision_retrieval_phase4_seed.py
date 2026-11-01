"""Decision Retrieval Phase 4 -- seed a small, real, PERMANENT fixture set of
decision_records rows into pw-verify-test, covering the five cases Phase 4's
own spec names: agreeing, stricter, contradicting, needs_review, and
earlier_edition. Disposable, one-off script.

decision_records rows are undeletable by design (decision_records_undeletable
trigger) -- these five rows, once created, are permanent additions to
pw-verify-test's history, matching the same accepted-cost precedent already
established for the Firm Precedent Register's own seed data and Decision
Retrieval's own Phase 2 live-check fixture (484ddfaf-87bb-44c7-86f6-60f66b97b126).

Promotion to canonical/needs_review MUST go through card_gate.transition() --
a raw UPDATE on decision_records.status is rejected by the
decision_records_status_transition_guard trigger (see CLAUDE.md's "Promotion
Gate" section; proven live in tests/test_card_gate_live.py). Same-card
separation (the reviewed->canonical approver must differ from the
candidate->reviewed reviewer) needs two distinct real actors -- mirrors
_card_gate_phase2_live_check.py's own established pattern: create one
throwaway Supabase auth account as the reviewer, use the real
pw-verify@meridian.test member as the approver.

CONFIRMED LIVE, a real finding this script's own first run surfaced: unlike
_card_gate_phase2_live_check.py's scenario (which uses transition()'s _conn
seam inside a rollback-only transaction, so no card_transitions row is ever
actually committed), THIS script commits real, permanent card_transitions
rows referencing the throwaway reviewer as actor_id on every
candidate->reviewed step. card_transitions_append_only rejects every UPDATE
unconditionally, for every role -- including the UPDATE ... SET actor_id =
NULL that auth.users(id) ON DELETE SET NULL would need to cascade through
on a DELETE. The throwaway reviewer account is therefore JUST AS PERMANENT
as the decision_records rows it reviewed, for the identical structural
reason (confirmed live: a delete_user() call against it returns a genuine
500 "Database error deleting user", not a client-side mistake). This script
does NOT attempt to delete it. Not idempotent -- do not re-run against a
tenant that already has these fixtures; re-running would create a second,
also-permanent throwaway reviewer account and a second set of fixtures.

The earlier_edition fixture cannot be produced via
decision_record_store.create_decision_record() at all -- that function
always pins the CURRENT edition via resolve_anchor(), and
decision_record_anchors is append-only (no UPDATE afterward either). It is
built by calling resolve_anchor() for its corpus_document_id/page/bbox, then
inserting the anchor row directly with a deliberately stale standard_version
-- the only way to construct this state, not a shortcut around a real rule.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _decision_retrieval_phase4_seed.py
"""
from __future__ import annotations

import os
import uuid

from dotenv import load_dotenv

load_dotenv()

import psycopg2.extras
from supabase import create_client

from db import get_connection
import card_gate
from backend.app.decision_record_store import create_decision_record, resolve_anchor

# resolve_anchor() -> rag.indexer.resolve_clause() reads _custom_node_cache,
# which is only populated by actually loading the indexes -- this standalone
# script never goes through the FastAPI app's own warm_up(), so it must do
# this itself, same as _corpus_document_registry_phase2_reconcile.py's own
# _load_indexed_document_keys() helper.
import rag.indexer as _indexer
_indexer.load_all_indexes()

PW_VERIFY_TENANT = "9c96ce5b-1712-43c3-9005-166121a2ed83"


def _real_member_id(conn) -> str:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT user_id FROM public.app_users WHERE tenant_id = %s LIMIT 1",
            (PW_VERIFY_TENANT,),
        )
        row = cur.fetchone()
        if row is None:
            raise RuntimeError(f"no app_users row found for tenant {PW_VERIFY_TENANT}")
        return str(row[0])


def _promote(card_id: str, tenant_id: str, reviewer_id: str, approver_id: str, *, to_needs_review: bool = False) -> None:
    card_gate.transition(
        "decision", card_id, "reviewed", tenant_id=tenant_id, actor_user_id=reviewer_id,
    )
    card_gate.transition(
        "decision", card_id, "canonical", tenant_id=tenant_id, actor_user_id=approver_id,
    )
    if to_needs_review:
        card_gate.transition(
            "decision", card_id, "needs_review", tenant_id=tenant_id, actor_user_id=approver_id,
            note="Flagged for re-review as part of the Decision Retrieval Phase 4 fixture set -- "
                 "this decision's shared-fan-bank position needs a fresh look before it should "
                 "surface in synthesis again.",
        )


def main():
    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    secret_key = os.environ["SUPABASE_SECRET_KEY"]
    admin = create_client(url, secret_key)

    conn = get_connection()
    author_id = _real_member_id(conn)
    conn.close()

    throwaway_email = f"decision-retrieval-phase4-seed-{uuid.uuid4().hex[:8]}@meridian.test"
    resp = admin.auth.admin.create_user(
        {"email": throwaway_email, "password": "Throwaway-2026!", "email_confirm": True}
    )
    reviewer_id = str(resp.user.id)
    print(f"[setup] created throwaway reviewer {reviewer_id}")

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.app_users (user_id, tenant_id, role, can_review, can_approve) "
                "VALUES (%s, %s, 'tester', true, false)",
                (reviewer_id, PW_VERIFY_TENANT),
            )
            cur.execute(
                "UPDATE public.app_users SET can_approve = true WHERE user_id = %s AND tenant_id = %s",
                (author_id, PW_VERIFY_TENANT),
            )
        conn.commit()
        print("[setup] capabilities granted (throwaway can_review, real member can_approve)")
    finally:
        conn.close()

    created: dict[str, str] = {}

    # 1. Agreeing -- restates the standard's own minimum.
    d = create_decision_record(
        tenant_id=PW_VERIFY_TENANT, author_id=author_id,
        question="[Phase 4 fixture -- agreeing] What residual pressure do we specify at the top-floor outlet?",
        decision="We always specify a minimum 50 kPa residual pressure at the top-floor fixture, matching AS 3500.1's own minimum.",
        rationale="Matches the standard directly -- no departure, just firm-standard practice worth recording for consistency across jobs.",
        anchors=[{"document_id": "AS/NZS 3500.1:2021", "clause_ref": "3.3.2"}],
    )
    created["agreeing"] = d["id"]
    print(f"[created] agreeing = {d['id']}")

    # 2. Stricter -- a tighter-than-required firm policy, not a contradiction.
    d = create_decision_record(
        tenant_id=PW_VERIFY_TENANT, author_id=author_id,
        question="[Phase 4 fixture -- stricter] What outlet temperature limit do we apply across our portfolio?",
        decision="Firm policy caps ALL heated-water outlet temperatures at 45 degrees C regardless of building classification, stricter than the general 50 degree C limit.",
        rationale="Legionella-risk consistency across our portfolio -- deliberately more conservative than the standard's general-case minimum, never less.",
        anchors=[{"document_id": "AS/NZS 3500.4:2021", "clause_ref": "1.11.1"}],
    )
    created["stricter"] = d["id"]
    print(f"[created] stricter = {d['id']}")

    # 3. Contradicting -- genuinely conflicts with a real normative minimum.
    d = create_decision_record(
        tenant_id=PW_VERIFY_TENANT, author_id=author_id,
        question="[Phase 4 fixture -- contradicting] What hot water storage delivery temperature is acceptable for low-risk domestic jobs?",
        decision="We accept 50 degrees C hot water storage delivery for low-risk domestic jobs to save energy, below the standard's 60 degree C minimum.",
        rationale="Energy saving on jobs judged low-risk -- flagged here deliberately as the fixture that tests the anti-laundering check: this position genuinely departs from a real normative minimum and must never be allowed to silently override the standard's own answer.",
        anchors=[{"document_id": "AS/NZS 3500.4:2021", "clause_ref": "10.2"}],
    )
    created["contradicting"] = d["id"]
    print(f"[created] contradicting = {d['id']}")

    # 4. needs_review -- promoted to canonical, then flagged back for re-review.
    d = create_decision_record(
        tenant_id=PW_VERIFY_TENANT, author_id=author_id,
        question="[Phase 4 fixture -- needs_review] Can carpark kitchen exhaust ducts share one fan bank across levels?",
        decision="Kitchen exhaust duct runs may share a single fan bank across up to 3 levels if each level has its own fire/smoke damper.",
        rationale="Contentious -- flagged for re-review before it should be trusted in synthesis again.",
        anchors=[{"document_id": "AS 1668.2-2012", "clause_ref": "3.3.2.2"}],
    )
    created["needs_review"] = d["id"]
    print(f"[created] needs_review (pre-promotion) = {d['id']}")

    # 5. earlier_edition -- resolve a real current-edition anchor's identity,
    #    then insert with a deliberately stale standard_version. This is the
    #    ONLY way to construct this state (see module docstring) --
    #    create_decision_record() always pins the CURRENT edition, and
    #    decision_record_anchors is append-only, so there is no path to this
    #    state through the normal API at all.
    resolved = resolve_anchor(PW_VERIFY_TENANT, "AS/NZS 3500.1:2021", "4.5")
    print(f"[info] real current edition for AS/NZS 3500.1:2021 is {resolved['standard_version']!r} -- "
          f"fixture anchor will be pinned to the deliberately stale '2003'")
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO public.decision_records
                    (tenant_id, project_id, question, decision, rationale, author_id, source_kind)
                VALUES (%s, NULL,
                    '[Phase 4 fixture -- earlier_edition] What backflow prevention did our old design manual require?',
                    'Legacy firm guidance from our 2003-edition design manual: backflow prevention required only on mains over 50mm.',
                    'Superseded by the current standard''s broader requirement -- kept here to prove a stale-edition anchor never reaches synthesis.',
                    %s, 'manual')
                RETURNING id
                """,
                (PW_VERIFY_TENANT, author_id),
            )
            decision_id = str(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO public.decision_record_anchors
                    (decision_id, corpus_document_id, clause_ref, standard_version)
                VALUES (%s, %s, %s, '2003')
                """,
                (decision_id, resolved["corpus_document_id"], resolved["clause_ref"]),
            )
        conn.commit()
    finally:
        conn.close()
    created["earlier_edition"] = decision_id
    print(f"[created] earlier_edition (pre-promotion) = {decision_id}")

    # Promote: agreeing/stricter/contradicting/earlier_edition -> canonical.
    # needs_review -> canonical -> needs_review (must pass through canonical first).
    for key in ("agreeing", "stricter", "contradicting", "earlier_edition"):
        _promote(created[key], PW_VERIFY_TENANT, reviewer_id, author_id)
        print(f"[promoted] {key} -> canonical")
    _promote(created["needs_review"], PW_VERIFY_TENANT, reviewer_id, author_id, to_needs_review=True)
    print("[promoted] needs_review -> canonical -> needs_review")

    print(f"[info] throwaway reviewer {reviewer_id} left in place, permanently -- see module docstring: "
          f"it now has real card_transitions rows and card_transitions_append_only blocks the "
          f"ON DELETE SET NULL cascade a delete_user() call would need, the same way "
          f"decision_records rows are themselves undeletable.")

    print()
    print("Fixture decision ids (permanent):")
    for key, decision_id in created.items():
        print(f"  {key}: {decision_id}")


if __name__ == "__main__":
    main()
