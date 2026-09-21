"""Prompt 20 Step 2 (extended Prompt 25): golden-set regression eval harness.

Runs every case in evals/golden_set.jsonl through the REAL pipeline --
rag.router.classify_query() followed by answer_fast_path() (fast_path route,
FastPathEscalate falls back to run_query()), answer_multi_doc() (multi_doc
route, MultiDocEscalate falls back to run_query()), or run_query() (agent
route) -- scores retrieval_hit / answer_hit / route_match / latency per case,
and compares against evals/baseline.json for regressions.

For multi_doc cases specifically, retrieval_hit requires ALL expected_chunk_ids
to be present (not just any one) -- this is what verifies the per-document
floor actually surfaced chunks from every target document, not just whichever
one happened to score highest. fast_path/agent cases keep the original ANY
semantics (route_match is reported but does not gate pass/fail for them).

WARNING: this makes real Anthropic API calls (router Haiku call + Sonnet
synthesis) for every case. Has real cost -- don't run in a tight loop.

Usage:
    ./venv/Scripts/python.exe scripts/run_evals.py [--mode standard] [--force-agent]

Behaviour:
    - If evals/baseline.json does not exist, this run BECOMES the baseline
      (written, notice printed, exit 0).
    - Every case is classified from its declared golden_set.jsonl `status`
      and whether ALL of its applicable checks (retrieval_hit/answer_hit
      via score_case()'s `passed`, plus route_guard match and the bbox
      guard where applicable) passed on THIS run -- see classify_case().
      This is NOT a diff against evals/baseline.json's previously-recorded
      pass/fail: a baseline_pass case failing is always a regression, even
      on a from-scratch run with no prior baseline entry for it; a
      known_gap case failing its documented way is never a regression,
      even if a check like route_guard fires for it. (This fixes a bug
      where route_guard ignored `status` entirely and could fail the build
      on an unchanged, already-documented known_gap flake -- confirmed
      during Prompt 30's Phase 4 close, where V2-3 reproduced its exact
      pre-existing flake byte-for-byte yet the harness still exited 1.)
      evals/baseline.json is still written when absent, and still printed
      for informational comparison, but no longer drives the exit-code
      decision:
        * baseline_pass, all checks pass  -> "pass"
        * baseline_pass, any check fails  -> "regression" (exit 1)
        * known_gap, any check fails      -> "known_gap_unchanged" (exit 0)
        * known_gap, all checks now pass  -> "known_gap_now_passing" --
          promotion candidate, not a failure (exit 0)
    - A case with a `status` outside {baseline_pass, known_gap} halts the
      run immediately (ValueError, before any case is executed) -- never
      silently defaulted either way.
    - Every run is written in full to evals/runs/{timestamp}.json regardless
      of outcome.

Exit codes:
    0 - no case classified as a regression
    1 - at least one case classified as a regression (a baseline_pass case
        failed one or more of its applicable checks this run)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.direct_retriever import (
    FastPathEscalate,
    MultiDocEscalate,
    answer_fast_path,
    answer_multi_doc,
)
from agent.orchestrator import (
    get_query_instrumentation,
    reset_query_instrumentation,
    run_query,
    set_retrieval_mode,
)
from agent.prompts import GROUNDING_INSTRUCTION, RESPONSE_MODES
from agent.stage_events import StageEvent
from models import ModelRole, resolve_model, resolve_model_key
from backend.app.query_logic import OUT_OF_SCOPE_REDIRECT
from rag.router import RouteDecision, classify_query

GOLDEN_SET_PATH = os.path.join("evals", "golden_set.jsonl")
BASELINE_PATH = os.path.join("evals", "baseline.json")

# ── bbox coverage guard ───────────────────────────────────────────────────────
#
# Maps case_id → (document_id, clause_id, expect_non_null).
#
# Positive anchors (expect_non_null=True): the matching context_node must carry
# a well-formed normalised bbox 4-tuple — proves the parser captured the
# header line's position at index time.
#
# Negative anchor (expect_non_null=False): bbox must be None — proves that
# table chunks are correctly excluded from positional capture (by design,
# header-detection only fires for text clauses, not table content).
#
# The check fires only when the guarded node IS present in context_nodes;
# absence is already caught by the existing retrieval_hit assertion.
#
# Selection rationale: 5 positive anchors spanning AS16682Parser,
# AS35001/35004Parser (two parts), NCCVol1Parser (state schedule), and
# NCCVol2Parser; 1 negative anchor (AS3500.2 Table 6.6.1).  See Phase 0
# report (2026-07-02) for the full selection and exclusion reasoning.
_BBOX_GUARDS: dict[str, tuple[str, str, bool]] = {
    "B2":   ("AS 1668.2-2012",      "3.3.2.2",   True),   # AS16682Parser text clause
    "B3":   ("AS/NZS 3500.1:2021",  "3.3.2",     True),   # AS35001Parser text clause
    "B4":   ("AS/NZS 3500.4:2021",  "1.11.2",    True),   # AS35004Parser text clause
    "V2-1": ("NCC 2022 Volume Two",  "H3D6",      True),   # NCCVol2Parser text clause
    "B5":   ("NCC 2022 Volume One",  "QLD::G1P2", True),   # NCCVol1Parser state schedule
    "B8":   ("AS/NZS 3500.2:2021",  "6.6.1",     False),  # Table 6.6.1 — is_table=True → bbox=None
}


def _is_valid_bbox(bbox: object) -> bool:
    """Return True for a well-formed normalised bbox: (x0, top, x1, bottom) in [0, 1]."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False
    try:
        x0, top, x1, bottom = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return False
    return (
        0.0 <= x0 <= 1.0
        and 0.0 <= top <= 1.0
        and 0.0 <= x1 <= 1.0
        and 0.0 <= bottom <= 1.0
        and x0 < x1
        and top < bottom
    )


