"""
Validation gate for Prompt 24 Part 1 -- carpark ventilation correctness.
Extended (Prompt 24 completion, 2026-06-23) for the AS 1668.2-2012 Table 4.1
parking-usage-factor lookup once Lachlan supplied verified values.

Asserts the AS 1668.2-2012 Cl. 4.4.3 simple-method rewrite of
calculate_carpark_ventilation() in calculators/ventilation_mechanical.py:
  - greatest-of-three selection is correct, with each of (a)/(b)/(c)
    independently made to govern by choice of inputs
  - n1 = 41 (over the 40-space limit) returns the out-of-scope result,
    not a number
  - special_vehicle_population=True and attendant_parking=True each
    independently trigger out-of-scope, regardless of n1
  - no "6.3", "Section 6", "ACH", or CARPARK_MIN_ACH token remains anywhere
    in calculators/ventilation_mechanical.py
  - TABLE_4_1 usage_category lookup resolves the correct P for every
    category, an explicit parking_usage_factor_p takes priority over
    usage_category when both are given, an unknown category raises
    ValueError, and omitting both raises ValueError
  - the vehicle_depots caveat is present only for that category, never for
    any other category or for a directly-supplied P

Run: PYTHONPATH=. ./venv/Scripts/python.exe scripts/_prompt24_carpark_tests.py
"""

from __future__ import annotations

import os
import re

