"""
psychrometrics.py
=================
Pure-Python psychrometric engine implementing ASHRAE Fundamentals 2021
equations in SI units.  Replaces the psychrolib dependency so the
application runs in any Python environment with only numpy/scipy.

All temperatures in °C unless stated, pressures in kPa, humidity ratios
in kg_w/kg_da, enthalpies in kJ/kg_da, airflow in m³/s.
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field
from typing import Optional

from constants import (
    PATM_KPA, EPSILON, CP_AIR, CP_WATER, HFG_0, KELVIN_OFFSET,
    C_ICE, C_LIQ,
)


# ===========================================================================
# Low-level saturation pressure
# ===========================================================================

def sat_pressure_kpa(tdb_c: float) -> float:
    """
    Saturation pressure of water vapour [kPa] as a function of dry-bulb
    temperature.

    Uses ASHRAE 2021 Fundamentals, Chapter 1, Equations 5 (ice) and 6
    (liquid water).

    Parameters
    ----------
    tdb_c : float
        Dry-bulb temperature [°C].

    Returns
    -------
    float
        Saturation pressure [kPa].
    """
    T = tdb_c + KELVIN_OFFSET   # convert to Kelvin

    if tdb_c < 0.0:
        # --- ice phase ---
        C1, C2, C3, C4, C5, C6, C7 = C_ICE
        ln_pws = (C1 / T + C2 + C3 * T + C4 * T**2
                  + C5 * T**3 + C6 * T**4 + C7 * math.log(T))
    else:
        # --- liquid water phase ---
        C8, C9, C10, C11, C12, C13 = C_LIQ
        ln_pws = (C8 / T + C9 + C10 * T + C11 * T**2
                  + C12 * T**3 + C13 * math.log(T))

    return math.exp(ln_pws) / 1000.0   # Pa → kPa


# ===========================================================================
# Humidity ratio
# ===========================================================================

def humidity_ratio_from_rh(tdb_c: float, rh: float,
                            patm_kpa: float = PATM_KPA) -> float:
    """
    Humidity ratio [kg_w/kg_da] from dry-bulb temperature and relative
    humidity.

    Parameters
    ----------
    tdb_c   : Dry-bulb temperature [°C].
    rh      : Relative humidity [0–1].
    patm_kpa: Atmospheric pressure [kPa].
    """
    rh = max(0.0, min(1.0, rh))
    pws = sat_pressure_kpa(tdb_c)
    pw  = rh * pws
    pw  = min(pw, patm_kpa * 0.9999)   # numerical guard
    return EPSILON * pw / (patm_kpa - pw)


def humidity_ratio_from_wb(tdb_c: float, twb_c: float,
                            patm_kpa: float = PATM_KPA) -> float:
    """
    Humidity ratio [kg_w/kg_da] from dry-bulb and wet-bulb temperatures.

    Uses the psychrometric equation (Sprung formula for aspirated
    psychrometer, ASHRAE 2021 Ch. 1 Eq. 35 / 36).

    Parameters
    ----------
    tdb_c   : Dry-bulb temperature [°C].
    twb_c   : Wet-bulb temperature [°C].
    patm_kpa: Atmospheric pressure [kPa].
    """
    pws_wb = sat_pressure_kpa(twb_c)
    w_sat_wb = EPSILON * pws_wb / (patm_kpa - pws_wb)

    # Sprung formula (ASHRAE 2021 Ch.1 Eq.35/36).
    # A is a dimensionless coefficient; patm must be in the same unit as pws.
    # With pressures in kPa:  A_kpa ≈ 6.66e-4 * 101.325 / 1 = same ratio.
    # The classic form uses pressures in Pa:  A = 6.66e-4 Pa⁻¹  → kPa form:
    #   w = w_sat_wb - (6.66e-4 / 1000) * patm_kpa * (T_db - T_wb)  — WRONG
    # Correct dimensionless form:
    #   w = w_sat_wb - A × (T_db - T_wb)          where A absorbs all units
    # From ASHRAE Table 2:
    #   A = 0.000799 (above 0°C aspirated),  0.000715 (below 0°C)
    # These are the psychrometer constants that give W directly in kg/kg
    # when ΔT is in °C.  No pressure factor needed here because it is
    # already embedded in the ASHRAE regression.
    #
    # However, the most numerically stable approach (used in psychrolib) is:
    #   w = [(2501 - 2.381*twb)*w_sat_wb - 1.006*(tdb - twb)]
    #       / [2501 + 1.805*tdb - 4.186*twb]
    # which comes from the adiabatic saturation (thermodynamic) definition.

    if tdb_c >= 0.0:
        # Adiabatic saturation formula for liquid water (ASHRAE Eq. 35)
        w = (((2501.0 - 2.381 * twb_c) * w_sat_wb - 1.006 * (tdb_c - twb_c))
             / (2501.0 + 1.805 * tdb_c - 4.186 * twb_c))
    else:
        # Adiabatic saturation formula for ice (ASHRAE Eq. 36)
        w = (((2830.0 - 0.24 * twb_c) * w_sat_wb - 1.006 * (tdb_c - twb_c))
             / (2830.0 + 1.86 * tdb_c - 2.1 * twb_c))

    return max(w, 0.0)


# ===========================================================================
# Enthalpy
# ===========================================================================

def enthalpy_kj(tdb_c: float, w: float) -> float:
    """
    Specific enthalpy of moist air [kJ/kg_da].

    h = Cp_air × T + w × (HFG_0 + Cp_wv × T)

    Parameters
    ----------
    tdb_c : Dry-bulb temperature [°C].
    w     : Humidity ratio [kg_w/kg_da].
    """
    w = max(w, 0.0)
    return CP_AIR * tdb_c + w * (HFG_0 + CP_WATER * tdb_c)


# ===========================================================================
# Relative humidity
# ===========================================================================

def rh_from_w(tdb_c: float, w: float,
              patm_kpa: float = PATM_KPA) -> float:
    """
    Relative humidity [0–1] from dry-bulb temperature and humidity ratio.
    """
    w = max(w, 0.0)
    pw = w * patm_kpa / (EPSILON + w)
    pws = sat_pressure_kpa(tdb_c)
    return max(0.0, min(1.0, pw / pws))


# ===========================================================================
# Wet-bulb temperature (iterative)
# ===========================================================================

def wet_bulb_from_w(tdb_c: float, w: float,
                    patm_kpa: float = PATM_KPA) -> float:
    """
    Wet-bulb temperature [°C] found by inverting the Sprung psychrometric
    equation via bisection.

    Searches in [T_dp, tdb_c] and is guaranteed to converge.
    """
    # lower bound: dew point
    twb_lo = dew_point_from_w(w, patm_kpa)
    twb_hi = tdb_c

    for _ in range(200):
        twb_mid = 0.5 * (twb_lo + twb_hi)
        w_calc  = humidity_ratio_from_wb(tdb_c, twb_mid, patm_kpa)
        if w_calc > w:
            twb_hi = twb_mid
        else:
            twb_lo = twb_mid
        if (twb_hi - twb_lo) < 1e-5:
            break

    return 0.5 * (twb_lo + twb_hi)


# ===========================================================================
# Dew point
# ===========================================================================

def dew_point_from_w(w: float,
                     patm_kpa: float = PATM_KPA) -> float:
    """
    Dew-point temperature [°C] from humidity ratio.

    Inverts sat_pressure_kpa() via bisection over [−60, 60] °C.
    """
    w = max(w, 1e-9)
    pw = w * patm_kpa / (EPSILON + w)   # partial pressure of water vapour

    # Bisection over temperature range
    t_lo, t_hi = -60.0, 60.0
    for _ in range(200):
        t_mid = 0.5 * (t_lo + t_hi)
        if sat_pressure_kpa(t_mid) < pw:
            t_lo = t_mid
        else:
            t_hi = t_mid
        if (t_hi - t_lo) < 1e-5:
            break

    return 0.5 * (t_lo + t_hi)


# ===========================================================================
# Psychrometric State dataclass
# ===========================================================================

@dataclass
class PsychrometricState:
    """
    Container for a complete psychrometric state point.

    All properties are in SI units:
      tdb [°C], twb [°C], tdp [°C], rh [0–1],
      w [kg_w/kg_da], h [kJ/kg_da].

    Attributes are populated by the factory class methods.
    """
    label:  str   = ""
    tdb:    float = 0.0    # Dry-bulb temperature          [°C]
    twb:    float = 0.0    # Wet-bulb temperature           [°C]
    tdp:    float = 0.0    # Dew-point temperature          [°C]
    rh:     float = 0.0    # Relative humidity              [0–1]
    w:      float = 0.0    # Humidity ratio         [kg_w/kg_da]
    h:      float = 0.0    # Specific enthalpy        [kJ/kg_da]

    # ------------------------------------------------------------------
    # Factory methods
    # ------------------------------------------------------------------

    @classmethod
    def from_db_rh(cls, label: str, tdb_c: float, rh: float,
                   patm_kpa: float = PATM_KPA) -> "PsychrometricState":
        """
        Construct state from dry-bulb temperature and relative humidity.

        Parameters
        ----------
        label   : State label (e.g. 'Room Air').
        tdb_c   : Dry-bulb temperature [°C].
        rh      : Relative humidity [0–1].
        patm_kpa: Atmospheric pressure [kPa].
        """
        rh = max(0.0, min(1.0, rh))
        w   = humidity_ratio_from_rh(tdb_c, rh, patm_kpa)
        h   = enthalpy_kj(tdb_c, w)
        twb = wet_bulb_from_w(tdb_c, w, patm_kpa)
        tdp = dew_point_from_w(w, patm_kpa)
        return cls(label=label, tdb=tdb_c, twb=twb, tdp=tdp, rh=rh, w=w, h=h)

    @classmethod
    def from_db_wb(cls, label: str, tdb_c: float, twb_c: float,
                   patm_kpa: float = PATM_KPA) -> "PsychrometricState":
        """
        Construct state from dry-bulb and wet-bulb temperatures.

        Parameters
        ----------
        label   : State label.
        tdb_c   : Dry-bulb temperature [°C].
        twb_c   : Wet-bulb temperature [°C].
        patm_kpa: Atmospheric pressure [kPa].
        """
        twb_c = min(twb_c, tdb_c)   # WB cannot exceed DB
        w   = humidity_ratio_from_wb(tdb_c, twb_c, patm_kpa)
        h   = enthalpy_kj(tdb_c, w)
        rh  = rh_from_w(tdb_c, w, patm_kpa)
        tdp = dew_point_from_w(w, patm_kpa)
        return cls(label=label, tdb=tdb_c, twb=twb_c, tdp=tdp, rh=rh, w=w, h=h)

    @classmethod
    def from_db_w(cls, label: str, tdb_c: float, w: float,
                  patm_kpa: float = PATM_KPA) -> "PsychrometricState":
        """
        Construct state from dry-bulb temperature and humidity ratio.

        Parameters
        ----------
        label   : State label.
        tdb_c   : Dry-bulb temperature [°C].
        w       : Humidity ratio [kg_w/kg_da].
        patm_kpa: Atmospheric pressure [kPa].
        """
        w   = max(w, 0.0)
        h   = enthalpy_kj(tdb_c, w)
        rh  = rh_from_w(tdb_c, w, patm_kpa)
        rh  = max(0.0, min(1.0, rh))
        twb = wet_bulb_from_w(tdb_c, w, patm_kpa)
        tdp = dew_point_from_w(w, patm_kpa)
        return cls(label=label, tdb=tdb_c, twb=twb, tdp=tdp, rh=rh, w=w, h=h)

    @classmethod
    def from_h_w(cls, label: str, h_kj: float, w: float,
                 patm_kpa: float = PATM_KPA) -> "PsychrometricState":
        """
        Construct state from enthalpy and humidity ratio.
        Derives dry-bulb temperature algebraically.

        h = Cp_air × T + w × (HFG_0 + Cp_wv × T)
        → T = (h − w × HFG_0) / (Cp_air + w × Cp_wv)
        """
        w   = max(w, 0.0)
        tdb = (h_kj - w * HFG_0) / (CP_AIR + w * CP_WATER)
        return cls.from_db_w(label, tdb, w, patm_kpa)

    # ------------------------------------------------------------------
    # Display helpers
    # ------------------------------------------------------------------

    def summary(self) -> str:
        """Return a formatted single-line summary of the state."""
        return (
            f"{self.label:<20s}  "
            f"DB={self.tdb:6.2f}°C  "
            f"WB={self.twb:6.2f}°C  "
            f"RH={self.rh*100:5.1f}%  "
            f"W={self.w*1000:6.3f} g/kg  "
            f"h={self.h:7.2f} kJ/kg"
        )

    def __repr__(self) -> str:
        return self.summary()
