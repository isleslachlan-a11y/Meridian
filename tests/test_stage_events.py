"""agent/stage_events.py -- DB-free tests, including Decision Retrieval's
additions: the "decision_lookup" stage id and the "failed" transition
(deliberately scoped to decision_lookup only)."""

from __future__ import annotations

import unittest

from agent.stage_events import StageEvent


class StageEventTests(unittest.TestCase):
    def test_known_stage_and_transition_construct_cleanly(self):
        StageEvent("retrieval", "started", 1.0)
        StageEvent("retrieval", "completed", 2.0)

    def test_decision_lookup_is_a_known_stage(self):
        StageEvent("decision_lookup", "started", 1.0)
        StageEvent("decision_lookup", "completed", 2.0)

    def test_decision_lookup_accepts_failed_transition(self):
        StageEvent("decision_lookup", "failed", 5.0)

    def test_failed_transition_rejected_for_a_stage_without_a_defined_failure_mode(self):
        with self.assertRaises(ValueError):
            StageEvent("synthesis", "failed", 5.0)
        with self.assertRaises(ValueError):
            StageEvent("retrieval", "failed", 5.0)

    def test_unknown_stage_raises(self):
        with self.assertRaises(ValueError):
            StageEvent("bogus_stage", "started", 1.0)

    def test_unknown_transition_raises(self):
        with self.assertRaises(ValueError):
            StageEvent("retrieval", "bogus_transition", 1.0)


if __name__ == "__main__":
    unittest.main()
