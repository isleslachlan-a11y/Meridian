"""card_gate is the sole authority for decision_records.status -- grep-level
regression guard, per this feature's own explicit Phase 2 instruction.

Same convention as scripts/check_single_db_factory.py (db.py is the sole
Postgres connection factory) and tests/test_firm_trust_tier_corpus_gate.py
(corpus_gate.py never gains a row-level check) -- a structural, source-scan
guard rather than trusting code review alone to catch a future regression.

Scans every .py file under backend/, rag/, agent/, calculators/, services/,
utils/, and the repo root (excluding card_gate.py itself, tests/, and the
disposable _-prefixed one-off scripts already exempted elsewhere in this
codebase for the identical reason) for a SQL statement that both targets
decision_records and sets its status column. card_gate.py's own transition()
is the only place this pattern may legitimately appear.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent

_SCAN_DIRS = ["backend", "rag", "agent", "calculators", "services", "utils"]

# UPDATE ... decision_records ... SET ... status -- allows the SET clause to
# span a little (multi-line triple-quoted SQL strings), case-insensitive,
# not a full SQL parser -- same pragmatic heuristic
# scripts/check_single_db_factory.py already uses for its own grep.
_STATUS_WRITE_RE = re.compile(
    r"UPDATE\s+public\.decision_records\b[\s\S]{0,300}?\bSET\b[\s\S]{0,300}?\bstatus\s*=",
    re.IGNORECASE,
)


def _iter_candidate_files():
    for name in _SCAN_DIRS:
        d = _REPO_ROOT / name
        if not d.is_dir():
            continue
        yield from d.rglob("*.py")
    for f in _REPO_ROOT.glob("*.py"):
        yield f


class NoOtherModuleWritesDecisionStatusTests(unittest.TestCase):
    def test_only_card_gate_sets_decision_records_status(self):
        offenders = []
        for path in _iter_candidate_files():
            rel = path.relative_to(_REPO_ROOT)
            parts = rel.parts
            if parts[0] == "card_gate.py" or str(rel) == "card_gate.py":
                continue
            if parts[0] == "tests":
                continue
            if parts[0].startswith("_"):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if _STATUS_WRITE_RE.search(text):
                offenders.append(str(rel))

        self.assertEqual(
            offenders, [],
            f"Found a direct decision_records.status write outside card_gate.py: {offenders}. "
            f"card_gate.transition() must be the sole writer of this column.",
        )

    def test_regex_itself_correctly_matches_a_real_offending_pattern(self):
        # Sanity check that the regex isn't vacuously matching nothing, so
        # the zero-offenders result above is meaningful rather than a
        # silently-broken regex. Deliberately NOT checked against card_gate.py's
        # own source: that module writes via an f-string-interpolated table
        # name (f"UPDATE public.{table} SET status = ...") specifically so
        # the same write path generalises to a future second real card kind
        # -- its literal source text never contains the string
        # "public.decision_records", so a literal-text grep can never
        # "recognise" its own legitimate write as such. That's fine: this
        # test's real job is finding OFFENDERS elsewhere, not vouching for
        # card_gate.py's own correctness (its own DB-free and live tests do
        # that). Proven instead against a synthetic string shaped exactly
        # like the violation this guard exists to catch.
        offending_snippet = """
            cur.execute(
                "UPDATE public.decision_records SET status = %s WHERE id = %s",
                (new_status, decision_id),
            )
        """
        self.assertTrue(
            _STATUS_WRITE_RE.search(offending_snippet),
            "regex failed to match a real offending pattern -- the guard is vacuous",
        )


if __name__ == "__main__":
    unittest.main()
