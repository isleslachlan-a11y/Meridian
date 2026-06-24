"""
Meridian -- Mechanical ventilation outdoor air calculator.
Standard: AS 1668.2-2012.

Key references:
  - Table 2:    Outdoor air supply rates by space type (L/s/person and L/s/m2)
  - Cl. 4.3:    Outdoor air quantity -- design OA = max(person-based, area-based)
  - Cl. 4.4.3:  Carpark ventilation -- simple method (bounded alternative to Cl. 4.4.4)
  - Cl. 4.4.4:  Carpark ventilation -- detailed (contaminant-generation) method
  - Table 4.1:  Carpark parking usage factor (P), by usage category -- see
                ``TABLE_4_1`` (populated Prompt 24 completion, 2026-06-23)

Critical constants:
  Office OA rate:        10 L/s/person + 0.5 L/s/m2  (AS 1668.2 Table 2)
  Carpark simple method: L/s = greatest of 400*n1*P, 2000, 2.5*A (Cl. 4.4.3),
                          eligible only for <=40 spaces, no special vehicle
                          population, no attendant parking
  Table 4.1 P values:     residential 0.3, commercial 0.5, retail/food&drink
                          0.7, entertainment/sports 1.0, vehicle_depots 2.4
                          (see VEHICLE_DEPOT_CAVEAT -- 2.4 assumes vehicles
                          idle for a significant period)

Note: carpark ventilation in this standard is expressed in L/s via Cl. 4.4.3 /
Cl. 4.4.4 -- not as an air-change rate, and not under any clause numbered
"6.x". An earlier version of this calculator cited a clause number that does
not exist in this standard; that logic has been removed entirely (Prompt 24).
"""

from __future__ import annotations

import math
from typing import NamedTuple

# ── Table 2 -- Occupancy density (persons/m2) ─────────────────────────────────
# Used when occupant_count is not supplied by the caller.
# Carpark and corridor carry no person-density (ventilation via other methods).

OCCUPANCY_RATES: dict[str, float] = {
    "office_open_plan":   1 / 10,
    "office_enclosed":    1 / 10,
    "meeting_room":       1 / 3,
    "reception":          1 / 10,
    "retail_general":     1 / 4,
    "retail_supermarket": 1 / 5,
    "restaurant_dining":  1 / 2,
    "kitchen_commercial": 1 / 10,
    "gym":                1 / 5,
    "cinema":             1 / 1.5,
    "classroom":          1 / 2,
    "library":            1 / 5,
    "hospital_ward":      1 / 10,
    "hospital_waiting":   1 / 3,
    "carpark":            0.0,
    "lobby_hotel":        1 / 10,
    "guestroom":          1 / 25,
    "corridor":           0.0,
}

# ── Table 2 -- Outdoor air rates (L/s/person, L/s/m2) ────────────────────────
# "special" space types (carpark, commercial kitchen) use dedicated functions.

class _VentRate(NamedTuple):
    per_person_ls: float   # L/s per person
    per_m2_ls: float       # L/s per m2 of floor area
    special: bool = False  # True => use dedicated calculation function


VENTILATION_RATES: dict[str, _VentRate] = {
    "office_open_plan":   _VentRate(10.0, 0.5),
    "office_enclosed":    _VentRate(10.0, 0.5),
    "meeting_room":       _VentRate(10.0, 0.5),
    "reception":          _VentRate(10.0, 0.5),
    "retail_general":     _VentRate(8.0,  0.5),
    "retail_supermarket": _VentRate(8.0,  0.5),
    "restaurant_dining":  _VentRate(12.5, 0.5),
    "kitchen_commercial": _VentRate(0.0,  0.0, special=True),
    "gym":                _VentRate(10.0, 1.0),
    "cinema":             _VentRate(8.0,  0.5),
    "classroom":          _VentRate(8.0,  0.5),
    "library":            _VentRate(8.0,  0.5),
    "hospital_ward":      _VentRate(8.0,  0.5),
    "hospital_waiting":   _VentRate(10.0, 0.5),
    "carpark":            _VentRate(0.0,  0.0, special=True),
    "lobby_hotel":        _VentRate(10.0, 0.5),
    "guestroom":          _VentRate(10.0, 0.5),
    "corridor":           _VentRate(0.0,  0.5),
}

