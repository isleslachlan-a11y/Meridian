"""
chart.py
========
Psychrometric chart plotting engine using matplotlib.

Draws:
  - Saturation curve (φ = 100 %)
  - Constant RH curves (10 %–90 %)
  - Psychrometric state points (outdoor, room, mixed, ADP, leaving coil,
    supply air)
  - Process lines (RSHF, ESHF, bypass-factor line, reheat line)
  - Professional grid, labels, and legend

All temperatures displayed in °C, humidity ratios in g/kg.
"""

from __future__ import annotations
from typing import Optional

import numpy as np
import matplotlib
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.figure import Figure
from matplotlib.axes import Axes

from constants import (
    CHART_DB_MIN, CHART_DB_MAX, CHART_W_MIN, CHART_W_MAX,
    RH_CURVES, PATM_KPA,
)
from psychrometrics import (
    PsychrometricState,
    sat_pressure_kpa,
    humidity_ratio_from_rh,
)
from hvac_calcs import HVACResults
from solver import eshf_line_w


# ---------------------------------------------------------------------------
# Colour and style palette
# ---------------------------------------------------------------------------
COLORS = {
    "saturation":    "#1a1a2e",    # deep navy
    "rh_curve":      "#adb5bd",    # light grey
    "outdoor":       "#e63946",    # vivid red
    "room":          "#457b9d",    # steel blue
    "mixed":         "#f4a261",    # amber
    "adp":           "#2d6a4f",    # forest green
    "leaving_coil":  "#6d6875",    # muted purple
    "supply":        "#023e8a",    # dark blue
    "rshf_line":     "#457b9d",    # steel blue (dashed)
    "eshf_line":     "#2d6a4f",    # green (dash-dot)
    "bf_line":       "#6d6875",    # purple (dotted)
    "reheat_line":   "#e63946",    # red (dashed)
    "grid":          "#e9ecef",    # very light grey
    "background":    "#ffffff",
    "axes":          "#212529",
}

POINT_STYLES = {
    "outdoor":       dict(marker="o", s=120, zorder=8, color=COLORS["outdoor"]),
    "room":          dict(marker="s", s=120, zorder=8, color=COLORS["room"]),
    "mixed":         dict(marker="D", s=100, zorder=8, color=COLORS["mixed"]),
    "adp":           dict(marker="*", s=200, zorder=9, color=COLORS["adp"]),
    "leaving_coil":  dict(marker="P", s=120, zorder=8, color=COLORS["leaving_coil"]),
    "supply":        dict(marker="^", s=140, zorder=9, color=COLORS["supply"]),
}


# ===========================================================================
# Chart generation
# ===========================================================================

def build_psychrometric_chart(
        results:  HVACResults,
        patm_kpa: float = PATM_KPA,
        figsize:  tuple  = (18, 11),
) -> Figure:
    """
    Build and return a complete psychrometric chart Figure.

    Parameters
    ----------
    results  : HVACResults object from run_hvac_calculations().
    patm_kpa : Atmospheric pressure [kPa].
    figsize  : Matplotlib figure size (width, height) in inches.

    Returns
    -------
    matplotlib.figure.Figure
    """
    fig, ax = plt.subplots(figsize=figsize, dpi=110)
    _style_axes(ax, results)
    _draw_rh_curves(ax, patm_kpa)
    _draw_saturation_curve(ax, patm_kpa)
    _draw_process_lines(ax, results)
    _draw_state_points(ax, results)
    _add_legend(ax, results)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    fig.subplots_adjust(left=0.06, right=0.98, top=0.93, bottom=0.08)
    return fig


# ===========================================================================
# Background and axes
# ===========================================================================

def _style_axes(ax: Axes, results: HVACResults) -> None:
    """Configure axis labels, limits, grid, and background."""

    # Determine dynamic chart limits
    tdb_min, tdb_max, w_min, w_max = _compute_axis_limits(results)

    ax.set_xlim(tdb_min, tdb_max)
    ax.set_ylim(w_min, w_max)

    ax.set_xlabel("Dry-Bulb Temperature  [°C]",
                  fontsize=11, fontweight="bold", color=COLORS["axes"])
    ax.set_ylabel("Specific Humidity  [g / kg dry air]",
                  fontsize=11, fontweight="bold", color=COLORS["axes"])
    ax.set_title("Psychrometric Chart  —  Summer HVAC Cooling / Dehumidification",
                 fontsize=13, fontweight="bold", pad=12, color=COLORS["axes"])

    ax.set_facecolor(COLORS["background"])
    ax.figure.patch.set_facecolor("#f8f9fa")

    ax.grid(True, color=COLORS["grid"], linewidth=0.6, linestyle="-")
    ax.tick_params(axis="both", labelsize=9, colors=COLORS["axes"])
    for spine in ax.spines.values():
        spine.set_color("#ced4da")


