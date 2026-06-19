from __future__ import annotations

"""
AS 5149.1 Refrigerant Charge Limit Calculator (CLI)

This script is based on the uploaded calculator brief and the follow-up data
provided in chat.

What is implemented:
- Refrigerant reference data (RCL / QLMV / QLAV)
- LFL lookup values provided by the user
- Formula A.4
- Formula A.5
- Table A.1 logic from the brief
- Table A.2 logic for flammability classes 2L and 2 using the completed data
  provided by the user, plus limited merged-cell assumptions where the table
  layout strongly suggests repeated Class III / Class IV values

Remaining known gaps:
- Table A.2 for flammability classes 1 and 3 is still not provided
- Some refrigerants still have no LFL value available in the supplied data
  (R407C, R744, R410A, R1234yf)
- The brief does not fully resolve whether Table A.1 should always use RCL,
  QLMV, or QLAV as the final toxicity limit, so this script defaults to RCL
  unless the user overrides it
- Some blank cells in the supplied Table A.2 remain unimplemented rather than
  assumed

Run:
    python as5149_refrigerant_charge_calculator.py
"""

from dataclasses import dataclass
from math import sqrt
from typing import Any

NO_RESTRICTION = float("inf")

# -----------------------------------------------------------------------------
# Reference refrigerant data from the uploaded brief
# -----------------------------------------------------------------------------
REFRIGERANT_DATA: dict[str, dict[str, float]] = {
    "R22": {"rcl": 0.21, "qlmv": 0.28, "qlav": 0.50},
    "R134a": {"rcl": 0.21, "qlmv": 0.28, "qlav": 0.58},
    "R407C": {"rcl": 0.27, "qlmv": 0.46, "qlav": 0.50},
    "R410A": {"rcl": 0.39, "qlmv": 0.42, "qlav": 0.42},
    "R744": {"rcl": 0.072, "qlmv": 0.074, "qlav": 0.18},
    "R32": {"rcl": 0.061, "qlmv": 0.063, "qlav": 0.016},
    "R1234yf": {"rcl": 0.06, "qlmv": 0.062, "qlav": 0.15},
}

# User-supplied LFL values. Leave N/A values as None and the script will ask
# for an override when needed.
LFL_LOOKUP: dict[str, float | None] = {
    "R32": 0.304,
    "R134a": 0.124,
    "R22": 0.31,
    "R407C": None,
    "R744": None,
    "R410A": None,
    "R1234yf": None,
}

# Formula A.4 / A.5 release heights
H0_BY_LOCATION: dict[str, float] = {
    "floor": 0.6,
    "window": 1.0,
    "wall": 1.8,
    "ceiling": 2.2,
}

# -----------------------------------------------------------------------------
# Occupancy variant menus
# -----------------------------------------------------------------------------
A1_VARIANT_DESCRIPTIONS: dict[str, str] = {
    "A": "Occupancy A",
    "B_upper": "Occupancy B – Upper floors/basement",
    "B_low_density": "Occupancy B – Density of personnel < 1 person per 10 m²",
    "B_other": "Occupancy B – Other",
    "C_upper": "Occupancy C – Upper floors/basement",
    "C_low_density": "Occupancy C – Density of personnel < 1 person per 10 m²",
    "C_other": "Occupancy C – Other",
}

A2_VARIANT_DESCRIPTIONS: dict[str, str] = {
    "A_human_comfort": "Occupancy A – Human comfort",
    "A_other": "Occupancy A – Other",
    "B_human_comfort": "Occupancy B – Human comfort",
    "B_other": "Occupancy B – Other",
    "C_human_comfort": "Occupancy C – Human comfort",
    "C_low_density": "Occupancy C – <1 person per 10 m²",
    "C_other": "Occupancy C – Other",
    "C_other_below_ground": "Occupancy C – Other below ground",
    "C_other_above_ground": "Occupancy C – Other above ground",
}

