"""
Validation gate for Prompt 24 Part 2 -- TMV attribution correctness.

Asserts the PCA B2D5 repoint of calculate_tmv_requirement() in
calculators/hot_water.py:
  - the correct limit (45 deg C) is selected for a sample aged-care/
    health-care case
  - the correct limit (50 deg C) is selected for a general case
  - the cited source is PCA B2D5 (not Cl. 6.5 / Cl. 10.2 / Cl. 3.3 for
    the outlet limit itself)
  - "Cl. 6.5" no longer appears anywhere in calculators/hot_water.py

Run: PYTHONPATH=. ./venv/Scripts/python.exe scripts/_prompt24_tmv_tests.py
"""

from __future__ import annotations

import os

from calculators.hot_water import calculate_tmv_requirement

_passes = 0
_failures = 0


def _check(label: str, condition: bool, detail: str = "") -> None:
    global _passes, _failures
    if condition:
        _passes += 1
        print(f"  PASS  {label}")
    else:
        _failures += 1
        detail_str = f"  ({detail})" if detail else ""
        print(f"  FAIL  {label}{detail_str}")


def run_tests() -> None:
    # ── 1. Aged-care / health-care case -- 45 deg C ───────────────────────────
    print("\n--- Aged-care / health-care outlet (healthcare_ward) ---")
    r_hc = calculate_tmv_requirement(supply_temp_c=65.0, outlet_type="healthcare_ward")
    _check("max_outlet_temp_c=45.0", r_hc["max_outlet_temp_c"] == 45.0,
           f"got {r_hc['max_outlet_temp_c']}")
    _check("clause_ref cites PCA B2D5", "B2D5" in r_hc["clause_ref"],
           f"got {r_hc['clause_ref']!r}")
    _check("clause_ref does NOT cite Cl. 6.5", "6.5" not in r_hc["clause_ref"])
    _check("clause_ref does NOT cite Cl. 10.2 as the limit source",
           "10.2" not in r_hc["clause_ref"])
    _check("clause_ref does NOT cite Cl. 3.3", "3.3" not in r_hc["clause_ref"])

    print("\n--- Early-childhood / school outlet (early_childhood) ---")
    r_ec = calculate_tmv_requirement(supply_temp_c=65.0, outlet_type="early_childhood")
    _check("max_outlet_temp_c=45.0", r_ec["max_outlet_temp_c"] == 45.0,
           f"got {r_ec['max_outlet_temp_c']}")
    _check("clause_ref cites PCA B2D5", "B2D5" in r_ec["clause_ref"])

    # ── 2. General case -- 50 deg C ───────────────────────────────────────────
    print("\n--- General case (general_residential) ---")
    r_gen = calculate_tmv_requirement(supply_temp_c=65.0, outlet_type="general_residential")
    _check("max_outlet_temp_c=50.0", r_gen["max_outlet_temp_c"] == 50.0,
           f"got {r_gen['max_outlet_temp_c']}")
    _check("clause_ref cites PCA B2D5", "B2D5" in r_gen["clause_ref"],
           f"got {r_gen['clause_ref']!r}")
    _check("clause_ref does NOT cite Cl. 6.5", "6.5" not in r_gen["clause_ref"])

    print("\n--- General case (general_commercial) ---")
    r_genc = calculate_tmv_requirement(supply_temp_c=65.0, outlet_type="general_commercial")
    _check("max_outlet_temp_c=50.0", r_genc["max_outlet_temp_c"] == 50.0,
           f"got {r_genc['max_outlet_temp_c']}")

    # ── 3. AS/NZS 3500.4 Cl. 1.11.1 deferral is named (not the limit source) ──
    print("\n--- Deferral pointer ---")
    _check("clause_ref names AS/NZS 3500.4 Cl. 1.11.1 as the deferral pointer",
           "1.11.1" in r_hc["clause_ref"], f"got {r_hc['clause_ref']!r}")

    # ── 4. Forbidden-token grep across the whole file ─────────────────────────
    print("\n--- 'Cl. 6.5' removed from calculators/hot_water.py ---")
    path = os.path.join("calculators", "hot_water.py")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    _check("'Cl. 6.5' does not appear anywhere in the file", "Cl. 6.5" not in text)


if __name__ == "__main__":
    run_tests()

    print(f"\n{'='*50}")
    total = _passes + _failures
    print(f"Results: {_passes}/{total} passed")
    if _failures:
        print(f"FAILED: {_failures} test(s) -- review output above.")
        raise SystemExit(1)
    else:
        print("All tests passed.")
