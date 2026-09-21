"""Tests for models.py -- the Claude model registry and resolution function.

Run: venv/Scripts/python.exe -m unittest tests.test_models -v  (from meridian/)

Stdlib unittest only, no pytest -- matches this codebase's general
dependency-consciousness (see scripts/check_single_db_factory.py's own
"zero dependencies" convention) and is the first real test module in this
project (CLAUDE.md: "There is no Python test suite yet"). Run from meridian/
as cwd, same requirement as everything else in this codebase.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models
from models import MODES, ModelRole, ModelResolutionError, resolve_model, resolve_model_key


class TestResolveModel(unittest.TestCase):
    def test_valid_resolution_every_mode_and_synthesis_role(self):
        for mode in MODES:
            for role in (ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, ModelRole.REACT_SYNTHESIS):
                model_id = resolve_model(role, mode)
                self.assertIn(model_id, models.MODEL_REGISTRY.values())

    def test_current_defaults_match_pre_refactor_literals(self):
        # This refactor is a literal-string relocation, not a model upgrade --
        # see models.py's own docstring. Every one of these must reproduce
        # exactly what the hardcoded literal was before the cutover.
        self.assertEqual(
            resolve_model(ModelRole.REACT_SYNTHESIS, "standard"), "claude-sonnet-4-6"
        )
        self.assertEqual(
            resolve_model(ModelRole.REACT_SYNTHESIS, "detailed"), "claude-sonnet-4-6"
        )
        self.assertEqual(
            resolve_model(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, "standard"),
            "claude-sonnet-4-6",
        )
        self.assertEqual(
            resolve_model(ModelRole.QUERY_CLASSIFIER, "standard"),
            "claude-haiku-4-5-20251001",
        )
        self.assertEqual(
            resolve_model(ModelRole.EXTRACTION, "standard"), "claude-haiku-4-5-20251001"
        )
        self.assertEqual(
            resolve_model(ModelRole.KNOWLEDGE_CARD_EXTRACTION, "standard"),
            "claude-sonnet-4-6",
        )
        self.assertEqual(resolve_model(ModelRole.HYDE, "standard"), "claude-sonnet-4-6")

    def test_fixed_role_ignores_mode_but_mode_is_still_validated(self):
        # QUERY_CLASSIFIER resolves the same regardless of mode ("stays on
        # haiku in all modes" -- Phase 0's own spec)...
        for mode in MODES:
            self.assertEqual(
                resolve_model(ModelRole.QUERY_CLASSIFIER, mode), "claude-haiku-4-5-20251001"
            )
        # ...but an invalid mode still raises even for a fixed role -- mode
        # validation is not skipped just because the role doesn't use it.
        with self.assertRaises(ModelResolutionError):
            resolve_model(ModelRole.QUERY_CLASSIFIER, "nonexistent-mode")

    def test_unknown_mode_raises(self):
        with self.assertRaises(ModelResolutionError):
            resolve_model(ModelRole.REACT_SYNTHESIS, "simple")  # the prompt's own error
        with self.assertRaises(ModelResolutionError):
            resolve_model(ModelRole.REACT_SYNTHESIS, "")
        with self.assertRaises(ModelResolutionError):
            resolve_model(ModelRole.REACT_SYNTHESIS, "STANDARD")  # case-sensitive, no coercion

    def test_unknown_role_raises(self):
        with self.assertRaises(ModelResolutionError):
            resolve_model("react_synthesis", "standard")  # str, not ModelRole
        with self.assertRaises(ModelResolutionError):
            resolve_model(None, "standard")

    def test_unknown_override_key_raises(self):
        with self.assertRaises(ModelResolutionError):
            resolve_model(ModelRole.REACT_SYNTHESIS, "standard", override="opus")
        with self.assertRaises(ModelResolutionError):
            # A raw model ID is never a valid override -- only a registry key is.
            resolve_model(ModelRole.REACT_SYNTHESIS, "standard", override="claude-opus-5")

    def test_override_precedence_over_mode_default(self):
        # standard's own default is sonnet-4-6 -- an override must win.
        self.assertEqual(
            resolve_model(ModelRole.REACT_SYNTHESIS, "standard", override="opus-5"),
            "claude-opus-5",
        )
        # Also true for a fixed role, which otherwise ignores mode entirely.
        self.assertEqual(
            resolve_model(ModelRole.QUERY_CLASSIFIER, "standard", override="sonnet-5"),
            "claude-sonnet-5",
        )

    def test_resolve_model_key_returns_key_not_id(self):
        self.assertEqual(
            resolve_model_key(ModelRole.REACT_SYNTHESIS, "standard"), "sonnet-4-6"
        )
        self.assertEqual(
            resolve_model_key(ModelRole.REACT_SYNTHESIS, "standard", override="opus-5"),
            "opus-5",
        )

    def test_never_returns_none_or_passthrough(self):
        # No call path should ever be able to make resolve_model() return
        # something that isn't a MODEL_REGISTRY value.
        for mode in MODES:
            for role in ModelRole:
                self.assertIn(resolve_model(role, mode), models.MODEL_REGISTRY.values())


class TestStartupValidation(unittest.TestCase):
    """Exercises models._validate_registry() directly against deliberately
    broken inputs, via its keyword-only parameters -- no need to construct a
    second copy of models.py on disk to prove the check fires."""

    def test_real_registry_passes(self):
        models._validate_registry()  # must not raise -- this already ran at import

    def test_missing_role_mode_combination_fails(self):
        broken_defaults = {
            "concise": dict(models.MODE_MODEL_DEFAULTS["concise"]),
            "standard": dict(models.MODE_MODEL_DEFAULTS["standard"]),
            "detailed": {ModelRole.DIRECT_RETRIEVAL_SYNTHESIS: "sonnet-4-6"},  # REACT_SYNTHESIS missing
        }
        with self.assertRaises(ModelResolutionError):
            models._validate_registry(mode_defaults=broken_defaults)

    def test_registry_value_not_in_registry_fails(self):
        broken_fixed = dict(models.FIXED_ROLE_MODELS)
        broken_fixed[ModelRole.QUERY_CLASSIFIER] = "haiku-4-0-does-not-exist"
        with self.assertRaises(ModelResolutionError):
            models._validate_registry(fixed_roles=broken_fixed)

    def test_role_covered_by_neither_map_fails(self):
        broken_fixed = dict(models.FIXED_ROLE_MODELS)
        del broken_fixed[ModelRole.HYDE]
        with self.assertRaises(ModelResolutionError):
            models._validate_registry(fixed_roles=broken_fixed)

    def test_accepts_sampling_params_key_mismatch_fails(self):
        broken_sampling = dict(models.ACCEPTS_SAMPLING_PARAMS)
        del broken_sampling["opus-5"]
        with self.assertRaises(ModelResolutionError):
            models._validate_registry(accepts_sampling=broken_sampling)

    def test_deterministic_role_on_non_sampling_model_fails(self):
        broken_fixed = dict(models.FIXED_ROLE_MODELS)
        broken_fixed[ModelRole.QUERY_CLASSIFIER] = "opus-5"  # doesn't accept sampling params
        with self.assertRaises(ModelResolutionError):
            models._validate_registry(fixed_roles=broken_fixed)

    def test_deterministic_role_on_sampling_capable_model_passes(self):
        broken_fixed = dict(models.FIXED_ROLE_MODELS)
        broken_fixed[ModelRole.QUERY_CLASSIFIER] = "sonnet-4-6"  # still accepts sampling params
        models._validate_registry(fixed_roles=broken_fixed)  # must not raise


if __name__ == "__main__":
    unittest.main()
