"""Review Capture -- Phase 4, live-database regression suite.

Covers this feature's own explicit Phase 4 checklist: review without
capability denied; accept allowed without comment, others require one;
reviews cannot be edited or deleted; promote twice raises; anchors limited
to resolved citations; a clause reference appearing only in DRAFTED TEXT is
never turned into an anchor. Two checklist items are proven elsewhere, not
repeated here: "Haiku draft never persists without the promote call" is a
structural, DB-free guarantee -- see tests/test_calc_review_drafting.py's
ModuleNeverTouchesPostgresTests (that module never even imports a DB
connection); "numbers not in the snapshot are flagged in the UI" is
frontend behaviour (PromoteReviewForm.tsx), outside this Python suite's
reach.

── Why this uses calc_review_store.py's own _conn testing seam, not raw SQL
   reimplementation of create_review()/promote_review() ──────────────────
calc_reviews rows are PERMANENT (append-only, undeletable -- see
0020_calc_reviews.sql) once created for real. create_review()/
promote_review() both accept an optional _conn parameter FOR TESTING ONLY
(see their own docstrings, mirroring card_gate.transition()'s identical
pattern) -- when given, the function uses the caller's connection and never
commits/closes it, letting this suite exercise the REAL Python validation
logic (live capability queries, live finalized-snapshot/step-ownership
checks, the FOR UPDATE lock in promote_review()) inside one connection per
test, rolled back in full in tearDown. Zero permanent rows from this suite,
ever -- re-runnable by anyone, any number of times, matching
tests/test_card_gate_live.py's and tests/test_decision_records_live.py's
own established convention for a feature whose real rows can never be
deleted.

promote_review()'s own docstring states the one real caveat this suite
respects throughout: reaching create_decision_record() (a DIFFERENT
module, no seam of its own) commits for real regardless of _conn. Every
test below is deliberately scoped to a validation path that raises BEFORE
that point is ever reached (ReviewNotFoundError / ReviewNotPromotableError
/ ReviewAlreadyPromotedError / InvalidAnchorSelectionError /
AdmissibilityError). The one successful, real promotion (an actual
decision_records row created) was already proven live via HTTP instead
(_calc_reviews_phase2_live_http_check.py) -- the same established split
this codebase already uses for card_gate (its own _conn-based suite for
the matrix, a separate HTTP check for the thin end-to-end/real-creation
layer).

Same graceful-skip-without-a-live-DB convention as
tests/test_decision_records_live.py.
"""

from __future__ import annotations

import unittest

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass


def _try_get_env():
    """Best-effort: a real (tenant_id, user_id) pair with a public.app_users
    row to run this suite's rollback-protected proofs against. Returns None
    on any failure -- callers skip gracefully, never fail the whole suite."""
    try:
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT tenant_id, user_id FROM public.app_users LIMIT 1")
                row = cur.fetchone()
                if row is None:
                    return None
                return {"tenant_id": str(row[0]), "user_id": str(row[1])}
        finally:
            conn.close()
    except Exception:
        return None


_ENV = _try_get_env()


