"""Conversation ownership and visibility -- Phase 5.

Exercises backend/app/pg_store.py DIRECTLY against a real Postgres
connection -- never RLS. RLS is bypassed entirely by this module's own
service-role connection (db.get_connection()), and a real authenticated-
session RLS proof already exists as a one-off, disposable script per this
codebase's established convention (_conversation_ownership_phase2_apply.py,
following _firm_trust_tier_rls_live_check.py's own precedent) -- an
RLS-only test suite would pass while proving nothing about the actual live
request path (pg_store's own WHERE-clause filtering + application-layer
checks), which is exactly the gap this feature's own Phase 5 instruction
calls out explicitly.

This is the first tests/ module in this codebase with a real Postgres
dependency -- every other module here (test_models.py,
test_no_literal_models.py, test_firm_trust_tier_corpus_gate.py,
test_project_id_inertness.py, test_document_intake_source_type.py) is
DB-free by design. Ownership/visibility is fundamentally row-level runtime
behaviour, not something a source-scan or pure-function check can prove --
a real connection is unavoidable here. Flagged as a deliberate departure,
not an oversight: LiveConversationOwnershipVisibilityTests is skipped
wholesale (unittest.SkipTest) if a real Postgres connection or a real
tenant/user row cannot be obtained, so a checkout without .env/Supabase
access still runs `python -m unittest discover -s tests` cleanly -- it just
skips this file's live cases rather than failing them.

No Anthropic API calls anywhere in this module (unlike the one-off
scratch script used for interactive HTTP verification, which does call
POST /query) -- these tests create/read/update/delete rows directly
through pg_store's own Python functions, never through the FastAPI HTTP
layer, so this suite has zero token cost and can be re-run freely. Golden-
set eval is deliberately NOT part of this suite -- per this codebase's own
established deferral convention (see CLAUDE.md's Workspace Project
Reconciliation / Document Intake sections), a real (paid)
scripts/run_evals.py pass is skipped since nothing in agent/rag/services/
calculators changed for this feature; flagged here, not silently omitted.

Run: venv/Scripts/python.exe -m unittest tests.test_conversation_ownership_visibility -v
(from meridian/ as cwd, same as every other module in this package).
"""
from __future__ import annotations

import unittest
import uuid

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

import backend.app.pg_store as pg_store


class SetConversationVisibilityValidationTests(unittest.TestCase):
    """Pure, DB-free: set_conversation_visibility() rejects an invalid
    visibility value BEFORE ever opening a connection -- its own source has
    the ValueError check as the function's first statement, before
    assert_conversation_owner()/get_connection() are ever reached. No
    mocking needed, and no live DB required for these three cases."""

    def test_rejects_unrecognised_visibility_value(self):
        with self.assertRaises(ValueError):
            pg_store.set_conversation_visibility(
                str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()), "public"
            )

    def test_rejects_empty_string(self):
        with self.assertRaises(ValueError):
            pg_store.set_conversation_visibility(
                str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()), ""
            )

    def test_valid_values_pass_the_validation_branch(self):
        # Both "private" and "tenant" are legal values -- if the validation
        # branch handled them correctly, the function proceeds to
        # assert_conversation_owner()/a real DB call against a nonexistent
        # conversation_id/tenant_id/user_id, which raises SOME exception
        # (ConversationNotFoundError if the DB is reachable, a connection
        # error if it isn't) but never a ValueError. This assertion holds
        # regardless of whether a live DB is actually available in this
        # environment -- it only proves the value-validation branch was
        # passed, not that the rest of the call succeeded.
        for value in ("private", "tenant"):
            with self.assertRaises(Exception) as ctx:
                pg_store.set_conversation_visibility(
                    str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()), value
                )
            self.assertNotIsInstance(ctx.exception, ValueError)


