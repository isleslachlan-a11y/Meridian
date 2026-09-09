"""Prompt 27 Phase 3 -- calculator parity check.

Disposable dev validation harness. For each of the 9 calculator endpoints,
calls the live FastAPI endpoint and the underlying calculators/*.py
function directly, in-process, with identical arguments, and asserts the
two results are byte-identical after JSON round-tripping. No LLM calls --
pure function calls, zero API cost.

Run with the backend already up:
    venv/Scripts/python.exe scripts/_prompt27_phase3_calculator_parity.py
"""

from __future__ import annotations

import json
import sys

import requests

sys.path.insert(0, ".")

from calculators.as3500_pipe_sizing_ht import size_pipe_ht
from calculators.as5149_refrigerant_charge_calculator import calculate_refrigerant_charge_limit
from calculators.heat_load import calculate_heat_load
from calculators.hot_water import calculate_storage_volume, calculate_tmv_requirement
from calculators.stormwater import calculate_rational_method, size_stormwater_pipe
from calculators.ventilation_mechanical import calculate_carpark_ventilation, calculate_multi_zone

BASE = "http://localhost:8000"

CASES = [
    ("pipe-sizing", size_pipe_ht, {
        "fixture_counts": {"water_closet": 12, "basin_standard": 12},
        "hm": 20, "hs": 3, "hx": 2, "index_length_m": 25,
    }),
    ("ventilation/multi-zone", lambda **kw: calculate_multi_zone(kw["zones"]), {
        "zones": [
            {"name": "Office A", "space_type": "office", "floor_area_m2": 200, "occupants": 20},
            {"name": "Office B", "space_type": "office", "floor_area_m2": 150},
        ],
    }),
    ("ventilation/carpark", calculate_carpark_ventilation, {
        "n1": 30, "floor_area_m2": 900, "usage_category": "residential",
        "special_vehicle_population": False, "attendant_parking": False,
    }),
    ("hot-water/storage", calculate_storage_volume, {
        "occupancy_type": "residential_house", "num_persons": 4,
    }),
    ("hot-water/tmv", calculate_tmv_requirement, {
        "supply_temp_c": 65.0, "outlet_type": "general_residential",
    }),
    ("stormwater/flow", calculate_rational_method, {
        "catchment_area_m2": 500.0, "surface_type": "roof_metal", "aep_percent": 10.0,
        "time_of_concentration_min": 10.0,
    }),
    ("stormwater/pipe-sizing", size_stormwater_pipe, {
        "design_flow_ls": 25, "grade_percent": 1, "material": "upvc",
    }),
    ("refrigerant-charge", calculate_refrigerant_charge_limit, {
        "actual_charge_kg": 5, "refrigerant": "R32", "toxicity_class": "A",
        "flammability_class": "2L", "location_class": "I",
        "occupancy_variant_a1": "A", "occupancy_variant_a2": "A_human_comfort",
        "room_volume_m3": 50, "floor_area_m2": 20, "h0_location": "floor",
        "is_sealed_absorption": False, "emergency_exits_available": True,
    }),
    ("heat-load", calculate_heat_load, {
        "area": 50, "height": 3, "n_people": 5, "activity_type": "moderately_active_office",
        "orientation": "N", "glazing_area": 10, "net_wall_area": 30, "roof_area": 0, "ach": 0.5,
    }),
]


def main() -> None:
    any_fail = False
    for endpoint, fn, payload in CASES:
        try:
            direct = fn(**payload)
        except Exception as exc:  # noqa: BLE001
            print(f"[{endpoint}] direct call raised before HTTP comparison was possible: {exc!r}")
            print("  -> trying option lists instead (likely an invalid hardcoded test value)")
            any_fail = True
            continue

        resp = requests.post(f"{BASE}/calculators/{endpoint}", json=payload, timeout=30)
        if resp.status_code != 200:
            print(f"[{endpoint}] FAIL -- HTTP {resp.status_code}: {resp.text[:300]}")
            any_fail = True
            continue
        api_result = resp.json()

        direct_norm = json.loads(json.dumps(direct, default=str))
        if direct_norm == api_result:
            print(f"[{endpoint}] OK -- identical (direct call == HTTP response)")
        else:
            any_fail = True
            print(f"[{endpoint}] MISMATCH")
            print(f"  direct: {direct_norm}")
            print(f"  api:    {api_result}")

    print("\n" + ("REGRESSION -- at least one calculator mismatch" if any_fail else "All 9 calculators: identical output via HTTP and direct call."))
    sys.exit(1 if any_fail else 0)


if __name__ == "__main__":
    main()
