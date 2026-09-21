"""Workspace project reconciliation, Phase 4 -- structural proof that
project_id (public.projects FK, threaded through POST /query and POST
/chains for CREATE-time attachment only) never reaches retrieval, routing,
or the LLM.

Two independent things carry a similar name and must never be conflated:
project_info (backend/app/routers/query.py's pre-existing field) is
free-text context (name/number/class/disciplines/location/jurisdiction)
that IS deliberately injected into full_query for the LLM to read, via
query_logic._build_context_prefix(). project_id is the real Postgres FK
introduced by this reconciliation -- it is persistence-only, used solely by
pg_store.persist_query()/calc_chain_store.create_chain() to attach a new
conversation/calc-chain to a project row. This test proves that boundary
holds, matching this codebase's own tests/test_firm_trust_tier_corpus_gate.py
convention: pure source/signature assertions, no database connection, no
live LLM call, stdlib unittest only.

Run: venv/Scripts/python.exe -m unittest tests.test_project_id_inertness -v
(from meridian/).
"""

from __future__ import annotations

import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent.direct_retriever as direct_retriever
import agent.orchestrator as orchestrator
import backend.app.dual_logging as dual_logging
import backend.app.pg_store as pg_store
import backend.app.query_logic as query_logic
import rag.router as router
import services.calc_extraction as calc_extraction


def _param_names(fn) -> list[str]:
    return list(inspect.signature(fn).parameters)


class TestEngineFunctionsHaveNoProjectIdParameter(unittest.TestCase):
    """project_id must never appear as a parameter on anything that builds
    retrieval queries, routes, or synthesises an answer."""

    def test_process_query_has_no_project_id_parameter(self):
        self.assertNotIn("project_id", _param_names(query_logic.process_query))

    def test_build_full_query_and_context_prefix_have_no_project_id_parameter(self):
        self.assertNotIn("project_id", _param_names(query_logic._build_full_query))
        self.assertNotIn("project_id", _param_names(query_logic._build_context_prefix))

    def test_router_classify_query_has_no_project_id_parameter(self):
        self.assertNotIn("project_id", _param_names(router.classify_query))

    def test_direct_retriever_functions_have_no_project_id_parameter(self):
        self.assertNotIn("project_id", _param_names(direct_retriever.answer_fast_path))
        self.assertNotIn("project_id", _param_names(direct_retriever.answer_multi_doc))

    def test_orchestrator_run_query_and_build_agent_have_no_project_id_parameter(self):
        self.assertNotIn("project_id", _param_names(orchestrator.run_query))
        self.assertNotIn("project_id", _param_names(orchestrator.build_agent))

    def test_calc_extraction_extract_has_no_project_id_parameter(self):
        self.assertNotIn("project_id", _param_names(calc_extraction.extract))


class TestEngineSourceNeverMentionsProjectId(unittest.TestCase):
    """A stronger check than the signature tests above: project_id must not
    appear ANYWHERE in these modules' source, not just absent from the one
    function signature we happened to check -- catches it sneaking in via a
    kwarg dict, a **kwargs passthrough, or a new helper function."""

    def _assert_source_clean(self, module) -> None:
        source = inspect.getsource(module)
        self.assertNotIn(
            "project_id", source,
            f"{module.__name__} must never reference project_id -- this is engine/"
            f"routing/synthesis code, and project_id is a persistence-only field "
            f"(see backend/app/pg_store.py's persist_query() and this test module's "
            f"own docstring for the full boundary).",
        )

    def test_query_logic_source_clean(self):
        self._assert_source_clean(query_logic)

    def test_router_source_clean(self):
        self._assert_source_clean(router)

    def test_direct_retriever_source_clean(self):
        self._assert_source_clean(direct_retriever)

    def test_orchestrator_source_clean(self):
        self._assert_source_clean(orchestrator)

    def test_calc_extraction_source_clean(self):
        self._assert_source_clean(calc_extraction)


class TestPersistenceLayerIsTheOnlyLegitimateHome(unittest.TestCase):
    """The flip side -- confirms project_id genuinely IS threaded through
    where it's supposed to be, so the "absence everywhere else" tests above
    aren't merely proving a parameter nobody ever added in the first place."""

    def test_pg_store_persist_query_has_project_id_parameter(self):
        self.assertIn("project_id", _param_names(pg_store.persist_query))

    def test_dual_logging_log_completed_query_has_project_id_parameter(self):
        self.assertIn("project_id", _param_names(dual_logging.log_completed_query))


if __name__ == "__main__":
    unittest.main()