def _compute_axis_limits(results: HVACResults) -> tuple[float, float, float, float]:
    """Compute dynamic axis limits that frame all state points with margin."""
    # Collect all state dry-bulb and humidity-ratio values
    states = [results.outdoor, results.room, results.mixed,
               results.adp, results.leaving_coil, results.supply]
    tdb_vals = [s.tdb for s in states if s is not None]
    w_vals   = [s.w * 1000 for s in states if s is not None]   # g/kg

    margin_t = 5.0
    margin_w = 0.5

    tdb_min = max(CHART_DB_MIN, min(tdb_vals) - margin_t) if tdb_vals else CHART_DB_MIN
    tdb_max = min(CHART_DB_MAX, max(tdb_vals) + margin_t) if tdb_vals else CHART_DB_MAX
    w_min = min(w_vals) - margin_w
    w_max = max(w_vals) + margin_w

    # Ensure ADP area is always visible
    tdb_min = min(tdb_min, CHART_DB_MIN)
    w_min   = max(0.0, w_min)

    return tdb_min, tdb_max, w_min, w_max


# ===========================================================================
# Saturation and RH curves
# ===========================================================================

def _draw_saturation_curve(ax: Axes, patm_kpa: float) -> None:
    """Draw the saturation curve (φ = 100 %)."""
    tdb = np.linspace(CHART_DB_MIN - 5, CHART_DB_MAX + 2, 400)
    w_sat = np.array([
        humidity_ratio_from_rh(t, 1.0, patm_kpa) * 1000.0
        for t in tdb
    ])
    ax.plot(tdb, w_sat,
            color=COLORS["saturation"], linewidth=2.2,
            label="Saturation (φ = 100 %)", zorder=5)
    ax.annotate("Saturation Curve", xy=(30, humidity_ratio_from_rh(30, 1.0, patm_kpa) * 1000),
                xytext=(28, humidity_ratio_from_rh(30, 1.0, patm_kpa) * 1000 + 1.5),
                fontsize=7.5, color=COLORS["saturation"],
                arrowprops=dict(arrowstyle="-", color=COLORS["saturation"], lw=0.8))


def _draw_rh_curves(ax: Axes, patm_kpa: float) -> None:
    """Draw constant RH curves at 10 %, 20 %, … 90 %."""
    tdb = np.linspace(CHART_DB_MIN - 5, CHART_DB_MAX + 2, 300)

    for rh in RH_CURVES:
        w_rh = np.array([
            humidity_ratio_from_rh(t, rh, patm_kpa) * 1000.0
            for t in tdb
        ])
        ax.plot(tdb, w_rh,
                color=COLORS["rh_curve"], linewidth=0.7,
                linestyle="--", alpha=0.7, zorder=2)
        # Label near the right edge of the chart
        label_t = CHART_DB_MAX - 2.0
        label_w = humidity_ratio_from_rh(label_t, rh, patm_kpa) * 1000.0
        if CHART_W_MIN <= label_w <= CHART_W_MAX:
            ax.text(label_t + 0.3, label_w, f"{int(rh*100)}%",
                    fontsize=7, color=COLORS["rh_curve"],
                    va="center", ha="left")


# ===========================================================================
# Process lines
# ===========================================================================

