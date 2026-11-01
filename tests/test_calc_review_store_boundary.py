"""backend/app/calc_review_store.py is the sole writer of
public.calc_reviews.promoted_decision_id -- grep-level regression guard,
same convention as tests/test_card_gate_boundary.py.

Unlike card_gate.py (which writes via an f-string-interpolated table name
specifically so the same path generalises to a future second card kind),
calc_review_store.py's own UPDATE is a literal
"UPDATE public.calc_reviews SET promoted_decision_id = ..." string -- so
THIS module is deliberately excluded from the scan (it is the one
legitimate writer), and the non-vacuity check can be proven directly
against a copy of that exact literal shape rather than needing a synthetic
stand-in.

Scans every .py file under backend/, rag/, agent/, calculators/, services/,
utils/, and the repo root (excluding calc_review_store.py itself, tests/,
and the disposable _-prefixed one-off scripts already exempted elsewhere in
this codebase for the identical reason).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent

_SCAN_DIRS = ["backend", "rag", "agent", "calculators", "services", "utils"]

_WRITE_RE = re.compile(
    r"(UPDATE\s+public\.calc_reviews\b|DELETE\s+FROM\s+public\.calc_reviews\b)",
    re.IGNORECASE,
)

_EXCLUDED_RELATIVE_PATH = Path("backend") / "app" / "calc_review_store.py"


def _iter_candidate_files():
    for name in _SCAN_DIRS:
        d = _REPO_ROOT / name
        if not d.is_dir():
            continue
        yield from d.rglob("*.py")
    for f in _REPO_ROOT.glob("*.py"):
        yield f


class NoOtherModuleWritesCalcReviewsTests(unittest.TestCase):
    def test_only_calc_review_store_writes_or_deletes_calc_reviews_rows(self):
        offenders = []
        for path in _iter_candidate_files():
            rel = path.relative_to(_REPO_ROOT)
            if rel == _EXCLUDED_RELATIVE_PATH:
                continue
            if rel.parts[0] == "tests":
                continue
            if rel.parts[0].startswith("_"):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if _WRITE_RE.search(text):
                offenders.append(str(rel))

        self.assertEqual(
            offenders, [],
            f"Found a direct UPDATE/DELETE on public.calc_reviews outside "
            f"calc_review_store.py: {offenders}. That table's append-only "
            f"guarantee (0020_calc_reviews.sql) depends on every write going "
            f"through create_review()/promote_review(), never a stray direct "
            f"statement elsewhere.",
        )

    def test_regex_itself_correctly_matches_a_real_offending_pattern(self):
        offending_snippet = """
            cur.execute(
                "UPDATE public.calc_reviews SET verdict = %s WHERE id = %s",
                (new_verdict, review_id),
            )
        """
        self.assertTrue(
            _WRITE_RE.search(offending_snippet),
            "regex failed to match a real offending UPDATE pattern -- the guard is vacuous",
        )

        offending_delete = 'cur.execute("DELETE FROM public.calc_reviews WHERE id = %s", (review_id,))'
        self.assertTrue(
            _WRITE_RE.search(offending_delete),
            "regex failed to match a real offending DELETE pattern -- the guard is vacuous",
        )

    def test_calc_review_store_itself_is_excluded_but_really_does_contain_the_pattern(self):
        # Confirms the exclusion is doing real work, not just skipping a file
        # that happens not to match anyway.
        path = _REPO_ROOT / _EXCLUDED_RELATIVE_PATH
        text = path.read_text(encoding="utf-8")
        self.assertTrue(
            _WRITE_RE.search(text),
            "calc_review_store.py no longer contains the expected UPDATE public.calc_reviews "
            "pattern -- if promote_review() was refactored, double check this exclusion is "
            "still correctly scoped to the real legitimate writer.",
        )


if __name__ == "__main__":
    unittest.main()
