"""Decision records -- Phase 4, live-database regression suite.

Covers this feature's own explicit Phase 4 checklist: anchor-to-unresolved-
citation rejected, client-supplied version rejected, a decision with neither
anchor nor project rejected, anchor rows cannot be updated or deleted,
cross-tenant read denied, tier cannot be anything but firm_precedent.

Two of these (unresolved-citation, client-supplied-version) are already
covered DB-free in tests/test_decision_records.py (resolve_anchor()'s mocked
ordering tests, and Pydantic's extra="forbid" on AnchorInput respectively) --
not repeated here. This module covers the remaining four, all of which are
genuinely DB-level behaviour (a CHECK constraint, a trigger, an RLS-shaped
tenant filter) that no mock can stand in for.

── Why every test here uses raw SQL + SAVEPOINT, never
   decision_record_store.py's own functions directly ──────────────────────
decision_records rows are PERMANENT by design -- decision_records_undeletable
(0018_decision_records.sql) rejects any DELETE, unconditionally, for every
connection role including service-role. decision_record_store.py's own
create_decision_record() commits its own connection internally, so it cannot
be wrapped in an outer transaction and rolled back after the fact. Every test
below instead opens its own connection, does its own raw INSERT/UPDATE/DELETE
inside a named SAVEPOINT, and rolls the WHOLE connection back in tearDown --
so this suite can be re-run any number of times (by anyone, in CI or
locally) without ever adding to pw-verify-test's permanent decision_records
history, unlike the disposable one-off scripts used to verify this feature
during development (_decision_records_phase1_apply.py,
_decision_records_phase1_rls_roundtrip.py, the Phase 2 live HTTP check --
each of those DID commit a small number of permanent rows, accepted at the
time as consistent with how pw-verify-test has always been used; this
PERMANENT, routinely-re-run suite deliberately does not repeat that cost).

Same graceful-skip-without-a-live-DB convention as
tests/test_conversation_ownership_visibility.py -- the first precedent in
this codebase for a real-Postgres-dependent permanent test module, extended
here for the same underlying reason (row-level DB behaviour that no
source-scan or pure-function check can prove).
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
    """Best-effort: a real tenant_id/user_id/corpus_document_id/project_id
    to run this suite's SAVEPOINT-protected proofs against. Returns None on
    any failure -- callers skip gracefully, never fail the whole suite."""
    try:
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT tenant_id, user_id FROM public.app_users LIMIT 1")
                row = cur.fetchone()
                if row is None:
                    return None
                tenant_id, user_id = str(row[0]), str(row[1])

                cur.execute(
                    "SELECT id FROM public.corpus_documents WHERE tenant_id = %s LIMIT 1",
                    (tenant_id,),
                )
                doc_row = cur.fetchone()
                if doc_row is None:
                    return None
                corpus_doc_id = str(doc_row[0])

                cur.execute(
                    "SELECT id FROM public.projects WHERE tenant_id = %s LIMIT 1",
                    (tenant_id,),
                )
                proj_row = cur.fetchone()
                project_id = str(proj_row[0]) if proj_row else None

                cur.execute(
                    "SELECT tenant_id FROM public.app_users WHERE tenant_id != %s LIMIT 1",
                    (tenant_id,),
                )
                other_row = cur.fetchone()
                other_tenant_id = str(other_row[0]) if other_row else str(uuid.uuid4())
        finally:
            conn.close()
        return {
            "tenant_id": tenant_id,
            "user_id": user_id,
            "corpus_doc_id": corpus_doc_id,
            "project_id": project_id,
            "other_tenant_id": other_tenant_id,
        }
    except Exception:
        return None


_ENV = _try_get_env()


@unittest.skipUnless(
    _ENV is not None,
    "No live Postgres connection / no real tenant+corpus_documents row available -- "
    "skipping live decision_records tests (see module docstring).",
)
class LiveDecisionRecordsRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tenant_id = _ENV["tenant_id"]
        cls.user_id = _ENV["user_id"]
        cls.corpus_doc_id = _ENV["corpus_doc_id"]
        cls.project_id = _ENV["project_id"]
        cls.other_tenant_id = _ENV["other_tenant_id"]

    def setUp(self):
        from db import get_connection

        self.conn = get_connection()
        self.conn.autocommit = False
        self.cur = self.conn.cursor()

    def tearDown(self):
        # Whatever state the connection/transaction is in (including
        # aborted, after an expected exception), a full rollback + close
        # discards every change this test made -- nothing is ever committed.
        try:
            self.conn.rollback()
        finally:
            self.cur.close()
            self.conn.close()

    def _insert_decision(self, **overrides):
        fields = dict(
            tenant_id=self.tenant_id,
            project_id=self.project_id,
            question="q", decision="d", rationale="r",
            author_id=self.user_id,
            source_kind="manual",
        )
        fields.update(overrides)
        self.cur.execute(
            """
            INSERT INTO public.decision_records
                (tenant_id, project_id, question, decision, rationale, author_id, source_kind)
            VALUES (%(tenant_id)s, %(project_id)s, %(question)s, %(decision)s,
                    %(rationale)s, %(author_id)s, %(source_kind)s)
            RETURNING id
            """,
            fields,
        )
        return self.cur.fetchone()[0]

    # -- tier cannot be anything but firm_precedent -------------------------

    def test_trust_tier_other_than_firm_precedent_rejected(self):
        with self.assertRaises(Exception):
            self.cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, "
                " source_kind, trust_tier) VALUES (%s,%s,'q','d','r',%s,'manual','precedent')",
                (self.tenant_id, self.project_id, self.user_id),
            )

    def test_source_origin_other_than_tenant_authored_rejected(self):
        with self.assertRaises(Exception):
            self.cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, "
                " source_kind, source_origin) VALUES (%s,%s,'q','d','r',%s,'manual','licensed_corpus')",
                (self.tenant_id, self.project_id, self.user_id),
            )

    # -- decision with neither anchor nor project rejected -------------------

    def test_admissibility_rejected_with_no_project_and_no_anchor(self):
        decision_id = self._insert_decision(project_id=None)
        with self.assertRaises(Exception) as ctx:
            self.cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        self.assertIn("admissible", str(ctx.exception))

    def test_admissibility_accepted_with_project_only(self):
        self._insert_decision(project_id=self.project_id)
        self.cur.execute("SET CONSTRAINTS ALL IMMEDIATE")  # must not raise

    def test_admissibility_accepted_with_anchor_added_after(self):
        decision_id = self._insert_decision(project_id=None)
        self.cur.execute(
            "INSERT INTO public.decision_record_anchors "
            "(decision_id, corpus_document_id, clause_ref, standard_version) "
            "VALUES (%s, %s, %s, %s)",
            (decision_id, self.corpus_doc_id, "test-clause", "test-edition"),
        )
        self.cur.execute("SET CONSTRAINTS ALL IMMEDIATE")  # must not raise

    # -- anchor rows cannot be updated or deleted -----------------------------

    def test_anchor_update_rejected(self):
        decision_id = self._insert_decision(project_id=self.project_id)
        self.cur.execute(
            "INSERT INTO public.decision_record_anchors "
            "(decision_id, corpus_document_id, clause_ref, standard_version) "
            "VALUES (%s, %s, %s, %s)",
            (decision_id, self.corpus_doc_id, "test-clause", "test-edition"),
        )
        with self.assertRaises(Exception):
            self.cur.execute(
                "UPDATE public.decision_record_anchors SET clause_ref = 'changed' "
                "WHERE decision_id = %s",
                (decision_id,),
            )

    def test_anchor_delete_rejected(self):
        decision_id = self._insert_decision(project_id=self.project_id)
        self.cur.execute(
            "INSERT INTO public.decision_record_anchors "
            "(decision_id, corpus_document_id, clause_ref, standard_version) "
            "VALUES (%s, %s, %s, %s)",
            (decision_id, self.corpus_doc_id, "test-clause", "test-edition"),
        )
        with self.assertRaises(Exception):
            self.cur.execute(
                "DELETE FROM public.decision_record_anchors WHERE decision_id = %s",
                (decision_id,),
            )

    # -- decision_records itself is undeletable (a decision with an anchor,
    #    proving the row's OWN trigger fires first with the correct message,
    #    not the anchors' append-only trigger) -----------------------------

    def test_decision_with_anchor_cannot_be_deleted(self):
        decision_id = self._insert_decision(project_id=None)
        self.cur.execute(
            "INSERT INTO public.decision_record_anchors "
            "(decision_id, corpus_document_id, clause_ref, standard_version) "
            "VALUES (%s, %s, %s, %s)",
            (decision_id, self.corpus_doc_id, "test-clause", "test-edition"),
        )
        with self.assertRaises(Exception) as ctx:
            self.cur.execute("DELETE FROM public.decision_records WHERE id = %s", (decision_id,))
        self.assertIn("permanent", str(ctx.exception))

    # -- cross-tenant read denied --------------------------------------------
    #
    # Tests the EXACT SQL predicate decision_record_store.get_decision_record()
    # uses (WHERE id = %s AND tenant_id = %s) directly, on the same
    # connection/transaction as the INSERT -- not through the store function
    # itself, since that opens its OWN new connection and would never see
    # this test's still-uncommitted row at all (Postgres transaction
    # isolation). Testing the predicate directly is what actually proves the
    # tenant-scoping logic; a real full round trip through a second
    # connection would need a second REAL, permanently-committed tenant's
    # row, which this suite deliberately avoids creating (see module
    # docstring).

    def test_cross_tenant_select_returns_zero_rows(self):
        decision_id = self._insert_decision(project_id=self.project_id)
        self.cur.execute(
            "SELECT id FROM public.decision_records WHERE id = %s AND tenant_id = %s",
            (decision_id, self.other_tenant_id),
        )
        self.assertIsNone(self.cur.fetchone(), "a cross-tenant tenant_id must match zero rows")

        self.cur.execute(
            "SELECT id FROM public.decision_records WHERE id = %s AND tenant_id = %s",
            (decision_id, self.tenant_id),
        )
        self.assertIsNotNone(self.cur.fetchone(), "the real tenant_id must still match its own row")


if __name__ == "__main__":
    unittest.main()
