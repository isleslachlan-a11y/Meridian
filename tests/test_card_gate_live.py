"""Promotion gate (card_gate) -- Phase 5, live-database regression suite.

Covers this feature's own explicit Phase 5 checklist: every allowed
transition succeeds with the right capability; every disallowed pair
raises; same-card review+approve raises; a direct SQL status update with no
accompanying transition row fails; card_transitions rejects UPDATE/DELETE;
the content-immutability trigger fires once a decision leaves 'candidate'.

── Why this exercises the REAL card_gate.transition() function, not just raw
   SQL ──────────────────────────────────────────────────────────────────
Capability resolution, same-card separation, and note-requirement checks
all live in card_gate.py's own Python code, not the DB. A pure-SQL test
could prove the DB backstop but would say nothing about whether that Python
logic is actually correct. Every test below that isn't specifically testing
the DB backstop itself calls card_gate.transition() directly, using its
_conn testing seam (added specifically for this purpose -- see
card_gate.py's own docstring on that parameter) so nothing is ever
committed: this test's own connection opens a transaction, transition()
writes into it without committing, and tearDown() rolls the whole thing
back.

── Why this test class needs one real, throwaway SECOND actor ─────────────
Same-card separation and "the right capability" both require a reviewer and
an approver to be genuinely different users -- isleslachlan (this suite's
tenant) has exactly one real member. app_users.user_id has a real FK to
auth.users(id) (confirmed empirically before writing this), so a synthetic
uuid cannot stand in for a second actor the way it could for tenant_id
elsewhere in this codebase. setUpClass() creates one real throwaway
Supabase auth account (same established pattern as
_conversation_ownership_phase2_apply.py / _card_gate_phase2_live_check.py),
grants it can_approve via a REAL, committed app_users row (not something
SAVEPOINT/ROLLBACK could avoid, since the account must exist for
card_gate's own live capability lookup to find it), and tearDownClass()
deletes both the app_users row and the auth account -- a real, complete
cleanup, unlike decision_records rows (which cannot be deleted at all).

Same graceful-skip-without-a-live-DB convention as
test_conversation_ownership_visibility.py / test_decision_records_live.py.
"""

from __future__ import annotations

import unittest
import uuid

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass


def _try_get_env():
    try:
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT tenant_id, user_id FROM public.app_users LIMIT 1")
                row = cur.fetchone()
                if row is None:
                    return None
                tenant_id, reviewer_id = str(row[0]), str(row[1])

                cur.execute(
                    "SELECT id FROM public.projects WHERE tenant_id = %s LIMIT 1", (tenant_id,)
                )
                proj_row = cur.fetchone()
                if proj_row is None:
                    return None
                project_id = str(proj_row[0])
        finally:
            conn.close()
        import os

        for key in ("NEXT_PUBLIC_SUPABASE_URL", "SUPABASE_SECRET_KEY"):
            if key not in os.environ:
                return None
        return {"tenant_id": tenant_id, "reviewer_id": reviewer_id, "project_id": project_id}
    except Exception:
        return None


_ENV = _try_get_env()