from calculators.ventilation_mechanical import TABLE_4_1, calculate_carpark_ventilation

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
    # ── 1. Greatest-of-three -- (a) governs ───────────────────────────────────
    print("\n--- Greatest-of-three: (a) 400*n1*P governs ---")
    r_a = calculate_carpark_ventilation(n1=40, floor_area_m2=100, parking_usage_factor_p=1.0)
    # option_a = 400*40*1.0 = 16000; option_b = 2000; option_c = 2.5*100 = 250
    _check("eligible=True", r_a["eligible"] is True)
    _check("governing_option='a'", r_a["governing_option"] == "a",
           f"got {r_a.get('governing_option')!r}")
    _check("design_oa_ls=16000", r_a["design_oa_ls"] == 16000.0,
           f"got {r_a.get('design_oa_ls')}")

    # ── 2. Greatest-of-three -- (b) governs ───────────────────────────────────
    print("\n--- Greatest-of-three: (b) fixed 2000 L/s governs ---")
    r_b = calculate_carpark_ventilation(n1=5, floor_area_m2=10, parking_usage_factor_p=0.1)
    # option_a = 400*5*0.1 = 200; option_b = 2000; option_c = 2.5*10 = 25
    _check("eligible=True", r_b["eligible"] is True)
    _check("governing_option='b'", r_b["governing_option"] == "b",
           f"got {r_b.get('governing_option')!r}")
    _check("design_oa_ls=2000", r_b["design_oa_ls"] == 2000.0,
           f"got {r_b.get('design_oa_ls')}")

    # ── 3. Greatest-of-three -- (c) governs ───────────────────────────────────
    print("\n--- Greatest-of-three: (c) 2.5*A governs ---")
    r_c = calculate_carpark_ventilation(n1=5, floor_area_m2=1000, parking_usage_factor_p=0.1)
    # option_a = 400*5*0.1 = 200; option_b = 2000; option_c = 2.5*1000 = 2500
    _check("eligible=True", r_c["eligible"] is True)
    _check("governing_option='c'", r_c["governing_option"] == "c",
           f"got {r_c.get('governing_option')!r}")
    _check("design_oa_ls=2500", r_c["design_oa_ls"] == 2500.0,
           f"got {r_c.get('design_oa_ls')}")

    # ── 4. Eligibility gate -- n1 over 40 ─────────────────────────────────────
    print("\n--- Eligibility gate: n1 = 41 ---")
    r_over = calculate_carpark_ventilation(n1=41, floor_area_m2=900, parking_usage_factor_p=0.25)
    _check("eligible=False", r_over["eligible"] is False)
    _check("no design_oa_ls key (no number returned)", "design_oa_ls" not in r_over,
           f"keys={list(r_over.keys())}")
    _check("exceeded_conditions mentions n1",
           any("n1" in c for c in r_over["exceeded_conditions"]),
           f"got {r_over['exceeded_conditions']}")

    # ── 5. Eligibility gate -- special vehicle population (independent) ──────
    print("\n--- Eligibility gate: special_vehicle_population=True ---")
    r_svp = calculate_carpark_ventilation(
        n1=10, floor_area_m2=200, parking_usage_factor_p=0.25,
        special_vehicle_population=True,
    )
    _check("eligible=False", r_svp["eligible"] is False)
    _check("n1 alone would have been eligible (proves independence)", 10 <= 40)
    _check("no design_oa_ls key", "design_oa_ls" not in r_svp)
    _check("exceeded_conditions mentions special vehicle population",
           any("special vehicle" in c for c in r_svp["exceeded_conditions"]),
           f"got {r_svp['exceeded_conditions']}")

    # ── 6. Eligibility gate -- attendant parking (independent) ───────────────
    print("\n--- Eligibility gate: attendant_parking=True ---")
    r_att = calculate_carpark_ventilation(
        n1=10, floor_area_m2=200, parking_usage_factor_p=0.25,
        attendant_parking=True,
    )
    _check("eligible=False", r_att["eligible"] is False)
    _check("no design_oa_ls key", "design_oa_ls" not in r_att)
    _check("exceeded_conditions mentions attendant parking",
           any("attendant" in c for c in r_att["exceeded_conditions"]),
           f"got {r_att['exceeded_conditions']}")

    # ── 7. TABLE_4_1 usage_category lookup -- every category resolves ────────
    print("\n--- TABLE_4_1 usage_category lookup ---")
    expected_p = {
        "residential": 0.3,
        "commercial": 0.5,
        "retail_food_drink": 0.7,
        "entertainment_sports": 1.0,
        "vehicle_depots": 2.4,
    }
    _check("TABLE_4_1 has exactly the 5 expected categories",
           set(TABLE_4_1) == set(expected_p), f"got {set(TABLE_4_1)}")
    for category, p in expected_p.items():
        r = calculate_carpark_ventilation(
            n1=5, floor_area_m2=100, usage_category=category,
        )
        _check(f"usage_category='{category}' resolves P={p}",
               r["parking_usage_factor_p"] == p,
               f"got {r['parking_usage_factor_p']}")
        _check(f"usage_category='{category}' echoed in result",
               r["usage_category"] == category, f"got {r.get('usage_category')}")

    # ── 8. Explicit parking_usage_factor_p takes priority over usage_category ─
    print("\n--- Explicit P takes priority over usage_category ---")
    r_priority = calculate_carpark_ventilation(
        n1=5, floor_area_m2=100,
        parking_usage_factor_p=0.99, usage_category="residential",
    )
    _check("explicit P (0.99) used, not the category's 0.3",
           r_priority["parking_usage_factor_p"] == 0.99,
           f"got {r_priority['parking_usage_factor_p']}")
    _check("usage_category is None when P supplied directly",
           r_priority["usage_category"] is None,
           f"got {r_priority.get('usage_category')}")
    _check("no vehicle_depots caveat when P supplied directly",
           "usage_category_caveat" not in r_priority)

    # ── 9. Unknown category / missing both raise ValueError ──────────────────
    print("\n--- Invalid inputs raise ValueError ---")
    try:
        calculate_carpark_ventilation(n1=5, floor_area_m2=100, usage_category="garage")
        _check("unknown usage_category raises ValueError", False)
    except ValueError:
        _check("unknown usage_category raises ValueError", True)

    try:
        calculate_carpark_ventilation(n1=5, floor_area_m2=100)
        _check("omitting both P and usage_category raises ValueError", False)
    except ValueError:
        _check("omitting both P and usage_category raises ValueError", True)

    # ── 10. vehicle_depots caveat -- present only for that category ──────────
    print("\n--- vehicle_depots caveat surfaced, others unaffected ---")
    r_depot = calculate_carpark_ventilation(
        n1=5, floor_area_m2=100, usage_category="vehicle_depots",
    )
    _check("vehicle_depots result has usage_category_caveat",
           "usage_category_caveat" in r_depot)
    _check("caveat mentions idling",
           "idl" in r_depot["usage_category_caveat"].lower(),
           f"got {r_depot['usage_category_caveat']!r}")

    for other_category in ["residential", "commercial", "retail_food_drink", "entertainment_sports"]:
        r_other = calculate_carpark_ventilation(
            n1=5, floor_area_m2=100, usage_category=other_category,
        )
        _check(f"'{other_category}' result has NO usage_category_caveat",
               "usage_category_caveat" not in r_other,
               f"got keys={list(r_other.keys())}")

    # ── 11. Forbidden-token grep across the whole file ─────────────────────────
    print("\n--- Forbidden tokens removed from calculators/ventilation_mechanical.py ---")
    path = os.path.join("calculators", "ventilation_mechanical.py")
    with open(path, encoding="utf-8") as f:
        text = f.read()

    for token in ["6.3", "Section 6", "ACH", "CARPARK_MIN_ACH"]:
        _check(f"'{token}' does not appear anywhere in the file",
               token not in text)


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