# ── Carpark constants -- AS 1668.2-2012 Cl. 4.4.3 (simple method) ───────────
# Cl. 4.4.3 is a bounded ALTERNATIVE to the detailed method (Cl. 4.4.4), not
# a general-purpose formula -- see the eligibility gate in
# calculate_carpark_ventilation() below.

CARPARK_SIMPLE_METHOD_MAX_SPACES: int = 40       # Cl. 4.4.3 eligibility limit
CARPARK_SIMPLE_METHOD_FIXED_MIN_LS: float = 2000.0   # Cl. 4.4.3(b)
CARPARK_SIMPLE_METHOD_PER_SPACE_FACTOR: float = 400.0  # Cl. 4.4.3(a) -- 400 x n1 x P
CARPARK_SIMPLE_METHOD_PER_AREA_FACTOR: float = 2.5     # Cl. 4.4.3(c) -- 2.5 x A

# AS 1668.2-2012 Table 4.1 -- parking usage factor (P), keyed by usage category.
# Values supplied and verified by Lachlan (2026-06-23) -- not independently
# re-derived from the PDF here, same provenance convention as the verified
# clause citations elsewhere in this file (see module docstring).
TABLE_4_1: dict[str, float] = {
    "residential": 0.3,
    "commercial": 0.5,
    "retail_food_drink": 0.7,        # Retail / food and drink services
    "entertainment_sports": 1.0,     # Entertainment / sports centres
    "vehicle_depots": 2.4,           # See VEHICLE_DEPOT_CAVEAT below
}

# Cl. 4.4.3 / Table 4.1 note for "vehicle_depots": this P value provides for
# areas where vehicles are left idling for a significant period. In other
# circumstances a lower figure may apply. Surfaced explicitly wherever this
# category drives the calculation (calculate_carpark_ventilation() result
# dict and _format_carpark() output) rather than applying 2.4 silently.
VEHICLE_DEPOT_CAVEAT: str = (
    "Table 4.1 P=2.4 for 'vehicle_depots' assumes vehicles are left idling for "
    "a significant period. If that does not apply to this car park, a lower P "
    "value may be appropriate -- confirm against AS 1668.2-2012 Table 4.1 "
    "before using 2.4."
)

# ── Validation helpers ────────────────────────────────────────────────────────

def _valid_space_type(space_type: str) -> None:
    if space_type not in VENTILATION_RATES:
        valid = ", ".join(sorted(VENTILATION_RATES))
        raise ValueError(
            f"Unknown space type '{space_type}'. Valid types: {valid}"
        )


# ── Core calculation functions ─────────────────────────────────────────────────

