"""
Meridian — Calculator extraction eval harness.

Runs evals/calc_extraction.jsonl through the real extraction pipeline
(services.calc_extraction.extract), scores each case against expected values,
and exits with code 1 if any baseline_pass case regresses.

Usage:
    python evals/run_calc_extraction.py [--verbose]

Cost: one Haiku API call per case. With 10 cases ≈ $0.002.

Exit codes:
    0   All baseline_pass cases passed (known_gap failures ignored).
    1   At least one baseline_pass case failed.

Scoring per case:
    calculator_id_match     expected_calculator_id == result.calculator_id
    extractable_match       expected_extractable == result.extractable
    confirmation_match      expected_requires_confirmation == result.requires_confirmation
    stated_fields_match     expected_stated_fields ⊆ {f.name : f.source == "stated"}
    missing_required_match  expected_missing_required == sorted(result.missing_required)
    ambiguous_match         expected_ambiguous ⊆ {a.field for a in result.ambiguous}
    normalised_value_match  expected_normalised_values keys all present and within 0.01%

All checks must pass for a case to be marked passed=True. known_gap cases
contribute to the printed table but never cause exit code 1.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

# Must be first — resolve relative-to-cwd imports (config.py, agent/, rag/, etc.)
_repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)

from dotenv import load_dotenv
load_dotenv(dotenv_path=os.path.join(_repo_root, ".env"))

from corpus_gate import BindingMode, bind_corpus
from models import ModelRole, resolve_model
from services.calc_extraction import extract

CASES_PATH = os.path.join(os.path.dirname(__file__), "calc_extraction.jsonl")
_REL_TOL = 1e-4  # 0.01% relative tolerance for normalised numeric checks


# ── Scoring ───────────────────────────────────────────────────────────────────

def _score(case: dict, result_dict: dict) -> tuple[bool, list[str]]:
    """Score one extraction result against a case's expected values.

    Returns (passed: bool, failures: list[str]).
    """
    failures: list[str] = []

    # calculator_id
    if case.get("expected_calculator_id") != result_dict.get("calculator_id"):
        failures.append(
            f"calculator_id: expected={case.get('expected_calculator_id')!r} "
            f"got={result_dict.get('calculator_id')!r}"
        )

    # extractable
    if case.get("expected_extractable") != result_dict.get("extractable"):
        failures.append(
            f"extractable: expected={case.get('expected_extractable')} "
            f"got={result_dict.get('extractable')}"
        )

    # requires_confirmation
    if case.get("expected_requires_confirmation") != result_dict.get("requires_confirmation"):
        failures.append(
            f"requires_confirmation: expected={case.get('expected_requires_confirmation')} "
            f"got={result_dict.get('requires_confirmation')}"
        )

    # missing_required — exact sorted list
    expected_missing = sorted(case.get("expected_missing_required", []))
    got_missing = sorted(result_dict.get("missing_required", []))
    if expected_missing != got_missing:
        failures.append(
            f"missing_required: expected={expected_missing} got={got_missing}"
        )

    # stated_fields — expected set must be ⊆ actual stated set
    fields = result_dict.get("fields", [])
    stated_set = {f["name"] for f in fields if f.get("source") == "stated"}
    expected_stated = set(case.get("expected_stated_fields", []))
    not_stated = expected_stated - stated_set
    if not_stated:
        failures.append(
            f"stated_fields: expected {sorted(not_stated)} to be stated; "
            f"actual stated={sorted(stated_set)}"
        )

    # ambiguous — expected set must be ⊆ actual ambiguous set
    ambiguous_set = {a["field"] for a in result_dict.get("ambiguous", [])}
    expected_ambiguous = set(case.get("expected_ambiguous", []))
    not_ambiguous = expected_ambiguous - ambiguous_set
    if not_ambiguous:
        failures.append(
            f"ambiguous: expected {sorted(not_ambiguous)} in ambiguous; "
            f"actual ambiguous={sorted(ambiguous_set)}"
        )

    # normalised_values (optional, only present in CE6/CE9 unit-conversion cases)
    expected_norm = case.get("expected_normalised_values", {})
    if expected_norm and result_dict.get("calculator_id") is not None:
        field_map = {f["name"]: f for f in fields}
        for field_name, expected_val in expected_norm.items():
            if field_name not in field_map:
                failures.append(f"normalised_value: field '{field_name}' not in fields")
                continue
            got_norm = field_map[field_name].get("normalised_value")
            if got_norm is None:
                failures.append(
                    f"normalised_value[{field_name}]: expected={expected_val} got=None"
                )
                continue
            if isinstance(expected_val, (int, float)) and isinstance(got_norm, (int, float)):
                rel = abs(float(got_norm) - float(expected_val)) / (abs(float(expected_val)) + 1e-12)
                if rel > _REL_TOL:
                    failures.append(
                        f"normalised_value[{field_name}]: expected≈{expected_val} "
                        f"got={got_norm} (rel_err={rel:.4%})"
                    )
            elif got_norm != expected_val:
                failures.append(
                    f"normalised_value[{field_name}]: expected={expected_val!r} "
                    f"got={got_norm!r}"
                )

    return len(failures) == 0, failures


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(description="Calculator extraction eval harness")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show per-field details")
    args = parser.parse_args()

    with open(CASES_PATH, encoding="utf-8") as f:
        cases = [json.loads(line) for line in f if line.strip()]

    binding = bind_corpus("bse", BindingMode.PRODUCTION)

    print(f"\nRunning {len(cases)} calc extraction eval cases against real API...")
    print(f"  Model: {resolve_model(ModelRole.EXTRACTION, 'standard')}  (one call per case)")
    print()

    results = []
    exit_code = 0

    header = f"{'Case':6}  {'Status':12}  {'Pass':4}  Details"
    print(header)
    print("-" * 80)

    for case in cases:
        case_id = case["case_id"]
        status = case.get("status", "baseline_pass")
        is_known_gap = status == "known_gap"

        t0 = time.time()
        result = extract(
            turn_text=case["turn_text"],
            recent_history=[],
            binding=binding,
        )
        elapsed = time.time() - t0

        result_dict = result.to_dict()
        passed, failures = _score(case, result_dict)

        if not passed and not is_known_gap:
            exit_code = 1

        status_tag = "(known_gap)" if is_known_gap else ""
        pass_tag = "PASS" if passed else ("FAIL(gap)" if is_known_gap else "FAIL")
        print(
            f"{case_id:6}  {status_tag:12}  {pass_tag:4}  "
            f"calc={result_dict.get('calculator_id', 'none')!r}  "
            f"extractable={result_dict.get('extractable')}  "
            f"conf={result_dict.get('confidence'):.1f}  "
            f"[{elapsed:.1f}s]"
        )

        if not passed and (args.verbose or not is_known_gap):
            for fail in failures:
                print(f"         FAIL: {fail}")
        elif args.verbose and passed:
            stated = [f["name"] for f in result_dict.get("fields", []) if f.get("source") == "stated"]
            print(f"         OK stated={stated}")
            if result_dict.get("missing_required"):
                print(f"         OK missing_required={result_dict['missing_required']}")
            if result_dict.get("ambiguous"):
                print(f"         OK ambiguous={[a['field'] for a in result_dict['ambiguous']]}")

        results.append({
            "case_id": case_id,
            "status": status,
            "passed": passed,
            "is_known_gap": is_known_gap,
            "failures": failures,
        })

    # Summary
    print()
    print("="*80)
    total = len(results)
    n_pass = sum(1 for r in results if r["passed"])
    n_gap_fail = sum(1 for r in results if not r["passed"] and r["is_known_gap"])
    n_regression = sum(1 for r in results if not r["passed"] and not r["is_known_gap"])
    print(f"SUMMARY: {n_pass}/{total} passed  |  {n_gap_fail} known-gap failures  |  {n_regression} regressions")

    if n_regression > 0:
        print()
        print("REGRESSIONS (baseline_pass cases that failed):")
        for r in results:
            if not r["passed"] and not r["is_known_gap"]:
                print(f"  {r['case_id']}")
                for fail in r["failures"]:
                    print(f"    {fail}")

    if n_gap_fail > 0:
        print()
        print("Known-gap failures (do not cause exit code 1):")
        for r in results:
            if not r["passed"] and r["is_known_gap"]:
                print(f"  {r['case_id']}: {cases[next(i for i, c in enumerate(cases) if c['case_id'] == r['case_id'])].get('gap_note', '')[:120]}")

    print()
    print(f"Exit code: {exit_code}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
