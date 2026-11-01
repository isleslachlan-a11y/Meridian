"""Corpus document registry, Phase 3 -- structural proof that the registry
(public.corpus_documents, backend/app/corpus_document_registry.py) and
corpus_gate.py never import each other.

Same precedent as tests/test_firm_trust_tier_corpus_gate.py, restated for a
second module built specifically not to repeat that violation: the registry
answers "which standard, which edition, where" and nothing else. It must
never answer "may this bind, is this servable, what trust tier applies" --
those stay corpus_gate.bind_corpus()'s sole job, whole-corpus-only,
unchanged.

Checks actual IMPORT statements via regex, not a bare substring scan of the
whole file -- the registry module's own docstring legitimately explains,
in prose, why it doesn't call corpus_gate (the same way corpus_gate.py's
own docstring freely discusses what it does NOT do). A test that fails on
that kind of boundary-documenting comment would be testing the wrong thing;
what actually matters is that no `import corpus_gate` / `from corpus_gate
import ...` statement exists, which is what this checks.

Pure source/import assertions -- no database connection, no live corpus_gate
call, matching this codebase's tests/test_models.py convention (stdlib
unittest, zero new dependencies).

Run: venv/Scripts/python.exe -m unittest tests.test_corpus_document_registry_boundary -v
(from meridian/).
"""

from __future__ import annotations

import inspect
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import corpus_gate
import backend.app.corpus_document_registry as registry

_IMPORT_PATTERN = re.compile(
    r"^\s*(import\s+corpus_gate\b|from\s+corpus_gate\s+import\b|import\s+.*corpus_document_registry\b|from\s+.*corpus_document_registry\s+import\b)",
    re.MULTILINE,
)


class TestNeitherModuleImportsTheOther(unittest.TestCase):
    def test_corpus_gate_does_not_import_the_registry(self):
        source = inspect.getsource(corpus_gate)
        match = re.search(
            r"^\s*(import\s+.*corpus_document_registry\b|from\s+.*corpus_document_registry\s+import\b)",
            source,
            re.MULTILINE,
        )
        self.assertIsNone(
            match,
            "corpus_gate.py must never import from the corpus document registry -- it is "
            "whole-corpus-only by design and must never gain a document-level check.",
        )

    def test_registry_does_not_import_corpus_gate(self):
        source = inspect.getsource(registry)
        match = re.search(
            r"^\s*(import\s+corpus_gate\b|from\s+corpus_gate\s+import\b)",
            source,
            re.MULTILINE,
        )
        self.assertIsNone(
            match,
            "backend/app/corpus_document_registry.py must never import or call corpus_gate -- "
            "it answers identity/edition only, never servability/status/tier.",
        )


class TestResolveDocumentSignatureHasNoBindingParameter(unittest.TestCase):
    """A narrower, still-structural check than a vocabulary scan (which
    would false-positive on this module's own legitimate boundary-
    documenting docstring, see the module docstring above): the public
    function's actual parameter list carries no status/tier/binding-shaped
    argument for a future caller to be tempted to pass."""

    def test_resolve_document_signature_has_no_status_or_tier_parameter(self):
        params = list(inspect.signature(registry.resolve_document).parameters)
        for forbidden in ("status", "trust_tier", "mode", "binding_mode", "watermark"):
            self.assertNotIn(forbidden, params)

    def test_resolve_document_return_type_is_a_plain_dict(self):
        # No CorpusBinding/BindingMode/CorpusStatus type anywhere in the
        # return annotation -- confirms the return shape can't smuggle a
        # binding-adjacent value through. registry.py uses `from __future__
        # import annotations` (PEP 563), so annotations are strings at
        # runtime, not live types -- compare against the string form.
        sig = inspect.signature(registry.resolve_document)
        self.assertEqual(str(sig.return_annotation), "dict")


if __name__ == "__main__":
    unittest.main()
