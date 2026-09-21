"""Tests for models.py's Phase 5 environment-variable model override
mechanism (_parse_env_overrides / _validate_env_overrides / the module-level
_ENV_MODE_OVERRIDES / _ENV_FIXED_OVERRIDES dicts resolve_model() consults).

Run: venv/Scripts/python.exe -m unittest tests.test_models_env_override -v
(from meridian/). Stdlib unittest only -- see tests/test_models.py's own
docstring for why.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models
from models import ModelRole, ModelResolutionError, resolve_model


class TestParseEnvOverrides(unittest.TestCase):
    """_parse_env_overrides() takes an explicit environ dict (never reads
    real os.environ in these tests) so no test here can be affected by, or
    leak into, the real process environment."""

    def test_valid_mode_dependent_override_parses(self):
        mode_overrides, fixed_overrides = models._parse_env_overrides(
            {"MERIDIAN_MODEL__DETAILED__REACT_SYNTHESIS": "opus-5"}
        )
        self.assertEqual(
            mode_overrides, {("detailed", ModelRole.REACT_SYNTHESIS): "opus-5"}
        )
        self.assertEqual(fixed_overrides, {})

    def test_valid_fixed_role_override_parses(self):
        mode_overrides, fixed_overrides = models._parse_env_overrides(
            {"MERIDIAN_MODEL__QUERY_CLASSIFIER": "sonnet-4-6"}
        )
        self.assertEqual(fixed_overrides, {ModelRole.QUERY_CLASSIFIER: "sonnet-4-6"})
        self.assertEqual(mode_overrides, {})

    def test_value_is_stripped_of_whitespace(self):
        mode_overrides, _ = models._parse_env_overrides(
            {"MERIDIAN_MODEL__STANDARD__REACT_SYNTHESIS": "  sonnet-5  "}
        )
        self.assertEqual(mode_overrides[("standard", ModelRole.REACT_SYNTHESIS)], "sonnet-5")

    def test_unrelated_env_vars_ignored(self):
        mode_overrides, fixed_overrides = models._parse_env_overrides(
            {"PATH": "/usr/bin", "ANTHROPIC_API_KEY": "sk-ant-xyz", "HOME": "/root"}
        )
        self.assertEqual(mode_overrides, {})
        self.assertEqual(fixed_overrides, {})

    def test_multiple_overrides_parse_together(self):
        mode_overrides, fixed_overrides = models._parse_env_overrides(
            {
                "MERIDIAN_MODEL__DETAILED__REACT_SYNTHESIS": "opus-5",
                "MERIDIAN_MODEL__STANDARD__DIRECT_RETRIEVAL_SYNTHESIS": "sonnet-5",
                "MERIDIAN_MODEL__EXTRACTION": "haiku-4-5",
            }
        )
        self.assertEqual(len(mode_overrides), 2)
        self.assertEqual(len(fixed_overrides), 1)

    def test_invalid_mode_segment_raises(self):
        with self.assertRaises(ModelResolutionError):
            models._parse_env_overrides(
                {"MERIDIAN_MODEL__SIMPLE__REACT_SYNTHESIS": "opus-5"}  # "simple" is the prompt's own error
            )

    def test_invalid_role_segment_in_mode_dependent_form_raises(self):
        with self.assertRaises(ModelResolutionError):
            # QUERY_CLASSIFIER is a fixed role -- not valid in the
            # {MODE}__{ROLE} form, which is mode-dependent-roles-only.
            models._parse_env_overrides(
                {"MERIDIAN_MODEL__STANDARD__QUERY_CLASSIFIER": "sonnet-4-6"}
            )

    def test_invalid_role_segment_in_fixed_form_raises(self):
        with self.assertRaises(ModelResolutionError):
            # REACT_SYNTHESIS is mode-dependent -- not valid in the bare
            # {ROLE} form, which is fixed-roles-only.
            models._parse_env_overrides({"MERIDIAN_MODEL__REACT_SYNTHESIS": "opus-5"})

    def test_unknown_role_name_raises(self):
        with self.assertRaises(ModelResolutionError):
            models._parse_env_overrides({"MERIDIAN_MODEL__NOT_A_REAL_ROLE": "opus-5"})

    def test_malformed_variable_name_raises(self):
        with self.assertRaises(ModelResolutionError):
            models._parse_env_overrides(
                {"MERIDIAN_MODEL__DETAILED__REACT_SYNTHESIS__EXTRA": "opus-5"}
            )


class TestValidateEnvOverrides(unittest.TestCase):
    def test_valid_overrides_pass(self):
        models._validate_env_overrides(
            {("detailed", ModelRole.REACT_SYNTHESIS): "opus-5"},
            {ModelRole.KNOWLEDGE_CARD_EXTRACTION: "sonnet-5"},
        )  # must not raise

    def test_mode_dependent_override_bad_registry_key_raises(self):
        with self.assertRaises(ModelResolutionError):
            models._validate_env_overrides(
                {("detailed", ModelRole.REACT_SYNTHESIS): "opus-9000-does-not-exist"}, {}
            )

    def test_fixed_override_bad_registry_key_raises(self):
        with self.assertRaises(ModelResolutionError):
            models._validate_env_overrides(
                {}, {ModelRole.QUERY_CLASSIFIER: "opus-9000-does-not-exist"}
            )

    def test_deterministic_role_override_to_non_sampling_model_raises(self):
        # opus-5 does not accept sampling params; QUERY_CLASSIFIER passes
        # temperature=0 at its call site -- same rule _validate_registry()
        # already enforces on the hardcoded default, now also enforced on an
        # env override of the same role (explicit Phase 5 requirement).
        with self.assertRaises(ModelResolutionError):
            models._validate_env_overrides({}, {ModelRole.QUERY_CLASSIFIER: "opus-5"})

    def test_deterministic_role_override_to_sampling_capable_model_passes(self):
        models._validate_env_overrides(
            {}, {ModelRole.EXTRACTION: "sonnet-4-6"}
        )  # must not raise -- sonnet-4-6 still accepts sampling params

    def test_non_deterministic_fixed_role_override_to_non_sampling_model_passes(self):
        # KNOWLEDGE_CARD_EXTRACTION and HYDE are NOT in
        # DETERMINISTIC_SAMPLING_ROLES -- pointing them at a non-sampling
        # model is fine, unlike QUERY_CLASSIFIER/EXTRACTION above.
        models._validate_env_overrides(
            {}, {ModelRole.KNOWLEDGE_CARD_EXTRACTION: "opus-5"}
        )  # must not raise


class TestResolveModelConsultsEnvOverrides(unittest.TestCase):
    """resolve_model() itself, with the module-level override dicts
    monkeypatched directly -- these dicts are populated once from the real
    process environment at import time, so this is the only way to exercise
    "does resolution actually consult them" without spawning a subprocess
    with a controlled environment."""

    def setUp(self):
        self._orig_mode = dict(models._ENV_MODE_OVERRIDES)
        self._orig_fixed = dict(models._ENV_FIXED_OVERRIDES)

    def tearDown(self):
        models._ENV_MODE_OVERRIDES.clear()
        models._ENV_MODE_OVERRIDES.update(self._orig_mode)
        models._ENV_FIXED_OVERRIDES.clear()
        models._ENV_FIXED_OVERRIDES.update(self._orig_fixed)

    def test_mode_dependent_env_override_changes_resolution(self):
        self.assertEqual(
            resolve_model(ModelRole.REACT_SYNTHESIS, "detailed"), "claude-sonnet-4-6"
        )
        models._ENV_MODE_OVERRIDES[("detailed", ModelRole.REACT_SYNTHESIS)] = "opus-5"
        self.assertEqual(
            resolve_model(ModelRole.REACT_SYNTHESIS, "detailed"), "claude-opus-5"
        )
        # A different mode for the same role is untouched by that override.
        self.assertEqual(
            resolve_model(ModelRole.REACT_SYNTHESIS, "standard"), "claude-sonnet-4-6"
        )

    def test_fixed_role_env_override_changes_resolution_for_every_mode(self):
        models._ENV_FIXED_OVERRIDES[ModelRole.QUERY_CLASSIFIER] = "sonnet-5"
        for mode in models.MODES:
            self.assertEqual(
                resolve_model(ModelRole.QUERY_CLASSIFIER, mode), "claude-sonnet-5"
            )

    def test_explicit_per_call_override_still_wins_over_env_override(self):
        # Per-call override (resolve_model()'s own `override` param, Phase 1)
        # must outrank an env-sourced override -- the most specific,
        # explicitly-supplied-at-this-call-site value always wins.
        models._ENV_MODE_OVERRIDES[("standard", ModelRole.REACT_SYNTHESIS)] = "opus-5"
        self.assertEqual(
            resolve_model(ModelRole.REACT_SYNTHESIS, "standard", override="sonnet-5"),
            "claude-sonnet-5",
        )


if __name__ == "__main__":
    unittest.main()