def calculate_outdoor_air(
    space_type: str,
    floor_area_m2: float,
    occupant_count: int | None = None,
) -> dict:
    """Calculate minimum outdoor air supply rate per AS 1668.2 Cl. 4.3.

    The design outdoor air quantity is the greater of:
      (a) occupant-based rate  = L/s/person x occupant_count
      (b) area-based rate      = L/s/m2    x floor_area_m2

    If ``occupant_count`` is not provided it is estimated from ``OCCUPANCY_RATES``
    using the default density for the space type.

    Special space types (``"carpark"``, ``"kitchen_commercial"``) are not
    supported here -- use :func:`calculate_carpark_ventilation` for carparkss.
    Commercial kitchens require an exhaust-first design approach per AS 1668.2
    Section 5; a ``ValueError`` is raised to direct the caller accordingly.

    Args:
        space_type: AS 1668.2 space classification -- must be a key of
                    ``VENTILATION_RATES``.
        floor_area_m2: Net floor area of the space in m2.
        occupant_count: Number of occupants. If ``None``, calculated from the
                        default occupancy density for the space type.

    Returns:
        Dict with keys:
          ``space_type``, ``floor_area_m2``, ``occupants``,
          ``rate_per_person_ls``, ``rate_per_m2_ls``,
          ``occupant_oa_ls``, ``area_oa_ls``, ``design_oa_ls``,
          ``governing_criterion``, ``method_note``, ``clause_ref``.

    Raises:
        ValueError: For unknown space types, special-case types, negative areas,
                    or negative occupant counts.
    """
    _valid_space_type(space_type)

    rate = VENTILATION_RATES[space_type]
    if rate.special:
        if space_type == "carpark":
            raise ValueError(
                "Use calculate_carpark_ventilation() for carpark spaces."
            )
        if space_type == "kitchen_commercial":
            raise ValueError(
                "Commercial kitchens require an exhaust-first design per "
                "AS 1668.2 Section 5. Size exhaust based on cooking appliance "
                "loads, then supply air to maintain negative pressure relative "
                "to adjacent spaces. This function does not cover that method."
            )

    if floor_area_m2 <= 0:
        raise ValueError(f"floor_area_m2 must be positive, got {floor_area_m2}")

    # Determine occupant count
    if occupant_count is None:
        density = OCCUPANCY_RATES[space_type]
        occupants = math.ceil(density * floor_area_m2)
        occupant_source = f"estimated from AS 1668.2 Table 2 density ({density:.3f} p/m2)"
    else:
        if occupant_count < 0:
            raise ValueError(f"occupant_count must be non-negative, got {occupant_count}")
        occupants = occupant_count
        occupant_source = "provided by designer"

    # Flag high-density spaces (>50% above Table 2 default)
    high_density_warning: str | None = None
    default_density = OCCUPANCY_RATES[space_type]
    if default_density > 0 and floor_area_m2 > 0:
        actual_density = occupants / floor_area_m2
        if actual_density > default_density * 1.5:
            high_density_warning = (
                f"WARNING: Actual density {actual_density:.3f} p/m2 exceeds "
                f"AS 1668.2 Table 2 default ({default_density:.3f} p/m2) by more than 50%. "
                "Verify with AHJ whether a higher design OA is required."
            )

    # AS 1668.2 Cl. 4.3 calculation
    occupant_oa_ls = rate.per_person_ls * occupants
    area_oa_ls = rate.per_m2_ls * floor_area_m2
    design_oa_ls = max(occupant_oa_ls, area_oa_ls)

    if occupant_oa_ls >= area_oa_ls:
        governing = "occupant-based"
    else:
        governing = "area-based"

    result = {
        "space_type": space_type,
        "floor_area_m2": floor_area_m2,
        "occupants": occupants,
        "occupant_source": occupant_source,
        "rate_per_person_ls": rate.per_person_ls,
        "rate_per_m2_ls": rate.per_m2_ls,
        "occupant_oa_ls": round(occupant_oa_ls, 2),
        "area_oa_ls": round(area_oa_ls, 2),
        "design_oa_ls": round(design_oa_ls, 2),
        "governing_criterion": governing,
        "high_density_warning": high_density_warning,
        "method_note": (
            f"Design OA = max({rate.per_person_ls} L/s/person x {occupants} persons, "
            f"{rate.per_m2_ls} L/s/m2 x {floor_area_m2} m2) = {design_oa_ls:.1f} L/s "
            f"[{governing} criterion governs]."
        ),
        "clause_ref": "AS 1668.2 Table 2, Cl. 4.3",
    }

    if high_density_warning:
        result["high_density_warning"] = high_density_warning

    return result