def check_bbox_guard(case_id: str, instrumentation: dict) -> str | None:
    """Return an error string if the bbox guard fails for this case, else None.

    Checks that the guarded (document_id, clause_id) node in context_nodes
    carries the expected bbox state — non-null for text clause anchors, null
    for the table-chunk negative anchor.

    Returns None if the case has no guard, or if the node is absent from
    context_nodes (retrieval absence is handled by the existing retrieval_hit
    check; this guard only fires when the node IS present but bbox is wrong).
    """
    guard = _BBOX_GUARDS.get(case_id)
    if guard is None:
        return None

    doc_id, clause_id, expect_non_null = guard
    context_nodes = instrumentation.get("context_nodes", [])

    node = next(
        (n for n in context_nodes
         if n.get("document_id") == doc_id and n.get("clause_id") == clause_id),
        None,
    )
    if node is None:
        return None  # absence already caught by retrieval_hit

    bbox = node.get("bbox")

    if expect_non_null:
        if not _is_valid_bbox(bbox):
            return (
                f"bbox guard FAIL — {doc_id} Cl. {clause_id}: "
                f"expected well-formed bbox in [0,1] space, got {bbox!r}"
            )
    else:
        if bbox is not None:
            return (
                f"bbox guard FAIL — {doc_id} Cl. {clause_id}: "
                f"expected bbox=None (table chunk), got {bbox!r}"
            )

    return None


# ── calc-chain resolution guard (Calculation Chain Phase 6) ──────────────────
#
# Structural regression guard on rag.indexer.resolve_clause() -- the SOLE
# determinant of whether backend/app/calc_chain_store.py's add_input_step()
# persists trust_tier='normative' vs 'precedent' (confirmed by reading
# add_input_step() directly: trust_tier='normative' iff resolve_clause()
# returns non-None; every other branch, including a candidate reference that
# fails to resolve, lands trust_tier='precedent' + unverified_reference=True
# and is NEVER rejected). Verifying resolve_clause()'s own behaviour is
# therefore sufficient to guarantee the persisted property end to end,
# without needing a live Postgres insert into calc_chains/calc_steps on
# every eval run.
#
# Unlike the bbox guard above, this is not ancillary to a natural-language
# query case's real instrumentation -- there is no NL query that naturally
# exercises "resolve this exact (document_id, clause_id) pair", so it is
# wired in as its own case (case_id "CC1", guard_type="calc_chain_resolution")
# that run_one()/score_case() special-case to call this function directly
# instead of the LLM pipeline. Costs zero additional Anthropic API calls --
# only a local index load if the standards corpus isn't already warm from an
# earlier case in the same run.
_CALC_CHAIN_GUARD_DOC_ID = "AS 1668.2-2012"
_CALC_CHAIN_GUARD_RESOLVABLE_CLAUSE = "4.4.3"
_CALC_CHAIN_GUARD_FABRICATED_CLAUSE = "99.99.99-not-a-real-clause"