@unittest.skipUnless(_ENV is not None, "no live Postgres / app_users row available")
class LiveCalcReviewsRegressionTests(unittest.TestCase):
    def setUp(self):
        import backend.app.calc_review_store as store
        from db import get_connection

        self.store = store
        self.tenant_id = _ENV["tenant_id"]
        self.user_id = _ENV["user_id"]

        self.conn = get_connection()
        self.conn.autocommit = False
        self.cur = self.conn.cursor()

        # can_review=true for the rest of this test's duration -- undone for
        # free by the full rollback in tearDown, whatever it was before.
        self.cur.execute(
            "UPDATE public.app_users SET can_review = true WHERE user_id = %s AND tenant_id = %s",
            (self.user_id, self.tenant_id),
        )

        # Fixture: a finalized chain, deliberately with NO project_id, with
        # one resolved (trust_tier='normative') input step -- so admissibility
        # for any promote() in this suite depends entirely on anchor
        # selection, never a project fallback. Real SQL INSERT directly
        # against calc_chains/calc_steps (no _conn seam needed there --
        # those tables aren't append-only/undeletable, and everything here
        # is rolled back anyway).
        self.cur.execute(
            "INSERT INTO public.calc_chains (tenant_id, corpus_id, title, status) "
            "VALUES (%s, 'bse', 'calc-reviews-live-test fixture (finalized)', 'finalized') "
            "RETURNING id",
            (self.tenant_id,),
        )
        (chain_id,) = self.cur.fetchone()
        self.chain_id = str(chain_id)

        self.cur.execute(
            "INSERT INTO public.calc_steps "
            "(chain_id, ordinal, step_type, trust_tier, value, unit, document_id, clause_id, page) "
            "VALUES (%s, 1, 'input', 'normative', '40', 'spaces', 'AS 1668.2-2012', '4.4.3', 45) "
            "RETURNING id",
            (chain_id,),
        )
        (step_id,) = self.cur.fetchone()
        self.step_id = str(step_id)

        # A second, DRAFT (never finalized) chain, for the not-finalized test.
        self.cur.execute(
            "INSERT INTO public.calc_chains (tenant_id, corpus_id, title, status) "
            "VALUES (%s, 'bse', 'calc-reviews-live-test fixture (draft)', 'draft') "
            "RETURNING id",
            (self.tenant_id,),
        )
        (draft_chain_id,) = self.cur.fetchone()
        self.draft_chain_id = str(draft_chain_id)

    def tearDown(self):
        # Full rollback -- undoes the fixture inserts above AND the
        # can_review flip, whatever create_review()/promote_review() did
        # via the same connection (_conn=self.conn), and any raw SQL this
        # test itself ran. No SAVEPOINT needed: each test gets its own
        # fresh connection, never shared across test methods.
        self.conn.rollback()
        self.cur.close()
        self.conn.close()

    # ── review without capability denied ──────────────────────────────────

    def test_create_review_without_can_review_raises(self):
        self.cur.execute(
            "UPDATE public.app_users SET can_review = false WHERE user_id = %s AND tenant_id = %s",
            (self.user_id, self.tenant_id),
        )
        with self.assertRaises(self.store.InsufficientCapabilityError):
            self.store.create_review(
                self.tenant_id, self.user_id, self.chain_id, "comment",
                comment="should be rejected", _conn=self.conn,
            )

    # ── snapshot must be finalized (courtesy of the same feature, proven
    #    again here alongside the capability checks it's tested next to) ────

    def test_create_review_against_draft_chain_raises(self):
        with self.assertRaises(self.store.SnapshotNotFinalizedError):
            self.store.create_review(
                self.tenant_id, self.user_id, self.draft_chain_id, "comment",
                comment="should be rejected", _conn=self.conn,
            )

    # ── accept allowed without comment, others require one ─────────────────

    def test_accept_verdict_without_comment_succeeds(self):
        review = self.store.create_review(
            self.tenant_id, self.user_id, self.chain_id, "accept", _conn=self.conn,
        )
        self.assertEqual(review["verdict"], "accept")
        self.assertIsNone(review["comment"])

    def test_comment_verdict_without_comment_text_raises(self):
        import psycopg2

        with self.assertRaises(psycopg2.Error):
            self.store.create_review(
                self.tenant_id, self.user_id, self.chain_id, "comment",
                comment=None, _conn=self.conn,
            )

    # ── reviews cannot be edited or deleted ────────────────────────────────

    def test_review_content_cannot_be_updated(self):
        import psycopg2

        review = self.store.create_review(
            self.tenant_id, self.user_id, self.chain_id, "comment",
            comment="original comment", _conn=self.conn,
        )
        with self.assertRaises(psycopg2.Error):
            self.cur.execute(
                "UPDATE public.calc_reviews SET comment = %s WHERE id = %s",
                ("changed after the fact", review["id"]),
            )

    def test_review_cannot_be_deleted(self):
        import psycopg2

        review = self.store.create_review(
            self.tenant_id, self.user_id, self.chain_id, "comment",
            comment="a comment", _conn=self.conn,
        )
        with self.assertRaises(psycopg2.Error):
            self.cur.execute("DELETE FROM public.calc_reviews WHERE id = %s", (review["id"],))

    # ── promote twice raises ────────────────────────────────────────────────

    def test_promote_an_already_promoted_review_raises(self):
        # A fake decision_records row + a review that already points at it,
        # inserted directly (INSERT is not blocked by the append-only
        # trigger, only UPDATE/DELETE) -- nothing here is ever committed.
        self.cur.execute(
            "INSERT INTO public.decision_records "
            "(tenant_id, question, decision, rationale, author_id, source_kind) "
            "VALUES (%s, 'q', 'd', 'r', %s, 'manual') RETURNING id",
            (self.tenant_id, self.user_id),
        )
        (fake_decision_id,) = self.cur.fetchone()

        self.cur.execute(
            "INSERT INTO public.calc_reviews "
            "(tenant_id, snapshot_id, reviewer_id, verdict, comment, promoted_decision_id) "
            "VALUES (%s, %s, %s, 'comment', 'already promoted', %s) RETURNING id",
            (self.tenant_id, self.chain_id, self.user_id, fake_decision_id),
        )
        (review_id,) = self.cur.fetchone()

        with self.assertRaises(self.store.ReviewAlreadyPromotedError):
            self.store.promote_review(
                self.tenant_id, str(review_id), self.user_id,
                question="q2", decision="d2", rationale="r2",
                selected_anchors=[], _conn=self.conn,
            )

    def test_promote_a_comment_less_review_raises(self):
        review = self.store.create_review(
            self.tenant_id, self.user_id, self.chain_id, "accept", _conn=self.conn,
        )
        with self.assertRaises(self.store.ReviewNotPromotableError):
            self.store.promote_review(
                self.tenant_id, review["id"], self.user_id,
                question="q", decision="d", rationale="r",
                selected_anchors=[], _conn=self.conn,
            )

    def test_promote_an_unknown_review_raises(self):
        with self.assertRaises(self.store.ReviewNotFoundError):
            self.store.promote_review(
                self.tenant_id, "00000000-0000-0000-0000-000000000000", self.user_id,
                question="q", decision="d", rationale="r",
                selected_anchors=[], _conn=self.conn,
            )

    # ── anchors limited to resolved citations ───────────────────────────────

    def test_promote_with_anchor_not_among_the_snapshots_own_resolved_steps_raises(self):
        review = self.store.create_review(
            self.tenant_id, self.user_id, self.chain_id, "comment",
            comment="a real comment", _conn=self.conn,
        )
        with self.assertRaises(self.store.InvalidAnchorSelectionError):
            self.store.promote_review(
                self.tenant_id, review["id"], self.user_id,
                question="q", decision="d", rationale="r",
                selected_anchors=[
                    {"document_id": "AS 1668.2-2012", "clause_id": "99.99.99-fabricated"},
                ],
                _conn=self.conn,
            )

    # The positive case -- a real anchor accepted, a real decision actually
    # created -- is deliberately NOT tested here (it would call
    # create_decision_record() for real and commit a permanent row, breaking
    # this suite's own zero-footprint guarantee). Already proven live via
    # HTTP instead (_calc_reviews_phase2_live_http_check.py: "promote (real)
    # -> 201", anchors length 1) -- not duplicated here.

    # ── a clause reference in DRAFTED TEXT is never turned into an anchor ──

    def test_clause_reference_mentioned_only_in_drafted_text_is_never_auto_anchored(self):
        # The fixture chain has no project_id -- so if (and only if) the
        # promote path ever silently parsed a clause reference out of
        # question/decision/rationale prose into an anchor, admissibility
        # would pass here despite selected_anchors=[]. It must instead fail
        # exactly the same way an ordinary manual decision with neither a
        # project nor a real anchor selection would -- proving the anchor
        # list is driven SOLELY by selected_anchors, never by text content.
        from backend.app.decision_record_store import AdmissibilityError

        review = self.store.create_review(
            self.tenant_id, self.user_id, self.chain_id, "comment",
            comment="We always cite AS 1668.2-2012 Cl 4.4.3 here.", _conn=self.conn,
        )
        with self.assertRaises(AdmissibilityError):
            self.store.promote_review(
                self.tenant_id, review["id"], self.user_id,
                question="Per AS 1668.2-2012 Cl 4.4.3, which method applies?",
                decision="As required by AS 1668.2-2012 Cl 4.4.3, we use the simple method.",
                rationale="See AS 1668.2-2012 Cl 4.4.3 for the basis.",
                selected_anchors=[],
                _conn=self.conn,
            )


if __name__ == "__main__":
    unittest.main()