def calculate_carpark_ventilation(
    n1: int,
    floor_area_m2: float,
    parking_usage_factor_p: float | None = None,
    usage_category: str | None = None,
    special_vehicle_population: bool = False,
    attendant_parking: bool = False,
) -> dict:
    """Calculate minimum carpark ventilation per AS 1668.2-2012 Cl. 4.4.3 (simple method).

    Cl. 4.4.3 is a bounded ALTERNATIVE to the detailed method (Cl. 4.4.4) --
    not a general-purpose formula. It is valid ONLY when ALL of the following
    eligibility conditions hold:
      - n1 (number of parking spaces, Cl. 4.3.2) <= 40
      - no special vehicle population
      - no attendant parking

    When eligible, the minimum airflow rate (L/s) is the GREATEST of:
      (a) 400 x n1 x P
      (b) 2000
      (c) 2.5 x A

    where P is the parking usage factor from AS 1668.2-2012 Table 4.1 and A
    is the area of the zone/level in m2.

    Returning a Cl. 4.4.3 figure for an ineligible car park is itself a
    compliance error, so ineligibility is a hard gate: this function returns
    a structured "out of scope" result -- no airflow number -- naming which
    condition was exceeded and directing the caller to the detailed method
    (Cl. 4.4.4), rather than a warning alongside a (wrong) number.

    Args:
        n1: Number of parking spaces in the zone/level (Cl. 4.3.2).
        floor_area_m2: Area of the zone/level in m2.
        parking_usage_factor_p: Parking usage factor P from AS 1668.2-2012
            Table 4.1, supplied directly. Takes priority over
            ``usage_category`` when both are given. At least one of
            ``parking_usage_factor_p`` / ``usage_category`` is required.
        usage_category: Key into ``TABLE_4_1`` (one of: ``"residential"``,
            ``"commercial"``, ``"retail_food_drink"``,
            ``"entertainment_sports"``, ``"vehicle_depots"``) -- looked up
            for P when ``parking_usage_factor_p`` is not supplied directly.
            ``"vehicle_depots"`` (P=2.4) carries a caveat -- see
            ``VEHICLE_DEPOT_CAVEAT`` -- surfaced in the result as
            ``usage_category_caveat`` rather than applied silently.
        special_vehicle_population: True if the car park serves a special
            vehicle population (e.g. emergency vehicles) -- disqualifies the
            simple method.
        attendant_parking: True if the car park uses attendant (valet)
            parking -- disqualifies the simple method.

    Returns:
        If eligible, a dict with keys: ``eligible`` (True), ``n1``,
        ``floor_area_m2``, ``parking_usage_factor_p``, ``usage_category``
        (the resolved category, or ``None`` if P was supplied directly),
        ``usage_category_caveat`` (str, only present for ``"vehicle_depots"``),
        ``option_a_ls``, ``option_b_ls``, ``option_c_ls``, ``design_oa_ls``,
        ``governing_option`` ("a"/"b"/"c"), ``governing_term``, ``clause_ref``.

        If ineligible, a dict with keys: ``eligible`` (False), ``n1``,
        ``floor_area_m2``, ``special_vehicle_population``,
        ``attendant_parking``, ``exceeded_conditions`` (list of str),
        ``note``, ``clause_ref``.

    Raises:
        ValueError: If n1 is negative, floor_area_m2 is non-positive, neither
            ``parking_usage_factor_p`` nor ``usage_category`` is given,
            ``usage_category`` is not a key of ``TABLE_4_1``, or the
            resolved P is not positive.
    """
    if n1 < 0:
        raise ValueError(f"n1 must be non-negative, got {n1}")
    if floor_area_m2 <= 0:
        raise ValueError(f"floor_area_m2 must be positive, got {floor_area_m2}")

    if parking_usage_factor_p is not None:
        resolved_category = None
    elif usage_category is not None:
        if usage_category not in TABLE_4_1:
            valid = ", ".join(sorted(TABLE_4_1))
            raise ValueError(
                f"Unknown usage_category '{usage_category}'. Valid categories: {valid}"
            )
        parking_usage_factor_p = TABLE_4_1[usage_category]
        resolved_category = usage_category
    else:
        raise ValueError(
            "Either parking_usage_factor_p or usage_category must be supplied "
            f"(AS 1668.2-2012 Table 4.1 categories: {', '.join(sorted(TABLE_4_1))})"
        )

    if parking_usage_factor_p <= 0:
        raise ValueError(
            f"parking_usage_factor_p must be positive, got {parking_usage_factor_p}"
        )

    exceeded: list[str] = []
    if n1 > CARPARK_SIMPLE_METHOD_MAX_SPACES:
        exceeded.append(
            f"n1 = {n1} exceeds the {CARPARK_SIMPLE_METHOD_MAX_SPACES}-space limit "
            "for the simple method"
        )
    if special_vehicle_population:
        exceeded.append("car park serves a special vehicle population")
    if attendant_parking:
        exceeded.append("car park uses attendant (valet) parking")

    if exceeded:
        return {
            "eligible": False,
            "n1": n1,
            "floor_area_m2": floor_area_m2,
            "special_vehicle_population": special_vehicle_population,
            "attendant_parking": attendant_parking,
            "exceeded_conditions": exceeded,
            "note": (
                "Out of scope for the AS 1668.2-2012 Cl. 4.4.3 simple method: "
                + "; ".join(exceeded) + ". "
                "Use the detailed (contaminant-generation) method instead "
                "[AS 1668.2-2012 Cl. 4.4.4]."
            ),
            "clause_ref": "AS 1668.2-2012 Cl. 4.4.3 (ineligible -- see Cl. 4.4.4)",
        }

    option_a_ls = CARPARK_SIMPLE_METHOD_PER_SPACE_FACTOR * n1 * parking_usage_factor_p
    option_b_ls = CARPARK_SIMPLE_METHOD_FIXED_MIN_LS
    option_c_ls = CARPARK_SIMPLE_METHOD_PER_AREA_FACTOR * floor_area_m2

    options = {
        "a": (
            option_a_ls,
            f"(a) 400 x n1 x P = 400 x {n1} x {parking_usage_factor_p} "
            f"= {option_a_ls:.0f} L/s",
        ),
        "b": (
            option_b_ls,
            f"(b) fixed minimum = {option_b_ls:.0f} L/s",
        ),
        "c": (
            option_c_ls,
            f"(c) 2.5 x A = 2.5 x {floor_area_m2:.0f} = {option_c_ls:.0f} L/s",
        ),
    }
    governing_option = max(options, key=lambda k: options[k][0])
    design_oa_ls = options[governing_option][0]

    result = {
        "eligible": True,
        "n1": n1,
        "floor_area_m2": floor_area_m2,
        "parking_usage_factor_p": parking_usage_factor_p,
        "usage_category": resolved_category,
        "option_a_ls": round(option_a_ls, 0),
        "option_b_ls": round(option_b_ls, 0),
        "option_c_ls": round(option_c_ls, 0),
        "design_oa_ls": round(design_oa_ls, 0),
        "governing_option": governing_option,
        "governing_term": options[governing_option][1],
        "clause_ref": "AS 1668.2-2012 Cl. 4.4.3",
    }
    if resolved_category == "vehicle_depots":
        result["usage_category_caveat"] = VEHICLE_DEPOT_CAVEAT

    return result


