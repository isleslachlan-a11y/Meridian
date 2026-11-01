"""Document intake source-type tagging, Phase 4 -- tests and regression.

Pure Python: no DB connection, no HTTP request, no LLM call, matching this
codebase's established tests/test_firm_trust_tier_corpus_gate.py /
tests/test_project_id_inertness.py convention (stdlib unittest, zero new
dependencies). The DB-level CHECK-constraint/trigger proofs already live in
_document_intake_source_type_phase1_apply.py (Phase 1, rollback-only,
verified live against real Postgres) -- this module covers the application-
layer logic on top of that schema: resolve_tier()'s pure mapping, and
validate_submission_fields()'s field-conditionality rules (pulled out of
routers/document_intake.py's create_submission_route() specifically so they
are unit-testable in isolation -- see that function's own module docstring).

Run: venv/Scripts/python.exe -m unittest tests.test_document_intake_source_type -v
(from meridian/).
"""

from __future__ import annotations

import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# routers/document_intake.py transitively imports backend.app.context ->
# jwt_verify, which reads NEXT_PUBLIC_SUPABASE_URL from the environment at
# MODULE IMPORT TIME (not lazily) -- this module must load .env itself to
# run standalone, unlike tests/test_project_id_inertness.py's modules,
# which happen not to touch that import chain.
from dotenv import load_dotenv

load_dotenv()

import backend.app.document_intake_store as store
import backend.app.routers.document_intake as router


_ALL_TYPES = (
    "licensed_standard", "client_guideline", "design_guide", "standard_detail",
    "project_report", "rfi_response", "correspondence",
)
_PROJECT_TYPES = ("project_report", "rfi_response", "correspondence")
_NON_PROJECT_TYPES = ("licensed_standard", "design_guide", "standard_detail")
_REAL_PROJECT_ID = "11111111-1111-1111-1111-111111111111"  # any non-empty string; ownership is checked elsewhere


class TestResolveTier(unittest.TestCase):
    """"Tier resolution returns the mapped value for all seven types and
    raises on an unknown one" -- this prompt's own Phase 4 requirement,
    verbatim."""

    def test_source_type_tier_map_has_exactly_the_seven_expected_keys(self):
        self.assertEqual(set(store.SOURCE_TYPE_TIER_MAP.keys()), set(_ALL_TYPES))

    def test_resolve_tier_returns_correct_spec_for_every_supported_type(self):
        expected = {
            "licensed_standard": ("normative", "licensed_corpus", "corpus"),
            "design_guide": ("firm_precedent", "tenant_authored", "tenant"),
            "standard_detail": ("firm_precedent", "tenant_authored", "tenant"),
            "project_report": ("firm_precedent", "tenant_authored", "tenant"),
            "rfi_response": ("firm_precedent", "tenant_authored", "tenant"),
            "correspondence": ("firm_precedent", "tenant_authored", "tenant"),
        }
        for source_type, (tier, origin, axis) in expected.items():
            spec = store.resolve_tier(source_type)
            self.assertEqual(spec.trust_tier, tier, source_type)
            self.assertEqual(spec.origin_marker, origin, source_type)
            self.assertEqual(spec.axis, axis, source_type)

    def test_resolve_tier_raises_source_type_not_yet_supported_for_client_guideline(self):
        with self.assertRaises(store.SourceTypeNotYetSupportedError):
            store.resolve_tier("client_guideline")

    def test_resolve_tier_raises_unrecognised_for_unknown_value(self):
        with self.assertRaises(store.UnrecognisedSourceTypeError):
            store.resolve_tier("not_a_real_type")

    def test_project_required_types_match_the_closed_set(self):
        required = {st for st, spec in store.SOURCE_TYPE_TIER_MAP.items() if spec.requires_project}
        self.assertEqual(required, set(_PROJECT_TYPES))

    def test_declared_standard_required_only_for_licensed_standard(self):
        required = {st for st, spec in store.SOURCE_TYPE_TIER_MAP.items() if spec.requires_declared_standard}
        self.assertEqual(required, {"licensed_standard"})