# -----------------------------------------------------------------------------
# Table A.1 rules from the uploaded brief
# -----------------------------------------------------------------------------
TABLE_A1_RULES: dict[tuple[str, str, str], str] = {
    # Toxicity class A
    ("A", "A", "I"): "toxicity_limit * room_volume",
    ("A", "A", "II"): "toxicity_limit * room_volume",
    ("A", "A", "III"): "NO_RESTRICTION",
    ("A", "A", "IV"): "REASSESS_ENCLOSURE",

    ("A", "B_upper", "I"): "toxicity_limit * room_volume",
    ("A", "B_upper", "II"): "NO_RESTRICTION",
    ("A", "B_upper", "III"): "NO_RESTRICTION",
    ("A", "B_upper", "IV"): "REASSESS_ENCLOSURE",

    ("A", "B_other", "I"): "NO_RESTRICTION",
    ("A", "B_other", "II"): "NO_RESTRICTION",
    ("A", "B_other", "III"): "NO_RESTRICTION",
    ("A", "B_other", "IV"): "REASSESS_ENCLOSURE",

    ("A", "C_upper", "I"): "toxicity_limit * room_volume",
    ("A", "C_upper", "II"): "NO_RESTRICTION",
    ("A", "C_upper", "III"): "NO_RESTRICTION",
    ("A", "C_upper", "IV"): "REASSESS_ENCLOSURE",

    ("A", "C_other", "I"): "NO_RESTRICTION",
    ("A", "C_other", "II"): "NO_RESTRICTION",
    ("A", "C_other", "III"): "NO_RESTRICTION",
    ("A", "C_other", "IV"): "REASSESS_ENCLOSURE",

    # Toxicity class B
    ("B", "A", "I"): "min(toxicity_limit * room_volume, 2.5) if is_sealed_absorption else toxicity_limit * room_volume",
    ("B", "A", "II"): "min(toxicity_limit * room_volume, 2.5) if is_sealed_absorption else toxicity_limit * room_volume",
    ("B", "A", "III"): "NO_RESTRICTION",
    ("B", "A", "IV"): "REASSESS_ENCLOSURE",

    ("B", "B_upper", "I"): "toxicity_limit * room_volume",
    ("B", "B_upper", "II"): "25.0",
    ("B", "B_upper", "III"): "NO_RESTRICTION",
    ("B", "B_upper", "IV"): "REASSESS_ENCLOSURE",

    ("B", "B_low_density", "I"): "10.0",
    ("B", "B_low_density", "II"): "NO_RESTRICTION",
    ("B", "B_low_density", "III"): "NO_RESTRICTION",
    ("B", "B_low_density", "IV"): "REASSESS_ENCLOSURE",

    ("B", "B_other", "I"): "10.0",
    ("B", "B_other", "II"): "25.0",
    ("B", "B_other", "III"): "NO_RESTRICTION",
    ("B", "B_other", "IV"): "REASSESS_ENCLOSURE",

    ("B", "C_low_density", "I"): "50.0 if emergency_exits_available else NOT_IMPLEMENTED",
    ("B", "C_low_density", "II"): "NO_RESTRICTION",
    ("B", "C_low_density", "III"): "NO_RESTRICTION",
    ("B", "C_low_density", "IV"): "REASSESS_ENCLOSURE",

    ("B", "C_other", "I"): "10.0",
    ("B", "C_other", "II"): "25.0",
    ("B", "C_other", "III"): "NO_RESTRICTION",
    ("B", "C_other", "IV"): "REASSESS_ENCLOSURE",
}