def check_calc_chain_resolution_guard() -> dict:
    """Positive/negative anchor check on resolve_clause().

    Positive anchor: a real, indexed clause must resolve with a non-null page.
    Negative anchor: a fabricated clause_id must resolve to None -- if this
    ever started "resolving" (e.g. a future change loosens the match), a
    fabricated calc-chain input-step reference could launder into
    trust_tier='normative', which is exactly the anti-laundering property
    the calc_steps_normative_requires_binding DB CHECK exists to prevent.

    Returns {"skipped": bool, "passed": bool, "detail": str}. skipped=True
    means the standards corpus isn't present/loaded on this machine (e.g. a
    CI environment without documents/ + index_storage/) -- not a regression
    signal either way, distinct from an actual failed anchor.
    """
    from config import get_config
    from rag.indexer import _custom_node_cache, build_or_load_index, resolve_clause

    if _CALC_CHAIN_GUARD_DOC_ID not in _custom_node_cache:
        cfg = get_config()
        build_or_load_index(cfg.standards_docs, cfg.standards_index)

    if _CALC_CHAIN_GUARD_DOC_ID not in _custom_node_cache:
        return {
            "skipped": True,
            "passed": False,
            "detail": f"{_CALC_CHAIN_GUARD_DOC_ID} not present in the local standards "
                      f"corpus -- guard skipped, not scored as a regression",
        }

    positive = resolve_clause(_CALC_CHAIN_GUARD_DOC_ID, _CALC_CHAIN_GUARD_RESOLVABLE_CLAUSE)
    negative = resolve_clause(_CALC_CHAIN_GUARD_DOC_ID, _CALC_CHAIN_GUARD_FABRICATED_CLAUSE)

    errors = []
    if positive is None or positive.get("page") is None:
        errors.append(
            f"positive anchor FAIL -- resolve_clause({_CALC_CHAIN_GUARD_DOC_ID!r}, "
            f"{_CALC_CHAIN_GUARD_RESOLVABLE_CLAUSE!r}) returned {positive!r}, "
            f"expected a resolved page (a real clause stopped resolving)"
        )
    if negative is not None:
        errors.append(
            f"negative anchor FAIL -- resolve_clause({_CALC_CHAIN_GUARD_DOC_ID!r}, "
            f"{_CALC_CHAIN_GUARD_FABRICATED_CLAUSE!r}) returned {negative!r}, expected "
            f"None (a fabricated clause must never resolve, or an input step could "
            f"launder into trust_tier='normative')"
        )

    if errors:
        return {"skipped": False, "passed": False, "detail": "; ".join(errors)}
    return {
        "skipped": False,
        "passed": True,
        "detail": (
            f"resolve_clause() correctly resolved {_CALC_CHAIN_GUARD_DOC_ID} Cl. "
            f"{_CALC_CHAIN_GUARD_RESOLVABLE_CLAUSE} and correctly refused the "
            f"fabricated clause '{_CALC_CHAIN_GUARD_FABRICATED_CLAUSE}'"
        ),
    }


RUNS_DIR = os.path.join("evals", "runs")


def _build_full_query(query: str, mode: str) -> str:
    return f"{RESPONSE_MODES[mode]}\n{GROUNDING_INSTRUCTION}\nQuestion: {query}"


def extract_final_answer(raw_response: str) -> str:
    """Strip the ReAct reasoning trace, returning only the final Answer: block."""
    idx = raw_response.rfind("Answer:")
    if idx == -1:
        return raw_response.strip()
    return raw_response[idx + len("Answer:"):].strip()


def _join_text_only(gen) -> str:
    """"".join() over a generator that may ALSO yield StageEvent objects
    (Response Animation) interleaved with str tokens -- answer_fast_path()/
    answer_multi_doc()/run_query() all do this now. A bare "".join(gen) here
    was a real, previously-undiscovered bug this eval run itself surfaced
    (TypeError: sequence item 0: expected str instance, StageEvent found) --
    this harness was never updated when Response Animation added StageEvent
    yields to these same generators. Fixed here, mirroring
    backend/app/query_logic.py's own isinstance() filtering exactly (see
    that module's _stream_direct()), rather than left broken -- without
    this fix, run_evals.py cannot run a single case, which blocks Phase 4's
    entire purpose, not just an unrelated feature."""
    return "".join(item for item in gen if not isinstance(item, StageEvent))