def calculate_multi_zone(zones: list[dict]) -> dict:
    """Calculate outdoor air for a multi-zone ventilation system.

    Each zone dict must contain:
      - ``name`` (str): Zone label for reporting
      - ``space_type`` (str): AS 1668.2 space classification
      - ``floor_area_m2`` (float): Net floor area
      - ``occupants`` (int, optional): If omitted, estimated from Table 2

    Calls :func:`calculate_outdoor_air` for each zone. Zones that use special
    methods (carpark, commercial kitchen) must be handled separately and are
    skipped with a warning in the results.

    Args:
        zones: List of zone specification dicts.

    Returns:
        Dict with keys:
          ``zone_results`` (list of per-zone dicts),
          ``total_oa_ls`` (float),
          ``total_floor_area_m2`` (float),
          ``weighted_oa_per_m2`` (float),
          ``zone_count`` (int),
          ``skipped_zones`` (list of zone names skipped due to special types),
          ``clause_ref`` (str).

    Raises:
        ValueError: If ``zones`` is empty.
    """
    if not zones:
        raise ValueError("zones list must not be empty")

    zone_results: list[dict] = []
    skipped_zones: list[str] = []
    total_oa_ls = 0.0
    total_floor_area_m2 = 0.0

    for zone in zones:
        name = zone.get("name", "Unnamed zone")
        space_type = zone["space_type"]
        floor_area_m2 = float(zone["floor_area_m2"])
        occupants = zone.get("occupants", None)

        # Skip special-method zones gracefully
        rate_info = VENTILATION_RATES.get(space_type)
        if rate_info and rate_info.special:
            skipped_zones.append(
                f"{name} ({space_type}) -- requires dedicated calculation method"
            )
            continue

        try:
            result = calculate_outdoor_air(space_type, floor_area_m2, occupants)
        except ValueError as exc:
            skipped_zones.append(f"{name} -- {exc}")
            continue

        result["zone_name"] = name
        zone_results.append(result)

        total_oa_ls += result["design_oa_ls"]
        total_floor_area_m2 += floor_area_m2

    weighted_oa_per_m2 = (
        total_oa_ls / total_floor_area_m2 if total_floor_area_m2 > 0 else 0.0
    )

    return {
        "zone_results": zone_results,
        "total_oa_ls": round(total_oa_ls, 1),
        "total_floor_area_m2": round(total_floor_area_m2, 1),
        "weighted_oa_per_m2": round(weighted_oa_per_m2, 3),
        "zone_count": len(zone_results),
        "skipped_zones": skipped_zones,
        "clause_ref": "AS 1668.2 Table 2, Cl. 4.3",
    }