def _try_get_real_tenant_and_user():
    """Best-effort: find one real (tenant_id, user_id) pair from
    public.app_users to run live tests against. Returns None on any
    failure (no .env, unreachable Postgres, empty table) -- callers use
    this to skip gracefully, never to fail the whole suite."""
    try:
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT tenant_id, user_id FROM public.app_users LIMIT 1")
                row = cur.fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return str(row[0]), str(row[1])
    except Exception:
        return None


_LIVE_ENV = _try_get_real_tenant_and_user()


def _assert_author_fields_consistent(test, detail):
    """author_display_name is None iff author_initials is None -- the
    pairing invariant _attach_author_info() establishes. Never asserts a
    SPECIFIC value (no real user in this environment has a display name
    set today, per direct confirmation during Phase 4 -- but that's a fact
    about current data, not a contract this test should hard-code)."""
    if detail["author_display_name"] is None:
        test.assertIsNone(detail["author_initials"])
    else:
        test.assertIsNotNone(detail["author_initials"])


@unittest.skipUnless(
    _LIVE_ENV is not None,
    "No live Postgres connection / no public.app_users row available -- "
    "skipping live pg_store tests (see module docstring).",
)
class LiveConversationOwnershipVisibilityTests(unittest.TestCase):
    """Exercises pg_store.py's real SQL against a real tenant, end to end.
    Every conversation this suite creates is deleted in tearDown -- it
    never mutates a pre-existing real conversation, and only ever READS a
    real grandfathered (created_by IS NULL) row where one is needed (see
    test_grandfathered_row_readable_and_writable_by_any_tenant_member)."""

    @classmethod
    def setUpClass(cls):
        cls.tenant_id, cls.owner_id = _LIVE_ENV
        # A second, same-tenant "different user" -- deliberately a random
        # UUID, never inserted as a real auth.users row. Safe because every
        # pg_store function used here only ever COMPARES user_id in a
        # WHERE/CHECK expression; it is never the target of an INSERT/FK in
        # any path this suite exercises with other_user_id (the one
        # function that inserts user_id as created_by, persist_query(), is
        # always called with cls.owner_id below).
        cls.other_user_id = str(uuid.uuid4())

        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT tenant_id FROM public.app_users WHERE tenant_id != %s LIMIT 1",
                    (cls.tenant_id,),
                )
                row = cur.fetchone()
        finally:
            conn.close()
        # A genuinely different REAL tenant when one exists in this
        # environment; a synthetic UUID otherwise still correctly proves
        # the cross-tenant SQL filter returns nothing (it can never match a
        # real row either way), just not against a second real tenant's
        # own data.
        cls.other_tenant_id = str(row[0]) if row else str(uuid.uuid4())

    def setUp(self):
        self._created_conversation_ids: list[str] = []

    def tearDown(self):
        if not self._created_conversation_ids:
            return
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                for conv_id in self._created_conversation_ids:
                    cur.execute(
                        "DELETE FROM public.messages WHERE conversation_id = %s", (conv_id,)
                    )
                    cur.execute("DELETE FROM public.conversations WHERE id = %s", (conv_id,))
            conn.commit()
        finally:
            conn.close()

    def _make_conversation(self, *, project_id=None, created_by=None):
        conv_id = pg_store.persist_query(
            tenant_id=self.tenant_id,
            conversation_id=None,
            title="test_conversation_ownership_visibility",
            user_content="test",
            assistant_content="test",
            payload={},
            project_id=project_id,
            created_by=created_by if created_by is not None else self.owner_id,
        )
        self._created_conversation_ids.append(conv_id)
        return conv_id

    # -- Creation defaults ------------------------------------------------

    def test_new_conversation_without_project_is_private_and_owned(self):
        conv_id = self._make_conversation()
        detail = pg_store.get_conversation_with_messages(conv_id, self.tenant_id, self.owner_id)
        self.assertEqual(detail["visibility"], "private")
        self.assertTrue(detail["is_owner"])

    def test_project_attached_conversation_is_tenant_visible_by_default(self):
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM public.projects WHERE tenant_id = %s LIMIT 1",
                    (self.tenant_id,),
                )
                row = cur.fetchone()
        finally:
            conn.close()
        if row is None:
            self.skipTest("tenant has no public.projects row to attach a test conversation to")
        conv_id = self._make_conversation(project_id=str(row[0]))
        detail = pg_store.get_conversation_with_messages(conv_id, self.tenant_id, self.owner_id)
        self.assertEqual(detail["visibility"], "tenant")

    # -- Cross-tenant -------------------------------------------------------

    def test_cross_tenant_read_denied(self):
        conv_id = self._make_conversation()
        detail = pg_store.get_conversation_with_messages(
            conv_id, self.other_tenant_id, self.owner_id
        )
        self.assertIsNone(detail)

    def test_cross_tenant_write_denied(self):
        conv_id = self._make_conversation()
        with self.assertRaises(pg_store.ConversationAccessError):
            pg_store.assert_conversation_owner(conv_id, self.other_tenant_id, self.owner_id)

    def test_cross_tenant_not_in_listing(self):
        conv_id = self._make_conversation()
        rows = pg_store.list_conversations(self.other_tenant_id, self.owner_id, limit=500)
        self.assertNotIn(conv_id, [r["id"] for r in rows])

    # -- Same-tenant, private, non-owner ------------------------------------

    def test_private_read_denied_for_non_owner_same_tenant(self):
        conv_id = self._make_conversation()
        detail = pg_store.get_conversation_with_messages(
            conv_id, self.tenant_id, self.other_user_id
        )
        self.assertIsNone(detail)

    def test_private_not_in_listing_for_non_owner_same_tenant(self):
        conv_id = self._make_conversation()
        rows = pg_store.list_conversations(self.tenant_id, self.other_user_id, limit=500)
        self.assertNotIn(conv_id, [r["id"] for r in rows])

    def test_private_write_denied_for_non_owner_same_tenant(self):
        conv_id = self._make_conversation()
        with self.assertRaises(pg_store.ConversationAccessError):
            pg_store.assert_conversation_owner(conv_id, self.tenant_id, self.other_user_id)

    def test_private_visibility_change_denied_for_non_owner(self):
        conv_id = self._make_conversation()
        with self.assertRaises(pg_store.ConversationAccessError):
            pg_store.set_conversation_visibility(
                conv_id, self.tenant_id, self.other_user_id, "tenant"
            )

    # -- Same-tenant, private, owner -----------------------------------------

    def test_private_read_allowed_for_owner(self):
        conv_id = self._make_conversation()
        detail = pg_store.get_conversation_with_messages(conv_id, self.tenant_id, self.owner_id)
        self.assertIsNotNone(detail)
        self.assertTrue(detail["is_owner"])

    def test_private_write_allowed_for_owner(self):
        conv_id = self._make_conversation()
        pg_store.assert_conversation_owner(conv_id, self.tenant_id, self.owner_id)  # must not raise

    def test_private_in_listing_for_owner(self):
        conv_id = self._make_conversation()
        rows = pg_store.list_conversations(self.tenant_id, self.owner_id, limit=500)
        self.assertIn(conv_id, [r["id"] for r in rows])

    # -- Tenant-visible ------------------------------------------------------

    def test_owner_can_flip_to_tenant_visible_and_it_persists(self):
        conv_id = self._make_conversation()
        updated = pg_store.set_conversation_visibility(
            conv_id, self.tenant_id, self.owner_id, "tenant"
        )
        self.assertEqual(updated["visibility"], "tenant")
        detail = pg_store.get_conversation_with_messages(conv_id, self.tenant_id, self.owner_id)
        self.assertEqual(detail["visibility"], "tenant")

    def test_tenant_visible_readable_by_non_owner(self):
        conv_id = self._make_conversation()
        pg_store.set_conversation_visibility(conv_id, self.tenant_id, self.owner_id, "tenant")
        detail = pg_store.get_conversation_with_messages(
            conv_id, self.tenant_id, self.other_user_id
        )
        self.assertIsNotNone(detail)
        self.assertFalse(detail["is_owner"])
        _assert_author_fields_consistent(self, detail)

    def test_tenant_visible_in_listing_for_non_owner(self):
        conv_id = self._make_conversation()
        pg_store.set_conversation_visibility(conv_id, self.tenant_id, self.owner_id, "tenant")
        rows = pg_store.list_conversations(self.tenant_id, self.other_user_id, limit=500)
        self.assertIn(conv_id, [r["id"] for r in rows])

    def test_tenant_visible_write_still_denied_for_non_owner(self):
        # "Tenant-visible threads are read-only to non-owners" -- being
        # listable/readable must never imply writable.
        conv_id = self._make_conversation()
        pg_store.set_conversation_visibility(conv_id, self.tenant_id, self.owner_id, "tenant")
        with self.assertRaises(pg_store.ConversationAccessError):
            pg_store.assert_conversation_owner(conv_id, self.tenant_id, self.other_user_id)

    def test_tenant_visible_visibility_change_still_denied_for_non_owner(self):
        conv_id = self._make_conversation()
        pg_store.set_conversation_visibility(conv_id, self.tenant_id, self.owner_id, "tenant")
        with self.assertRaises(pg_store.ConversationAccessError):
            pg_store.set_conversation_visibility(
                conv_id, self.tenant_id, self.other_user_id, "private"
            )

    def test_owner_can_flip_back_to_private(self):
        conv_id = self._make_conversation()
        pg_store.set_conversation_visibility(conv_id, self.tenant_id, self.owner_id, "tenant")
        updated = pg_store.set_conversation_visibility(
            conv_id, self.tenant_id, self.owner_id, "private"
        )
        self.assertEqual(updated["visibility"], "private")
        # Non-owner can no longer read it once it's private again.
        detail = pg_store.get_conversation_with_messages(
            conv_id, self.tenant_id, self.other_user_id
        )
        self.assertIsNone(detail)

    # -- Grandfathered (created_by IS NULL) rows ------------------------------

    def test_grandfathered_row_readable_and_writable_by_any_tenant_member(self):
        # Cannot manufacture a grandfathered row for this test -- the
        # conversations_created_by_guard trigger structurally rejects any
        # INSERT/UPDATE that would set/leave created_by NULL (see
        # 0016_conversations_ownership.sql's own migration header): "never
        # a valid target state for a write, only a legacy value." This test
        # uses a REAL pre-existing legacy row and only ever READS it
        # (including the assert_conversation_owner() call below, which
        # never mutates) -- it must never call set_conversation_visibility()
        # or any other write against it.
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM public.conversations "
                    "WHERE tenant_id = %s AND created_by IS NULL LIMIT 1",
                    (self.tenant_id,),
                )
                row = cur.fetchone()
        finally:
            conn.close()
        if row is None:
            self.skipTest(
                "tenant has no grandfathered (created_by IS NULL) conversation row to test against"
            )
        conv_id = str(row[0])

        detail = pg_store.get_conversation_with_messages(
            conv_id, self.tenant_id, self.other_user_id
        )
        self.assertIsNotNone(detail)
        self.assertTrue(detail["is_owner"])
        self.assertIsNone(detail["author_display_name"])
        self.assertIsNone(detail["author_initials"])

        pg_store.assert_conversation_owner(conv_id, self.tenant_id, self.other_user_id)  # must not raise

    def test_grandfathered_row_in_listing_for_any_tenant_member(self):
        from db import get_connection

        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM public.conversations "
                    "WHERE tenant_id = %s AND created_by IS NULL LIMIT 1",
                    (self.tenant_id,),
                )
                row = cur.fetchone()
        finally:
            conn.close()
        if row is None:
            self.skipTest(
                "tenant has no grandfathered (created_by IS NULL) conversation row to test against"
            )
        conv_id = str(row[0])
        rows = pg_store.list_conversations(self.tenant_id, self.other_user_id, limit=500)
        self.assertIn(conv_id, [r["id"] for r in rows])


if __name__ == "__main__":
    unittest.main()