def run_one(case: dict, mode: str = "standard", force_agent: bool = False) -> dict:
    """Run a single golden-set case through the real pipeline.

    Returns a dict with the synthesised response text, the actual route
    taken, route confidence/reason, per-query instrumentation, and latency.
    """
    if case.get("guard_type") == "calc_chain_resolution":
        # Not an LLM-routed query -- see check_calc_chain_resolution_guard()'s
        # docstring for why this case bypasses the router/agent pipeline
        # entirely rather than being scored via retrieval_hit/answer_hit.
        guard = check_calc_chain_resolution_guard()
        return {
            "response": guard["detail"],
            "route": "guard",
            "route_confidence": 1.0,
            "route_reason": "calc_chain_resolution guard -- not an LLM-routed query",
            "instrumentation": {"calc_chain_guard": guard},
            "elapsed_s": 0.0,
        }

    set_retrieval_mode(mode)

    if force_agent:
        route_decision = RouteDecision(route="agent", confidence=1.0, reason="forced via --force-agent")
    else:
        route_decision = classify_query(case["query"], "", mode=mode)

    reset_query_instrumentation(
        resolve_model(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, mode),
        resolve_model_key(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, mode),
    )

    t0 = time.perf_counter()
    route = route_decision.route

    if route == "out_of_scope":
        # Mirrors backend/app/query_logic.py's process_query() short-circuit
        # exactly: no answer_fast_path()/answer_multi_doc()/run_query() call
        # at all -- this harness must exercise the SAME "no retrieval, no
        # agent call" safety property the real backend enforces, not just
        # classify_query()'s output in isolation. Reuses the real
        # OUT_OF_SCOPE_REDIRECT constant rather than a local copy so the two
        # can never silently drift apart.
        response = OUT_OF_SCOPE_REDIRECT
    elif route == "fast_path":
        try:
            raw_response = _join_text_only(answer_fast_path(case["query"], route_decision, [], mode=mode))
            response = raw_response.strip()
        except FastPathEscalate:
            route = "fast_path_escalated"
            raw_response = _join_text_only(run_query(
                full_query=_build_full_query(case["query"], mode),
                mode=mode,
                clean_query=case["query"],
                history=[],
            ))
            response = extract_final_answer(raw_response)
    elif route == "multi_doc":
        try:
            raw_response = _join_text_only(answer_multi_doc(case["query"], route_decision, [], mode=mode))
            response = raw_response.strip()
        except MultiDocEscalate:
            route = "multi_doc_escalated"
            raw_response = _join_text_only(run_query(
                full_query=_build_full_query(case["query"], mode),
                mode=mode,
                clean_query=case["query"],
                history=[],
            ))
            response = extract_final_answer(raw_response)
    else:
        raw_response = _join_text_only(run_query(
            full_query=_build_full_query(case["query"], mode),
            mode=mode,
            clean_query=case["query"],
            history=[],
        ))
        response = extract_final_answer(raw_response)

    elapsed = time.perf_counter() - t0
    inst = get_query_instrumentation() or {}

    return {
        "response": response,
        "route": route,
        "route_confidence": route_decision.confidence,
        "route_reason": route_decision.reason,
        "instrumentation": inst,
        "elapsed_s": elapsed,
    }


