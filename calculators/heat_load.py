"""
Heat Load Estimation Calculator
Extracted from Cheetah heat load calculation engine.
All Streamlit UI code removed — calculation logic only.
Integrated into Meridian Engineering AI Platform.

Method: AIRAH DA09 / ASHRAE Fundamentals 2017
All loads in kW, temperatures in °C, areas in m², flows in L/s.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------------------
# Physical constants
# ---------------------------------------------------------------------------

RHO_AIR = 1.2       # kg/m³ — air density
CP_AIR = 1.005      # kJ/kg·K — specific heat of air
L_WATER = 2450      # kJ/kg — latent heat of water vaporisation
CHW_DELTA_T = 6.0   # K — chilled water temperature rise

DEFAULT_BF = 0.15            # Bypass factor
DEFAULT_OFF_COIL_TEMP = 12.0 # °C
MIN_LEAVING_COIL_TEMP = 10.0 # °C

# ---------------------------------------------------------------------------
# Embedded reference data
# ---------------------------------------------------------------------------

# Activity types from AIRAH Technical Handbook
ACTIVITY_TYPES: dict[str, dict] = {
    "seated_rest_day":          {"label": "Seated at rest – day (theatre, cinema matinee)",        "sensible_w": 65,  "latent_w": 30},
    "seated_rest_night":        {"label": "Seated at rest – night (theatre, cinema evening)",       "sensible_w": 70,  "latent_w": 35},
    "seated_very_light":        {"label": "Seated, very light work (offices, hotels, apartments)",  "sensible_w": 70,  "latent_w": 45},
    "moderately_active_office": {"label": "Moderately active office work",                          "sensible_w": 75,  "latent_w": 55},
    "standing_light_walking":   {"label": "Standing, light work / walking (retail)",                "sensible_w": 75,  "latent_w": 55},
    "walking_standing_bank":    {"label": "Walking, standing (bank, chemist)",                      "sensible_w": 75,  "latent_w": 70},
    "sedentary_work":           {"label": "Sedentary work (school, university)",                    "sensible_w": 70,  "latent_w": 45},
    "light_bench_work":         {"label": "Light bench work (factory)",                             "sensible_w": 75,  "latent_w": 75},
    "light_machine_work":       {"label": "Light machine work (factory)",                           "sensible_w": 80,  "latent_w":  0},
    "dancing":                  {"label": "Dancing (dance hall)",                                   "sensible_w": 90,  "latent_w": 160},
    "walking_3kmh":             {"label": "Walking 3 km/h (factory / slow)",                       "sensible_w": 110, "latent_w": 140},
    "bowling":                  {"label": "Bowling",                                                "sensible_w": 170, "latent_w": 150},
    "walking_5kmh":             {"label": "Walking 5 km/h",                                        "sensible_w": 110, "latent_w": 185},
    "heavy_work":               {"label": "Heavy work (factory)",                                   "sensible_w": 170, "latent_w": 255},
    "athletics":                {"label": "Athletics / gymnasium",                                  "sensible_w": 210, "latent_w": 315},
}

# Solar gains (W/m²) for Brisbane — only fully-populated city in current data.
# Source: AIRAH Technical Handbook / Cheetah solar_gains.json.
SOLAR_GAINS_BRISBANE: dict[str, float] = {
    "N": 270.0, "NE": 370.0, "E": 430.0, "SE": 380.0,
    "S": 120.0, "SW": 380.0, "W": 430.0, "NW": 370.0,
}

ORIENTATIONS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

# Default Brisbane design conditions (AIRAH DA09 / BOM 1% values)
DEFAULT_SUMMER_DB            = 32.0
DEFAULT_SUMMER_WB            = 25.5
DEFAULT_SUMMER_HUMIDITY_RATIO = 0.01794   # kg/kg
DEFAULT_SUMMER_ENTHALPY      = 78.13      # kJ/kg
DEFAULT_WINTER_DB            = 7.0
DEFAULT_WINTER_HUMIDITY_RATIO = 0.00309   # kg/kg
DEFAULT_WINTER_ENTHALPY      = 14.83      # kJ/kg
DEFAULT_INTERNAL_SETPOINT    = 23.0
DEFAULT_INTERNAL_HUMIDITY_RATIO = 0.0087  # kg/kg at 23°C / 50% RH

# ---------------------------------------------------------------------------
# Psychrometric functions (ASHRAE Fundamentals 2017, Chapter 1)
# ---------------------------------------------------------------------------

# Saturation pressure coefficients — over liquid water (0–200 °C, Eq. 6)
_C8  = -5.8002206e+03
_C9  =  1.3914993
_C10 = -4.8640239e-02
_C11 =  4.1764768e-05
_C12 = -1.4452093e-08
_C13 =  6.5459673

# Over ice (-60–0 °C, Eq. 5)
_C1 = -5.6745359e+03
_C2 =  6.3925247
_C3 = -9.677843e-03
_C4 =  6.2215701e-07
_C5 =  2.0747825e-09
_C6 = -9.484024e-13
_C7 =  4.1635019

P_ATM_DEFAULT = 101.325  # kPa


def saturation_pressure(T_celsius: float) -> float:
    """Saturation vapour pressure (kPa) at T_celsius. ASHRAE 2017 Ch.1 Eq.5/6."""
    T_K = T_celsius + 273.15
    if T_celsius >= 0.0:
        ln_pws = (_C8/T_K + _C9 + _C10*T_K + _C11*T_K**2
                  + _C12*T_K**3 + _C13*math.log(T_K))
    else:
        ln_pws = (_C1/T_K + _C2 + _C3*T_K + _C4*T_K**2
                  + _C5*T_K**3 + _C6*T_K**4 + _C7*math.log(T_K))
    return math.exp(ln_pws) / 1000.0


def humidity_ratio_from_rh(
    T_celsius: float, rh: float, P_atm: float = P_ATM_DEFAULT
) -> float:
    """Humidity ratio (kg/kg) from dry bulb and relative humidity (0–1)."""
    pws = saturation_pressure(T_celsius)
    pw = rh * pws
    return 0.62198 * pw / (P_atm - pw)


def humidity_ratio_from_wb(
    db: float, wb: float, P_atm: float = P_ATM_DEFAULT
) -> float:
    """Humidity ratio from dry bulb and wet bulb (°C). ASHRAE Fundamentals 2017 Ch.1.

    Uses the adiabatic-saturation approximation (Sprung psychrometer formula):
        omega = ((2501 - 2.381·wb)·omega_s - 1.006·(db - wb))
                / (2501 + 1.805·db - 4.186·wb)
    """
    pws_wb = saturation_pressure(wb)
    omega_s = 0.62198 * pws_wb / (P_atm - pws_wb)
    return (
        (2501.0 - 2.381 * wb) * omega_s - 1.006 * (db - wb)
    ) / (2501.0 + 1.805 * db - 4.186 * wb)


def enthalpy_moist_air(T_celsius: float, omega: float) -> float:
    """Specific enthalpy of moist air (kJ/kg dry air). ASHRAE 2017 Ch.1 Eq.32."""
    return 1.006 * T_celsius + omega * (2501.0 + 1.86 * T_celsius)


# ---------------------------------------------------------------------------
# Individual heat load calculation functions
# (Ported verbatim from Cheetah calculations/heat_loads.py)
# ---------------------------------------------------------------------------

def calc_glazing_area(glazing_length: float, glazing_height: float) -> float:
    """Glazing area (m²). Formula: A = length × height."""
    return glazing_length * glazing_height


def calc_solar_gain(
    glazing_area: float,
    solar_w_m2: float,
    shgc: float,
    summer_db: float,
    internal_setpoint: float,
    u_window: float,
) -> float:
    """Solar heat gain + conduction through glazing (kW). AIRAH Technical Handbook."""
    return (
        solar_w_m2 * glazing_area * shgc / 1000.0
        + glazing_area * u_window * (summer_db - internal_setpoint) / 1000.0
    )


def calc_glazing_heat_loss(
    glazing_area: float, u_window: float, internal_setpoint: float, winter_db: float
) -> float:
    """Conduction heat loss through glazing in winter (kW)."""
    return u_window * glazing_area * (internal_setpoint - winter_db) / 1000.0


def calc_wall_heat_gain(
    wall_area: float, u_wall: float, delta_T_summer: float
) -> float:
    """Conduction heat gain through external walls in summer (kW)."""
    return u_wall * wall_area * delta_T_summer / 1000.0


def calc_wall_heat_loss(
    wall_area: float, u_wall: float, delta_T_winter: float
) -> float:
    """Conduction heat loss through external walls in winter (kW)."""
    return u_wall * wall_area * delta_T_winter / 1000.0


def calc_roof_heat_gain(
    roof_area: float, u_roof: float, delta_T_summer: float
) -> float:
    """Conduction heat gain through roof in summer (kW). u_roof = downward U-value."""
    return u_roof * roof_area * delta_T_summer / 1000.0


def calc_roof_heat_loss(
    roof_area: float, u_roof: float, delta_T_winter: float
) -> float:
    """Conduction heat loss through roof in winter (kW). u_roof = upward U-value."""
    return u_roof * roof_area * delta_T_winter / 1000.0


def calc_infiltration(
    conditioned_volume: float,
    ach: float,
    delta_T_summer: float,
    delta_T_winter: float,
    delta_omega_summer: float,
) -> dict[str, float]:
    """Infiltration sensible gain, latent gain, and heat loss (kW).

    q_inf = ACH × V / 3600 [m³/s]
    sensible_gain = ρ × Cp × q_inf × ΔT_summer
    latent_gain   = 0.8 × ACH × V × Δω_summer   (simplified latent formula)
    heat_loss     = ρ × Cp × q_inf × ΔT_winter
    """
    q_inf = ach * conditioned_volume / 3600.0
    return {
        "sensible_gain": RHO_AIR * CP_AIR * q_inf * delta_T_summer,
        "latent_gain":   0.8 * ach * conditioned_volume * delta_omega_summer,
        "heat_loss":     RHO_AIR * CP_AIR * q_inf * delta_T_winter,
    }


def calc_occupant_gains(
    n_people: float, sensible_w: float, latent_w: float
) -> dict[str, float]:
    """Occupant sensible and latent heat gains (kW)."""
    return {
        "sensible_gain": n_people * sensible_w / 1000.0,
        "latent_gain":   n_people * latent_w   / 1000.0,
    }


def calc_equipment_gain(n_people: float, equipment_w_per_person: float) -> float:
    """Equipment heat gain (kW). Formula: n_people × W/person / 1000."""
    return n_people * equipment_w_per_person / 1000.0


def calc_lighting_gain(area: float, lighting_w_m2: float) -> float:
    """Lighting heat gain (kW). Formula: W/m² × floor_area / 1000."""
    return area * lighting_w_m2 / 1000.0


def calc_outside_air_loads(
    q_oa_ls: float,
    h_outside: float,
    h_inside: float,
    omega_outside: float,
    omega_inside: float,
    summer_db: float,
    internal_setpoint: float,
) -> dict[str, float]:
    """Outside air sensible, latent, and total loads (kW). AIRAH DA09."""
    q_oa_m3s = q_oa_ls / 1000.0
    total    = RHO_AIR * q_oa_m3s * (h_outside - h_inside)
    sensible = RHO_AIR * CP_AIR * q_oa_m3s * (summer_db - internal_setpoint)
    latent   = total - sensible
    return {"total": total, "sensible": sensible, "latent": latent}


def calc_supply_air_flow(rsh_kw: float, T_room: float, T_off_coil: float) -> float:
    """Supply air flow (L/s). Formula: RSH / (1.2 × 1.005 × ΔT) × 1000."""
    dT = T_room - T_off_coil
    if dT <= 0:
        return 0.0
    return (rsh_kw / (1.2 * 1.005 * dT)) * 1000.0


# ---------------------------------------------------------------------------
# Master calculation function
# ---------------------------------------------------------------------------

def calculate_heat_load(
    # ── Design conditions ──────────────────────────────────────────────────────
    summer_db: float = DEFAULT_SUMMER_DB,
    summer_humidity_ratio: float = DEFAULT_SUMMER_HUMIDITY_RATIO,
    summer_enthalpy: float = DEFAULT_SUMMER_ENTHALPY,
    winter_db: float = DEFAULT_WINTER_DB,
    winter_humidity_ratio: float = DEFAULT_WINTER_HUMIDITY_RATIO,
    internal_setpoint: float = DEFAULT_INTERNAL_SETPOINT,
    internal_humidity_ratio: float = DEFAULT_INTERNAL_HUMIDITY_RATIO,
    # ── Room geometry ───────────────────────────────────────────────────────────
    area: float = 50.0,
    height: float = 3.0,
    # ── Occupancy ───────────────────────────────────────────────────────────────
    n_people: float = 5.0,
    activity_type: str = "moderately_active_office",
    fresh_air_per_person: float = 10.0,
    # ── Glazing (single face) ───────────────────────────────────────────────────
    orientation: str = "N",
    glazing_area: float = 0.0,
    u_window: float = 6.0,
    shgc: float = 0.6,
    solar_w_m2: Optional[float] = None,
    # ── External walls ──────────────────────────────────────────────────────────
    net_wall_area: float = 0.0,
    u_wall: float = 0.8,
    # ── Roof ────────────────────────────────────────────────────────────────────
    roof_area: float = 0.0,
    u_roof_down: float = 0.5,
    u_roof_up: float = 0.5,
    # ── Internal loads ──────────────────────────────────────────────────────────
    ach: float = 0.5,
    equipment_w_per_person: float = 120.0,
    lighting_w_m2: float = 10.0,
    # ── System parameters ───────────────────────────────────────────────────────
    t_off_coil: float = DEFAULT_OFF_COIL_TEMP,
    bypass_factor: float = DEFAULT_BF,
    # ── Location solar override ──────────────────────────────────────────────────
    solar_gains_dict: Optional[dict] = None,
    # ── Occupancy W/person overrides (UI layer — supersede ACTIVITY_TYPES lookup) ─
    occupant_sensible_w_override: Optional[float] = None,
    occupant_latent_w_override: Optional[float] = None,
) -> dict:
    """Single-room heat load calculation following AIRAH DA09.

    Returns a comprehensive result dict with all components, totals, supply air
    flow, outside air loads, methodology note, warnings, and echoed inputs.

    clause_ref: AIRAH DA09 Section 9 / ASHRAE Fundamentals 2017 Ch.1
    """
    warnings: list[str] = []

    # --- Validate inputs ---
    if area <= 0:
        raise ValueError("Room area must be greater than 0 m².")
    if height <= 0:
        raise ValueError("Room height must be greater than 0 m.")

    # --- Resolve activity type ---
    if activity_type in ACTIVITY_TYPES:
        act = ACTIVITY_TYPES[activity_type]
        occupant_sensible_w = float(act["sensible_w"])
        occupant_latent_w   = float(act["latent_w"])
        activity_label      = act["label"]
        if activity_type == "light_machine_work":
            warnings.append(
                "Latent heat not in AIRAH source table for 'light machine work' — 0 W/person assumed."
            )
    else:
        occupant_sensible_w = 75.0
        occupant_latent_w   = 55.0
        activity_label      = activity_type

    # Apply UI-layer overrides when provided (supersede ACTIVITY_TYPES values)
    if occupant_sensible_w_override is not None:
        occupant_sensible_w = float(occupant_sensible_w_override)
    if occupant_latent_w_override is not None:
        occupant_latent_w = float(occupant_latent_w_override)

    # --- Resolve solar irradiance ---
    if solar_w_m2 is None:
        _solar_table = solar_gains_dict if solar_gains_dict is not None else SOLAR_GAINS_BRISBANE
        solar_w_m2 = _solar_table.get(orientation, 0.0)
        if solar_w_m2 == 0.0 and orientation in ORIENTATIONS:
            warnings.append(
                f"No solar gain data for orientation '{orientation}' in current dataset."
            )

    # --- Derived temperature deltas ---
    dT_summer = summer_db - internal_setpoint
    dT_winter = internal_setpoint - winter_db
    delta_omega = max(0.0, summer_humidity_ratio - internal_humidity_ratio)
    volume = area * height

    # Sanity checks
    if dT_summer <= 0:
        warnings.append(
            f"Summer DB ({summer_db}°C) ≤ internal setpoint ({internal_setpoint}°C) — "
            "cooling loads will be zero or negative. Check design conditions."
        )
    if dT_winter <= 0:
        warnings.append(
            f"Winter DB ({winter_db}°C) ≥ internal setpoint ({internal_setpoint}°C) — "
            "heating loads will be zero or negative. Check design conditions."
        )

    # --- Glazing ---
    solar_gain = calc_solar_gain(glazing_area, solar_w_m2, shgc,
                                 summer_db, internal_setpoint, u_window)
    glazing_loss = calc_glazing_heat_loss(glazing_area, u_window,
                                          internal_setpoint, winter_db)

    # --- Walls ---
    wall_gain = calc_wall_heat_gain(net_wall_area, u_wall, dT_summer)
    wall_loss = calc_wall_heat_loss(net_wall_area, u_wall, dT_winter)

    # --- Roof ---
    roof_gain = calc_roof_heat_gain(roof_area, u_roof_down, dT_summer)
    roof_loss = calc_roof_heat_loss(roof_area, u_roof_up, dT_winter)

    # --- Infiltration ---
    inf = calc_infiltration(volume, ach, dT_summer, dT_winter, delta_omega)

    # --- Occupants ---
    occ = calc_occupant_gains(n_people, occupant_sensible_w, occupant_latent_w)

    # --- Equipment & lighting ---
    equip   = calc_equipment_gain(n_people, equipment_w_per_person)
    lighting = calc_lighting_gain(area, lighting_w_m2)

    # --- Room sensible / latent / total ---
    rsh = (solar_gain + wall_gain + roof_gain
           + inf["sensible_gain"] + occ["sensible_gain"] + equip + lighting)
    rlh = inf["latent_gain"] + occ["latent_gain"]
    total_heat = rsh + rlh
    heat_loss  = glazing_loss + wall_loss + roof_loss + inf["heat_loss"]
    rshf = rsh / total_heat if total_heat > 0.0 else 1.0

    # --- Outside air loads (plant sizing — not added to RSH/RLH) ---
    q_oa_ls  = n_people * fresh_air_per_person
    h_inside = enthalpy_moist_air(internal_setpoint, internal_humidity_ratio)
    oa = calc_outside_air_loads(
        q_oa_ls, summer_enthalpy, h_inside,
        summer_humidity_ratio, internal_humidity_ratio,
        summer_db, internal_setpoint,
    )

    # --- Supply air flow ---
    supply_flow = calc_supply_air_flow(rsh, internal_setpoint, t_off_coil)

    # --- CHW flow (plant sizing, all rooms) ---
    chw_flow = total_heat / (4.18 * CHW_DELTA_T)

    # --- Density W/m² sanity check ---
    w_per_m2 = (total_heat * 1000.0 / area) if area > 0 else 0.0
    if w_per_m2 > 0 and not (60 <= w_per_m2 <= 200):
        warnings.append(
            f"Total load density {w_per_m2:.0f} W/m² is outside the typical commercial "
            "range of 60–200 W/m². Review inputs."
        )

    return {
        # Primary results
        "room_sensible_heat_kW":  round(rsh, 3),
        "room_latent_heat_kW":    round(rlh, 3),
        "room_total_heat_kW":     round(total_heat, 3),
        "room_heat_loss_kW":      round(heat_loss, 3),
        "rshf":                   round(rshf, 3),
        "supply_air_flow_Ls":     round(supply_flow, 1),
        "outside_air_Ls":         round(q_oa_ls, 1),
        "load_density_W_m2":      round(w_per_m2, 1),
        "chw_flow_Ls":            round(chw_flow, 3),
        # Component breakdown
        "intermediates": {
            "solar_and_glazing_gain_kW":     round(solar_gain, 3),
            "glazing_heat_loss_kW":          round(glazing_loss, 3),
            "wall_heat_gain_kW":             round(wall_gain, 3),
            "wall_heat_loss_kW":             round(wall_loss, 3),
            "roof_heat_gain_kW":             round(roof_gain, 3),
            "roof_heat_loss_kW":             round(roof_loss, 3),
            "infiltration_sensible_gain_kW": round(inf["sensible_gain"], 3),
            "infiltration_latent_gain_kW":   round(inf["latent_gain"], 3),
            "infiltration_heat_loss_kW":     round(inf["heat_loss"], 3),
            "occupant_sensible_gain_kW":     round(occ["sensible_gain"], 3),
            "occupant_latent_gain_kW":       round(occ["latent_gain"], 3),
            "equipment_gain_kW":             round(equip, 3),
            "lighting_gain_kW":              round(lighting, 3),
            "oa_total_load_kW":              round(oa["total"], 3),
            "oa_sensible_load_kW":           round(oa["sensible"], 3),
            "oa_latent_load_kW":             round(oa["latent"], 3),
            "conditioned_volume_m3":         round(volume, 1),
            "delta_T_summer_K":              round(dT_summer, 1),
            "delta_T_winter_K":              round(dT_winter, 1),
            "activity_type":                 activity_label,
            "occupant_sensible_W_person":    occupant_sensible_w,
            "occupant_latent_W_person":      occupant_latent_w,
        },
        "inputs": {
            "area_m2":                  area,
            "height_m":                 height,
            "n_people":                 n_people,
            "activity_type":            activity_label,
            "fresh_air_L_s_person":     fresh_air_per_person,
            "orientation":              orientation,
            "glazing_area_m2":          glazing_area,
            "u_window_W_m2K":           u_window,
            "shgc":                     shgc,
            "solar_irradiance_W_m2":    solar_w_m2,
            "net_wall_area_m2":         net_wall_area,
            "u_wall_W_m2K":             u_wall,
            "roof_area_m2":             roof_area,
            "u_roof_down_W_m2K":        u_roof_down,
            "u_roof_up_W_m2K":          u_roof_up,
            "ach":                      ach,
            "equipment_W_person":       equipment_w_per_person,
            "lighting_W_m2":            lighting_w_m2,
            "t_off_coil_C":             t_off_coil,
            "bypass_factor":            bypass_factor,
            "summer_DB_C":              summer_db,
            "winter_DB_C":              winter_db,
            "internal_setpoint_C":      internal_setpoint,
        },
        "methodology_note": (
            "AIRAH DA09 Section 9 / ASHRAE Fundamentals 2017 Ch.1. "
            "Solar gain includes conduction through glazing. "
            "Outside air loads computed separately — not included in RSH/RLH."
        ),
        "clause_ref": "AIRAH DA09 Cl. 9 / ASHRAE Fundamentals 2017",
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Output formatter
# ---------------------------------------------------------------------------

def format_result(result: dict) -> str:
    """Format calculate_heat_load result as a plain-text calculation note."""
    lines = [
        "Heat Load Estimation — Calculation Result",
        "=" * 52,
    ]

    inputs = result.get("inputs", {})
    if inputs:
        lines.append("INPUTS:")
        for k, v in inputs.items():
            lines.append(f"  {k}: {v}")
        lines.append("")

    lines.append("RESULTS:")
    skip = {"inputs", "methodology_note", "warnings", "intermediates", "clause_ref"}
    for k, v in result.items():
        if k not in skip:
            lines.append(f"  {k}: {v}")

    intermediates = result.get("intermediates", {})
    if intermediates:
        lines.append("")
        lines.append("COMPONENT BREAKDOWN:")
        for k, v in intermediates.items():
            lines.append(f"  {k}: {v}")

    note = result.get("methodology_note", "")
    if note:
        lines.append(f"\nMETHODOLOGY: {note}")

    ref = result.get("clause_ref", "")
    if ref:
        lines.append(f"REFERENCE:   {ref}")

    warnings = result.get("warnings", [])
    if warnings:
        lines.append("")
        lines.append("WARNINGS:")
        for w in warnings:
            lines.append(f"  ⚠ {w}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# __main__ — worked example using Brisbane defaults, Class 5 office
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    result = calculate_heat_load(
        # Brisbane design conditions (defaults)
        summer_db=32.0,
        summer_humidity_ratio=0.01794,
        summer_enthalpy=78.13,
        winter_db=7.0,
        winter_humidity_ratio=0.00309,
        internal_setpoint=23.0,
        internal_humidity_ratio=0.0087,
        # Room: 10 × 8 m open plan office, 3 m high
        area=80.0,
        height=3.0,
        # Occupancy: 8 people, moderately active office
        n_people=8,
        activity_type="moderately_active_office",
        fresh_air_per_person=10.0,
        # East-facing glazing: 6 m wide × 2.4 m high, double glass, SHGC 0.4
        orientation="E",
        glazing_area=14.4,
        u_window=3.21,
        shgc=0.4,
        # External east wall: 8 m wide × 3 m high, cavity brick
        net_wall_area=max(0.0, 8.0 * 3.0 - 14.4),
        u_wall=1.6,
        # Roof: full floor area, metal deck insulated
        roof_area=80.0,
        u_roof_down=0.5,
        u_roof_up=0.5,
        # Internal loads
        ach=0.5,
        equipment_w_per_person=120.0,
        lighting_w_m2=10.0,
        # System
        t_off_coil=12.0,
        bypass_factor=0.15,
    )
    print(format_result(result))
