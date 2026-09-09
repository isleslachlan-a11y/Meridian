"""
Meridian — Unit normalisation for calculator inputs.

Converts user-stated dimensional values to the canonical units expected by
each calculator function. Pure Python — the extraction model is never in
this path; it only reports what the user stated. This module does the
actual numeric conversion.

Raises UnitConversionError (typed, loud) for unknown or unconvertible unit
strings. No silent passthrough for unrecognised units — every gap must be
fixed here, not papered over.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from calculators.registry import CalculatorSpec


class UnitConversionError(ValueError):
    """Raised when a unit string is unknown or a {value,unit} object is
    malformed. Never caught and silently swallowed — the caller (the execute
    endpoint) surfaces it as a 422 with the exact message."""


# ── Conversion table ──────────────────────────────────────────────────────────
# (from_unit_lower, to_unit_lower) → (factor, offset)
# value_target = value_source * factor + offset
#
# All lookup keys are pre-lowercased so "L/s" / "l/s" / "L/S" all resolve
# identically. Target-unit strings match what is stored in ParamSpec.unit in
# registry.py. Add a row when a new unit pair is needed; never add a silent
# passthrough.

_CONVERSIONS: dict[tuple[str, str], tuple[float, float]] = {

    # ── Length / pressure head ────────────────────────────────────────────────
    ("m",   "m"):    (1.0,            0.0),
    ("mm",  "m"):    (0.001,          0.0),
    ("ft",  "m"):    (0.3048,         0.0),
    ("kpa", "m"):    (0.101972,       0.0),   # 1 kPa ≈ 0.102 m head (water)

    # ── Area ─────────────────────────────────────────────────────────────────
    ("m2",  "m2"):   (1.0,            0.0),
    ("m²",  "m2"):   (1.0,            0.0),
    ("ft2", "m2"):   (0.092903,       0.0),
    ("ft²", "m2"):   (0.092903,       0.0),
    ("ha",  "m2"):   (10000.0,        0.0),

    # ── Volume ───────────────────────────────────────────────────────────────
    ("m3",  "m3"):   (1.0,            0.0),
    ("m³",  "m3"):   (1.0,            0.0),
    ("l",   "m3"):   (0.001,          0.0),   # litre → m³

    # ── Flow rate ─────────────────────────────────────────────────────────────
    ("l/s",   "l/s"): (1.0,            0.0),
    ("m3/h",  "l/s"): (1000.0 / 3600,  0.0),
    ("m³/h",  "l/s"): (1000.0 / 3600,  0.0),
    ("m3/s",  "l/s"): (1000.0,         0.0),
    ("m³/s",  "l/s"): (1000.0,         0.0),

    # ── Temperature ───────────────────────────────────────────────────────────
    # value_target = value_source * factor + offset
    ("degc",  "degc"): (1.0,              0.0),
    ("°c",    "degc"): (1.0,              0.0),
    ("c",     "degc"): (1.0,              0.0),
    ("degf",  "degc"): (5.0 / 9.0, -32.0 * 5.0 / 9.0),
    ("°f",    "degc"): (5.0 / 9.0, -32.0 * 5.0 / 9.0),
    ("f",     "degc"): (5.0 / 9.0, -32.0 * 5.0 / 9.0),
    ("k",     "degc"): (1.0,        -273.15),

    # ── Mass ──────────────────────────────────────────────────────────────────
    ("kg", "kg"): (1.0,    0.0),
    ("g",  "kg"): (0.001,  0.0),
    ("t",  "kg"): (1000.0, 0.0),
    ("lb", "kg"): (0.4536, 0.0),

    # ── Time ──────────────────────────────────────────────────────────────────
    ("min",   "min"): (1.0,         0.0),
    ("s",     "min"): (1.0 / 60.0,  0.0),
    ("h",     "min"): (60.0,        0.0),
    ("hr",    "min"): (60.0,        0.0),
    ("hours", "min"): (60.0,        0.0),

    # ── Percentage ────────────────────────────────────────────────────────────
    ("%", "%"): (1.0, 0.0),

    # ── Power density ─────────────────────────────────────────────────────────
    ("w/m2",  "w/m2"):  (1.0, 0.0),
    ("w/m²",  "w/m2"):  (1.0, 0.0),

    # ── Thermal transmittance (U-value) ───────────────────────────────────────
    ("w/m2k",   "w/m2k"): (1.0, 0.0),
    ("w/m²k",   "w/m2k"): (1.0, 0.0),
    ("w/(m2k)", "w/m2k"): (1.0, 0.0),
    ("w/(m²k)", "w/m2k"): (1.0, 0.0),

    # ── Occupant-based rates ──────────────────────────────────────────────────
    ("w/person",      "w/person"):      (1.0, 0.0),
    ("l/s/person",    "l/s/person"):    (1.0, 0.0),
    ("l/s per person","l/s/person"):    (1.0, 0.0),
}


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert value from from_unit to to_unit.

    Unit strings are normalised (stripped, lowercased) before lookup so
    "L/s" / "l/s" / "L/S" all resolve identically.

    Raises:
        UnitConversionError: if the (from_unit, to_unit) pair has no
            conversion row. Add one to _CONVERSIONS in this module.
    """
    from_key = from_unit.strip().lower()
    to_key = to_unit.strip().lower()
    pair = (from_key, to_key)
    conversion = _CONVERSIONS.get(pair)
    if conversion is None:
        raise UnitConversionError(
            f"No conversion from '{from_unit}' to '{to_unit}'. "
            f"Add ({from_key!r}, {to_key!r}) to calculators/units.py _CONVERSIONS."
        )
    factor, offset = conversion
    return value * factor + offset


