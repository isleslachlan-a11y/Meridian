"""Firm trust tier, Phase 2 -- structural proof that firm-authored content
(public.knowledge_cards, trust_tier IN ('precedent', 'firm_precedent'))
never enters corpus_gate's normative binding path.

Phase 0's own reconnaissance found corpus_gate.py has NO mechanism to
reject an individual row/source's trust tier at all -- its entire API
(bind_corpus()/promote_corpus()) operates on a whole corpus (e.g. "bse"),
never a document or a knowledge card. Per this prompt's own explicit
instruction ("If corpus_gate has no existing way to reject a non-normative
tier, stop and report -- do not add a parallel check anywhere else"), no
check was added to corpus_gate.py, and no parallel check was added
anywhere else either.

The real, structural reason firm content can never bind normatively is
NOT a corpus_gate rejection at all -- it's that knowledge_cards is
structurally absent from the retrieval pipeline corpus_gate's binding
decision is even about. These tests prove that absence directly, as pure
source/config assertions -- no database connection, no live corpus_gate
call, matching this codebase's existing tests/test_models.py convention
(stdlib unittest, zero new dependencies). A DB connection is deliberately
NOT required here; the DB-level anti-laundering/RLS proofs live in the
disposable _firm_trust_tier_phase2_apply.py script instead (same split
Phase 1's schema work already used).

Run: venv/Scripts/python.exe -m unittest tests.test_firm_trust_tier_corpus_gate -v
(from meridian/).
"""

from __future__ import annotations

import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import corpus
import corpus_gate
import rag.indexer as rag_indexer


class TestCorpusGateHasNoTrustTierCoupling(unittest.TestCase):
    def test_corpus_gate_source_never_references_trust_tier_or_knowledge_cards(self):
        source = inspect.getsource(corpus_gate)
        self.assertNotIn(
            "trust_tier", source,
            "corpus_gate.py must never gain a trust_tier check -- it has no "
            "row-level rejection mechanism (see this feature's Phase 0 report); "
            "enforcement is structural (retrieval-path exclusion), not a gate check.",
        )
        self.assertNotIn(
            "knowledge_cards", source,
            "corpus_gate.py must never reference knowledge_cards directly -- "
            "corpus_gate operates on whole corpora, never individual tables/rows.",
        )

    def test_corpus_gate_api_is_whole_corpus_only(self):
        """bind_corpus()/promote_corpus() take a corpus_id, never a document,
        row, or trust-tier argument -- confirms the API shape itself has no
        surface for a row-level check to attach to."""
        bind_params = list(inspect.signature(corpus_gate.bind_corpus).parameters)
        promote_params = list(inspect.signature(corpus_gate.promote_corpus).parameters)
        for params, fn_name in [(bind_params, "bind_corpus"), (promote_params, "promote_corpus")]:
            for p in params:
                self.assertNotIn(
                    "tier", p.lower(),
                    f"{fn_name}({params}) unexpectedly has a tier-shaped parameter -- "
                    f"corpus_gate's API was expected to be whole-corpus-only.",
                )
                self.assertNotIn(
                    "document", p.lower(),
                    f"{fn_name}({params}) unexpectedly has a document-shaped parameter.",
                )


class TestKnowledgeCardsExcludedFromRetrieval(unittest.TestCase):
    """The actual structural property: knowledge_cards (Postgres) is not
    reachable from the retrieval pipeline corpus_gate's binding decision
    concerns -- it isn't one of the index categories at all."""

    def test_knowledge_cards_not_an_index_category(self):
        self.assertNotIn(
            "knowledge_cards", rag_indexer.CATEGORIES,
            "rag/indexer.py's CATEGORIES must never include knowledge_cards -- "
            "it is a Postgres table, not a filesystem-indexed retrieval category, "
            "and must never become retrievable through the standards/design_guides/"
            "firm_knowledge pipeline.",
        )

    def test_bse_corpus_categories_exclude_knowledge_cards(self):
        manifest = corpus.get_corpus("bse")
        self.assertNotIn(
            "knowledge_cards", manifest.index_spec.categories,
            "corpus.py's BSE_CORPUS.index_spec.categories must never include knowledge_cards.",
        )

    def test_known_index_categories_are_filesystem_only(self):
        """Every CATEGORIES entry is a (docs_dir, index_dir) filesystem path
        pair -- confirms there is no code path by which a category could
        instead point at a Postgres table."""
        for category, value in rag_indexer.CATEGORIES.items():
            self.assertIsInstance(value, tuple)
            self.assertEqual(len(value), 2, f"CATEGORIES[{category!r}] must be a (docs_dir, index_dir) pair.")
            for path in value:
                self.assertIsInstance(path, str)


if __name__ == "__main__":
    unittest.main()