def score_case(case: dict, result: dict) -> dict:
    """Score a run result against a golden-set case's expectations.

    For expected_route == "multi_doc", retrieval_hit requires ALL
    expected_chunk_ids to be present, not just any one -- this is the check
    that the per-document floor (_apply_per_document_floor in
    agent/direct_retriever.py) actually surfaced chunks from EVERY target
    document, rather than one document's chunks crowding out another's.
    fast_path/agent cases keep the original ANY semantics, since they only
    ever target a single retrieval round over content the router considered
    sufficient for one answer.

    Two further special cases, both added for out_of_scope coverage:

    - expected_route == "out_of_scope": retrieval_hit means NO retrieval
      occurred at all (retrieved_ids is empty) -- this is a POSITIVE check
      of the short-circuit's safety property (run_one() never calls
      answer_fast_path()/answer_multi_doc()/run_query() for this route), not
      a vacuous pass. If a future change accidentally lets retrieval happen
      before the scope gate fires, this catches it even though
      expected_chunk_ids is (by design) always empty for these cases.
    - expected_chunk_ids is empty on an IN-SCOPE case (e.g. the
      engineering-adjacent "what's a TMV" guards from Phase 1 -- routed
      fast_path but with no single standards clause to anchor to, since
      target_documents is deliberately []): retrieval_hit is vacuously True.
      Unlike the out_of_scope case above, there is no safety property being
      asserted here -- retrieval may or may not incidentally fire, and
      that's fine. What actually guards these cases against a future scope-
      boundary tightening is route_guard (see main()), not retrieval_hit.
    """
    if case.get("guard_type") == "calc_chain_resolution":
        guard = result["instrumentation"].get("calc_chain_guard", {})
        # "skipped" (corpus not present on this machine) scores as not-passed
        # but is reported distinctly below -- see main()'s print branch --
        # rather than conflated with an actual anchor failure.
        return {
            "retrieval_hit": guard.get("passed", False),
            "answer_hit": guard.get("passed", False),
            "route_match": True,
            "latency_s": round(result["elapsed_s"], 2),
            "passed": bool(guard.get("passed")),
            "skipped": bool(guard.get("skipped")),
        }

    inst = result["instrumentation"]
    retrieved_ids = {c.get("chunk_id") for c in inst.get("retrieved_chunks", [])}
    if case.get("expected_route") == "out_of_scope":
        retrieval_hit = len(retrieved_ids) == 0
    elif not case.get("expected_chunk_ids"):
        retrieval_hit = True
    elif case.get("expected_route") == "multi_doc":
        retrieval_hit = all(cid in retrieved_ids for cid in case["expected_chunk_ids"])
    else:
        retrieval_hit = any(cid in retrieved_ids for cid in case["expected_chunk_ids"])

    response_lower = result["response"].lower()
    answer_hit = all(s.lower() in response_lower for s in case["expected_answer_contains"])

    route_match = result["route"] == case["expected_route"]

    return {
        "retrieval_hit": retrieval_hit,
        "answer_hit": answer_hit,
        "route_match": route_match,
        "latency_s": round(result["elapsed_s"], 2),
        # A case "passes" when both retrieval and answer expectations are
        # met. route_match is reported but does not gate pass/fail -- the
        # router's classification can shift slightly without affecting the
        # quality of the final answer.
        "passed": retrieval_hit and answer_hit,
    }


# ── exit-code classification ──────────────────────────────────────────────
#
# Single source of truth for "does this case's outcome fail the build",
# replacing three previously-scattered, inconsistently status-aware exit_code
# assignments in main() (the baseline_pass-vs-baseline.json compare, the
# route_guard check, and the bbox guard check -- see the Phase 0 audit).
# Every applicable check for a case is folded into one `checks_passed`
# boolean by main()'s per-case loop before this is called; this function's
# only job is to turn (status, checks_passed) into one of exactly four
# classifications, unconditionally -- never by diffing against
# evals/baseline.json's previously-recorded result.

_RECOGNIZED_STATUSES = {"baseline_pass", "known_gap"}


def _validate_statuses(cases: list[dict]) -> None:
    """Fail loud, before any case runs, if any case has a missing or
    unrecognized `status`. Never default an unrecognized status to either
    baseline_pass or known_gap -- an eval case whose status can't be
    trusted must halt the run, not be silently scored either way.
    """
    bad = [
        (c.get("case_id", "<no case_id>"), c.get("status"))
        for c in cases
        if c.get("status") not in _RECOGNIZED_STATUSES
    ]
    if bad:
        detail = "; ".join(f"{cid!r} has status={status!r}" for cid, status in bad)
        raise ValueError(
            f"evals/golden_set.jsonl contains case(s) with an unrecognized or "
            f"missing status (must be one of {sorted(_RECOGNIZED_STATUSES)}): {detail}"
        )


