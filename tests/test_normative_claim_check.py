"""agent/normative_claim_check.py -- DB-free tests for the anti-laundering
structural check."""

from __future__ import annotations

import unittest

from agent.normative_claim_check import check_decision_only_normative_claims


class CheckDecisionOnlyNormativeClaimsTests(unittest.TestCase):
    def test_flags_decision_only_normative_sentence(self):
        text = "Carpark ventilation must use the simple method [decision:abc-123]."
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0].decision_ids, ["abc-123"])

    def test_does_not_flag_when_a_clause_citation_is_also_present(self):
        text = (
            "Carpark ventilation must comply with the simple method "
            "[AS 1668.2 Cl. 4.4.3], consistent with our own prior position [decision:abc-123]."
        )
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(flagged, [])

    def test_does_not_flag_decision_citation_with_no_normative_trigger(self):
        text = "We generally prefer the simple method here [decision:abc-123]."
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(flagged, [])

    def test_does_not_flag_clause_only_sentence(self):
        text = "Ventilation must comply with AS 1668.2 [AS 1668.2 Cl. 4.4.3]."
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(flagged, [])

    def test_multiple_decision_ids_in_one_sentence_all_captured(self):
        text = "This is required per our positions [decision:abc-123] and [decision:def-456]."
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(len(flagged), 1)
        self.assertEqual(set(flagged[0].decision_ids), {"abc-123", "def-456"})

    def test_bare_required_as_noun_phrase_does_not_trigger(self):
        text = "The required airflow rate is noted in our position [decision:abc-123]."
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(flagged, [])

    def test_is_required_phrase_does_trigger(self):
        text = "A simple method is required here [decision:abc-123]."
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(len(flagged), 1)

    def test_shall_and_mandatory_trigger(self):
        self.assertEqual(
            len(check_decision_only_normative_claims("This shall apply [decision:a]. ")), 1,
        )
        self.assertEqual(
            len(check_decision_only_normative_claims("This is mandatory [decision:a]. ")), 1,
        )

    def test_only_the_qualifying_sentence_is_flagged_in_a_multi_sentence_answer(self):
        text = (
            "The simple method applies per AS 1668.2 [AS 1668.2 Cl. 4.4.3]. "
            "This must be followed [decision:abc-123]. "
            "No further action is needed."
        )
        flagged = check_decision_only_normative_claims(text)
        self.assertEqual(len(flagged), 1)
        self.assertIn("This must be followed", flagged[0].sentence)

    def test_empty_and_none_like_input_returns_empty_list(self):
        self.assertEqual(check_decision_only_normative_claims(""), [])

    def test_no_decision_citation_at_all_never_flags_regardless_of_normative_language(self):
        text = "This must comply with the standard."
        self.assertEqual(check_decision_only_normative_claims(text), [])


if __name__ == "__main__":
    unittest.main()