def supply_air_quantity(
    outdoor_air_ls: float,
    recirculation_fraction: float = 0.0,
) -> dict:
    """Calculate total supply air given outdoor air and recirculation fraction.

    Supply air = OA / (1 - recirculation_fraction)

    A recirculation fraction of 0.0 means 100% OA (no recirculation).
    A fraction of 0.5 means 50% of supply air is recirculated return air.
    Maximum allowed recirculation is 0.9 (90%) per good engineering practice;
    values >= 1.0 are physically impossible.

    Note: Recirculation is not permitted in spaces with high contaminant loads
    (commercial kitchens, laboratories, hospital isolation rooms) per AS 1668.2.

    Args:
        outdoor_air_ls: Required outdoor air flow rate in L/s.
        recirculation_fraction: Fraction of supply air that is recirculated
                                (0.0 = 100% OA; must be in range [0.0, 0.9]).

    Returns:
        Dict with keys: ``oa_ls``, ``recirculation_fraction``,
        ``supply_air_ls``, ``recirculated_ls``, ``note``.

    Raises:
        ValueError: If outdoor_air_ls <= 0 or recirculation_fraction is
                    outside [0.0, 0.9].
    """
    if outdoor_air_ls <= 0:
        raise ValueError(f"outdoor_air_ls must be positive, got {outdoor_air_ls}")
    if not (0.0 <= recirculation_fraction <= 0.9):
        raise ValueError(
            f"recirculation_fraction must be in range [0.0, 0.9], "
            f"got {recirculation_fraction}"
        )

    supply_air_ls = outdoor_air_ls / (1.0 - recirculation_fraction)
    recirculated_ls = supply_air_ls - outdoor_air_ls
    oa_pct = (1.0 - recirculation_fraction) * 100.0

    note = (
        f"Supply air = {supply_air_ls:.1f} L/s "
        f"({oa_pct:.0f}% OA = {outdoor_air_ls:.1f} L/s, "
        f"{recirculation_fraction * 100:.0f}% recirculated = {recirculated_ls:.1f} L/s). "
        "Recirculation is not permitted in kitchens, labs, or isolation rooms."
    )

    return {
        "oa_ls": round(outdoor_air_ls, 1),
        "recirculation_fraction": recirculation_fraction,
        "supply_air_ls": round(supply_air_ls, 1),
        "recirculated_ls": round(recirculated_ls, 1),
        "oa_percentage": round(oa_pct, 1),
        "note": note,
    }


# ── Formatted output ──────────────────────────────────────────────────────────

def format_ventilation_result(result: dict) -> str:
    """Format any ventilation result dict as a professional calculation note.

    Detects result type from its keys and delegates to the appropriate
    sub-formatter. Supported result types: single-zone OA, carpark, multi-zone.

    Args:
        result: Output of ``calculate_outdoor_air``, ``calculate_carpark_ventilation``,
                or ``calculate_multi_zone``.

    Returns:
        A multi-line string structured as a professional calculation note.
    """
    if "zone_results" in result:
        return _format_multi_zone(result)
    if "n1" in result:
        return _format_carpark(result)
    return _format_single_zone(result)


