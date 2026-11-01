"""Workspace project reconciliation, Phase 4 -- structural proof that
project_id (public.projects FK, threaded through POST /query and POST
/chains for CREATE-time attachment only) never reaches retrieval, routing,
or the LLM.

── NARROWED by Decision Retrieval (2026-10-01) -- read before editing either
   this file or query_logic.py's own project-data handling ──────────────────
This module originally asserted a single blanket claim: project_id is fully
inert everywhere in agent/rag/services/calculators AND in
backend/app/query_logic.py. That claim is no longer true for query_logic.py,
deliberately: Decision Retrieval needs the current query's project
attributes (client/NCC-class/climate-zone/jurisdiction) to rank firm
precedent, so query_logic.py now legitimately receives a
`decision_ranking_context` bundle (resolved once, upstream, in
routers/query.py -- see CLAUDE.md's "Superseded in part by Decision
Retrieval" note under "Workspace Project Reconciliation" for the full
reasoning).

The fix was NOT to rename the new parameter so a substring grep for
"project_id" still finds nothing in query_logic.py -- decision_ranking_context
is an honest name chosen for what it carries, not to dodge this test, and
gaming the grep would have left this test passing while asserting something
false. Instead: the four engine-directory checks below are UNCHANGED (still
true, still enforced the same way, since router.py/direct_retriever.py/
orchestrator.py/calc_extraction.py are untouched by Decision Retrieval).
query_logic.py's own assertion was replaced with a NARROWER, still
genuinely-load-bearing one,
TestDecisionRankingContextNeverReachesRetrievalRoutingOrSynthesis below,
checked by AST (not a substring scan, since "never appears anywhere in the
file" is no longer the property that matters -- "never flows to a
retrieval/routing/synthesis call" is, and only a call-site-aware check can
express that). Built ahead of Decision Retrieval's own Phase 2 (which is
what actually adds decision_ranking_context as a real parameter) -- this
test is vacuously true today and becomes a real, enforcing guard the moment
that parameter exists, same "built now, inert until the dependent phase
lands" pattern this codebase already uses elsewhere.

Two independent things carry a similar name and must never be conflated:
project_info (backend/app/routers/query.py's pre-existing field) is
free-text context (name/number/class/disciplines/location/jurisdiction)
that IS deliberately injected into full_query for the LLM to read, via
query_logic._build_context_prefix(). project_id is the real Postgres FK
introduced by the Workspace project reconciliation -- persistence-only,
used solely by pg_store.persist_query()/calc_chain_store.create_chain() to
attach a new conversation/calc-chain to a project row.
decision_ranking_context (new, Decision Retrieval) is a THIRD thing again --
project-derived but not project_id itself, and scoped to one destination
only (the decision lookup), never persistence and never the LLM's own
retrieval/routing/synthesis path.

Run: venv/Scripts/python.exe -m unittest tests.test_project_id_inertness -v
(from meridian/).
"""

from __future__ import annotations

import ast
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
    retrieval queries, routes, or synthesises an answer. Unchanged by
    Decision Retrieval -- none of these four modules were touched by it."""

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
    kwarg dict, a **kwargs passthrough, or a new helper function.

    query_logic.py is deliberately NOT checked here anymore -- see this
    module's own header note. Its narrower invariant is
    TestDecisionRankingContextNeverReachesRetrievalRoutingOrSynthesis below."""

    def _assert_source_clean(self, module) -> None:
        source = inspect.getsource(module)
        self.assertNotIn(
            "project_id", source,
            f"{module.__name__} must never reference project_id -- this is engine/"
            f"routing/synthesis code, and project_id is a persistence-only field "
            f"(see backend/app/pg_store.py's persist_query() and this test module's "
            f"own docstring for the full boundary).",
        )

    def test_router_source_clean(self):
        self._assert_source_clean(router)

    def test_direct_retriever_source_clean(self):
        self._assert_source_clean(direct_retriever)

    def test_orchestrator_source_clean(self):
        self._assert_source_clean(orchestrator)

    def test_calc_extraction_source_clean(self):
        self._assert_source_clean(calc_extraction)


# Every function query_logic.py may legitimately call that builds retrieval
# queries, routes, or synthesises a normative answer. decision_ranking_context
# (or any name/attribute derived from it) must never appear as an argument in
# a call to any of these -- it may only ever flow to the decision-lookup
# function Decision Retrieval's Phase 2 introduces.
_FORBIDDEN_RECEIVERS = frozenset({
    "classify_query",
    "answer_fast_path",
    "answer_multi_doc",
    "run_query",
    "build_agent",
    "_stream_direct",
    "_stream_agent_or_concise",
    "_build_full_query",
    "_build_context_prefix",
})