# -----------------------------------------------------------------------------
# Table A.2 rules updated from the user-supplied completion.
# Assumptions made:
# - Repeated Class III / Class IV entries in the scanned table are treated as
#   merged cells spanning the flammability-class block.
# - Truly blank cells remain NOT_IMPLEMENTED rather than assumed.
# - For rows using "or according to A.5", the calculator takes the more
#   permissive of the alternative compliant paths, i.e. max(option_1, option_2).
#   A5 is converted to an equivalent charge limit using the supplied floor area.
# -----------------------------------------------------------------------------
TABLE_A2_RULES: dict[tuple[str, str, str], str] = {
    # 2L ----------------------------------------------------------------------
    # Class I
    ("2L", "A_human_comfort", "I"): "max(min(A4, 1.5 * M2), min(A5, 1.5 * M3))",
    ("2L", "A_other", "I"): "max(min(0.2 * lfl * room_volume, 1.5 * M2), min(A5, 1.5 * M3))",
    ("2L", "B_human_comfort", "I"): "max(min(A4, 1.5 * M2), min(A5, 1.5 * M3))",
    ("2L", "B_other", "I"): "max(min(0.2 * lfl * room_volume, 1.5 * M2), min(A5, 1.5 * M3))",
    ("2L", "C_human_comfort", "I"): "max(min(A4, 1.5 * M2), min(A5, 1.5 * M3))",
    ("2L", "C_other", "I"): "max(min(0.2 * lfl * room_volume, 1.5 * M2), min(A5, 1.5 * M3))",
    ("2L", "C_low_density", "I"): "max(min(0.2 * lfl * room_volume, 50.0), min(A5, 1.5 * M3))",

    # Class II
    ("2L", "B_other", "II"): "max(min(0.2 * lfl * room_volume, 25.0), min(A5, 1.5 * M3))",
    ("2L", "C_other", "II"): "max(min(0.2 * lfl * room_volume, 25.0), min(A5, 1.5 * M3))",
    ("2L", "C_low_density", "II"): "NO_RESTRICTION",

    # Class III (merged-cell assumption)
    ("2L", "A_human_comfort", "III"): "NO_RESTRICTION",
    ("2L", "A_other", "III"): "NO_RESTRICTION",
    ("2L", "B_human_comfort", "III"): "NO_RESTRICTION",
    ("2L", "B_other", "III"): "NO_RESTRICTION",
    ("2L", "C_human_comfort", "III"): "NO_RESTRICTION",
    ("2L", "C_other", "III"): "NO_RESTRICTION",
    ("2L", "C_low_density", "III"): "NO_RESTRICTION",

    # Class IV (merged-cell assumption)
    ("2L", "A_human_comfort", "IV"): "1.5 * M3",
    ("2L", "A_other", "IV"): "1.5 * M3",
    ("2L", "B_human_comfort", "IV"): "1.5 * M3",
    ("2L", "B_other", "IV"): "1.5 * M3",
    ("2L", "C_human_comfort", "IV"): "1.5 * M3",
    ("2L", "C_other", "IV"): "1.5 * M3",
    ("2L", "C_low_density", "IV"): "1.5 * M3",

    # 2 -----------------------------------------------------------------------
    # Class I
    ("2", "A_human_comfort", "I"): "min(A4, M2)",
    ("2", "A_other", "I"): "min(0.2 * lfl * room_volume, M2)",
    ("2", "B_human_comfort", "I"): "min(A4, M2)",
    ("2", "B_other", "I"): "min(0.2 * lfl * room_volume, M2)",
    ("2", "C_human_comfort", "I"): "min(A4, M2)",
    ("2", "C_other_below_ground", "I"): "min(0.2 * lfl * room_volume, M2)",
    ("2", "C_other_above_ground", "I"): "min(0.2 * lfl * room_volume, M2)",

    # Class II
    ("2", "C_other_above_ground", "II"): "min(0.2 * lfl * room_volume, 25.0)",

    # Class III (merged-cell assumption)
    ("2", "A_human_comfort", "III"): "NO_RESTRICTION",
    ("2", "A_other", "III"): "NO_RESTRICTION",
    ("2", "B_human_comfort", "III"): "NO_RESTRICTION",
    ("2", "B_other", "III"): "NO_RESTRICTION",
    ("2", "C_human_comfort", "III"): "NO_RESTRICTION",
    ("2", "C_other_below_ground", "III"): "NO_RESTRICTION",
    ("2", "C_other_above_ground", "III"): "NO_RESTRICTION",

    # Class IV (merged-cell assumption)
    ("2", "A_human_comfort", "IV"): "M3",
    ("2", "A_other", "IV"): "M3",
    ("2", "B_human_comfort", "IV"): "M3",
    ("2", "B_other", "IV"): "M3",
    ("2", "C_human_comfort", "IV"): "M3",
    ("2", "C_other_below_ground", "IV"): "M3",
    ("2", "C_other_above_ground", "IV"): "M3",

    # 1 and 3 remain unimplemented pending source data
}


