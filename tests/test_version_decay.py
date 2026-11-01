"""Version-aware decay -- Phase 2 pure-function tests. DB-free: exercises
_normalize_text()/_compare() directly with synthetic text, matching this
codebase's established convention (tests/test_decision_retrieval.py) of
testing the pure comparison/classification logic in isolation from Postgres.
"""
import unittest

from backend.app.version_decay_store import _compare, _normalize_text


class NormalizeTextTests(unittest.TestCase):
    def test_collapses_internal_whitespace_runs(self):
        self.assertEqual(_normalize_text("a   b\t\tc"), "a b c")

    def test_collapses_newlines(self):
        self.assertEqual(_normalize_text("line one\nline two\n\nline three"), "line one line two line three")

    def test_strips_leading_and_trailing_whitespace(self):
        self.assertEqual(_normalize_text("  hello world  "), "hello world")

    def test_does_not_lowercase(self):
        # Deliberately NOT normalised -- a genuine case change in clause
        # text is a real difference, not formatting noise.
        self.assertEqual(_normalize_text("Hello World"), "Hello World")

    def test_does_not_strip_punctuation(self):
        self.assertEqual(_normalize_text("50 kPa, minimum."), "50 kPa, minimum.")

    def test_empty_string(self):
        self.assertEqual(_normalize_text(""), "")

    def test_whitespace_only_string(self):
        self.assertEqual(_normalize_text("   \n\t  "), "")


class CompareTests(unittest.TestCase):
    def test_identical_text_is_unchanged(self):
        self.assertEqual(_compare("The minimum residual pressure is 50 kPa.",
                                   "The minimum residual pressure is 50 kPa."), "unchanged")

    def test_whitespace_only_difference_is_unchanged(self):
        self.assertEqual(
            _compare("The minimum residual   pressure is 50 kPa.",
                      "The minimum residual pressure is\n50 kPa."),
            "unchanged",
        )

    def test_real_wording_difference_is_changed(self):
        self.assertEqual(_compare("The minimum residual pressure is 50 kPa.",
                                   "The minimum residual pressure is 35 kPa."), "changed")

    def test_case_difference_is_changed_not_unchanged(self):
        # Deliberately: _normalize_text() never lowercases, so this counts
        # as a real difference, not formatting noise.
        self.assertEqual(_compare("Must comply", "must comply"), "changed")

    def test_new_text_none_is_missing_regardless_of_old_text(self):
        self.assertEqual(_compare("Some clause text.", None), "missing")

    def test_missing_takes_priority_over_text_comparison(self):
        # Even if old_text is empty, a None new_text is still "missing", not
        # "unchanged" via some accidental empty-string equality.
        self.assertEqual(_compare("", None), "missing")

    def test_renumbering_is_never_inferred_by_this_function(self):
        # _compare() has no way to know the clause moved -- the caller
        # (resolve_clause_text() finding nothing under the OLD clause_id in
        # the new edition) is what produces new_text=None here. This test
        # documents that this function's own contract is exactly "missing",
        # never an attempt to search for the clause elsewhere.
        self.assertEqual(_compare("Old clause text, now renumbered elsewhere.", None), "missing")


if __name__ == "__main__":
    unittest.main()
