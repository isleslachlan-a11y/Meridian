from __future__ import annotations

"""AS 3500.1 Pipe Sizing Calculator — Pressure Drop Table Method
Standard: AS 3500.1—2021 Water Services
Method: Loading unit demand flow → pressure drop table → pipe DN selection.
Index length is multiplied ×1.5 internally. Pressure drop = Hm - Hs - Hx.
Source: Meridian Engineering AI Platform
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# ============================================================
# AS3500.1 Pipe Sizing Calculator
# ============================================================
# Logic implemented from the uploaded design note:
# - User inputs the number of each fixture type in the schedule
# - Count × loading unit value = fixture loading units
# - Total loading units are converted to demand flow rate (L/s)
# - Pressure drop = Hm - Hs - Hx
# - If pressure drop < 5 m -> Pump required
# - Index length is multiplied by 1.5 internally only
# - Pipe DN is selected from the pressure drop tables using:
#     demand flow, adjusted index length, and pressure drop
# ============================================================


# ── Table 3.1 — Loading units (AS 3500.1—2021) ───────────────────────
FIXTURE_UNITS: Dict[str, float] = {
    "water_closet": 2.0,
    "basin_standard": 1.0,
    "bath": 8.0,
    "shower": 2.0,
    "sink_standard": 3.0,
    "sink_aerated": 2.0,
    "dishwasher": 3.0,
    "washing_machine": 3.0,
    "water_heater": 8.0,
    "hose_tap_20mm": 8.0,
    "hose_tap_15mm": 4.0,
}

DISPLAY_NAMES: Dict[str, str] = {
    "water_closet": "Water closet",
    "basin_standard": "Basin - standard",
    "bath": "Bath",
    "shower": "Shower",
    "sink_standard": "Sink - standard",
    "sink_aerated": "Sink - aerated",
    "dishwasher": "Dishwasher",
    "washing_machine": "Washing machine",
    "water_heater": "Water heater",
    "hose_tap_20mm": "Hose tap - 20 mm",
    "hose_tap_15mm": "Hose tap - 15 mm",
}

# ── Table 3.2 — Design flow rate vs total fixture units ──────────────
# Format: (total_fixture_units, design_flow_ls)
# Linear interpolation is applied between tabulated points.
DEMAND_FLOW_RATE: List[Tuple[float, float]] = [
    (1, 0.09),
    (2, 0.12),
    (3, 0.14),
    (4, 0.16),
    (5, 0.18),
    (6, 0.20),
    (7, 0.22),
    (8, 0.24),
    (9, 0.25),
    (10, 0.26),
    (15, 0.33),
    (20, 0.38),
    (30, 0.47),
    (40, 0.55),
    (50, 0.62),
    (60, 0.68),
]

INDEX_LENGTHS = [5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 90, 100, 110, 120, 130, 140, 150, 160]

# Format:
# pressure_drop_data[pressure_drop_head_m][dn][length_index] = probable simultaneous flow rate (L/s)
PRESSURE_DROP_DATA: Dict[int, Dict[int, List[float]]] = {
    4: {
        10: [0.08, 0.05, 0.04, 0.04, 0.03, 0.03, 0.03, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01],
        15: [0.19, 0.13, 0.10, 0.09, 0.08, 0.07, 0.07, 0.06, 0.06, 0.05, 0.05, 0.04, 0.04, 0.04, 0.04, 0.03, 0.03, 0.03, 0.03, 0.03, 0.03],
        18: [0.36, 0.25, 0.20, 0.17, 0.15, 0.14, 0.12, 0.12, 0.11, 0.10, 0.09, 0.08, 0.08, 0.07, 0.07, 0.07, 0.06, 0.06, 0.06, 0.06, 0.05],
        20: [0.63, 0.43, 0.34, 0.29, 0.26, 0.23, 0.22, 0.20, 0.19, 0.18, 0.16, 0.15, 0.14, 0.13, 0.12, 0.11, 0.11, 0.10, 0.10, 0.10, 0.09],
        25: [1.24, 0.96, 0.77, 0.65, 0.58, 0.52, 0.48, 0.44, 0.42, 0.39, 0.35, 0.33, 0.30, 0.28, 0.27, 0.25, 0.24, 0.23, 0.22, 0.21, 0.21],
        32: [2.02, 1.84, 1.47, 1.25, 1.11, 1.00, 0.92, 0.85, 0.80, 0.75, 0.68, 0.62, 0.58, 0.54, 0.51, 0.49, 0.46, 0.44, 0.43, 0.41, 0.39],
        40: [3.00, 3.00, 2.47, 2.11, 1.87, 1.69, 1.55, 1.44, 1.35, 1.27, 1.15, 1.05, 0.98, 0.92, 0.86, 0.82, 0.78, 0.75, 0.72, 0.69, 0.67],
        50: [5.51, 5.51, 5.51, 4.77, 4.21, 3.80, 3.49, 3.24, 3.03, 2.86, 2.59, 2.37, 2.21, 2.07, 1.95, 1.85, 1.76, 1.68, 1.62, 1.56, 1.50],
        65: [8.78, 8.78, 8.78, 8.78, 7.85, 7.05, 6.50, 6.03, 5.65, 5.33, 4.82, 4.42, 4.11, 3.85, 3.63, 3.44, 3.28, 3.14, 3.01, 2.90, 2.80],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 11.34, 10.44, 9.69, 9.08, 8.57, 7.74, 7.11, 6.60, 6.18, 5.83, 5.53, 5.27, 5.04, 4.84, 4.66, 4.49],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 21.50, 20.16, 19.00, 17.17, 15.77, 14.64, 13.71, 12.94, 12.27, 11.69, 11.18, 10.73, 10.33, 9.97],
    },
    6: {
        10: [0.10, 0.07, 0.05, 0.04, 0.04, 0.04, 0.03, 0.03, 0.03, 0.03, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.01, 0.01],
        15: [0.24, 0.16, 0.13, 0.11, 0.10, 0.09, 0.08, 0.08, 0.07, 0.07, 0.06, 0.06, 0.05, 0.05, 0.05, 0.04, 0.04, 0.04, 0.04, 0.04, 0.04],
        18: [0.45, 0.31, 0.25, 0.21, 0.19, 0.17, 0.16, 0.14, 0.14, 0.13, 0.12, 0.11, 0.10, 0.09, 0.09, 0.08, 0.08, 0.07, 0.07, 0.07, 0.07],
        20: [0.68, 0.54, 0.43, 0.37, 0.32, 0.29, 0.27, 0.25, 0.23, 0.22, 0.20, 0.18, 0.17, 0.16, 0.15, 0.14, 0.14, 0.13, 0.12, 0.12, 0.12],
        25: [1.24, 1.20, 0.96, 0.82, 0.72, 0.65, 0.60, 0.56, 0.52, 0.49, 0.44, 0.41, 0.38, 0.35, 0.33, 0.32, 0.30, 0.29, 0.28, 0.27, 0.26],
        32: [2.02, 2.02, 1.83, 1.57, 1.39, 1.25, 1.15, 1.07, 1.00, 0.94, 0.85, 0.78, 0.73, 0.68, 0.64, 0.61, 0.58, 0.55, 0.53, 0.51, 0.49],
        40: [3.00, 3.00, 3.00, 2.65, 2.34, 2.11, 1.94, 1.80, 1.69, 1.59, 1.44, 1.32, 1.23, 1.15, 1.08, 1.03, 0.98, 0.94, 0.90, 0.86, 0.83],
        50: [5.51, 5.51, 5.51, 5.51, 5.28, 4.74, 4.37, 4.06, 3.80, 3.58, 3.24, 2.97, 2.76, 2.59, 2.44, 2.31, 2.21, 2.11, 2.02, 1.95, 1.88],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.13, 7.55, 7.08, 6.68, 6.03, 5.54, 5.14, 4.82, 4.54, 4.31, 4.11, 3.93, 3.77, 3.63, 3.50],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.13, 11.38, 10.72, 9.69, 8.90, 8.26, 7.74, 7.30, 6.93, 6.60, 6.31, 6.06, 5.83, 5.63],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 21.50, 19.74, 18.34, 17.17, 16.20, 15.36, 14.64, 14.00, 13.44, 12.94, 12.48],
    },
    8: {
        10: [0.11, 0.08, 0.06, 0.05, 0.05, 0.04, 0.04, 0.04, 0.03, 0.03, 0.03, 0.03, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02],
        15: [0.28, 0.19, 0.15, 0.13, 0.12, 0.10, 0.10, 0.09, 0.08, 0.08, 0.07, 0.07, 0.06, 0.06, 0.05, 0.05, 0.05, 0.05, 0.04, 0.04, 0.04],
        18: [0.45, 0.36, 0.29, 0.25, 0.22, 0.20, 0.18, 0.17, 0.16, 0.15, 0.14, 0.12, 0.12, 0.11, 0.10, 0.09, 0.09, 0.09, 0.08, 0.08, 0.08],
        20: [0.68, 0.63, 0.51, 0.43, 0.38, 0.34, 0.32, 0.29, 0.27, 0.26, 0.23, 0.22, 0.20, 0.19, 0.18, 0.17, 0.16, 0.15, 0.15, 0.14, 0.14],
        25: [1.24, 1.24, 1.12, 0.96, 0.85, 0.77, 0.70, 0.65, 0.61, 0.58, 0.52, 0.48, 0.44, 0.42, 0.39, 0.37, 0.35, 0.34, 0.33, 0.31, 0.30],
        32: [2.02, 2.02, 2.02, 1.84, 1.62, 1.47, 1.35, 1.25, 1.17, 1.11, 1.00, 0.92, 0.85, 0.80, 0.75, 0.71, 0.68, 0.65, 0.62, 0.60, 0.58],
        40: [3.00, 3.00, 3.00, 3.00, 2.74, 2.40, 2.27, 2.11, 1.98, 1.87, 1.69, 1.55, 1.44, 1.35, 1.27, 1.20, 1.15, 1.10, 1.05, 1.01, 0.98],
        50: [5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.12, 4.75, 4.41, 4.21, 3.80, 3.49, 3.24, 3.03, 2.86, 2.72, 2.59, 2.47, 2.37, 2.29, 2.21],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.31, 7.82, 7.07, 6.45, 6.03, 5.65, 5.33, 5.06, 4.82, 4.61, 4.42, 4.26, 4.11],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 11.36, 10.43, 9.69, 9.08, 8.57, 8.12, 7.74, 7.40, 7.11, 6.84, 6.60],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 21.50, 20.15, 19.00, 18.02, 17.17, 16.43, 15.77, 15.17, 14.64],
    },
    10: {
        10: [0.13, 0.09, 0.07, 0.06, 0.05, 0.05, 0.04, 0.04, 0.04, 0.04, 0.03, 0.03, 0.03, 0.03, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02],
        15: [0.28, 0.22, 0.17, 0.15, 0.13, 0.12, 0.11, 0.10, 0.09, 0.09, 0.08, 0.07, 0.07, 0.06, 0.06, 0.06, 0.05, 0.05, 0.05, 0.05, 0.05],
        18: [0.45, 0.42, 0.33, 0.28, 0.25, 0.22, 0.21, 0.19, 0.18, 0.17, 0.15, 0.14, 0.13, 0.12, 0.12, 0.11, 0.10, 0.10, 0.10, 0.09, 0.09],
        20: [0.68, 0.68, 0.57, 0.49, 0.43, 0.39, 0.36, 0.33, 0.31, 0.29, 0.27, 0.24, 0.23, 0.21, 0.20, 0.19, 0.18, 0.17, 0.17, 0.16, 0.15],
        25: [1.24, 1.24, 1.24, 1.09, 0.96, 0.87, 0.80, 0.74, 0.69, 0.65, 0.59, 0.54, 0.50, 0.47, 0.44, 0.42, 0.40, 0.38, 0.37, 0.35, 0.34],
        32: [2.02, 2.02, 2.02, 2.02, 1.84, 1.66, 1.53, 1.42, 1.33, 1.25, 1.13, 1.04, 0.96, 0.90, 0.85, 0.81, 0.77, 0.74, 0.71, 0.68, 0.66],
        40: [3.00, 3.00, 3.00, 3.00, 3.00, 2.80, 2.57, 2.39, 2.24, 2.11, 1.91, 1.75, 1.63, 1.52, 1.44, 1.36, 1.30, 1.24, 1.19, 1.15, 1.11],
        50: [5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.38, 5.05, 4.75, 4.30, 3.95, 3.67, 3.44, 3.24, 3.07, 2.93, 2.80, 2.60, 2.59, 2.50],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.01, 7.35, 6.83, 6.40, 6.03, 5.72, 5.45, 5.22, 5.01, 4.82, 4.65],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 11.82, 10.98, 10.28, 9.70, 9.20, 8.76, 8.38, 8.04, 7.74, 7.47],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 21.50, 20.40, 19.45, 18.60, 17.85, 17.17, 16.47],
    },
    15: {
        10: [0.14, 0.11, 0.09, 0.07, 0.07, 0.06, 0.05, 0.05, 0.05, 0.04, 0.04, 0.04, 0.03, 0.03, 0.03, 0.03, 0.03, 0.03, 0.03, 0.02, 0.02],
        15: [0.28, 0.27, 0.22, 0.19, 0.16, 0.15, 0.14, 0.13, 0.12, 0.11, 0.10, 0.09, 0.09, 0.08, 0.08, 0.07, 0.07, 0.07, 0.06, 0.06, 0.06],
        18: [0.45, 0.45, 0.41, 0.35, 0.31, 0.28, 0.26, 0.24, 0.22, 0.21, 0.19, 0.18, 0.16, 0.15, 0.14, 0.14, 0.13, 0.12, 0.12, 0.12, 0.11],
        20: [0.68, 0.68, 0.68, 0.61, 0.54, 0.49, 0.45, 0.42, 0.39, 0.37, 0.33, 0.30, 0.28, 0.27, 0.25, 0.24, 0.23, 0.22, 0.21, 0.20, 0.19],
        25: [1.24, 1.24, 1.24, 1.24, 1.20, 1.08, 0.99, 0.93, 0.87, 0.82, 0.74, 0.68, 0.63, 0.59, 0.56, 0.53, 0.50, 0.48, 0.46, 0.44, 0.43],
        32: [2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 1.91, 1.77, 1.65, 1.57, 1.42, 1.30, 1.21, 1.13, 1.07, 1.01, 0.96, 0.92, 0.89, 0.85, 0.82],
        40: [3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 2.81, 2.64, 2.39, 2.19, 2.04, 1.91, 1.80, 1.71, 1.63, 1.56, 1.49, 1.44, 1.39],
        50: [5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.38, 4.91, 4.59, 4.30, 4.06, 3.85, 3.67, 3.51, 3.37, 3.24, 3.13],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.56, 8.01, 7.55, 7.16, 6.83, 6.53, 6.27, 6.03, 5.82],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.14, 11.51, 11.00, 10.50, 10.07, 9.69, 9.35],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.35, 21.52, 20.75],
    },
    20: {
        10: [0.14, 0.13, 0.10, 0.09, 0.08, 0.07, 0.06, 0.06, 0.06, 0.05, 0.05, 0.04, 0.04, 0.04, 0.04, 0.03, 0.03, 0.03, 0.03, 0.03, 0.03],
        15: [0.28, 0.28, 0.25, 0.22, 0.19, 0.17, 0.16, 0.15, 0.14, 0.13, 0.12, 0.11, 0.10, 0.09, 0.09, 0.08, 0.08, 0.08, 0.07, 0.07, 0.07],
        18: [0.45, 0.45, 0.45, 0.41, 0.36, 0.33, 0.30, 0.28, 0.26, 0.25, 0.22, 0.21, 0.19, 0.18, 0.17, 0.16, 0.15, 0.15, 0.14, 0.14, 0.13],
        20: [0.68, 0.68, 0.68, 0.68, 0.63, 0.57, 0.53, 0.49, 0.46, 0.43, 0.39, 0.36, 0.33, 0.31, 0.29, 0.28, 0.27, 0.25, 0.24, 0.23, 0.23],
        25: [1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.17, 1.08, 1.00, 0.96, 0.87, 0.80, 0.74, 0.69, 0.65, 0.62, 0.59, 0.56, 0.54, 0.52, 0.50],
        32: [2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 1.94, 1.84, 1.66, 1.53, 1.42, 1.33, 1.25, 1.19, 1.13, 1.08, 1.04, 1.00, 0.96],
        40: [3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 2.80, 2.56, 2.39, 2.24, 2.11, 2.00, 1.91, 1.83, 1.75, 1.69, 1.63],
        50: [5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.38, 5.04, 4.76, 4.51, 4.30, 4.12, 3.95, 3.80, 3.67],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.40, 8.01, 7.66, 7.35, 7.08, 6.83],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.31, 11.82, 11.38, 10.97],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78],
    },
    25: {
        10: [0.14, 0.14, 0.11, 0.10, 0.09, 0.08, 0.07, 0.07, 0.06, 0.06, 0.05, 0.05, 0.05, 0.04, 0.04, 0.04, 0.04, 0.03, 0.03, 0.03, 0.03],
        15: [0.28, 0.28, 0.28, 0.25, 0.22, 0.20, 0.18, 0.17, 0.16, 0.15, 0.13, 0.12, 0.11, 0.11, 0.10, 0.10, 0.09, 0.09, 0.08, 0.08, 0.08],
        18: [0.45, 0.45, 0.45, 0.45, 0.41, 0.37, 0.34, 0.32, 0.30, 0.28, 0.25, 0.23, 0.22, 0.20, 0.19, 0.18, 0.17, 0.17, 0.16, 0.15, 0.15],
        20: [0.68, 0.68, 0.68, 0.68, 0.68, 0.64, 0.59, 0.55, 0.52, 0.49, 0.44, 0.40, 0.38, 0.35, 0.33, 0.31, 0.30, 0.29, 0.28, 0.27, 0.26],
        25: [1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.23, 1.15, 1.08, 0.98, 0.90, 0.84, 0.78, 0.74, 0.70, 0.67, 0.64, 0.61, 0.59, 0.57],
        32: [2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 1.88, 1.71, 1.60, 1.50, 1.42, 1.34, 1.28, 1.23, 1.18, 1.13, 1.09],
        40: [3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 2.90, 2.70, 2.53, 2.40, 2.27, 2.16, 2.07, 1.98, 1.91, 1.84],
        50: [5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.38, 5.11, 4.87, 4.65, 4.47, 4.30, 4.15],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.67, 8.32, 8.00, 7.73],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.42],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78],
    },
    30: {
        10: [0.14, 0.14, 0.13, 0.11, 0.10, 0.09, 0.08, 0.07, 0.07, 0.07, 0.06, 0.05, 0.05, 0.05, 0.04, 0.04, 0.04, 0.04, 0.04, 0.04, 0.03],
        15: [0.28, 0.28, 0.28, 0.27, 0.24, 0.22, 0.20, 0.19, 0.17, 0.16, 0.15, 0.14, 0.13, 0.12, 0.11, 0.11, 0.10, 0.10, 0.09, 0.09, 0.09],
        18: [0.45, 0.45, 0.45, 0.45, 0.45, 0.41, 0.38, 0.35, 0.33, 0.31, 0.28, 0.26, 0.24, 0.22, 0.21, 0.20, 0.19, 0.18, 0.18, 0.17, 0.16],
        20: [0.68, 0.68, 0.68, 0.68, 0.68, 0.68, 0.66, 0.61, 0.56, 0.54, 0.49, 0.45, 0.42, 0.39, 0.37, 0.35, 0.33, 0.32, 0.30, 0.29, 0.28],
        25: [1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.20, 1.08, 0.99, 0.93, 0.87, 0.82, 0.78, 0.74, 0.71, 0.68, 0.65, 0.63],
        32: [2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 1.90, 1.77, 1.66, 1.57, 1.49, 1.42, 1.36, 1.30, 1.25, 1.21],
        40: [3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 2.80, 2.64, 2.51, 2.39, 2.29, 2.19, 2.11, 2.04],
        50: [5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.39, 5.15, 4.94, 4.76, 4.59],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.55],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78],
    },
    35: {
        10: [0.14, 0.14, 0.14, 0.12, 0.10, 0.09, 0.09, 0.08, 0.08, 0.07, 0.06, 0.06, 0.05, 0.05, 0.05, 0.05, 0.04, 0.04, 0.04, 0.04, 0.04],
        15: [0.28, 0.28, 0.28, 0.28, 0.26, 0.24, 0.23, 0.20, 0.19, 0.18, 0.16, 0.15, 0.14, 0.13, 0.12, 0.12, 0.11, 0.11, 0.10, 0.10, 0.09],
        18: [0.45, 0.45, 0.45, 0.45, 0.45, 0.45, 0.41, 0.38, 0.36, 0.34, 0.31, 0.28, 0.26, 0.24, 0.23, 0.22, 0.21, 0.20, 0.19, 0.18, 0.18],
        20: [0.68, 0.68, 0.68, 0.68, 0.68, 0.68, 0.68, 0.66, 0.62, 0.58, 0.53, 0.49, 0.45, 0.42, 0.40, 0.38, 0.36, 0.35, 0.33, 0.32, 0.31],
        25: [1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.24, 1.18, 1.09, 1.01, 0.94, 0.89, 0.84, 0.80, 0.77, 0.74, 0.71, 0.69],
        32: [2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 2.02, 1.93, 1.81, 1.70, 1.62, 1.54, 1.48, 1.42, 1.36, 1.32],
        40: [3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 3.00, 2.88, 2.73, 2.60, 2.49, 2.39, 2.30, 2.22],
        50: [5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.51, 5.38, 5.18, 5.00],
        65: [8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78, 8.78],
        80: [12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54, 12.54],
        100: [22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78, 22.78],
    },
}


@dataclass
class FixtureBreakdown:
    fixture_key: str
    quantity: int
    loading_unit_each: float

    @property
    def total_loading_units(self) -> float:
        return self.quantity * self.loading_unit_each


@dataclass
class SizingResult:
    fixture_breakdown: List[FixtureBreakdown]
    total_loading_units: float
    demand_flow_lps: float
    pressure_drop_m: float
    adjusted_index_length_m: float
    selected_pressure_drop_table_m: int
    selected_length_column_m: int
    selected_dn: Optional[int]
    pump_required: bool


class PipeSizingError(Exception):
    """Raised for invalid inputs or out-of-range lookups."""


def calculate_pressure_drop(hm: float, hs: float, hx: float) -> float:
    return hm - hs - hx


def adjusted_index_length(index_length_m: float) -> float:
    return index_length_m * 1.5


def interpolate(x1: float, y1: float, x2: float, y2: float, x: float) -> float:
    if x2 == x1:
        return y1
    return y1 + (y2 - y1) * (x - x1) / (x2 - x1)


def lookup_demand_flow(total_fixture_units: float) -> float:
    """Return demand flow in L/s using linear interpolation between tabulated points."""
    table = sorted(DEMAND_FLOW_RATE, key=lambda item: item[0])

    if total_fixture_units <= 0:
        return 0.0

    first_fu, first_flow = table[0]
    last_fu, last_flow = table[-1]

    if total_fixture_units < first_fu:
        raise PipeSizingError(
            f"Total fixture units ({total_fixture_units:.2f}) are below the minimum tabulated value of {first_fu}."
        )

    if total_fixture_units > last_fu:
        raise PipeSizingError(
            f"Total fixture units ({total_fixture_units:.2f}) exceed the maximum tabulated value of {last_fu}."
        )

    for fu, flow in table:
        if total_fixture_units == fu:
            return flow

    for i in range(len(table) - 1):
        fu_1, flow_1 = table[i]
        fu_2, flow_2 = table[i + 1]
        if fu_1 <= total_fixture_units <= fu_2:
            return interpolate(fu_1, flow_1, fu_2, flow_2, total_fixture_units)

    raise PipeSizingError("Demand flow lookup failed.")


def select_pressure_drop_table(pressure_drop_m: float) -> int:
    """Select the most conservative available head table not exceeding the actual pressure drop."""
    available = sorted(PRESSURE_DROP_DATA.keys())
    suitable = [head for head in available if head <= pressure_drop_m]
    if not suitable:
        raise PipeSizingError(
            "Pressure drop is below the minimum available table. The design note requires a pump when pressure drop < 5 m."
        )
    return max(suitable)


def select_length_column(adjusted_length_m: float) -> int:
    """Select the first table length greater than or equal to the adjusted index length."""
    for idx, table_length in enumerate(INDEX_LENGTHS):
        if adjusted_length_m <= table_length:
            return idx
    raise PipeSizingError(
        f"Adjusted index length ({adjusted_length_m:.2f} m) exceeds the maximum table length of {INDEX_LENGTHS[-1]} m."
    )


def select_pipe_dn(demand_flow_lps: float, pressure_drop_table_m: int, length_idx: int) -> Optional[int]:
    """Return the smallest DN with capacity greater than or equal to the demand flow."""
    dn_table = PRESSURE_DROP_DATA[pressure_drop_table_m]
    for dn in sorted(dn_table.keys()):
        available_flow = dn_table[dn][length_idx]
        if demand_flow_lps <= available_flow:
            return dn
    return None


def calculate_fixture_schedule_loading_units(fixture_counts: Dict[str, int]) -> List[FixtureBreakdown]:
    breakdown: List[FixtureBreakdown] = []
    for fixture_key, unit_value in FIXTURE_UNITS.items():
        quantity = fixture_counts.get(fixture_key, 0)
        if quantity < 0:
            raise PipeSizingError(f"Fixture count for '{fixture_key}' cannot be negative.")
        breakdown.append(
            FixtureBreakdown(
                fixture_key=fixture_key,
                quantity=quantity,
                loading_unit_each=unit_value,
            )
        )
    return breakdown


def calculate_total_loading_units(breakdown: List[FixtureBreakdown]) -> float:
    return sum(item.total_loading_units for item in breakdown)


def size_pipe(
    fixture_counts: Dict[str, int],
    hm: float,
    hs: float,
    hx: float,
    index_length_m: float,
) -> SizingResult:
    breakdown = calculate_fixture_schedule_loading_units(fixture_counts)
    total_loading_units = calculate_total_loading_units(breakdown)
    demand_flow = lookup_demand_flow(total_loading_units)
    pressure_drop = calculate_pressure_drop(hm, hs, hx)
    adjusted_length = adjusted_index_length(index_length_m)
    pump_required = pressure_drop < 5

    if pump_required:
        return SizingResult(
            fixture_breakdown=breakdown,
            total_loading_units=total_loading_units,
            demand_flow_lps=demand_flow,
            pressure_drop_m=pressure_drop,
            adjusted_index_length_m=adjusted_length,
            selected_pressure_drop_table_m=-1,
            selected_length_column_m=-1,
            selected_dn=None,
            pump_required=True,
        )

    pressure_drop_table = select_pressure_drop_table(pressure_drop)
    length_idx = select_length_column(adjusted_length)
    selected_dn = select_pipe_dn(demand_flow, pressure_drop_table, length_idx)

    return SizingResult(
        fixture_breakdown=breakdown,
        total_loading_units=total_loading_units,
        demand_flow_lps=demand_flow,
        pressure_drop_m=pressure_drop,
        adjusted_index_length_m=adjusted_length,
        selected_pressure_drop_table_m=pressure_drop_table,
        selected_length_column_m=INDEX_LENGTHS[length_idx],
        selected_dn=selected_dn,
        pump_required=False,
    )


def prompt_int(prompt: str) -> int:
    while True:
        raw = input(prompt).strip()
        try:
            value = int(raw)
            if value < 0:
                print("Please enter 0 or a positive integer.")
                continue
            return value
        except ValueError:
            print("Please enter a whole number.")



def prompt_float(prompt: str) -> float:
    while True:
        raw = input(prompt).strip()
        try:
            return float(raw)
        except ValueError:
            print("Please enter a valid number.")



def prompt_fixture_counts() -> Dict[str, int]:
    print("Enter the number of each fixture type in the schedule:\n")
    fixture_counts: Dict[str, int] = {}
    for fixture_key, unit_value in FIXTURE_UNITS.items():
        display_name = DISPLAY_NAMES.get(fixture_key, fixture_key)
        quantity = prompt_int(f"{display_name} (LU each = {unit_value}): ")
        fixture_counts[fixture_key] = quantity
    return fixture_counts



def print_result(result: SizingResult) -> None:
    print("\n--- Fixture Schedule ---")
    for item in result.fixture_breakdown:
        if item.quantity > 0:
            display_name = DISPLAY_NAMES.get(item.fixture_key, item.fixture_key)
            print(
                f"{display_name}: quantity = {item.quantity}, "
                f"LU each = {item.loading_unit_each:.2f}, "
                f"LU total = {item.total_loading_units:.2f}"
            )

    if all(item.quantity == 0 for item in result.fixture_breakdown):
        print("No fixtures entered.")

    print("\n--- Pipe Sizing Result ---")
    print(f"Total loading units: {result.total_loading_units:.2f}")
    print(f"Demand flow rate: {result.demand_flow_lps:.3f} L/s")
    print(f"Pressure drop: {result.pressure_drop_m:.2f} m")

    if result.pump_required:
        print("Pump required")
        return

    print(f"Adjusted index length used internally: {result.adjusted_index_length_m:.2f} m")
    print(f"Selected pressure drop table: {result.selected_pressure_drop_table_m} m head")
    print(f"Selected index length column: {result.selected_length_column_m} m")

    if result.selected_dn is None:
        print("No DN found in the available pressure-drop tables for this demand flow.")
    else:
        print(f"Selected pipe size: DN {result.selected_dn}")



def main() -> None:
    print("AS3500.1 Pipe Sizing Calculator\n")

    try:
        fixture_counts = prompt_fixture_counts()
        print()
        hm = prompt_float("Minimum head available, Hm (m): ")
        hs = prompt_float("Height of highest fixture outlet, Hs (m): ")
        hx = prompt_float("Minimum head required at fixture outlet, Hx (m): ")
        index_length_m = prompt_float("Index length (m): ")

        result = size_pipe(
            fixture_counts=fixture_counts,
            hm=hm,
            hs=hs,
            hx=hx,
            index_length_m=index_length_m,
        )
        print_result(result)

    except PipeSizingError as exc:
        print(f"\nError: {exc}")


def size_pipe_ht(
    fixture_counts: Dict[str, int],
    hm: float,
    hs: float,
    hx: float,
    index_length_m: float,
) -> dict:
    """Size a water main using AS 3500.1 pressure drop tables. Returns a result dict."""
    result = size_pipe(fixture_counts, hm, hs, hx, index_length_m)

    fixture_summary = {
        DISPLAY_NAMES.get(item.fixture_key, item.fixture_key): {
            "quantity": item.quantity,
            "lu_each": item.loading_unit_each,
            "lu_total": item.total_loading_units,
        }
        for item in result.fixture_breakdown
        if item.quantity > 0
    }

    return {
        "inputs": {
            "hm_m": hm,
            "hs_m": hs,
            "hx_m": hx,
            "index_length_m": index_length_m,
            "adjusted_index_length_m": result.adjusted_index_length_m,
        },
        "fixture_summary": fixture_summary,
        "total_loading_units": result.total_loading_units,
        "demand_flow_lps": result.demand_flow_lps,
        "pressure_drop_m": result.pressure_drop_m,
        "pump_required": result.pump_required,
        "selected_dn": result.selected_dn,
        "selected_pressure_drop_table_m": result.selected_pressure_drop_table_m,
        "selected_length_column_m": result.selected_length_column_m,
        "methodology_note": (
            "AS 3500.1—2021 Table 3.1 (Loading Units), Table 3.2 (Demand Flow Rate), "
            "Pressure Drop Table method. Index length multiplied by 1.5 internally. "
            "Available pressure drop = Hm − Hs − Hx. Pump required when drop < 5 m head."
        ),
    }


def format_result(result: dict) -> str:
    """Format a size_pipe_ht result dict as a plain-text calculation note."""
    lines = [
        "AS 3500.1 Pipe Sizing — Pressure Drop Table Method",
        "=" * 50,
    ]
    inputs = result.get("inputs", {})
    if inputs:
        lines.append("INPUTS:")
        for k, v in inputs.items():
            lines.append(f"  {k}: {v}")
        lines.append("")

    fixtures = result.get("fixture_summary", {})
    if fixtures:
        lines.append("FIXTURE SCHEDULE:")
        for name, data in fixtures.items():
            lines.append(
                f"  {name}: qty={data['quantity']}, "
                f"LU each={data['lu_each']:.2f}, "
                f"LU total={data['lu_total']:.2f}"
            )
        lines.append("")

    lines.append("RESULTS:")
    lines.append(f"  Total loading units:    {result.get('total_loading_units', 0):.2f} LU")
    lines.append(f"  Demand flow rate:       {result.get('demand_flow_lps', 0):.3f} L/s")
    lines.append(f"  Available pressure drop:{result.get('pressure_drop_m', 0):.2f} m head")

    if result.get("pump_required"):
        lines.append("  *** PUMP REQUIRED — pressure drop < 5 m head ***")
    else:
        dn = result.get("selected_dn")
        if dn:
            lines.append(f"  Selected pipe size:     DN {dn}")
        else:
            lines.append("  No DN found — demand flow exceeds all table entries.")
        lines.append(f"  Table used:             {result.get('selected_pressure_drop_table_m', '-')} m head")
        lines.append(f"  Length column used:     {result.get('selected_length_column_m', '-')} m")

    note = result.get("methodology_note", "")
    if note:
        lines.append(f"\nMETHODOLOGY:\n  {note}")

    return "\n".join(lines)


if __name__ == "__main__":
    main()