def _format_single_zone(r: dict) -> str:
    label = r["space_type"].replace("_", " ").title()
    lines: list[str] = [
        "## Mechanical Ventilation -- Outdoor Air Calculation",
        f"### Space: {label}  [{r['clause_ref']}]",
        "",
        f"  Floor area:          {r['floor_area_m2']:.0f} m2",
        f"  Occupants:           {r['occupants']} persons  ({r['occupant_source']})",
        f"  Rate (person-based): {r['rate_per_person_ls']} L/s/person",
        f"  Rate (area-based):   {r['rate_per_m2_ls']} L/s/m2",
        "",
        "### Working  [AS 1668.2 Cl. 4.3]",
        f"  Occupant-based OA = {r['rate_per_person_ls']} x {r['occupants']} "
        f"= {r['occupant_oa_ls']:.1f} L/s",
        f"  Area-based OA     = {r['rate_per_m2_ls']} x {r['floor_area_m2']:.0f} "
        f"= {r['area_oa_ls']:.1f} L/s",
        f"  Design OA         = max({r['occupant_oa_ls']:.1f}, {r['area_oa_ls']:.1f}) "
        f"= **{r['design_oa_ls']:.1f} L/s**  ({r['governing_criterion']} governs)",
        "",
    ]

    if r.get("high_density_warning"):
        lines += [f"  {r['high_density_warning']}", ""]

    lines += [
        "### Compliance Statement",
        f"  Design OA of {r['design_oa_ls']:.1f} L/s satisfies AS 1668.2 Table 2 "
        f"minimum requirements for {label} [Cl. 4.3].",
    ]
    return "\n".join(lines)


def _format_carpark(r: dict) -> str:
    if not r.get("eligible", True):
        lines: list[str] = [
            "## Mechanical Ventilation -- Carpark",
            f"### {r['clause_ref']}",
            "",
            f"  Car spaces (n1):           {r['n1']}",
            f"  Floor area:                {r['floor_area_m2']:.0f} m2",
            f"  Special vehicle population: {r['special_vehicle_population']}",
            f"  Attendant parking:          {r['attendant_parking']}",
            "",
            "### OUT OF SCOPE for the Cl. 4.4.3 simple method",
        ]
        for cond in r["exceeded_conditions"]:
            lines.append(f"  - {cond}")
        lines += [
            "",
            f"  {r['note']}",
        ]
        return "\n".join(lines)

    category = r.get("usage_category")
    category_s = (
        f" ({category.replace('_', ' ')} category)" if category else " (user-supplied)"
    )
    lines = [
        "## Mechanical Ventilation -- Carpark",
        f"### Method: AS 1668.2-2012 Cl. 4.4.3 simple method  [{r['clause_ref']}]",
        "",
        f"  Car spaces (n1):           {r['n1']}",
        f"  Floor area (A):            {r['floor_area_m2']:.0f} m2",
        f"  Parking usage factor (P):  {r['parking_usage_factor_p']}{category_s} "
        "[AS 1668.2-2012 Table 4.1]",
        "",
    ]
    if r.get("usage_category_caveat"):
        lines += [f"  CAVEAT: {r['usage_category_caveat']}", ""]
    lines += [
        "### Working  [AS 1668.2-2012 Cl. 4.4.3]",
        f"  (a) 400 x n1 x P = 400 x {r['n1']} x {r['parking_usage_factor_p']} "
        f"= {r['option_a_ls']:.0f} L/s",
        f"  (b) fixed minimum                = {r['option_b_ls']:.0f} L/s",
        f"  (c) 2.5 x A = 2.5 x {r['floor_area_m2']:.0f} "
        f"= {r['option_c_ls']:.0f} L/s",
        "",
        f"  Design airflow = greatest of (a), (b), (c) = **{r['design_oa_ls']:.0f} L/s**",
        f"  Governing term: {r['governing_term']}",
        "",
        "### Compliance Statement",
        f"  Minimum supply/exhaust of {r['design_oa_ls']:.0f} L/s required "
        f"[AS 1668.2-2012 Cl. 4.4.3]. Eligible for the simple method: "
        "n1 <= 40, no special vehicle population, no attendant parking.",
    ]
    return "\n".join(lines)