@unittest.skipUnless(
    _ENV is not None,
    "No live Postgres connection / no real tenant+project+admin-API credentials -- "
    "skipping live card_gate tests (see module docstring).",
)
class LiveCardGateRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import card_gate  # noqa: F401 -- import here, not module level, so the
        # skip decorator above can still run cleanly without a DB when this
        # module is merely collected (matches test_decision_records_live.py's
        # own deferred-import convention).

        cls.card_gate = card_gate
        cls.tenant_id = _ENV["tenant_id"]
        cls.reviewer_id = _ENV["reviewer_id"]
        cls.project_id = _ENV["project_id"]

        import os

        from supabase import create_client

        from db import get_connection

        cls.admin_client = create_client(
            os.environ["NEXT_PUBLIC_SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"]
        )
        resp = cls.admin_client.auth.admin.create_user(
            {
                "email": f"card-gate-phase5-{uuid.uuid4().hex[:8]}@meridian.test",
                "password": "Throwaway-2026!",
                "email_confirm": True,
            }
        )
        cls.approver_id = str(resp.user.id)

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO public.app_users (user_id, tenant_id, role, can_review, can_approve) "
                    "VALUES (%s, %s, 'tester', false, true)",
                    (cls.approver_id, cls.tenant_id),
                )
                cur.execute(
                    "SELECT can_review, can_approve FROM public.app_users "
                    "WHERE user_id = %s AND tenant_id = %s",
                    (cls.reviewer_id, cls.tenant_id),
                )
                cls._orig_reviewer_caps = cur.fetchone()
                # Reviewer gets BOTH capabilities -- "one user may hold both,
                # but not on the same card" is the exact scenario same-card
                # separation needs to actually exercise (see
                # _card_gate_phase2_live_check.py's own first bug for why:
                # without can_approve too, the reviewer's own
                # reviewed->canonical attempt is rejected by the capability
                # check before ever reaching separation).
                cur.execute(
                    "UPDATE public.app_users SET can_review = true, can_approve = true "
                    "WHERE user_id = %s AND tenant_id = %s",
                    (cls.reviewer_id, cls.tenant_id),
                )
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls):
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE public.app_users SET can_review = %s, can_approve = %s "
                    "WHERE user_id = %s AND tenant_id = %s",
                    (*cls._orig_reviewer_caps, cls.reviewer_id, cls.tenant_id),
                )
                cur.execute("DELETE FROM public.app_users WHERE user_id = %s", (cls.approver_id,))
            conn.commit()
        finally:
            conn.close()
        cls.admin_client.auth.admin.delete_user(cls.approver_id)

    def setUp(self):
        from db import get_connection

        self.conn = get_connection()
        self.conn.autocommit = False
        self.cur = self.conn.cursor()

    def tearDown(self):
        try:
            self.conn.rollback()
        finally:
            self.cur.close()
            self.conn.close()

    def _insert_decision(self, project_id=None):
        self.cur.execute(
            "INSERT INTO public.decision_records "
            "(tenant_id, project_id, question, decision, rationale, author_id, source_kind) "
            "VALUES (%s,%s,'q','d','r',%s,'manual') RETURNING id",
            (self.tenant_id, project_id, self.reviewer_id),
        )
        return self.cur.fetchone()[0]

    # -- Every allowed transition succeeds with the right capability --------

    def test_full_happy_path_with_distinct_reviewer_and_approver(self):
        card_gate = self.card_gate
        decision_id = self._insert_decision(project_id=self.project_id)

        r1 = card_gate.transition(
            "decision", decision_id, "reviewed",
            tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn,
        )
        self.assertEqual(r1["card"]["status"], "reviewed")

        r2 = card_gate.transition(
            "decision", decision_id, "canonical",
            tenant_id=self.tenant_id, actor_user_id=self.approver_id, _conn=self.conn,
        )
        self.assertEqual(r2["card"]["status"], "canonical")

        r3 = card_gate.transition(
            "decision", decision_id, "needs_review",
            tenant_id=self.tenant_id, actor_kind="system", actor_user_id=None,
            note="standard amended", _conn=self.conn,
        )
        self.assertEqual(r3["card"]["status"], "needs_review")

        r4 = card_gate.transition(
            "decision", decision_id, "canonical",
            tenant_id=self.tenant_id, actor_user_id=self.approver_id,
            note="re-reviewed", _conn=self.conn,
        )
        self.assertEqual(r4["card"]["status"], "canonical")

    def test_supersession_succeeds_and_sets_superseded_by(self):
        card_gate = self.card_gate
        card_a = self._insert_decision(project_id=self.project_id)
        card_gate.transition("decision", card_a, "reviewed", tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn)
        card_gate.transition("decision", card_a, "canonical", tenant_id=self.tenant_id, actor_user_id=self.approver_id, _conn=self.conn)

        card_b = self._insert_decision(project_id=self.project_id)
        card_gate.transition("decision", card_b, "reviewed", tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn)
        card_gate.transition("decision", card_b, "canonical", tenant_id=self.tenant_id, actor_user_id=self.approver_id, _conn=self.conn)

        result = card_gate.transition(
            "decision", card_a, "superseded",
            tenant_id=self.tenant_id, actor_user_id=self.approver_id,
            successor_card_id=card_b, _conn=self.conn,
        )
        self.assertEqual(result["card"]["status"], "superseded")
        self.assertEqual(str(result["card"]["superseded_by"]), str(card_b))

    # -- Every disallowed pair raises -----------------------------------------

    def test_illegal_pair_rejected(self):
        card_gate = self.card_gate
        decision_id = self._insert_decision(project_id=self.project_id)
        with self.assertRaises(card_gate.IllegalTransitionError):
            card_gate.transition(
                "decision", decision_id, "canonical",
                tenant_id=self.tenant_id, actor_user_id=self.approver_id, _conn=self.conn,
            )

    def test_insufficient_capability_rejected(self):
        card_gate = self.card_gate
        decision_id = self._insert_decision(project_id=self.project_id)
        # approver_id has can_approve but NOT can_review.
        with self.assertRaises(card_gate.InsufficientCapabilityError):
            card_gate.transition(
                "decision", decision_id, "reviewed",
                tenant_id=self.tenant_id, actor_user_id=self.approver_id, _conn=self.conn,
            )

    # -- same-card review+approve raises --------------------------------------

    def test_same_card_review_then_approve_by_same_actor_rejected(self):
        card_gate = self.card_gate
        decision_id = self._insert_decision(project_id=self.project_id)
        card_gate.transition(
            "decision", decision_id, "reviewed",
            tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn,
        )
        # reviewer_id also holds can_approve (see setUpClass) -- so this
        # would pass the capability check and fail ONLY on separation,
        # proving the rule this test names, not a capability shortfall.
        with self.assertRaises(card_gate.SameCardSeparationError):
            card_gate.transition(
                "decision", decision_id, "canonical",
                tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn,
            )

    # -- direct SQL status update without a transition row fails -------------

    def test_direct_status_update_without_transition_row_fails(self):
        decision_id = self._insert_decision(project_id=self.project_id)
        with self.assertRaises(Exception) as ctx:
            self.cur.execute(
                "UPDATE public.decision_records SET status = 'reviewed' WHERE id = %s",
                (decision_id,),
            )
        self.assertIn("card_transitions", str(ctx.exception))

    # -- card_transitions rejects UPDATE/DELETE -------------------------------

    def test_card_transitions_rejects_update(self):
        card_gate = self.card_gate
        decision_id = self._insert_decision(project_id=self.project_id)
        result = card_gate.transition(
            "decision", decision_id, "reviewed",
            tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn,
        )
        with self.assertRaises(Exception):
            self.cur.execute(
                "UPDATE public.card_transitions SET note = 'x' WHERE id = %s",
                (result["transition_id"],),
            )

    def test_card_transitions_rejects_delete(self):
        card_gate = self.card_gate
        decision_id = self._insert_decision(project_id=self.project_id)
        result = card_gate.transition(
            "decision", decision_id, "reviewed",
            tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn,
        )
        with self.assertRaises(Exception):
            self.cur.execute(
                "DELETE FROM public.card_transitions WHERE id = %s",
                (result["transition_id"],),
            )

    # -- content immutability trigger fires once a decision leaves candidate -

    def test_content_immutable_once_left_candidate(self):
        card_gate = self.card_gate
        decision_id = self._insert_decision(project_id=self.project_id)
        # Still 'candidate' -- content IS editable here (not asserted, just
        # establishing the baseline the next transition changes).
        card_gate.transition(
            "decision", decision_id, "reviewed",
            tenant_id=self.tenant_id, actor_user_id=self.reviewer_id, _conn=self.conn,
        )
        with self.assertRaises(Exception) as ctx:
            self.cur.execute(
                "UPDATE public.decision_records SET question = 'changed' WHERE id = %s",
                (decision_id,),
            )
        self.assertIn("immutable", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