def _draw_process_lines(ax: Axes, results: HVACResults) -> None:
    """
    Draw all psychrometric process lines, each connecting its correct
    state-point endpoints.

    Lines drawn
    -----------
    1. ESHF line    — reference line through mixed air toward ADP, extended
                      slightly beyond both endpoints for readability.
    2. RSHF line    — reference line through room air, spanning ±10 °C.
    3. Room → OA    — thin dotted mixing reference line.
    4. OA + RA → MA — mixing process: Outdoor Air and Room Air mix to Mixed Air.
                      Drawn as two arrows converging on MA.
    5. MA → LC      — cooling/dehumidification process arrow (Mixed → Leaving Coil).
    6. ADP tick     — small marker on saturation curve at the ADP.
    7. LC → SA      — reheat arrow, only drawn when supply is warmer than LC.
    8. SA → RA      — room process arrow (Supply Air delivered to room,
                      absorbs RSH + RLH back to Room Air condition).
    """
    room  = results.room
    adp   = results.adp
    mixed = results.mixed
    lc    = results.leaving_coil
    sup   = results.supply
    oa    = results.outdoor

    if room is None or adp is None or mixed is None or lc is None or sup is None:
        return

    # ── 1. ESHF line ────────────────────────────────────────────────────────
    # Anchored at mixed air (matches the ADP solver anchor), extended from
    # just below ADP to just beyond mixed air.
    t_eshf = np.linspace(adp.tdb - 1.5, mixed.tdb + 3.0, 300)
    w_eshf = np.array([
        eshf_line_w(t, mixed.tdb, mixed.w, results.eshf) * 1000.0
        for t in t_eshf
    ])
    w_eshf = np.clip(w_eshf, 0.0, CHART_W_MAX + 5)
    ax.plot(t_eshf, w_eshf,
            color=COLORS["eshf_line"], linewidth=1.4,
            linestyle="-.", alpha=0.85, zorder=4,
            label=f"ESHF line  (ESHF = {results.eshf:.3f})")

    # ── 2. RSHF line ────────────────────────────────────────────────────────
    # Anchored at room air, passes through the supply air point (or toward
    # ADP if supply == LC).  Extended ±10 °C from room for context.
    if 0.0 < results.rshf < 1.0:
        from constants import RHO_CP_FACTOR, RHO_HFG_FACTOR
        slope_rshf = (RHO_CP_FACTOR / RHO_HFG_FACTOR) * (1.0 - results.rshf) / results.rshf
        t_rshf = np.linspace(room.tdb - 10.0, room.tdb + 3.0, 200)
        w_rshf = (room.w + slope_rshf * (t_rshf - room.tdb)) * 1000.0
        w_rshf = np.clip(w_rshf, 0.0, CHART_W_MAX + 5)
        ax.plot(t_rshf, w_rshf,
                color=COLORS["rshf_line"], linewidth=1.2,
                linestyle="--", alpha=0.75, zorder=4,
                label=f"RSHF line  (RSHF = {results.rshf:.3f})")

    # ── 3. Room → OA reference line ─────────────────────────────────────────
    if oa is not None:
        ax.plot([room.tdb, oa.tdb],
                [room.w * 1000, oa.w * 1000],
                color="#cccccc", linewidth=0.9,
                linestyle=":", alpha=0.5, zorder=3,
                label="OA – RA mixing reference")

    # ── 4. Mixing process: OA + RA → Mixed Air ──────────────────────────────
    # Two arrows converging on the mixed air point, one from OA and one
    # from RA, showing mass-weighted mixing.
    if oa is not None:
        ax.annotate("",
                    xy=(mixed.tdb, mixed.w * 1000),
                    xytext=(oa.tdb, oa.w * 1000),
                    arrowprops=dict(arrowstyle="-|>",
                                    color=COLORS["outdoor"],
                                    lw=1.4, alpha=0.8),
                    zorder=5)
    ax.annotate("",
                xy=(mixed.tdb, mixed.w * 1000),
                xytext=(room.tdb, room.w * 1000),
                arrowprops=dict(arrowstyle="-|>",
                                color=COLORS["room"],
                                lw=1.4, alpha=0.8),
                zorder=5)

    # ── 5. Cooling process: Mixed Air → Leaving Coil ────────────────────────
    # This is the main coil process line.  It runs straight from MA through
    # LC and, if extended, would hit ADP on the saturation curve — consistent
    # with the bypass factor geometry.
    ax.annotate("",
                xy=(lc.tdb, lc.w * 1000),
                xytext=(mixed.tdb, mixed.w * 1000),
                arrowprops=dict(arrowstyle="-|>",
                                color=COLORS["leaving_coil"],
                                lw=1.8),
                zorder=6)
    # Extend the line faintly all the way to ADP so the BF geometry is visible
    ax.plot([mixed.tdb, adp.tdb],
            [mixed.w * 1000, adp.w * 1000],
            color=COLORS["bf_line"], linewidth=1.0,
            linestyle=":", alpha=0.6, zorder=4,
            label=f"Coil process line  (BF = {results.bf:.3f})")

    # ── 6. ADP tick on saturation curve ─────────────────────────────────────
    # Small vertical tick mark at ADP to show where the extended coil line
    # meets the saturation curve.
    ax.scatter(adp.tdb, adp.w * 1000,
               marker="|", s=200, linewidths=2.0,
               color=COLORS["adp"], zorder=7)

    # ── 7. Reheat: Leaving Coil → Supply Air ────────────────────────────────
    if sup.tdb > lc.tdb + 0.2:
        ax.plot([lc.tdb, sup.tdb],
                [lc.w * 1000, sup.w * 1000],
                color=COLORS["reheat_line"], linewidth=1.8,
                linestyle="--", alpha=0.9, zorder=5,
                label="Reheat")
        ax.annotate("",
                    xy=(sup.tdb, sup.w * 1000),
                    xytext=(lc.tdb, lc.w * 1000),
                    arrowprops=dict(arrowstyle="-|>",
                                    color=COLORS["reheat_line"],
                                    lw=1.8),
                    zorder=6)

    # ── 8. Room process: Supply Air → Room Air ──────────────────────────────
    # The supply air enters the room, picks up RSH + RLH, and returns to the
    # room condition.  This closes the room loop on the chart.
    ax.annotate("",
                xy=(room.tdb, room.w * 1000),
                xytext=(sup.tdb, sup.w * 1000),
                arrowprops=dict(arrowstyle="-|>",
                                color=COLORS["room"],
                                lw=1.4, alpha=0.7,
                                linestyle="dashed"),
                zorder=5)


