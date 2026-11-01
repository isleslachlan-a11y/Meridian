"""card_gate Phase 2 -- live sanity check of the real transition() function,
using its _conn testing seam so no decision_records/card_transitions data is
ever committed. Disposable.

Same-card separation genuinely needs a SECOND real actor (reviewer !=
approver) -- isleslachlan tenant has exactly one real member, so this script
creates a genuine throwaway second member via Supabase's admin API (same
established pattern as _conversation_ownership_phase2_apply.py), uses it as
the approver throughout, then deletes it (both the app_users row and the
auth account) at the end. Unlike decision_records, app_users/auth.users rows
ARE cleanly deletable -- this cleanup is real and complete, not accepted
permanent cost the way decision_records rows are.
"""
import os
import uuid

from dotenv import load_dotenv

load_dotenv()

from db import get_connection
import card_gate

ISLESLACHLAN_TENANT = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"
REVIEWER = "88ac4256-b87d-4bd6-be2c-548799ba4003"


def main():
    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    secret_key = os.environ["SUPABASE_SECRET_KEY"]
    admin = create_client(url, secret_key)

    throwaway_email = f"card-gate-phase2-check-{uuid.uuid4().hex[:8]}@meridian.test"
    resp = admin.auth.admin.create_user(
        {"email": throwaway_email, "password": "Throwaway-2026!", "email_confirm": True}
    )
    approver_id = str(resp.user.id)
    print(f"[setup] created throwaway approver {approver_id}")

    orig_review, orig_approve = None, None
    conn = get_connection()
    conn.autocommit = False
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO public.app_users (user_id, tenant_id, role, can_review, can_approve) "
            "VALUES (%s, %s, 'tester', false, true)",
            (approver_id, ISLESLACHLAN_TENANT),
        )
        conn.commit()
        print("[setup] throwaway approver added to isleslachlan tenant with can_approve=true")

        cur.execute("SELECT id FROM public.projects WHERE tenant_id = %s LIMIT 1", (ISLESLACHLAN_TENANT,))
        project_id = cur.fetchone()[0]

        cur.execute(
            "SELECT can_review, can_approve FROM public.app_users WHERE user_id=%s AND tenant_id=%s",
            (REVIEWER, ISLESLACHLAN_TENANT),
        )
        orig_review, orig_approve = cur.fetchone()
        # REVIEWER gets BOTH capabilities -- "one user may hold both, but not
        # on the same card" is the exact scenario same-card separation (test
        # #2 below) needs to actually exercise: without can_approve too,
        # REVIEWER's own reviewed->canonical attempt would be rejected by the
        # capability check before ever reaching the separation check, which
        # would test the wrong thing entirely (confirmed live -- this was
        # this script's own first bug, not card_gate.py's).
        cur.execute(
            "UPDATE public.app_users SET can_review=true, can_approve=true WHERE user_id=%s AND tenant_id=%s",
            (REVIEWER, ISLESLACHLAN_TENANT),
        )
        conn.commit()

        def insert_decision():
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, source_kind) "
                "VALUES (%s,%s,'q','d','r',%s,'manual') RETURNING id",
                (ISLESLACHLAN_TENANT, project_id, REVIEWER),
            )
            return cur.fetchone()[0]

        # 1. Full happy path: candidate -> reviewed (REVIEWER) -> canonical
        #    (APPROVER) -> needs_review (system) -> canonical (APPROVER).
        cur.execute("SAVEPOINT sp")
        decision_id = insert_decision()
        r1 = card_gate.transition(
            "decision", decision_id, "reviewed",
            tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, _conn=conn,
        )
        assert r1["card"]["status"] == "reviewed", r1
        print("[proof] candidate -> reviewed:", r1["transition_id"])

        r2 = card_gate.transition(
            "decision", decision_id, "canonical",
            tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id, _conn=conn,
        )
        assert r2["card"]["status"] == "canonical", r2
        print("[proof] reviewed -> canonical (distinct approver):", r2["transition_id"])

        r3 = card_gate.transition(
            "decision", decision_id, "needs_review",
            tenant_id=ISLESLACHLAN_TENANT, actor_kind="system", actor_user_id=None,
            note="standard amended", _conn=conn,
        )
        assert r3["card"]["status"] == "needs_review", r3
        print("[proof] canonical -> needs_review (system actor):", r3["transition_id"])

        r4 = card_gate.transition(
            "decision", decision_id, "canonical",
            tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id,
            note="re-reviewed, still correct", _conn=conn,
        )
        assert r4["card"]["status"] == "canonical", r4
        print("[proof] needs_review -> canonical:", r4["transition_id"])
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 2. Same-card separation: the SAME user reviewed the card -- their
        #    own reviewed->canonical attempt must be rejected.
        cur.execute("SAVEPOINT sp")
        decision_id2 = insert_decision()
        card_gate.transition(
            "decision", decision_id2, "reviewed",
            tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, _conn=conn,
        )
        try:
            card_gate.transition(
                "decision", decision_id2, "canonical",
                tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, _conn=conn,
            )
            raise AssertionError("same-card separation: expected SameCardSeparationError")
        except card_gate.SameCardSeparationError as exc:
            print("[proof] same-card separation correctly rejected:", exc)
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 3. Missing capability -- a user with neither capability attempts
        #    candidate->reviewed.
        cur.execute("SAVEPOINT sp")
        decision_id3 = insert_decision()
        try:
            card_gate.transition(
                "decision", decision_id3, "reviewed",
                tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id, _conn=conn,  # approver has no can_review
            )
            raise AssertionError("missing capability: expected InsufficientCapabilityError")
        except card_gate.InsufficientCapabilityError as exc:
            print("[proof] missing can_review correctly rejected:", exc)
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 4. Illegal transition pair (candidate -> canonical, skipping reviewed).
        cur.execute("SAVEPOINT sp")
        decision_id4 = insert_decision()
        try:
            card_gate.transition(
                "decision", decision_id4, "canonical",
                tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id, _conn=conn,
            )
            raise AssertionError("illegal pair: expected IllegalTransitionError")
        except card_gate.IllegalTransitionError as exc:
            print("[proof] candidate->canonical (skipping reviewed) correctly rejected:", exc)
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 5. Missing note where required.
        cur.execute("SAVEPOINT sp")
        decision_id5 = insert_decision()
        try:
            card_gate.transition(
                "decision", decision_id5, "rejected",
                tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, note=None, _conn=conn,
            )
            raise AssertionError("missing note: expected NoteRequiredError")
        except card_gate.NoteRequiredError as exc:
            print("[proof] missing note on ->rejected correctly rejected:", exc)
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 6. Supersession: card A reaches canonical (via both distinct
        #    actors), card B (successor) reaches canonical, then A is
        #    superseded by B.
        cur.execute("SAVEPOINT sp")
        card_a = insert_decision()
        card_gate.transition("decision", card_a, "reviewed", tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, _conn=conn)
        card_gate.transition("decision", card_a, "canonical", tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id, _conn=conn)

        card_b = insert_decision()
        card_gate.transition("decision", card_b, "reviewed", tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, _conn=conn)
        card_gate.transition("decision", card_b, "canonical", tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id, _conn=conn)

        r_super = card_gate.transition(
            "decision", card_a, "superseded",
            tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id,
            successor_card_id=card_b, _conn=conn,
        )
        assert r_super["card"]["status"] == "superseded"
        assert str(r_super["card"]["superseded_by"]) == str(card_b)
        print("[proof] canonical -> superseded via successor already canonical: succeeded, superseded_by set correctly")

        # Successor NOT yet canonical -> rejected by InvalidSuccessorError
        # specifically (not IllegalTransitionError).
        card_d = insert_decision()
        card_gate.transition("decision", card_d, "reviewed", tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, _conn=conn)
        card_gate.transition("decision", card_d, "canonical", tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id, _conn=conn)
        card_e = insert_decision()  # deliberately left at 'candidate'
        try:
            card_gate.transition(
                "decision", card_d, "superseded",
                tenant_id=ISLESLACHLAN_TENANT, actor_user_id=approver_id,
                successor_card_id=card_e, _conn=conn,
            )
            raise AssertionError("successor not canonical: expected InvalidSuccessorError")
        except card_gate.InvalidSuccessorError as exc:
            print("[proof] successor not yet canonical correctly rejected:", exc)
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 7. calc_snapshot: known kind, not yet implemented.
        try:
            card_gate.transition(
                "calc_snapshot", str(uuid.uuid4()), "reviewed",
                tenant_id=ISLESLACHLAN_TENANT, actor_user_id=REVIEWER, _conn=conn,
            )
            raise AssertionError("calc_snapshot: expected CardKindNotYetImplementedError")
        except card_gate.CardKindNotYetImplementedError as exc:
            print("[proof] calc_snapshot correctly not-yet-implemented:", exc)

        conn.rollback()
        print("\n[cleanup] decision_records/card_transitions transaction rolled back -- zero rows persisted")
    finally:
        # Restore REVIEWER's original capabilities and remove the throwaway
        # approver entirely -- both real, committed cleanup actions.
        conn2 = get_connection()
        try:
            with conn2.cursor() as cur2:
                if orig_review is not None:
                    cur2.execute(
                        "UPDATE public.app_users SET can_review=%s, can_approve=%s WHERE user_id=%s AND tenant_id=%s",
                        (orig_review, orig_approve, REVIEWER, ISLESLACHLAN_TENANT),
                    )
                cur2.execute("DELETE FROM public.app_users WHERE user_id = %s", (approver_id,))
            conn2.commit()
        finally:
            conn2.close()
        conn.close()
        admin.auth.admin.delete_user(approver_id)
        print(f"[cleanup] throwaway approver {approver_id} fully removed (app_users row + auth account)")

    print("\nALL PHASE 2 LIVE CHECKS PASSED")


if __name__ == "__main__":
    main()