def _format_multi_zone(r: dict) -> str:
    lines: list[str] = [
        "## Mechanical Ventilation -- Multi-Zone Outdoor Air Schedule",
        f"### AS 1668.2 Table 2 / Cl. 4.3 | {r['zone_count']} zones",
        "",
        f"{'Zone':<28} {'Type':<22} {'Area m2':>8}  {'Persons':>8}  {'OA L/s':>8}  {'Criterion':<16}",
        "-" * 96,
    ]

    for z in r["zone_results"]:
        label = z["space_type"].replace("_", " ").title()
        lines.append(
            f"{z.get('zone_name', ''):<28} {label:<22} "
            f"{z['floor_area_m2']:>8.0f}  {z['occupants']:>8}  "
            f"{z['design_oa_ls']:>8.1f}  {z['governing_criterion']:<16}"
        )

    lines += [
        "-" * 96,
        f"{'TOTAL':<28} {'':<22} "
        f"{r['total_floor_area_m2']:>8.0f}  {'':>8}  {r['total_oa_ls']:>8.1f}",
        "",
        f"  Weighted average OA intensity: {r['weighted_oa_per_m2']:.3f} L/s/m2",
        "",
    ]

    if r["skipped_zones"]:
        lines.append("  Zones excluded from totals (require separate calculation):")
        for skip in r["skipped_zones"]:
            lines.append(f"    - {skip}")
        lines.append("")

    lines += [
        "### Compliance Statement",
        f"  Total design outdoor air = {r['total_oa_ls']:.1f} L/s across "
        f"{r['zone_count']} zones. Each zone satisfies AS 1668.2 Table 2 "
        "minimum rates [Cl. 4.3].",
    ]
    return "\n".join(lines)


# ── Worked example ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 60)
    print("Meridian -- Mechanical Ventilation Worked Example")
    print("AS 1668.2 Outdoor Air Calculation")
    print("=" * 60)

    zones = [
        {"name": "Open Plan Office",  "space_type": "office_open_plan", "floor_area_m2": 800},
        {"name": "Meeting Room",      "space_type": "meeting_room",      "floor_area_m2":  60},
        {"name": "Reception",         "space_type": "reception",         "floor_area_m2":  40},
    ]

    print("\n--- Multi-Zone OA Schedule ---\n")
    multi = calculate_multi_zone(zones)
    print(format_ventilation_result(multi))

    print("\n--- Individual Zone Detail ---")
    for z in multi["zone_results"]:
        print()
        print(format_ventilation_result(z))

    print("\n--- Supply Air with 30% Recirculation ---\n")
    supply = supply_air_quantity(multi["total_oa_ls"], recirculation_fraction=0.3)
    print(f"  OA required:     {supply['oa_ls']:.1f} L/s")
    print(f"  Supply air:      {supply['supply_air_ls']:.1f} L/s")
    print(f"  Recirculated:    {supply['recirculated_ls']:.1f} L/s")
    print(f"  Note: {supply['note']}")

    print("\n--- Carpark (eligible: 35 spaces, 900 m2, P=0.25 user-supplied) ---\n")
    cp = calculate_carpark_ventilation(
        n1=35, floor_area_m2=900, parking_usage_factor_p=0.25
    )
    print(format_ventilation_result(cp))

    print("\n--- Carpark (eligible: 20 spaces, 500 m2, usage_category='commercial') ---\n")
    cp_category = calculate_carpark_ventilation(
        n1=20, floor_area_m2=500, usage_category="commercial"
    )
    print(format_ventilation_result(cp_category))

    print("\n--- Carpark (eligible: 10 spaces, 300 m2, usage_category='vehicle_depots') ---\n")
    cp_depot = calculate_carpark_ventilation(
        n1=10, floor_area_m2=300, usage_category="vehicle_depots"
    )
    print(format_ventilation_result(cp_depot))

    print("\n--- Carpark (ineligible: 45 spaces) ---\n")
    cp_ineligible = calculate_carpark_ventilation(
        n1=45, floor_area_m2=900, parking_usage_factor_p=0.25
    )
    print(format_ventilation_result(cp_ineligible))