@dataclass
class UserInputs:
    actual_charge_kg: float
    refrigerant: str
    toxicity_class: str
    flammability_class: str
    location_class: str
    occupancy_variant_a1: str
    occupancy_variant_a2: str
    room_volume_m3: float
    floor_area_m2: float | None
    h0_location: str | None
    toxicity_limit_override: float | None
    lfl_override: float | None
    is_sealed_absorption: bool
    emergency_exits_available: bool


def prompt_choice(prompt: str, options: list[str]) -> str:
    while True:
        print(f"\n{prompt}")
        for i, option in enumerate(options, start=1):
            print(f"  {i}. {option}")
        raw = input("Select option number: ").strip()
        try:
            index = int(raw) - 1
            if 0 <= index < len(options):
                return options[index]
        except ValueError:
            pass
        print("Invalid selection. Please try again.")


def prompt_yes_no(prompt: str) -> bool:
    while True:
        raw = input(f"{prompt} [y/n]: ").strip().lower()
        if raw in {"y", "yes"}:
            return True
        if raw in {"n", "no"}:
            return False
        print("Please enter y or n.")


def prompt_float(prompt: str, allow_blank: bool = False) -> float | None:
    while True:
        raw = input(prompt).strip()
        if allow_blank and raw == "":
            return None
        try:
            return float(raw)
        except ValueError:
            if allow_blank:
                print("Enter a number or leave blank.")
            else:
                print("Please enter a valid number.")


def formula_a4(lfl: float, floor_area_m2: float, h0: float) -> float:
    """Maximum refrigerant charge [kg]."""
    return 2.5 * (lfl ** 1.25) * h0 * sqrt(floor_area_m2)


def formula_a5_min_area(charge_kg: float, lfl: float, h0: float) -> float:
    """Minimum floor area [m²] to install a system with refrigerant charge m [kg]."""
    return (charge_kg / (2.5 * (lfl ** 1.25) * h0)) ** 2


def get_toxicity_limit(refrigerant: str, override: float | None) -> float:
    if override is not None:
        return override
    return REFRIGERANT_DATA[refrigerant]["rcl"]


def get_lfl(refrigerant: str, override: float | None) -> float:
    if override is not None:
        return override
    lfl = LFL_LOOKUP.get(refrigerant)
    if lfl is None:
        raise ValueError(
            f"No LFL value configured for {refrigerant}. "
            f"Add it to LFL_LOOKUP or enter an override when prompted."
        )
    return lfl


def _build_expression_env(inputs: UserInputs, toxicity_limit: float, lfl: float | None) -> dict[str, Any]:
    env: dict[str, Any] = {
        "room_volume": inputs.room_volume_m3,
        "toxicity_limit": toxicity_limit,
        "lfl": lfl,
        "is_sealed_absorption": inputs.is_sealed_absorption,
        "emergency_exits_available": inputs.emergency_exits_available,
        "min": min,
        "max": max,
        "sqrt": sqrt,
        "NO_RESTRICTION": NO_RESTRICTION,
        "NOT_IMPLEMENTED": "NOT_IMPLEMENTED",
    }

    if lfl is not None:
        env["M1"] = 4.0 * lfl
        env["M2"] = 26.0 * lfl
        env["M3"] = 130.0 * lfl
    else:
        env["M1"] = None
        env["M2"] = None
        env["M3"] = None

    if inputs.floor_area_m2 is not None and inputs.h0_location is not None and lfl is not None:
        h0 = H0_BY_LOCATION[inputs.h0_location]
        env["A4"] = formula_a4(lfl, inputs.floor_area_m2, h0)
        # A.5 is a minimum-area check, but rearranges to the same charge relation
        # when converted to an equivalent allowable-charge expression for a known area.
        env["A5"] = formula_a4(lfl, inputs.floor_area_m2, h0)
    else:
        env["A4"] = None
        env["A5"] = None

    return env