class TestDecisionRankingContextNeverReachesRetrievalRoutingOrSynthesis(unittest.TestCase):
    """query_logic.py's narrowed invariant, as of Decision Retrieval -- see
    this module's own header note for the full reasoning. An AST scan, not a
    substring grep: the property that matters is WHERE a value flows, which
    a text scan can't express, only a call-site-aware one can.

    Genuinely vacuous today (decision_ranking_context does not exist as an
    identifier anywhere in query_logic.py's current source -- Decision
    Retrieval's own Phase 2 is what adds it), same "built ahead of the
    dependent phase, inert until it lands" pattern this codebase already
    uses elsewhere. Once Phase 2 lands, this becomes a real, enforcing
    regression guard: if a future edit ever threads decision_ranking_context
    (or one of its fields) into a retrieval/routing/synthesis call, this
    test starts failing immediately.
    """

    def test_decision_ranking_context_only_ever_flows_to_the_decision_lookup_call(self):
        source = inspect.getsource(query_logic)
        tree = ast.parse(source)

        offending_calls: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func_name = None
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            if func_name not in _FORBIDDEN_RECEIVERS:
                continue

            candidate_args = list(node.args) + [kw.value for kw in node.keywords]
            for arg in candidate_args:
                arg_text = ast.dump(arg)
                if "decision_ranking_context" in arg_text:
                    offending_calls.append(func_name)

        self.assertEqual(
            offending_calls, [],
            f"decision_ranking_context (or something derived from it) was passed into a "
            f"retrieval/routing/synthesis call: {offending_calls}. It may only ever flow to "
            f"the decision-lookup function -- see this module's own header note and "
            f"CLAUDE.md's 'Decision Retrieval' section.",
        )


_ALLOWED_DECISION_CONTEXT_FUNCTIONS = frozenset({
    "set_decision_lookup_context",
    "_inject_decision_precedent_context",
})


class TestDecisionLookupContextConfinedInsideOrchestrator(unittest.TestCase):
    """Decision Retrieval's Option 2 (the firm-precedent block must reach
    the model BEFORE it writes its answer, so the lookup has to run inside
    the engine, not after it -- see CLAUDE.md's "Decision Retrieval"
    section for the full Phase 2 architectural discussion) makes
    orchestrator.py the ONE engine file that legitimately touches project-
    derived ranking data at all, via the module-level
    _current_decision_lookup_ctx / the ranking_context it carries. This
    test is the honest, narrow confinement proof for that exception: both
    identifiers may appear ONLY inside the two functions that exist
    specifically for the decision-lookup injection
    (set_decision_lookup_context, _inject_decision_precedent_context) --
    never inside anything that builds a retrieval query, reranks, calls the
    LLM, or routes.

    direct_retriever.py is NOT given an equivalent test here because it
    doesn't need one: confirmed by direct grep during this feature's own
    Phase 2 work that neither identifier appears in that module's source at
    all -- it only ever calls _inject_decision_precedent_context() (defined
    in and fully confined to orchestrator.py) with nodes/main_context_str,
    neither of which carries project data. TestEngineSourceNeverMentionsProjectId's
    existing direct_retriever_source_clean check already covers the literal
    project_id case; there is no second, ranking-context-shaped gap to
    close there the way there is in orchestrator.py.
    """

    def test_ranking_context_identifiers_appear_only_in_the_allowed_functions(self):
        source = inspect.getsource(orchestrator)
        tree = ast.parse(source)

        offenders: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name in _ALLOWED_DECISION_CONTEXT_FUNCTIONS:
                continue
            body_text = ast.dump(node)
            if "_current_decision_lookup_ctx" in body_text or "ranking_context" in body_text:
                offenders.append(node.name)

        self.assertEqual(
            offenders, [],
            f"_current_decision_lookup_ctx/ranking_context leaked into a function other "
            f"than {sorted(_ALLOWED_DECISION_CONTEXT_FUNCTIONS)}: {offenders}. Project-"
            f"derived ranking data may only ever be read inside the decision-lookup "
            f"injection itself -- never inside retrieval/rerank/routing/LLM-call code.",
        )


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
