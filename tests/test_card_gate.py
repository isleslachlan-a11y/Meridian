"""card_gate.transition() -- DB-free validation tests.

Every check tested here is transition()'s own first statements, before
get_connection() is ever called (confirmed by reading the source) -- same
"prove the validation branch was reached without needing a live database"
convention already used by tests/test_conversation_ownership_visibility.py's
SetConversationVisibilityValidationTests and
tests/test_decision_records.py's CreateDecisionRecordAdmissibilityCourtesyChecksTests.

Live behavioural tests (the full status machine, capabilities, same-card
separation, the DB backstop) are Phase 5's own test_card_gate_live.py --
not duplicated here.
"""

from __future__ import annotations

import unittest

import card_gate


class TransitionValidationTests(unittest.TestCase):
    def test_unknown_card_kind_raises(self):
        with self.assertRaises(card_gate.UnknownCardKindError):
            card_gate.transition(
                "bogus_kind", "id", "reviewed",
                tenant_id="t", actor_user_id="u",
            )

    def test_unknown_status_raises(self):
        with self.assertRaises(card_gate.UnknownStatusError):
            card_gate.transition(
                "decision", "id", "bogus_status",
                tenant_id="t", actor_user_id="u",
            )

    def test_unknown_actor_kind_raises(self):
        with self.assertRaises(card_gate.UnknownActorKindError):
            card_gate.transition(
                "decision", "id", "reviewed",
                tenant_id="t", actor_kind="robot", actor_user_id="u",
            )

    def test_user_actor_without_actor_user_id_raises(self):
        with self.assertRaises(card_gate.CardGateError):
            card_gate.transition(
                "decision", "id", "reviewed",
                tenant_id="t", actor_kind="user", actor_user_id=None,
            )

    def test_system_actor_with_actor_user_id_raises(self):
        with self.assertRaises(card_gate.CardGateError):
            card_gate.transition(
                "decision", "id", "needs_review",
                tenant_id="t", actor_kind="system", actor_user_id="u",
            )

    def test_superseded_without_successor_card_id_raises(self):
        with self.assertRaises(card_gate.InvalidSuccessorError):
            card_gate.transition(
                "decision", "id", "superseded",
                tenant_id="t", actor_user_id="u", successor_card_id=None,
            )

    def test_non_superseded_with_successor_card_id_raises(self):
        with self.assertRaises(card_gate.InvalidSuccessorError):
            card_gate.transition(
                "decision", "id", "reviewed",
                tenant_id="t", actor_user_id="u", successor_card_id="some-id",
            )

    def test_calc_snapshot_is_a_known_kind_but_not_yet_implemented(self):
        # Confirms the honest "registered but not reachable" distinction:
        # calc_snapshot must NEVER raise UnknownCardKindError (it's a real,
        # recognised kind), but also has no backing table, so it must raise
        # CardKindNotYetImplementedError -- a specific, different exception --
        # once past the value-level validation. Both checks happen before any
        # DB call, so this is provable without a live connection.
        with self.assertRaises(card_gate.CardKindNotYetImplementedError):
            card_gate.transition(
                "calc_snapshot", "id", "reviewed",
                tenant_id="t", actor_user_id="u",
            )


if __name__ == "__main__":
    unittest.main()