def evaluate_rule_expression(expression: str, env: dict[str, Any]) -> float:
    if expression == "NO_RESTRICTION":
        return NO_RESTRICTION
    if expression == "REASSESS_ENCLOSURE":
        raise NotImplementedError(
            "Location Class IV requires reassessment according to location classification "
            "I, II, or III depending on the location of the ventilated enclosure."
        )
    if expression == "NOT_IMPLEMENTED":
        raise NotImplementedError(
            "This Table A rule has not been fully implemented yet. "
            "Update the editable rule table near the top of the script."
        )

    result = eval(expression, {"__builtins__": {}}, env)
    if result == "NOT_IMPLEMENTED":
        raise NotImplementedError(
            "This Table A rule requires additional source information. "
            "Update the editable rule table near the top of the script."
        )
    if result is None:
        raise NotImplementedError(
            "This rule depends on values that are not available yet. "
            "Check LFL / A.4 / A.5 inputs and the editable rule tables."
        )
    return float(result)


def calculate_table_a1_limit(inputs: UserInputs, toxicity_limit: float) -> float:
    key = (inputs.toxicity_class, inputs.occupancy_variant_a1, inputs.location_class)
    expression = TABLE_A1_RULES.get(key)
    if expression is None:
        raise KeyError(
            f"No Table A.1 rule is configured for {key}. "
            f"Add it to TABLE_A1_RULES near the top of the script."
        )
    env = _build_expression_env(inputs, toxicity_limit=toxicity_limit, lfl=None)
    return evaluate_rule_expression(expression, env)


def calculate_table_a2_limit(inputs: UserInputs, toxicity_limit: float, lfl: float) -> float:
    key = (inputs.flammability_class, inputs.occupancy_variant_a2, inputs.location_class)
    expression = TABLE_A2_RULES.get(key)
    if expression is None:
        raise KeyError(
            f"No Table A.2 rule is configured for {key}. "
            f"This may still be a blank or incomplete cell in the supplied Table A.2."
        )
    env = _build_expression_env(inputs, toxicity_limit=toxicity_limit, lfl=lfl)
    return evaluate_rule_expression(expression, env)


def describe_limit(value: float) -> str:
    if value == NO_RESTRICTION:
        return "No charge restriction"
    return f"{value:.3f} kg"


def print_variant_menu(title: str, descriptions: dict[str, str]) -> str:
    keys = list(descriptions.keys())
    print(f"\n{title}")
    for idx, key in enumerate(keys, start=1):
        print(f"  {idx}. {key} -> {descriptions[key]}")
    while True:
        raw = input("Select option number: ").strip()
        try:
            index = int(raw) - 1
            if 0 <= index < len(keys):
                return keys[index]
        except ValueError:
            pass
        print("Invalid selection. Please try again.")


def collect_inputs() -> UserInputs:
    print("AS 5149.1 Refrigerant Charge Limit Calculator")
    print("This script is based on the uploaded calculator brief plus your completed A.5 / LFL / A.2 data.")

    actual_charge_kg = float(prompt_float("\nEnter actual refrigerant charge [kg]: "))
    refrigerant = prompt_choice("Select refrigerant:", list(REFRIGERANT_DATA.keys()))
    toxicity_class = prompt_choice("Select toxicity class:", ["A", "B"])
    flammability_class = prompt_choice("Select flammability class:", ["1", "2L", "2", "3"])
    location_class = prompt_choice("Select location class:", ["I", "II", "III", "IV"])

    room_volume_m3 = float(prompt_float("Enter room volume [m^3]: "))
    floor_area_m2 = prompt_float(
        "Enter floor area [m^2] (leave blank if not required for this case): ",
        allow_blank=True,
    )

    h0_location = None
    if floor_area_m2 is not None:
        h0_location = prompt_choice(
            "Select release location for h0 (used in Formula A.4 / A.5):",
            list(H0_BY_LOCATION.keys()),
        )

    print("\nTable A.1 occupancy variant selection")
    occupancy_variant_a1 = print_variant_menu("Choose the Table A.1 occupancy variant:", A1_VARIANT_DESCRIPTIONS)

    print("\nTable A.2 occupancy variant selection")
    occupancy_variant_a2 = print_variant_menu("Choose the Table A.2 occupancy variant:", A2_VARIANT_DESCRIPTIONS)

    toxicity_limit_override = prompt_float(
        "Enter toxicity limit override [kg/m^3] (leave blank to default to RCL): ",
        allow_blank=True,
    )
    lfl_override = prompt_float(
        "Enter LFL override [kg/m^3] (leave blank to use LFL_LOOKUP): ",
        allow_blank=True,
    )

    is_sealed_absorption = prompt_yes_no("Is this a sealed absorption system?")
    emergency_exits_available = prompt_yes_no("Are emergency exits available?")

    return UserInputs(
        actual_charge_kg=actual_charge_kg,
        refrigerant=refrigerant,
        toxicity_class=toxicity_class,
        flammability_class=flammability_class,
        location_class=location_class,
        occupancy_variant_a1=occupancy_variant_a1,
        occupancy_variant_a2=occupancy_variant_a2,
        room_volume_m3=room_volume_m3,
        floor_area_m2=floor_area_m2,
        h0_location=h0_location,
        toxicity_limit_override=toxicity_limit_override,
        lfl_override=lfl_override,
        is_sealed_absorption=is_sealed_absorption,
        emergency_exits_available=emergency_exits_available,
    )


