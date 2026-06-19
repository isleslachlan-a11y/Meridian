"""
constants.py
============
Physical and engineering constants for the HVAC psychrometric application.
All values are in SI units unless noted.

References:
  - ASHRAE Fundamentals Handbook 2021
  - ISO 5801 / CIBSE Guide A
"""

# ---------------------------------------------------------------------------
# Atmospheric conditions
# ---------------------------------------------------------------------------
PATM_KPA: float = 101.325          # Standard atmospheric pressure [kPa]
PATM_PA:  float = 101_325.0        # Standard atmospheric pressure [Pa]

# ---------------------------------------------------------------------------
# Air / water vapour physical constants
# ---------------------------------------------------------------------------
R_AIR:    float = 287.058          # Specific gas constant – dry air [J/(kg·K)]
R_WATER:  float = 461.522          # Specific gas constant – water vapour [J/(kg·K)]
EPSILON:  float = R_AIR / R_WATER  # Ratio of molecular masses ≈ 0.621945

CP_AIR:   float = 1.006            # Specific heat of dry air [kJ/(kg·K)]
CP_WATER: float = 1.805            # Specific heat of water vapour [kJ/(kg·K)]
HFG_0:    float = 2501.0           # Latent heat of vaporisation at 0 °C [kJ/kg]

# ---------------------------------------------------------------------------
# Unit conversion helpers
# ---------------------------------------------------------------------------
KELVIN_OFFSET: float = 273.15      # °C → K  (T_K = T_C + 273.15)

# ---------------------------------------------------------------------------
# HVAC / air-side constants (approximate for standard air at ~20 °C)
# ---------------------------------------------------------------------------
# Specific volume of standard air at 20 °C, 50 % RH ≈ 0.8333 m³/kg
# Mass-flow approximation factor used in simplified sensible-heat equation:
#   Q_sensible [W] = RHO_CP_FACTOR [W·s/(m³·K)] × V [m³/s] × ΔT [K]
#
# RHO_CP_FACTOR ≈ ρ × Cp = 1.2 kg/m³ × 1006 J/(kg·K) ≈ 1207 W·s/(m³·K)
# The specification uses the rounded value 1200.
RHO_CP_FACTOR: float = 1200.0      # [W·s/(m³·K)]  –  Q = 1200 × Vs × ΔT

# Latent heat factor for volumetric airflow:
#   Q_latent [W] = RHO_HFG_FACTOR × V [m³/s] × Δω [kg/kg]
# ρ × h_fg ≈ 1.2 × 2501 000 ≈ 3 001 200  →  rounded to 3 010 000
RHO_HFG_FACTOR: float = 3_010_000.0   # [W·s/m³]

# ---------------------------------------------------------------------------
# Saturation pressure coefficients (ASHRAE 2021, Ch. 1, Eq. 5 & 6)
# Valid range: −100 °C to +200 °C
# ---------------------------------------------------------------------------
# Coefficients for ice  (T < 0 °C)  – Eq. 5
C_ICE = (
    -5.6745359e+03,   # C1
    6.3925247e+00,    # C2
    -9.6778430e-03,   # C3
     6.2215701e-07,   # C4
     2.0747825e-09,   # C5
    -9.4840240e-13,   # C6
     4.1635019e+00,   # C7
)

# Coefficients for liquid water  (T ≥ 0 °C)  – Eq. 6
C_LIQ = (
    -5.8002206e+03,   # C8
     1.3914993e+00,   # C9
    -4.8640239e-02,   # C10
     4.1764768e-05,   # C11
    -1.4452093e-08,   # C12
     6.5459673e+00,   # C13
)

# ---------------------------------------------------------------------------
# Chart display defaults
# ---------------------------------------------------------------------------
CHART_DB_MIN:  float = -10.0       # Psychrometric chart X-axis minimum [°C]
CHART_DB_MAX:  float =  50.0       # Psychrometric chart X-axis maximum [°C]
CHART_W_MIN:   float =   0.0       # Specific humidity minimum [g/kg]
CHART_W_MAX:   float =  30.0       # Specific humidity maximum [g/kg]
RH_CURVES:     tuple  = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)

# ---------------------------------------------------------------------------
# Numerical solver tolerances
# ---------------------------------------------------------------------------
ADP_TOL:    float = 1e-6           # Convergence tolerance for ADP solver
ADP_MAXITER: int  = 500            # Maximum iterations
BF_MIN:     float = 0.05           # Minimum realistic bypass factor
BF_MAX:     float = 0.30           # Maximum realistic bypass factor
