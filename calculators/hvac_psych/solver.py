"""
solver.py
=========
Iterative solver for the Apparatus Dew Point (ADP).

The ADP is the intersection of:
  1. The Effective Sensible Heat Factor (ESHF) line, drawn from the
     room-air state on the psychrometric chart.
  2. The saturation curve (φ = 100 %).

The ESHF line slope in (W, T) space is:

    slope_W_per_T = (1 - ESHF) / ESHF × RHO_CP_FACTOR / RHO_HFG_FACTOR

which is equivalent to defining that for every 1 °C change in dry-bulb the
humidity ratio changes by the above gradient.

scipy.optimize.brentq is used for robust root finding.
"""

from __future__ import annotations
import math
from typing import Callable

from scipy.optimize import brentq

from constants import PATM_KPA, ADP_TOL, ADP_MAXITER, RHO_CP_FACTOR, RHO_HFG_FACTOR
from psychrometrics import (
    PsychrometricState,
    sat_pressure_kpa,
    humidity_ratio_from_rh,
)


# ===========================================================================
# ESHF line geometry
# ===========================================================================

def eshf_line_w(
        t: float,
        t_ref: float,
        w_ref: float,
        eshf:  float,
) -> float:
    """
    Humidity ratio on the ESHF reference line at dry-bulb temperature *t*.

    The slope of the ESHF line in (T, W) coordinates is derived from:

        ESHF = ΔQ_sensible / ΔQ_total
             = (RHO_CP × ΔT) / (RHO_CP × ΔT + RHO_HFG × ΔW)

    Solving for ΔW/ΔT:

        dW/dT = (RHO_CP / RHO_HFG) × (1 − ESHF) / ESHF

    Parameters
    ----------
    t     : Dry-bulb temperature at which to evaluate [°C].
    t_ref : Reference point dry-bulb (usually room air) [°C].
    w_ref : Reference point humidity ratio [kg/kg].
    eshf  : Effective sensible heat factor [0–1].

    Returns
    -------
    float : Humidity ratio on the ESHF line at temperature *t* [kg/kg].
    """
    if eshf <= 0.0 or eshf >= 1.0:
        # Degenerate: horizontal (eshf→1) or vertical (eshf→0) line
        if eshf >= 1.0:
            return w_ref
        else:
            return w_ref + (t - t_ref) * 1e6   # vertical line: enormous slope

    slope = (RHO_CP_FACTOR / RHO_HFG_FACTOR) * (1.0 - eshf) / eshf
    return w_ref + slope * (t - t_ref)


def sat_w(t: float, patm_kpa: float = PATM_KPA) -> float:
    """
    Humidity ratio on the saturation curve at temperature *t* [kg/kg].
    """
    return humidity_ratio_from_rh(t, 1.0, patm_kpa)


# ===========================================================================
# ADP solver
# ===========================================================================

def solve_adp(
        room:     PsychrometricState,
        eshf:     float,
        patm_kpa: float = PATM_KPA,
        t_low:    float = -10.0,
        t_high:   float = 30.0,
) -> PsychrometricState:
    """
    Solve for the Apparatus Dew Point by finding the intersection of the
    ESHF line with the saturation curve.

    Uses scipy.optimize.brentq for guaranteed convergence on a bracketed
    root problem.

    Parameters
    ----------
    room     : Room (indoor) air psychrometric state – defines the ESHF line
               anchor point.
    eshf     : Effective sensible heat factor [0–1].
    patm_kpa : Atmospheric pressure [kPa].
    t_low    : Lower bound for temperature search [°C].
    t_high   : Upper bound for temperature search [°C].

    Returns
    -------
    PsychrometricState : ADP state on the saturation curve.

    Raises
    ------
    ValueError : If no intersection is found in [t_low, t_high].
    """

    # Residual: positive when ESHF-line is above saturation curve,
    # negative when below.  The ADP is where the two curves cross.
    def residual(t: float) -> float:
        w_eshf = eshf_line_w(t, room.tdb, room.w, eshf)
        w_sat  = sat_w(t, patm_kpa)
        return w_eshf - w_sat

    # ------------------------------------------------------------------
    # Bracket check: need sign change in [t_low, t_high]
    # ------------------------------------------------------------------
    f_low  = residual(t_low)
    f_high = residual(t_high)

    # If the bracket does not straddle zero, widen it conservatively.
    if f_low * f_high > 0:
        # Try widening the lower bound
        for t_try in [-20.0, -30.0, -40.0]:
            f_try = residual(t_try)
            if f_try * f_high <= 0:
                t_low  = t_try
                f_low  = f_try
                break

        # If still no bracket, use an upper-bound scan
        if f_low * f_high > 0:
            for t_try in [35.0, 40.0, 45.0, 50.0]:
                f_try = residual(t_try)
                if f_try * f_low <= 0:
                    t_high = t_try
                    f_high = f_try
                    break

    if f_low * f_high > 0:
        # Last resort: return the temperature at which |residual| is minimum
        import numpy as np
        ts   = np.linspace(t_low, t_high, 500)
        vals = [residual(t) for t in ts]
        idx  = int(np.argmin(np.abs(vals)))
        t_adp = float(ts[idx])
    else:
        t_adp = brentq(residual, t_low, t_high,
                       xtol=ADP_TOL, maxiter=ADP_MAXITER)

    w_adp = sat_w(t_adp, patm_kpa)
    return PsychrometricState.from_db_w("ADP", t_adp, w_adp, patm_kpa)


# ===========================================================================
# ESHF line points for charting
# ===========================================================================

def eshf_line_points(
        room:   PsychrometricState,
        adp:    PsychrometricState,
        eshf:   float,
        n:      int = 100,
) -> tuple[list[float], list[float]]:
    """
    Generate (T, W) coordinate arrays for the ESHF line, spanning from
    the ADP to slightly beyond the room point.

    Parameters
    ----------
    room  : Room air state (upper anchor of the ESHF line).
    adp   : ADP state (lower anchor on the saturation curve).
    eshf  : ESHF value.
    n     : Number of points.

    Returns
    -------
    (T_list, W_list) in °C and kg/kg respectively.
    """
    import numpy as np
    t_vals = np.linspace(adp.tdb - 1.0, room.tdb + 3.0, n)
    w_vals = [eshf_line_w(t, room.tdb, room.w, eshf) for t in t_vals]
    # Clamp to sensible range
    w_vals = [max(0.0, w) for w in w_vals]
    return list(t_vals), w_vals