def main() -> None:
    try:
        inputs = collect_inputs()
        ref = REFRIGERANT_DATA[inputs.refrigerant]
        toxicity_limit = get_toxicity_limit(inputs.refrigerant, inputs.toxicity_limit_override)
        lfl = get_lfl(inputs.refrigerant, inputs.lfl_override)

        m1 = 4.0 * lfl
        m2 = 26.0 * lfl
        m3 = 130.0 * lfl

        a4 = None
        a5_min_area = None
        a5_equivalent_charge = None
        if inputs.floor_area_m2 is not None and inputs.h0_location is not None:
            h0 = H0_BY_LOCATION[inputs.h0_location]
            a4 = formula_a4(lfl, inputs.floor_area_m2, h0)
            a5_min_area = formula_a5_min_area(inputs.actual_charge_kg, lfl, h0)
            a5_equivalent_charge = formula_a4(lfl, inputs.floor_area_m2, h0)

        table_a1_limit = calculate_table_a1_limit(inputs, toxicity_limit)
        table_a2_limit = calculate_table_a2_limit(inputs, toxicity_limit, lfl)

        refrigerant_charge_limit = min(table_a1_limit, table_a2_limit)
        compliant = inputs.actual_charge_kg <= refrigerant_charge_limit or refrigerant_charge_limit == NO_RESTRICTION

        print("\n" + "=" * 72)
        print("RESULTS")
        print("=" * 72)
        print(f"Refrigerant:                 {inputs.refrigerant}")
        print(f"Actual refrigerant charge:   {inputs.actual_charge_kg:.3f} kg")
        print(f"Toxicity class:              {inputs.toxicity_class}")
        print(f"Flammability class:          {inputs.flammability_class}")
        print(f"Location class:              {inputs.location_class}")
        print(f"Table A.1 occupancy variant: {inputs.occupancy_variant_a1} ({A1_VARIANT_DESCRIPTIONS.get(inputs.occupancy_variant_a1, 'Custom')})")
        print(f"Table A.2 occupancy variant: {inputs.occupancy_variant_a2} ({A2_VARIANT_DESCRIPTIONS.get(inputs.occupancy_variant_a2, 'Custom')})")
        print()
        print("Reference refrigerant data")
        print(f"  RCL:                 {ref['rcl']:.6f} kg/m^3")
        print(f"  QLMV:                {ref['qlmv']:.6f} kg/m^3")
        print(f"  QLAV:                {ref['qlav']:.6f} kg/m^3")
        print(f"  Toxicity limit used: {toxicity_limit:.6f} kg/m^3")
        print(f"  LFL used:            {lfl:.6f} kg/m^3")
        print()
        print("Intermediate values")
        print(f"  M1 = 4 * LFL:        {m1:.6f} kg")
        print(f"  M2 = 26 * LFL:       {m2:.6f} kg")
        print(f"  M3 = 130 * LFL:      {m3:.6f} kg")
        if a4 is not None:
            print(f"  A4 max charge:       {a4:.6f} kg")
        if a5_min_area is not None:
            print(f"  A5 min floor area:   {a5_min_area:.6f} m^2")
        if a5_equivalent_charge is not None:
            print(f"  A5 equiv. charge:    {a5_equivalent_charge:.6f} kg")
            if inputs.floor_area_m2 is not None:
                satisfies_a5 = inputs.floor_area_m2 >= a5_min_area
                print(f"  A5 satisfied?:       {'Yes' if satisfies_a5 else 'No'}")
        print()
        print(f"Table A.1 limit:            {describe_limit(table_a1_limit)}")
        print(f"Table A.2 limit:            {describe_limit(table_a2_limit)}")
        print(f"Refrigerant charge limit:   {describe_limit(refrigerant_charge_limit)}")
        print()
        if compliant:
            print("Status: COMPLIANT")
        else:
            print("Status: NOT COMPLIANT")
            if refrigerant_charge_limit != NO_RESTRICTION:
                exceedance = inputs.actual_charge_kg - refrigerant_charge_limit
                print(f"Charge exceeds limit by:    {exceedance:.3f} kg")
        print("=" * 72)

    except Exception as exc:
        print("\nERROR")
        print("-" * 72)
        print(str(exc))
        print("\nCheck the editable configuration sections near the top of the script.")