def classify_case(status: str, checks_passed: bool) -> str:
    """Classify one case's outcome this run.

    `checks_passed` must already fold together every check that applies to
    this case -- score_case()'s `passed` (retrieval_hit and answer_hit),
    the route_guard match if the case sets `route_guard`, and the bbox
    guard result if the case is bbox-guarded (see main()'s per-case loop).
    This function does not itself know which checks applied; it only turns
    the combined verdict into one of four classifications:

        baseline_pass + checks_passed      -> "pass"
        baseline_pass + not checks_passed  -> "regression"
        known_gap     + not checks_passed  -> "known_gap_unchanged"
        known_gap     + checks_passed      -> "known_gap_now_passing"

    Deliberately independent of evals/baseline.json's previously-recorded
    result -- a baseline_pass case failing is a regression full stop, even
    on a from-scratch run with no prior baseline entry for it.

    `status` should already have passed _validate_statuses() before this is
    ever called; the check here is defense in depth, not the primary gate.
    """
    if status not in _RECOGNIZED_STATUSES:
        raise ValueError(f"classify_case() called with unrecognized status={status!r}")
    if status == "baseline_pass":
        return "pass" if checks_passed else "regression"
    return "known_gap_now_passing" if checks_passed else "known_gap_unchanged"


# ── classification summary (Phase 2) ──────────────────────────────────────
#
# Extends the existing per-run report -- it does not replace the per-case
# detail printed during the loop, nor the "Regression check vs baseline.json"
# / "Bbox guard" sections above. This is the run's final, single place to
# read off "did anything actually break" without eyeballing 24 individual
# case blocks, and the list a human checks manually to decide whether to
# promote a known_gap case's status in golden_set.jsonl (never done
# automatically here -- see the Calculation Chain / V2-1..V2-5 promotion
# convention this repo already follows).

_CLASSIFICATION_ORDER = [
    "regression",
    "known_gap_now_passing",
    "pass",
    "known_gap_unchanged",
]


def print_classification_summary(run_results: list[dict]) -> None:
    """Print counts + case IDs under each of classify_case()'s four
    classifications. "known_gap_now_passing" (promotion candidates) is
    rendered in its own visually distinct, bordered block -- distinct from
    both an ordinary pass and a regression, since it's neither noise nor a
    build failure, just something worth a human's attention.
    """
    buckets: dict[str, list[str]] = {
        "pass": [], "regression": [], "known_gap_unchanged": [], "known_gap_now_passing": [],
    }
    for result in run_results:
        buckets[result["classification"]].append(result["case_id"])

    print(f"\n{'=' * 70}\nSummary ({len(run_results)} case(s))\n{'=' * 70}")
    for key in _CLASSIFICATION_ORDER:
        ids = buckets[key]
        print(f"  {key:<24} {len(ids):>2}   {ids}")

    if buckets["known_gap_now_passing"]:
        border = "*" * 70
        print(f"\n{border}")
        print("*** PROMOTION CANDIDATE(S) -- known_gap case(s) with ALL checks now")
        print("*** passing. Not a failure, not exit-code-relevant -- review each one,")
        print("*** then move its status to baseline_pass in evals/golden_set.jsonl by")
        print("*** hand (this script never edits case data itself).")
        for case_id in buckets["known_gap_now_passing"]:
            print(f"***   -> {case_id}")
        print(border)

    if buckets["regression"]:
        print(f"\n{len(buckets['regression'])} REGRESSION(S) -- exit code 1: {buckets['regression']}")
    else:
        print("\nNo regressions -- exit code 0.")


