"""services/calc_review_drafting.py -- DB-free tests.

Covers: the tool schema structurally cannot carry a clause reference/anchor
(no such field exists at all); summarize_snapshot_for_draft() never leaks
bbox/page positional data into the drafting prompt; the retry contract
(succeed on first valid response, raise after exactly one retry on
malformed output or an API failure -- never more, per this feature's own
"no retry-and-guess loop beyond one retry" instruction); and a structural
proof that this module never touches Postgres at all, which is the real
guarantee behind "Haiku draft never persists without the promote call" --
draft_decision_text() has no connection to persist THROUGH even if it
wanted to.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest.mock import patch

from services import calc_review_drafting as drafting

_REPO_ROOT = Path(__file__).resolve().parent.parent


class _FakeBlock:
    def __init__(self, type_, name=None, input_=None):
        self.type = type_
        self.name = name
        self.input = input_


class _FakeResponse:
    def __init__(self, content):
        self.content = content


class _FakeMessages:
    def __init__(self, responses):
        # A list of either an _FakeResponse or an Exception instance --
        # consumed one per call, in order.
        self._responses = list(responses)
        self.call_count = 0

    def create(self, **kwargs):
        self.call_count += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeClient:
    def __init__(self, responses):
        self.messages = _FakeMessages(responses)


_VALID_TOOL_USE = _FakeResponse([
    _FakeBlock("tool_use", name="draft_decision", input_={
        "question": "Q?", "decision": "D.", "rationale": "R.",
    }),
])

_MALFORMED_TOOL_USE = _FakeResponse([
    _FakeBlock("tool_use", name="draft_decision", input_={
        "question": "Q?", "decision": "D.",  # rationale missing
    }),
])

_FAKE_CHAIN = {
    "title": "Test chain",
    "steps": [
        {
            "ordinal": 1,
            "step_type": "input",
            "value": "40",
            "unit": "spaces",
            "narrative": None,
            "document_id": "AS 1668.2-2012",
            "clause_id": "4.4.3",
            "unverified_reference": False,
            # Distinctive, never read by summarize_snapshot_for_draft() --
            # if either number below ever showed up in the output, that
            # would mean bbox/page leaked into the drafting prompt.
            "page": 987654,
            "bbox": [0.111111, 0.222222, 0.333333, 0.444444],
        },
    ],
}


class DraftToolSchemaTests(unittest.TestCase):
    def test_tool_schema_has_no_clause_or_anchor_field(self):
        props = set(drafting._DRAFT_TOOL["input_schema"]["properties"].keys())
        self.assertEqual(
            props, {"question", "decision", "rationale"},
            "The draft tool schema must have exactly these three text fields -- no "
            "clause_ref/document_id/anchor field may ever be added; the model must be "
            "structurally unable to produce a citation.",
        )


class SummarizeSnapshotTests(unittest.TestCase):
    def test_never_leaks_bbox_or_page_but_does_include_the_clause_label(self):
        summary = drafting.summarize_snapshot_for_draft(_FAKE_CHAIN)
        self.assertIn("AS 1668.2-2012", summary)
        self.assertIn("4.4.3", summary)
        self.assertNotIn("987654", summary)
        self.assertNotIn("0.111111", summary)
        self.assertNotIn("0.222222", summary)
        self.assertNotIn("bbox", summary.lower())


class DraftDecisionTextRetryContractTests(unittest.TestCase):
    def test_succeeds_on_first_valid_response(self):
        fake = _FakeClient([_VALID_TOOL_USE])
        with patch.object(drafting, "_get_client", return_value=fake):
            result = drafting.draft_decision_text("a comment", _FAKE_CHAIN)
        self.assertEqual(result.question, "Q?")
        self.assertEqual(result.decision, "D.")
        self.assertEqual(result.rationale, "R.")
        self.assertEqual(fake.messages.call_count, 1)

    def test_raises_after_exactly_one_retry_on_malformed_output(self):
        fake = _FakeClient([_MALFORMED_TOOL_USE, _MALFORMED_TOOL_USE])
        with patch.object(drafting, "_get_client", return_value=fake):
            with self.assertRaises(drafting.DraftGenerationError):
                drafting.draft_decision_text("a comment", _FAKE_CHAIN)
        self.assertEqual(fake.messages.call_count, 2)

    def test_raises_after_exactly_one_retry_on_api_failure(self):
        fake = _FakeClient([RuntimeError("boom"), RuntimeError("boom again")])
        with patch.object(drafting, "_get_client", return_value=fake):
            with self.assertRaises(drafting.DraftGenerationError):
                drafting.draft_decision_text("a comment", _FAKE_CHAIN)
        self.assertEqual(fake.messages.call_count, 2)

    def test_recovers_on_retry_after_one_transient_failure(self):
        fake = _FakeClient([RuntimeError("transient"), _VALID_TOOL_USE])
        with patch.object(drafting, "_get_client", return_value=fake):
            result = drafting.draft_decision_text("a comment", _FAKE_CHAIN)
        self.assertEqual(result.question, "Q?")
        self.assertEqual(fake.messages.call_count, 2)


class ModuleNeverTouchesPostgresTests(unittest.TestCase):
    def test_no_db_connection_or_write_statement_anywhere_in_the_module(self):
        path = _REPO_ROOT / "services" / "calc_review_drafting.py"
        text = path.read_text(encoding="utf-8")
        for forbidden in ("get_connection", "psycopg2", "import db", "from db "):
            self.assertNotIn(
                forbidden, text,
                f"services/calc_review_drafting.py must never touch Postgres at all -- "
                f"found {forbidden!r}. This module's complete absence of any DB "
                f"connection is the real structural guarantee behind 'a draft never "
                f"persists without the promote call', not just an API convention.",
            )
        self.assertIsNone(
            re.search(r"\b(INSERT\s+INTO|UPDATE\s+public\.|DELETE\s+FROM)\b", text, re.IGNORECASE),
            "found a SQL write statement in services/calc_review_drafting.py",
        )


if __name__ == "__main__":
    unittest.main()