def calculate_refrigerant_charge_limit(
    actual_charge_kg: float,
    refrigerant: str,
    toxicity_class: str,
    flammability_class: str,
    location_class: str,
    occupancy_variant_a1: str,
    occupancy_variant_a2: str,
    room_volume_m3: float,
    floor_area_m2: "float | None" = None,
    h0_location: "str | None" = None,
    toxicity_limit_override: "float | None" = None,
    lfl_override: "float | None" = None,
    is_sealed_absorption: bool = False,
    emergency_exits_available: bool = True,
) -> dict:
    """Calculate AS 5149.1 refrigerant charge limit for a given installation.

    Returns a result dict with Table A.1/A.2 limits, governing charge limit,
    intermediate values (M1/M2/M3, A4/A5), and compliance status.
    """
    inputs_obj = UserInputs(
        actual_charge_kg=actual_charge_kg,
        refrigerant=refrigerant,
        toxicity_class=toxicity_class,
        flammability_class=flammability_class,
        location_class=location_class,
        occupancy_variant_a1=occupancy_variant_a1,
        occupancy_variant_a2=occupancy_variant_a2,
        room_volume_m3=room_volume_m3,
        floor_area_m2=floor_area_m2,
        h0_location=h0_location,
        toxicity_limit_override=toxicity_limit_override,
        lfl_override=lfl_override,
        is_sealed_absorption=is_sealed_absorption,
        emergency_exits_available=emergency_exits_available,
    )

    ref = REFRIGERANT_DATA[refrigerant]
    toxicity_limit = get_toxicity_limit(refrigerant, toxicity_limit_override)
    lfl = get_lfl(refrigerant, lfl_override)

    m1 = 4.0 * lfl
    m2 = 26.0 * lfl
    m3 = 130.0 * lfl

    a4 = None
    a5_min_area = None
    if floor_area_m2 is not None and h0_location is not None:
        h0 = H0_BY_LOCATION[h0_location]
        a4 = formula_a4(lfl, floor_area_m2, h0)
        a5_min_area = formula_a5_min_area(actual_charge_kg, lfl, h0)

    table_a1_limit = calculate_table_a1_limit(inputs_obj, toxicity_limit)
    table_a2_limit = calculate_table_a2_limit(inputs_obj, toxicity_limit, lfl)

    refrigerant_charge_limit = min(table_a1_limit, table_a2_limit)
    compliant = (
        actual_charge_kg <= refrigerant_charge_limit
        or refrigerant_charge_limit == NO_RESTRICTION
    )

    exceedance_kg = None
    if not compliant and refrigerant_charge_limit != NO_RESTRICTION:
        exceedance_kg = actual_charge_kg - refrigerant_charge_limit

    return {
        "inputs": {
            "refrigerant": refrigerant,
            "actual_charge_kg": actual_charge_kg,
            "toxicity_class": toxicity_class,
            "flammability_class": flammability_class,
            "location_class": location_class,
            "occupancy_variant_a1": A1_VARIANT_DESCRIPTIONS.get(
                occupancy_variant_a1, occupancy_variant_a1
            ),
            "occupancy_variant_a2": A2_VARIANT_DESCRIPTIONS.get(
                occupancy_variant_a2, occupancy_variant_a2
            ),
            "room_volume_m3": room_volume_m3,
            "floor_area_m2": floor_area_m2,
            "h0_location": h0_location,
        },
        "ref_rcl_kg_m3": ref["rcl"],
        "ref_qlmv_kg_m3": ref["qlmv"],
        "ref_qlav_kg_m3": ref["qlav"],
        "toxicity_limit_used_kg_m3": toxicity_limit,
        "lfl_used_kg_m3": lfl,
        "m1_kg": m1,
        "m2_kg": m2,
        "m3_kg": m3,
        "a4_max_charge_kg": a4,
        "a5_min_floor_area_m2": a5_min_area,
        "table_a1_limit_kg": table_a1_limit,
        "table_a2_limit_kg": table_a2_limit,
        "refrigerant_charge_limit_kg": refrigerant_charge_limit,
        "table_a1_limit": describe_limit(table_a1_limit),
        "table_a2_limit": describe_limit(table_a2_limit),
        "refrigerant_charge_limit": describe_limit(refrigerant_charge_limit),
        "compliant": compliant,
        "exceedance_kg": exceedance_kg,
        "methodology_note": (
            "AS 5149.1 Appendix A — Table A.1 (toxicity limit) and Table A.2 (flammability limit). "
            "Formula A.4 applied when floor area and release height location are provided. "
            "Governing charge limit = min(Table A.1, Table A.2)."
        ),
    }