def normalise_inputs(spec: CalculatorSpec, extracted: dict) -> dict:
    """Convert dimensional fields in extracted from {value, unit} form to
    the scalar the calculator function expects.

    Only fields present in extracted are processed; absent fields are left
    absent (the execute endpoint separately checks which required params are
    missing and returns them as errors, not silent defaults).

    Special-cased fields:
    - zones (list): each zone's floor_area {value, unit} is converted and
      renamed to floor_area_m2 as calculate_multi_zone() expects.
    - fixture_counts (dict): integer counts, no unit — passed through unchanged.

    Raises:
        UnitConversionError: if a {value, unit} object has an unknown unit,
            or the object structure is malformed. The execute endpoint
            surfaces this as a 422 detail.
    """
    result: dict = {}
    for p in spec.params:
        if p.name not in extracted:
            continue
        raw = extracted[p.name]

        if p.name == "zones":
            result[p.name] = _normalise_zones(raw)
        elif p.unit is not None:
            # Dimensional field — must arrive as {value, unit}
            if not isinstance(raw, dict) or "value" not in raw or "unit" not in raw:
                raise UnitConversionError(
                    f"Field '{p.name}' is dimensional (target unit: {p.unit}) and "
                    f"must be an object with 'value' and 'unit', got: {raw!r}"
                )
            result[p.name] = convert(float(raw["value"]), raw["unit"], p.unit)
        else:
            # Enum, bool, int, or structured pass-through
            result[p.name] = raw

    return result


def _normalise_zones(zones: object) -> list:
    """Convert floor_area: {value, unit} → floor_area_m2: float in each zone dict."""
    if not isinstance(zones, list):
        raise UnitConversionError(
            f"'zones' must be a list, got: {type(zones).__name__}"
        )
    out = []
    for i, zone in enumerate(zones):
        if not isinstance(zone, dict):
            raise UnitConversionError(
                f"zones[{i}] must be an object, got: {type(zone).__name__}"
            )
        z = dict(zone)
        if "floor_area" in z:
            fa = z.pop("floor_area")
            if not isinstance(fa, dict) or "value" not in fa or "unit" not in fa:
                raise UnitConversionError(
                    f"zones[{i}].floor_area must be {{value, unit}}, got: {fa!r}"
                )
            z["floor_area_m2"] = convert(float(fa["value"]), fa["unit"], "m2")
        out.append(z)
    return out
