"""
utils.py
========
General utility helpers for the HVAC psychrometric application.

Includes:
  - Unit conversion functions
  - Numerical clamping and guard helpers
  - Formatting helpers for the GUI output panel
"""

from __future__ import annotations
from typing import Union


# ===========================================================================
# Unit conversions
# ===========================================================================

def ls_to_m3s(flow_ls: float) -> float:
    """Convert airflow from L/s to m³/s."""
    return flow_ls / 1000.0


def m3s_to_ls(flow_m3s: float) -> float:
    """Convert airflow from m³/s to L/s."""
    return flow_m3s * 1000.0


def w_to_kw(watts: float) -> float:
    """Convert power from W to kW."""
    return watts / 1000.0


def kw_to_w(kilowatts: float) -> float:
    """Convert power from kW to W."""
    return kilowatts * 1000.0


def kg_per_kg_to_g_per_kg(w: float) -> float:
    """Convert humidity ratio from kg/kg to g/kg."""
    return w * 1000.0


def celsius_to_kelvin(t_c: float) -> float:
    """Convert temperature from °C to K."""
    return t_c + 273.15


def kelvin_to_celsius(t_k: float) -> float:
    """Convert temperature from K to °C."""
    return t_k - 273.15


# ===========================================================================
# Numerical guards
# ===========================================================================

def clamp(value: float, lo: float, hi: float) -> float:
    """Clamp *value* to the closed interval [lo, hi]."""
    return max(lo, min(hi, value))


def safe_divide(numerator: float, denominator: float,
                fallback: float = 0.0) -> float:
    """
    Divide numerator by denominator, returning *fallback* if the
    denominator is effectively zero.
    """
    if abs(denominator) < 1e-12:
        return fallback
    return numerator / denominator


def positive_or_zero(value: float) -> float:
    """Return *value* if positive, else 0.0."""
    return max(0.0, value)


# ===========================================================================
# GUI formatting helpers
# ===========================================================================

def fmt_temp(t: float, decimals: int = 1) -> str:
    """Format a temperature value with °C suffix."""
    return f"{t:.{decimals}f} °C"


def fmt_rh(rh_fraction: float, decimals: int = 1) -> str:
    """Format a relative humidity fraction (0–1) as a percentage string."""
    return f"{rh_fraction * 100:.{decimals}f} %"


def fmt_w(w_kg_kg: float, decimals: int = 2) -> str:
    """Format a humidity ratio [kg/kg] as g/kg string."""
    return f"{w_kg_kg * 1000:.{decimals}f} g/kg"


def fmt_h(h_kj: float, decimals: int = 1) -> str:
    """Format specific enthalpy [kJ/kg] with unit suffix."""
    return f"{h_kj:.{decimals}f} kJ/kg"


def fmt_kw(watts: float, decimals: int = 2) -> str:
    """Format power in watts as kW string."""
    return f"{watts / 1000:.{decimals}f} kW"


def fmt_flow(flow_m3s: float, decimals: int = 1) -> str:
    """Format volumetric airflow [m³/s] as L/s string."""
    return f"{flow_m3s * 1000:.{decimals}f} L/s"


def fmt_factor(value: float, decimals: int = 3) -> str:
    """Format a dimensionless factor (e.g. BF, SHF)."""
    return f"{value:.{decimals}f}"


# ===========================================================================
# Input validation
# ===========================================================================

def validate_inputs(
        outdoor_tdb: float,
        outdoor_twb: float,
        indoor_tdb:  float,
        indoor_rh:   float,
        rsh:         float,
        rlh:         float,
        v_outdoor_ls: float,
) -> list[str]:
    """
    Validate user inputs and return a list of error messages.
    An empty list means all inputs are valid.

    Parameters
    ----------
    All parameters mirror the main calculation function signature.

    Returns
    -------
    list[str] : List of human-readable error messages (empty = valid).
    """
    errors: list[str] = []

    if outdoor_twb > outdoor_tdb:
        errors.append("Outdoor wet-bulb must be ≤ outdoor dry-bulb.")

    if not (-10.0 <= outdoor_tdb <= 55.0):
        errors.append("Outdoor dry-bulb must be between −10 °C and 55 °C.")

    if not (15.0 <= indoor_tdb <= 30.0):
        errors.append("Indoor dry-bulb must be between 15 °C and 30 °C.")

    if not (0.0 < indoor_rh <= 100.0):
        errors.append("Indoor relative humidity must be between 0 % and 100 %.")

    if rsh <= 0.0:
        errors.append("Room sensible heat must be > 0 W.")

    if rlh < 0.0:
        errors.append("Room latent heat must be ≥ 0 W.")

    if v_outdoor_ls < 0.0:
        errors.append("Outdoor airflow must be ≥ 0 L/s.")

    return errors