def format_result(result: dict) -> str:
    """Format a calculate_refrigerant_charge_limit result as a plain-text calculation note."""
    lines = [
        "AS 5149 Refrigerant Charge — Calculation Result",
        "=" * 50,
    ]
    inputs = result.get("inputs", {})
    if inputs:
        lines.append("INPUTS:")
        for k, v in inputs.items():
            if v is not None:
                lines.append(f"  {k}: {v}")
        lines.append("")

    lines.append("REFERENCE DATA:")
    lines.append(f"  RCL:                   {result.get('ref_rcl_kg_m3', '-'):.6f} kg/m³")
    lines.append(f"  LFL used:              {result.get('lfl_used_kg_m3', '-'):.6f} kg/m³")
    lines.append(f"  Toxicity limit used:   {result.get('toxicity_limit_used_kg_m3', '-'):.6f} kg/m³")
    lines.append(f"  M1 (4×LFL):            {result.get('m1_kg', '-'):.6f} kg")
    lines.append(f"  M2 (26×LFL):           {result.get('m2_kg', '-'):.6f} kg")
    lines.append(f"  M3 (130×LFL):          {result.get('m3_kg', '-'):.6f} kg")

    a4 = result.get("a4_max_charge_kg")
    if a4 is not None:
        lines.append(f"  Formula A.4 max charge:{a4:.6f} kg")
    a5 = result.get("a5_min_floor_area_m2")
    if a5 is not None:
        lines.append(f"  Formula A.5 min area:  {a5:.6f} m²")

    lines.append("")
    lines.append("RESULTS:")
    lines.append(f"  Table A.1 limit: {result.get('table_a1_limit', '-')}")
    lines.append(f"  Table A.2 limit: {result.get('table_a2_limit', '-')}")
    lines.append(f"  Governing limit: {result.get('refrigerant_charge_limit', '-')}")
    lines.append(f"  Status:          {'COMPLIANT' if result.get('compliant') else 'NOT COMPLIANT'}")

    exc = result.get("exceedance_kg")
    if exc is not None:
        lines.append(f"  Exceedance:      {exc:.3f} kg")

    note = result.get("methodology_note", "")
    if note:
        lines.append(f"\nMETHODOLOGY:\n  {note}")

    return "\n".join(lines)


if __name__ == "__main__":
    main()