# ===========================================================================
# State points and labels
# ===========================================================================

def _draw_state_points(ax: Axes, results: HVACResults) -> None:
    """Scatter-plot all psychrometric state points with short labels."""

    state_map = {
        "outdoor":      (results.outdoor,      "OA"),
        "room":         (results.room,          "RA"),
        "mixed":        (results.mixed,         "MA"),
        "adp":          (results.adp,           "ADP"),
        "leaving_coil": (results.leaving_coil,  "LC"),
        "supply":       (results.supply,        "SA"),
    }

    # Per-point label offset (dx °C, dw g/kg) — nudge labels off the markers
    label_offsets = {
        "outdoor":      ( 0.35,  0.25),
        "room":         ( 0.35,  0.25),
        "mixed":        ( 0.35, -0.45),
        "adp":          ( 0.35,  0.30),
        "leaving_coil": ( 0.35, -0.45),
        "supply":       ( 0.35,  0.25),
    }

    for key, (state, short_label) in state_map.items():
        if state is None:
            continue

        style = POINT_STYLES[key]
        dx, dw = label_offsets[key]

        ax.scatter(
            state.tdb,
            state.w * 1000,
            **style,
            edgecolors="white",
            linewidths=0.8,
        )
        ax.text(
            state.tdb + dx,
            state.w * 1000 + dw,
            short_label,
            fontsize=8,
            fontweight="bold",
            color=style["color"],
            zorder=10,
        )


# ===========================================================================
# Legend
# ===========================================================================

def _add_legend(ax: Axes, results: HVACResults) -> None:
    """Add a compact state-point legend below the process-line legend."""

    # Legend entry for each state point
    state_entries = [
        mpatches.Patch(color=COLORS["outdoor"],      label=f"Outdoor Air  ({results.outdoor.tdb:.1f}°C / {results.outdoor.twb:.1f}°C WB)" if results.outdoor else "Outdoor Air"),
        mpatches.Patch(color=COLORS["room"],         label=f"Room Air  ({results.room.tdb:.1f}°C / {results.room.rh*100:.0f}% RH)" if results.room else "Room Air"),
        mpatches.Patch(color=COLORS["mixed"],        label=f"Mixed Air  ({results.mixed.tdb:.1f}°C)" if results.mixed else "Mixed Air"),
        mpatches.Patch(color=COLORS["adp"],          label=f"ADP  ({results.adp.tdb:.1f}°C)" if results.adp else "ADP"),
        mpatches.Patch(color=COLORS["leaving_coil"], label=f"Leaving Coil  ({results.leaving_coil.tdb:.1f}°C)" if results.leaving_coil else "Leaving Coil"),
        mpatches.Patch(color=COLORS["supply"],       label=f"Supply Air  ({results.supply.tdb:.1f}°C)" if results.supply else "Supply Air"),
    ]

    # Combine auto-collected line handles with state patches
    line_handles, line_labels = ax.get_legend_handles_labels()
    all_handles = line_handles + state_entries
    ax.legend(
        handles=all_handles,
        loc="upper left",
        fontsize=7.5,
        framealpha=0.92,
        edgecolor="#ced4da",
        ncol=1,
        handlelength=1.8,
    )