class TestValidateSubmissionFields(unittest.TestCase):
    """Every rejection case Phase 4 names, exercised against the pure
    validation function directly -- no HTTP layer, no DB."""

    def test_unknown_source_type_rejected(self):
        with self.assertRaises(store.UnrecognisedSourceTypeError):
            store.validate_submission_fields("not_a_real_type", None, None, None, None)

    def test_client_guideline_rejected_with_named_error_type(self):
        with self.assertRaises(store.SourceTypeNotYetSupportedError) as ctx:
            store.validate_submission_fields("client_guideline", None, None, None, None)
        self.assertEqual(ctx.exception.source_type, "client_guideline")

    def test_client_supplied_trust_tier_rejected(self):
        with self.assertRaises(store.SubmissionValidationError):
            store.validate_submission_fields(
                "design_guide", None, None, "firm_precedent", None
            )

    def test_client_supplied_origin_marker_rejected(self):
        with self.assertRaises(store.SubmissionValidationError):
            store.validate_submission_fields(
                "design_guide", None, None, None, "tenant_authored"
            )

    def test_declared_standard_missing_on_licensed_standard_rejected(self):
        with self.assertRaises(store.SubmissionValidationError):
            store.validate_submission_fields("licensed_standard", None, None, None, None)
        with self.assertRaises(store.SubmissionValidationError):
            store.validate_submission_fields("licensed_standard", "   ", None, None, None)

    def test_declared_standard_present_on_non_licensed_standard_rejected(self):
        for source_type in _NON_PROJECT_TYPES:
            if source_type == "licensed_standard":
                continue
            with self.assertRaises(store.SubmissionValidationError, msg=source_type):
                store.validate_submission_fields(source_type, "AS 1668.2-2012", None, None, None)
        for source_type in _PROJECT_TYPES:
            with self.assertRaises(store.SubmissionValidationError, msg=source_type):
                store.validate_submission_fields(
                    source_type, "AS 1668.2-2012", _REAL_PROJECT_ID, None, None
                )

    def test_project_required_types_without_project_id_rejected(self):
        for source_type in _PROJECT_TYPES:
            with self.assertRaises(store.SubmissionValidationError, msg=source_type):
                store.validate_submission_fields(source_type, None, None, None, None)
            with self.assertRaises(store.SubmissionValidationError, msg=source_type):
                store.validate_submission_fields(source_type, None, "   ", None, None)

    def test_project_id_present_on_non_project_type_rejected(self):
        for source_type in _NON_PROJECT_TYPES:
            declared = "AS 1668.2-2012" if source_type == "licensed_standard" else None
            with self.assertRaises(store.SubmissionValidationError, msg=source_type):
                store.validate_submission_fields(source_type, declared, _REAL_PROJECT_ID, None, None)

    def test_valid_licensed_standard_accepted(self):
        spec = store.validate_submission_fields(
            "licensed_standard", "AS 1668.2-2012", None, None, None
        )
        self.assertEqual(spec.trust_tier, "normative")

    def test_valid_project_anchored_types_accepted(self):
        for source_type in _PROJECT_TYPES:
            spec = store.validate_submission_fields(
                source_type, None, _REAL_PROJECT_ID, None, None
            )
            self.assertEqual(spec.trust_tier, "firm_precedent", source_type)

    def test_valid_non_project_tenant_types_accepted(self):
        for source_type in ("design_guide", "standard_detail"):
            spec = store.validate_submission_fields(source_type, None, None, None, None)
            self.assertEqual(spec.trust_tier, "firm_precedent", source_type)


class TestLicensedStandardTakesNoAutomatedAction(unittest.TestCase):
    """"A licensed_standard submission is accepted, typed, and provably
    takes no automated action (no parser invocation, no index rebuild, no
    filesystem write)" -- this prompt's own Phase 4 requirement, verbatim.
    Proven structurally: the intake module's source never mentions any of
    the real entry points a genuine automated pipeline would need, matching
    tests/test_project_id_inertness.py's own "full-source string scan, not
    just a signature check" convention.
    """

    _FORBIDDEN_TOKENS = (
        "rebuild_index",
        "PARSER_REGISTRY",
        "get_parser_for_document",
        "build_or_load_index",
        'open("documents',
        "open('documents",
    )

    def _assert_source_clean(self, module) -> None:
        source = inspect.getsource(module)
        for token in self._FORBIDDEN_TOKENS:
            self.assertNotIn(
                token, source,
                f"{module.__name__} must never reference {token!r} -- licensed_standard intake "
                f"triggers no automated action; corpus ingestion stays the manual runbook "
                f"documented in CLAUDE.md's 'Adding Documents to the Knowledge Base'.",
            )

    def test_document_intake_store_source_clean(self):
        self._assert_source_clean(store)

    def test_document_intake_router_source_clean(self):
        self._assert_source_clean(router)


if __name__ == "__main__":
    unittest.main()
