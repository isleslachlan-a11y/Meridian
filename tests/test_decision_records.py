"""Decision records -- resolve_anchor() ordering regression guard.

_custom_node_cache (rag.indexer.resolve_clause()'s own backing store) is
process-global, not tenant-scoped -- see CLAUDE.md's "Calculation Chain"
section. Tenant isolation for a decision anchor is real ONLY because
resolve_anchor() calls corpus_document_registry.resolve_document(tenant_id,
document_key=...) FIRST, and that call is what's actually tenant-scoped
(raises UnknownDocumentError for a document the caller's tenant registry
doesn't know about). If a future change reversed that order -- called
resolve_clause() first, or resolve_document() after -- cross-tenant clause
resolution would silently reopen with no other test catching it, since
resolve_clause() itself has no concept of tenant at all.

This is a pure, DB-free unit test (mocks both dependencies via
unittest.mock.patch) specifically so it can assert something a live/
integration test cannot as precisely: not just "the wrong-tenant case
returns an error," but that resolve_clause() is NEVER CALLED AT ALL once
resolve_document() has already failed -- proving the ordering, not just the
outcome. A live HTTP proof of the same behaviour (a real unknown document_id
correctly producing 422 before any clause lookup could matter) also exists
as part of this feature's own Phase 2 live verification -- this module is
the permanent, fast, dependency-free regression guard for the same property.

Same DB-free-by-default convention as test_models.py/test_no_literal_models.py/
test_firm_trust_tier_corpus_gate.py/test_project_id_inertness.py/
test_document_intake_source_type.py in this directory -- unlike
test_conversation_ownership_visibility.py (which genuinely needs a live
connection for row-level behaviour), resolve_anchor()'s ordering invariant is
exactly the kind of thing mocking can prove cleanly and DB-free.
"""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, call, patch

import backend.app.decision_record_store as store


class ResolveAnchorOrderingTests(unittest.TestCase):
    def test_resolve_document_is_called_before_resolve_clause_on_the_happy_path(self):
        manager = MagicMock()
        manager.resolve_document.return_value = {
            "id": "corpus-doc-uuid", "edition": "2021", "document_key": "AS/NZS 3500.4:2021",
        }
        manager.resolve_clause.return_value = {"page": 12, "bbox": None}

        with patch.object(store, "resolve_document", manager.resolve_document), \
             patch.object(store, "resolve_clause", manager.resolve_clause):
            result = store.resolve_anchor("tenant-a", "AS/NZS 3500.4:2021", "1.11.2")

        # Both were called, and resolve_document strictly before resolve_clause.
        manager.assert_has_calls(
            [
                call.resolve_document("tenant-a", document_key="AS/NZS 3500.4:2021"),
                call.resolve_clause("AS/NZS 3500.4:2021", "1.11.2"),
            ]
        )
        self.assertEqual(result["corpus_document_id"], "corpus-doc-uuid")
        self.assertEqual(result["standard_version"], "2021")
        self.assertEqual(result["page"], 12)
        self.assertIsNone(result["bbox"])

    def test_resolve_clause_is_never_called_when_resolve_document_rejects_the_tenant(self):
        # Simulates the exact cross-tenant case: a document_id that exists
        # for SOME tenant but not the caller's -- resolve_document() raises
        # UnknownDocumentError; resolve_clause() (which cannot itself tell
        # tenants apart) must never be reached at all.
        resolve_clause_mock = MagicMock()

        def fake_resolve_document(tenant_id, *, document_key=None, standard_id=None):
            raise store.UnknownDocumentError(
                f"No corpus_documents row for tenant_id={tenant_id!r}, document_key={document_key!r}."
            )

        with patch.object(store, "resolve_document", side_effect=fake_resolve_document), \
             patch.object(store, "resolve_clause", resolve_clause_mock):
            with self.assertRaises(store.UnknownDocumentError):
                store.resolve_anchor("tenant-b", "AS/NZS 3500.4:2021", "1.11.2")

        resolve_clause_mock.assert_not_called()

    def test_bbox_none_is_still_admissible_resolved_not_unresolved(self):
        # The confirmed Phase 0 correction: page required, bbox optional --
        # a table-only clause (bbox=None) must resolve successfully, not
        # raise UnresolvedClauseError.
        with patch.object(
            store, "resolve_document",
            return_value={"id": "doc-id", "edition": "2021", "document_key": "AS/NZS 3500.2:2021"},
        ), patch.object(store, "resolve_clause", return_value={"page": 40, "bbox": None}):
            result = store.resolve_anchor("tenant-a", "AS/NZS 3500.2:2021", "6.6.1")

        self.assertEqual(result["page"], 40)
        self.assertIsNone(result["bbox"])

    def test_resolve_clause_returning_none_raises_unresolved_clause_error(self):
        with patch.object(
            store, "resolve_document",
            return_value={"id": "doc-id", "edition": "2012", "document_key": "AS 1668.2-2012"},
        ), patch.object(store, "resolve_clause", return_value=None):
            with self.assertRaises(store.UnresolvedClauseError):
                store.resolve_anchor("tenant-a", "AS 1668.2-2012", "99.99.99-not-a-real-clause")


class CreateDecisionRecordAdmissibilityCourtesyChecksTests(unittest.TestCase):
    """Pure, DB-free: the two courtesy app-layer checks in
    create_decision_record() raise before any DB call is ever attempted --
    proven the same way SetConversationVisibilityValidationTests proves
    set_conversation_visibility()'s value check (an exception is raised
    without needing a working connection)."""

    def test_no_project_id_and_no_anchors_raises_admissibility_error(self):
        with self.assertRaises(store.AdmissibilityError):
            store.create_decision_record(
                tenant_id="t", author_id="u", question="q", decision="d", rationale="r",
                project_id=None, anchors=[],
            )

    def test_non_manual_source_kind_without_source_ref_raises(self):
        with self.assertRaises(store.MissingSourceRefError):
            store.create_decision_record(
                tenant_id="t", author_id="u", question="q", decision="d", rationale="r",
                project_id="some-project-id", source_kind="chat_answer", source_ref=None,
            )


if __name__ == "__main__":
    unittest.main()