def _load_golden_set() -> list[dict]:
    cases = []
    with open(GOLDEN_SET_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                cases.append(json.loads(line))
    return cases


def _load_baseline() -> dict | None:
    if not os.path.exists(BASELINE_PATH):
        return None
    with open(BASELINE_PATH, encoding="utf-8") as f:
        return json.load(f)


def _write_baseline(cases: list[dict], results: list[dict], mode: str) -> None:
    baseline = {
        "created": datetime.now().isoformat(),
        # Composer redesign / per-conversation mode selection, Phase 1:
        # records which mode established this baseline -- purely additive
        # to the existing "created"/"cases" shape, no restructuring.
        "mode": mode,
        "cases": {
            case["case_id"]: {
                "status": case["status"],
                "passed": result["scores"]["passed"],
                "retrieval_hit": result["scores"]["retrieval_hit"],
                "answer_hit": result["scores"]["answer_hit"],
                "route_match": result["scores"]["route_match"],
            }
            for case, result in zip(cases, results)
        },
    }
    with open(BASELINE_PATH, "w", encoding="utf-8") as f:
        json.dump(baseline, f, indent=2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    # Composer redesign / per-conversation mode selection: now that mode is
    # user-selectable in the UI, this flag is load-bearing for
    # reproducibility, not just a convenience -- every case in a run uses
    # this SAME pinned value, never an ambient/inherited default from
    # anywhere else. Matches backend/app/routers/query.py's DEFAULT_MODE
    # ("standard") deliberately, but is its own independent, explicit
    # default -- this script never imports or reads the app's default, so
    # the two staying in sync is a convention to maintain by hand, not an
    # enforced coupling.
    parser.add_argument("--mode", default="standard", choices=["concise", "standard", "detailed"],
                         help="Response mode to run every case under, pinned for the whole run "
                              "(default: standard). Recorded in the run output and baseline.json.")
    parser.add_argument("--force-agent", action="store_true",
                         help="Bypass classify_query() and force route=agent for every case")
    args = parser.parse_args()

    cases = _load_golden_set()
    _validate_statuses(cases)  # fail loud before spending any API calls
    baseline = _load_baseline()

    run_results: list[dict] = []
    for case in cases:
        print(f"\n{'=' * 70}\n{case['case_id']}  [{case['status']}]\n{case['query']}\n{'=' * 70}")
        result = run_one(case, mode=args.mode, force_agent=args.force_agent)
        scores = score_case(case, result)
        bbox_error = check_bbox_guard(case["case_id"], result["instrumentation"])

        # Fold every applicable check into one verdict for classify_case() --
        # route_guard and the bbox guard only apply to some cases, so a case
        # that doesn't set them is trivially "ok" on that axis.
        route_guard_ok = scores["route_match"] if case.get("route_guard") else True
        bbox_ok = bbox_error is None if case["case_id"] in _BBOX_GUARDS else True
        checks_passed = scores["passed"] and route_guard_ok and bbox_ok
        classification = classify_case(case["status"], checks_passed)

        print(f"route={result['route']} (expected {case['expected_route']}, "
              f"confidence={result['route_confidence']:.2f})")
        print(f"retrieval_hit={scores['retrieval_hit']}  answer_hit={scores['answer_hit']}  "
              f"route_match={scores['route_match']}  latency={scores['latency_s']:.1f}s")
        if scores.get("skipped"):
            print("  SKIPPED -- local corpus not present, not scored as a regression")
        if bbox_error:
            print(f"  *** {bbox_error}")
        print(f"response: {result['response'][:200]!r}")

        run_results.append({
            "case_id": case["case_id"],
            "status": case["status"],
            "query": case["query"],
            "response": result["response"],
            "route": result["route"],
            "route_confidence": result["route_confidence"],
            "route_reason": result["route_reason"],
            "retrieved_chunk_ids": [
                c.get("chunk_id") for c in result["instrumentation"].get("retrieved_chunks", [])
            ],
            "scores": scores,
            "bbox_guard_error": bbox_error,
            "checks_passed": checks_passed,
            "classification": classification,
        })

    os.makedirs(RUNS_DIR, exist_ok=True)
    run_path = os.path.join(RUNS_DIR, f"{datetime.now().strftime('%Y%m%dT%H%M%S')}.json")
    with open(run_path, "w", encoding="utf-8") as f:
        # Composer redesign / per-conversation mode selection, Phase 1: the
        # run file now records which mode it was run under (and whether
        # --force-agent was set) -- previously a flat array of cases with
        # no run-level metadata at all, so two run files with different
        # --mode values were indistinguishable without cross-referencing
        # shell history. Nothing else in this repo reads evals/runs/*.json
        # programmatically (confirmed by grep before this change), so
        # wrapping the array in an object is safe -- no consumer depends on
        # the top-level shape being a bare list.
        json.dump(
            {"mode": args.mode, "force_agent": args.force_agent, "cases": run_results},
            f,
            indent=2,
            ensure_ascii=False,
        )
    print(f"\nFull run written to {run_path} (mode={args.mode})")

    # exit_code is derived from `classification` alone -- computed per case in
    # the loop above from (status, this run's own checks) -- and is set here,
    # unconditionally of whether evals/baseline.json exists yet. A from-
    # scratch run with no prior baseline is not exempt from this: a
    # baseline_pass case failing on its very first recorded run is still a
    # regression, not something the "no baseline found" branch below should
    # silently wave through.
    regressions = [r["case_id"] for r in run_results if r["classification"] == "regression"]
    exit_code = 1 if regressions else 0

    if baseline is None:
        _write_baseline(cases, run_results, args.mode)
        print(f"\nNo baseline found -- this run has become the new baseline ({BASELINE_PATH}).")
        if regressions:
            print(
                f"NOTE: {len(regressions)} baseline_pass case(s) failed on this very first "
                f"run and are being written into the new baseline as failures: {regressions}. "
                f"Exit code will still be 1 -- a fresh baseline does not exempt a baseline_pass "
                f"case from failing."
            )
    else:
        print(f"\n{'=' * 70}\nRegression check vs {BASELINE_PATH}\n{'=' * 70}")
        baseline_cases = baseline.get("cases", {})
        for case, result in zip(cases, run_results):
            case_id = case["case_id"]
            classification = result["classification"]
            base_entry = baseline_cases.get(case_id)
            base_passed = base_entry["passed"] if base_entry else None
            # Informational only, from here down -- exit_code is driven
            # entirely by `classification` (computed in the loop above from
            # status + this run's own checks), never by base_passed. Shown
            # alongside each line purely as context on whether this run's
            # result also matches what was previously recorded.
            baseline_note = (
                "" if base_passed is None
                else " [baseline.json previously: pass]" if base_passed
                else " [baseline.json previously: fail]"
            )

            if classification == "pass":
                print(f"  {case_id}: pass{baseline_note}")
            elif classification == "regression":
                # exit_code was already set to 1 for this case above (from
                # `regressions`) -- not reassigned here, so there is exactly
                # one place in this file that decides the exit code.
                print(f"  {case_id}: REGRESSION -- baseline_pass case is now FAILING{baseline_note}")
            elif classification == "known_gap_unchanged":
                print(f"  {case_id}: still failing (known gap){baseline_note}")
            elif classification == "known_gap_now_passing":
                print(
                    f"  {case_id}: GAP CLOSED -- promote to baseline_pass in "
                    f"golden_set.jsonl{baseline_note}"
                )

            # route_guard cases assert the ROUTE itself, independent of
            # answer/retrieval quality -- e.g. a deferral-chain query that
            # must stay "agent" to demonstrate the router's conservative
            # bias (Prompt 25). Already folded into `classification` above
            # (via checks_passed) -- this line is annotation only, it does
            # not set exit_code a second time. A known_gap case whose
            # route_guard mismatch IS the documented gap must not double as
            # a second, status-blind trigger for exit 1 (the bug this
            # prompt fixes -- see V2-3).
            if case.get("route_guard") and not result["scores"]["route_match"]:
                tag = "REGRESSION" if classification == "regression" else "known gap, unchanged"
                print(
                    f"  {case_id}: route_guard -- routed to '{result['route']}', "
                    f"expected '{case['expected_route']}' [{tag}]"
                )

    # ── bbox guard summary ────────────────────────────────────────────────────
    # Runs unconditionally (not gated on baseline existence) since this is a
    # structural invariant of the parser/indexer pipeline, not a quality
    # check. Already folded into `classification` per case (via
    # checks_passed) in the main loop above — this section is reporting
    # only, it does not set exit_code a second time.
    guarded_cases = [(c, r) for c, r in zip(cases, run_results)
                     if c["case_id"] in _BBOX_GUARDS]
    if guarded_cases:
        print(f"\n{'=' * 70}\nBbox guard\n{'=' * 70}")
        for case, run_result in guarded_cases:
            case_id = case["case_id"]
            bbox_error = run_result.get("bbox_guard_error")
            guard = _BBOX_GUARDS[case_id]
            label = "non-null" if guard[2] else "null"
            if bbox_error:
                tag = "REGRESSION" if run_result["classification"] == "regression" else "known gap, unchanged"
                print(f"  {case_id}: {bbox_error} [{tag}]")
            else:
                print(f"  {case_id}: bbox={label} OK  ({guard[0]} Cl. {guard[1]})")

    print_classification_summary(run_results)

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
