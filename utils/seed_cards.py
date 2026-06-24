"""
Meridian — Seed knowledge cards for the Knowledge Hub.

Populates the knowledge base with a curated starter set of engineering reference
cards so the Browse page is not empty on first run. Seed cards are manually
authored with accurate values — not AI-generated.

Run directly to seed:
    python utils/seed_cards.py
"""

from __future__ import annotations

from utils.knowledge_cards import add_card, load_cards

SEED_CARDS: list[dict] = [
    # ── Mechanical ────────────────────────────────────────────────────────────
    {
        "title": "Duct Sizing — Equal Friction Method",
        "topic": "Duct Sizing",
        "discipline": "mechanical",
        "tags": ["CIBSE Guide B", "equal friction", "pressure drop", "duct velocity"],
        "summary": (
            "The equal friction method sizes ducts so that pressure drop per unit length "
            "is constant throughout the system, typically 0.8–1.2 Pa/m for HVAC distribution."
        ),
        "content": (
            "## Equal Friction Duct Sizing\n\n"
            "**Method:** Select duct sizes so that friction loss is the same per metre of run.\n\n"
            "**Target friction rate:** 0.8–1.2 Pa/m for supply/return mains (CIBSE Guide B recommendation).\n\n"
            "**Velocity limits (CIBSE Guide B):**\n"
            "- Main ducts: 5–8 m/s (office), up to 10 m/s (plant rooms)\n"
            "- Branch ducts: 3–5 m/s\n"
            "- Final connections: 1.5–3 m/s\n\n"
            "**Noise criterion:** Limit velocity to ≤ 4 m/s near occupied spaces for NR35.\n\n"
            "**Procedure:** Start from the index run (longest path), size each section at "
            "0.8–1.2 Pa/m, then balance branches using dampers.\n\n"
            "**Reference:** CIBSE Guide B Section 3 — Duct Sizing."
        ),
        "source": "CIBSE Guide B",
        "source_page": "Section 3",
    },
    {
        "title": "Office Outdoor Air Ventilation Rate",
        "topic": "Ventilation",
        "discipline": "mechanical",
        "tags": ["AS 1668.2", "outdoor air", "office", "Cl. 4.3", "Table 2"],
        "summary": (
            "AS 1668.2 requires a minimum outdoor air supply to occupied office spaces "
            "of 10 L/s per person plus 0.5 L/s per m² of floor area."
        ),
        "content": (
            "## Office Outdoor Air — AS 1668.2\n\n"
            "**Design OA rate** = max(occupant-based, area-based)\n\n"
            "**Occupant-based:** 10 L/s per person [AS 1668.2 Table 2]\n\n"
            "**Area-based:** 0.5 L/s per m² net floor area [AS 1668.2 Table 2]\n\n"
            "**Governing criterion:** Take the greater of the two results per Cl. 4.3.\n\n"
            "**Worked example:** 200 m² open plan, 20 occupants:\n"
            "- Occupant OA = 20 × 10 = 200 L/s\n"
            "- Area OA = 200 × 0.5 = 100 L/s\n"
            "- Design OA = 200 L/s\n\n"
            "**Reference:** AS 1668.2 Table 2, Cl. 4.3."
        ),
        "source": "AS 1668.2",
        "source_page": "Table 2, Cl. 4.3",
    },
    {
        "title": "Carpark Ventilation Requirements",
        "topic": "Ventilation",
        "discipline": "mechanical",
        "tags": ["AS 1668.2-2012", "carpark", "Cl. 4.4.3", "L/s", "simple method", "Table 4.1"],
        "summary": (
            "AS 1668.2-2012 Cl. 4.4.3 (simple method) sizes carpark ventilation in L/s as "
            "the greatest of 400×n1×P, 2000, and 2.5×A — valid only for car parks with "
            "40 or fewer spaces, no special vehicle population, and no attendant parking."
        ),
        "content": (
            "## Carpark Ventilation — AS 1668.2-2012 Cl. 4.4.3 (simple method)\n\n"
            "**Eligibility (bounded alternative to the detailed method, Cl. 4.4.4):** "
            "valid only when ALL of the following hold — n1 (parking spaces) ≤ 40, "
            "no special vehicle population, no attendant parking.\n\n"
            "**Minimum airflow (L/s)** = greatest of:\n"
            "- (a) 400 × n1 × P\n"
            "- (b) 2000\n"
            "- (c) 2.5 × A\n\n"
            "where n1 = number of parking spaces (Cl. 4.3.2), P = parking usage factor "
            "[AS 1668.2-2012 Table 4.1], A = area of the zone/level (m²).\n\n"
            "**Table 4.1 — parking usage factor (P) by category:**\n"
            "| Category | P |\n|---|---|\n"
            "| Residential | 0.3 |\n"
            "| Commercial | 0.5 |\n"
            "| Retail / food and drink | 0.7 |\n"
            "| Entertainment / sports | 1.0 |\n"
            "| Vehicle depots | 2.4 |\n\n"
            "**Caveat (vehicle depots):** P=2.4 assumes vehicles are left idling for a "
            "significant period — a lower figure may apply otherwise; confirm against "
            "Table 4.1 before using 2.4.\n\n"
            "**If ineligible:** use the detailed (contaminant-generation) method "
            "[AS 1668.2-2012 Cl. 4.4.4] instead — do not apply the simple-method figure.\n\n"
            "**Reference:** AS 1668.2-2012 Cl. 4.4.3, Table 4.1."
        ),
        "source": "AS 1668.2-2012",
        "source_page": "Cl. 4.4.3",
    },
    {
        "title": "Natural Ventilation — Simple Procedure",
        "topic": "Natural Ventilation",
        "discipline": "mechanical",
        "tags": ["AS 1668.4", "natural ventilation", "Cl. 3.4", "opening area"],
        "summary": (
            "AS 1668.4 Cl. 3.4 requires openable window areas as a percentage of floor area, "
            "with safety factors of 5% for Class 1/2/4 and 10% for Class 5–9 buildings."
        ),
        "content": (
            "## Natural Ventilation Simple Procedure — AS 1668.4 Cl. 3.4\n\n"
            "**Safety factors:**\n"
            "| Building Class | Factor |\n|---|---|\n"
            "| Class 1, 2, 4 | 5% |\n"
            "| Class 5–9 | 10% |\n"
            "| Classroom <16 yrs | 12.5% |\n\n"
            "**Arrangements (Cl. 3.2):**\n"
            "- **Direct** (Cl. 3.2.1): External opening ≥ sf × floor area\n"
            "- **Borrowed** (Cl. 3.2.2): Internal opening = 2 × sf × area_B; "
            "External = sf × (area_A + area_B)\n"
            "- **Flowthrough** (Cl. 3.2.3): Each external ≥ sf × total combined area\n\n"
            "**Reference:** AS 1668.4—2012 Cl. 3.4."
        ),
        "source": "AS 1668.4—2012",
        "source_page": "Cl. 3.4",
    },
    {
        "title": "Cooling Load Rules of Thumb",
        "topic": "Cooling Load",
        "discipline": "mechanical",
        "tags": ["AIRAH DA20", "cooling load", "rule of thumb", "W/m²"],
        "summary": (
            "Preliminary cooling load estimates for commercial buildings typically range "
            "from 80–130 W/m² gross floor area depending on use and glazing ratio."
        ),
        "content": (
            "## Cooling Load Rules of Thumb — AIRAH DA20\n\n"
            "**Commercial buildings (typical ranges):**\n"
            "| Occupancy | W/m² GFA |\n|---|---|\n"
            "| Office (typical) | 80–100 |\n"
            "| Office (high glazing) | 100–130 |\n"
            "| Retail (enclosed mall) | 100–150 |\n"
            "| Hotel guestroom | 70–90 |\n"
            "| Restaurant | 150–250 |\n"
            "| Server room / data | 500–1500 |\n\n"
            "**Apply only for early feasibility** — use detailed load calculations "
            "per AIRAH DA20 or AS 1374 for design documentation.\n\n"
            "**Key drivers:** Solar gain (orientation, glazing), internal loads "
            "(lighting, equipment, occupancy), and infiltration.\n\n"
            "**Reference:** AIRAH DA20 — Load Estimation."
        ),
        "source": "AIRAH DA20",
        "source_page": "Section 3",
    },
    {
        "title": "Chilled Water System Delta-T Design",
        "topic": "Chilled Water",
        "discipline": "mechanical",
        "tags": ["AIRAH DA17", "chilled water", "delta-T", "CHWST", "CHWR"],
        "summary": (
            "Standard chilled water systems use 6°C ΔT with supply at 6°C and return "
            "at 12°C. Higher ΔT (10–14°C) reduces flow rates and pumping energy."
        ),
        "content": (
            "## Chilled Water Delta-T — AIRAH DA17\n\n"
            "**Standard design (AIRAH DA17):**\n"
            "- CHWST (supply): 6°C\n"
            "- CHWR (return): 12°C\n"
            "- ΔT: 6°C\n\n"
            "**Flow rate:** Q = kW / (4.187 × ΔT) [L/s], where 4.187 kJ/(kg·K)\n\n"
            "**High ΔT designs (10–14°C):**\n"
            "- Significantly reduced flow rate and pipe sizes\n"
            "- Lower pumping energy\n"
            "- Larger coil surface area required\n"
            "- Preferred for variable flow systems (AIRAH DA17 recommendation)\n\n"
            "**Variable flow:** Use differential pressure control valves at coils "
            "and bypass at chillers.\n\n"
            "**Reference:** AIRAH DA17 — Chilled Water Systems."
        ),
        "source": "AIRAH DA17",
        "source_page": "Section 4",
    },
    {
        "title": "Supply Air Temperature Differential",
        "topic": "Air Side Design",
        "discipline": "mechanical",
        "tags": ["DA09", "supply air", "temperature differential", "comfort cooling"],
        "summary": (
            "Comfort cooling typically uses supply air 8–14°C below room temperature. "
            "AIRAH DA09 Carrier method gives the leaving coil conditions from ESHF."
        ),
        "content": (
            "## Supply Air Temperature Differential — AIRAH DA09\n\n"
            "**Typical ΔT for comfort cooling:** 8–14°C below room set point\n\n"
            "**Common design point:** Room 24°C DB, supply 12–14°C → ΔT = 10–12°C\n\n"
            "**Carrier method (AIRAH DA09 Sect. 9):**\n"
            "- ERSH = Effective Room Sensible Heat [W]\n"
            "- ERLH = Effective Room Latent Heat [W]\n"
            "- ESHF = ERSH / (ERSH + ERLH)\n"
            "- ADP from ESHF line intersection with saturation curve\n"
            "- EDB (entering) and LDB (leaving) from Eq. 31/32\n\n"
            "**Key constants:**\n"
            "- Sensible capacity: 1.20 × L/s × ΔT [W]\n"
            "- Latent capacity: 3.0 × L/s × Δω [W], where ω in g/kg\n\n"
            "**Reference:** AIRAH DA09 Section 9, Equations 4–36."
        ),
        "source": "AIRAH DA09",
        "source_page": "Section 9",
    },
    {
        "title": "HVAC Plant Room Space Allowance",
        "topic": "Plant Room",
        "discipline": "mechanical",
        "tags": ["CIBSE Guide B", "plant room", "space allowance", "GFA"],
        "summary": (
            "HVAC plant rooms typically require 3–5% of gross floor area for central "
            "plant, plus roof plant and riser allowances per CIBSE Guide B."
        ),
        "content": (
            "## HVAC Plant Room Space Allowance — CIBSE Guide B\n\n"
            "**Central plant room:** 3–5% of GFA (CIBSE Guide B rule of thumb)\n\n"
            "**Air handling units (AHU):**\n"
            "- Allow 1.5–2.0× AHU footprint for maintenance access\n"
            "- Minimum 1.2 m clear around all sides\n"
            "- Coil pull-out space equal to coil depth on one end\n\n"
            "**Roof plant:**\n"
            "- Cooling towers: 1.5 m from parapet, 3 m between towers\n"
            "- Condenser units: 1 m clearance on intake side, 1.5 m on discharge\n\n"
            "**Riser shafts:** Typically 0.5–1.0% of GFA per riser\n\n"
            "**Note:** Confirm with structural engineer for slab loadings "
            "(chiller 5–15 kN/m², cooling tower 10–20 kN/m²).\n\n"
            "**Reference:** CIBSE Guide B — Plant and Equipment."
        ),
        "source": "CIBSE Guide B",
        "source_page": "Plant and Equipment section",
    },

    # ── Hydraulic ─────────────────────────────────────────────────────────────
    {
        "title": "Cold Water Pipe Velocity Limits",
        "topic": "Pipe Sizing",
        "discipline": "hydraulic",
        "tags": ["AS 3500.1", "velocity", "Cl. 3.4.3", "pipe sizing"],
        "summary": (
            "AS 3500.1 Cl. 3.4.3 limits cold water pipe velocity to 3.0 m/s maximum "
            "to prevent noise, erosion, and pressure surge damage."
        ),
        "content": (
            "## Pipe Velocity Limits — AS 3500.1 Cl. 3.4.3\n\n"
            "**Maximum velocity:** 3.0 m/s [AS 3500.1—2021 Cl. 3.4.3]\n\n"
            "**Preferred design velocity:** 1.5–2.5 m/s for most applications\n\n"
            "**Velocity formula:** v = Q / A = Q / (π × r²)\n"
            "where Q = flow [m³/s], r = internal radius [m]\n\n"
            "**Noise note:** Velocities > 2.5 m/s in copper pipes near occupied areas "
            "can produce objectionable flow noise — check noise-sensitive locations.\n\n"
            "**Erosion corrosion:** Limit to 1.5 m/s for copper in high-chlorine water.\n\n"
            "**Check also:** Minimum residual pressure at furthest outlet "
            "[AS 3500.1 Cl. 7.4.1 — 100 kPa minimum].\n\n"
            "**Reference:** AS 3500.1—2021 Cl. 3.4.3."
        ),
        "source": "AS 3500.1—2021",
        "source_page": "Cl. 3.4.3",
    },
    {
        "title": "Minimum Residual Water Pressure",
        "topic": "Pipe Sizing",
        "discipline": "hydraulic",
        "tags": ["AS 3500.1", "residual pressure", "Cl. 7.4.1", "100 kPa"],
        "summary": (
            "AS 3500.1 Cl. 7.4.1 requires a minimum residual pressure of 100 kPa "
            "at the furthest and highest fixture outlet in the installation."
        ),
        "content": (
            "## Minimum Residual Pressure — AS 3500.1 Cl. 7.4.1\n\n"
            "**Minimum residual pressure:** 100 kPa at the furthest/highest outlet\n\n"
            "**Pressure check:** P_residual = P_static − ΔP_friction − ΔP_elevation\n\n"
            "where:\n"
            "- P_static = mains pressure at connection [kPa]\n"
            "- ΔP_friction = friction loss through index run [kPa]\n"
            "- ΔP_elevation = ρgh = 9.81 × height [kPa] per metre of rise\n\n"
            "**Note:** 10 m of height ≈ 98 kPa static head loss\n\n"
            "**High-rise buildings:** Above approximately 7 floors, booster pumps "
            "are required to maintain 100 kPa at upper outlets.\n\n"
            "**Maximum static pressure:** 500 kPa at any outlet "
            "[AS 3500.1 Cl. 7.4.2] — PRVs required above this.\n\n"
            "**Reference:** AS 3500.1—2021 Cl. 7.4.1."
        ),
        "source": "AS 3500.1—2021",
        "source_page": "Cl. 7.4.1",
    },
    {
        "title": "Hot Water Storage Temperature",
        "topic": "Hot Water",
        "discipline": "hydraulic",
        "tags": ["AS 3500.4", "storage temperature", "legionella", "60°C"],
        "summary": (
            "AS 3500.4 requires hot water storage temperature to be maintained at "
            "≥60°C to control Legionella bacteria growth risk."
        ),
        "content": (
            "## Hot Water Storage Temperature — AS 3500.4\n\n"
            "**Minimum storage temperature:** 60°C [AS 3500.4]\n\n"
            "**Legionella risk zone:** 20°C–50°C — bacteria can proliferate rapidly\n\n"
            "**Pasteurisation:** Legionella is killed at:\n"
            "- 60°C within 2 minutes\n"
            "- 70°C instantly\n\n"
            "**Outlet temperature:** Must not exceed 50°C at general outlets "
            "(45°C for aged-care residential, health-care patient-care, early-childhood/"
            "school, and designated accessible facilities) — requires TMV "
            "[PCA B2D5, NCC 2022 Volume Three; AS/NZS 3500.4 Cl. 1.11.1 deferral]\n\n"
            "**Practical implication:**\n"
            "- Store at 60–65°C\n"
            "- Temper with TMV at each outlet or zone\n"
            "- Weekly thermal flush at ≥70°C for large systems (AS/NZS 3666 recommendation)\n\n"
            "**Reference:** AS 3500.4, AS/NZS 3666.1."
        ),
        "source": "AS 3500.4",
        "source_page": "",
    },
    {
        "title": "TMV Outlet Temperature Requirements",
        "topic": "Hot Water",
        "discipline": "hydraulic",
        "tags": ["PCA B2D5", "NCC Volume Three", "TMV", "AS 3500.4 Cl. 1.11.1", "outlet temperature"],
        "summary": (
            "Thermostatic mixing valves (TMVs) are required where hot water supply "
            "exceeds the PCA B2D5 outlet temperature limits: ≤50°C general, ≤45°C for "
            "aged-care, health-care, early-childhood/school, and accessible facilities."
        ),
        "content": (
            "## TMV Outlet Temperature — PCA B2D5 (NCC 2022 Volume Three)\n\n"
            "**Maximum outlet temperatures:**\n"
            "| Outlet Type | Max Temp |\n|---|---|\n"
            "| General residential/commercial | 50°C |\n"
            "| Aged-care residential / health-care patient-care | 45°C |\n"
            "| Early-childhood / school (areas used by children) | 45°C |\n"
            "| Designated accessible facilities | 45°C |\n\n"
            "**TMV required when:** Supply temperature exceeds the outlet limit "
            "for that outlet type.\n\n"
            "**TMV standard:** AS 4032 series (TMV1, TMV2, TMV3 levels)\n\n"
            "**Source:** The limit itself is set by PCA B2D5 (NCC 2022 Volume Three). "
            "AS/NZS 3500.4 Cl. 1.11.1 is only the deferral pointer to the PCA — it does "
            "not set the temperature. Do not attribute the limit to AS/NZS 3500.4 "
            "Cl. 10.2 (storage delivery temperature, a different requirement) or "
            "Cl. 3.3 (TMV installation, no temperature).\n\n"
            "**Legionella check:** If storage < 60°C, flag Legionella risk "
            "[AS/NZS 3500.4 Cl. 10.2] even if TMV limits outlet temperature.\n\n"
            "**Reference:** PCA B2D5 (NCC 2022 Volume Three); AS/NZS 3500.4 Cl. 1.11.1."
        ),
        "source": "PCA B2D5 (NCC 2022 Volume Three)",
        "source_page": "B2D5",
    },
    {
        "title": "Stormwater Rational Method",
        "topic": "Stormwater",
        "discipline": "hydraulic",
        "tags": ["AS 3500.3", "rational method", "Q=CIA/360", "Cl. 3.2"],
        "summary": (
            "Peak stormwater flow is calculated using Q = CIA/360, where C is the "
            "runoff coefficient, I is rainfall intensity (mm/hr), and A is catchment area (m²)."
        ),
        "content": (
            "## Stormwater Rational Method — AS 3500.3 Cl. 3.2\n\n"
            "**Formula:** Q = C × I × A / 360\n\n"
            "where:\n"
            "- Q = peak flow [L/s]\n"
            "- C = runoff coefficient (dimensionless)\n"
            "- I = rainfall intensity [mm/hr] at time of concentration\n"
            "- A = catchment area [m²]\n\n"
            "**Typical runoff coefficients:**\n"
            "| Surface | C |\n|---|---|\n"
            "| Metal roof | 0.95 |\n"
            "| Concrete/asphalt | 0.90 |\n"
            "| Lawn (flat) | 0.35 |\n"
            "| Garden bed | 0.20 |\n\n"
            "**Design AEP:** 1% AEP (1-in-100 year) for most hydraulic design.\n\n"
            "**Rainfall intensity:** Obtain site-specific IFD data from the BoM "
            "IFD portal — do not use generic tables for design submissions.\n\n"
            "**Reference:** AS 3500.3—2018 Cl. 3.2."
        ),
        "source": "AS 3500.3—2018",
        "source_page": "Cl. 3.2",
    },
    {
        "title": "Sanitary Drainage Grade Requirements",
        "topic": "Drainage",
        "discipline": "hydraulic",
        "tags": ["AS 3500.2", "drainage grade", "fall", "DN100"],
        "summary": (
            "AS 3500.2 requires minimum grades for sanitary drains: 1 in 60 (1.67%) "
            "for DN100 and 1 in 80 (1.25%) for DN150 connections."
        ),
        "content": (
            "## Sanitary Drainage Grades — AS 3500.2\n\n"
            "**Minimum drain grades:**\n"
            "| Pipe Size | Minimum Grade |\n|---|---|\n"
            "| DN65–DN80 | 1 in 40 (2.5%) |\n"
            "| DN100 | 1 in 60 (1.67%) |\n"
            "| DN150 | 1 in 80 (1.25%) |\n"
            "| DN200+ | 1 in 150 (0.67%) |\n\n"
            "**Maximum grade:** Avoid grades steeper than 1 in 10 (10%) — can cause "
            "self-scouring and solids deposition.\n\n"
            "**Self-cleansing velocity:** Minimum 0.7 m/s at part-full flow.\n\n"
            "**Invert levels:** Allow 150 mm cover over pipe crown in concrete slabs "
            "and 300 mm in trafficked areas.\n\n"
            "**Reference:** AS 3500.2 Cl. 3.3."
        ),
        "source": "AS 3500.2",
        "source_page": "Cl. 3.3",
    },
    {
        "title": "Backflow Prevention Device Selection",
        "topic": "Backflow Prevention",
        "discipline": "hydraulic",
        "tags": ["AS 3500.1", "backflow", "hazard rating", "RPZ", "DCV"],
        "summary": (
            "AS 3500.1 requires backflow prevention devices selected by hazard level: "
            "RPZ for high hazard, DCVC for medium, and check valves for low hazard connections."
        ),
        "content": (
            "## Backflow Prevention — AS 3500.1\n\n"
            "**Hazard classification:**\n"
            "| Hazard | Device | Example |\n|---|---|---|\n"
            "| High | Reduced Pressure Zone (RPZ) | Irrigation, fire hydrant, chemical dosing |\n"
            "| Medium | Double Check Valve (DCV) | Commercial HWS, HVAC top-up |\n"
            "| Low | Single check valve | Most domestic connections |\n\n"
            "**High hazard examples (RPZ required):**\n"
            "- Cooling tower makeup\n"
            "- Chemical dosing systems\n"
            "- Fire hydrant/sprinkler connections\n"
            "- Irrigation with pesticides/fertilisers\n"
            "- Swimming pool connections\n\n"
            "**RPZ testing:** Annual third-party test required by most water authorities.\n\n"
            "**Location:** RPZ valves must be installed in accessible locations "
            "with downstream tundish to floor drain (air gap minimum 25 mm).\n\n"
            "**Reference:** AS 3500.1 Section 8, AS/NZS 2845 series."
        ),
        "source": "AS 3500.1",
        "source_page": "Section 8",
    },
    {
        "title": "Legionella Risk Management — Cooling Towers",
        "topic": "Legionella",
        "discipline": "hydraulic",
        "tags": ["AS/NZS 3666", "legionella", "cooling tower", "WMP", "water treatment"],
        "summary": (
            "AS/NZS 3666.1 requires a Water Management Plan (WMP) for cooling tower systems, "
            "including chemical treatment, monthly Legionella testing, and annual audits."
        ),
        "content": (
            "## Cooling Tower Legionella Risk — AS/NZS 3666.1\n\n"
            "**Regulatory requirement:** Water Management Plan (WMP) required for "
            "all cooling tower systems [AS/NZS 3666.1].\n\n"
            "**Minimum WMP elements:**\n"
            "- System description and risk assessment\n"
            "- Disinfection and chemical treatment program\n"
            "- Biological monitoring protocol\n"
            "- Emergency response procedure\n\n"
            "**Monitoring frequency:**\n"
            "| Test | Frequency |\n|---|---|\n"
            "| Water samples (Legionella) | Monthly minimum |\n"
            "| Physical/chemical | Weekly |\n"
            "| System audit | Annual |\n\n"
            "**Target Legionella count:** < 10 CFU/mL (some authorities: < 1 CFU/mL)\n\n"
            "**Action level:** Remedial action if > 100 CFU/mL; immediate shutdown if > 1000 CFU/mL.\n\n"
            "**Reference:** AS/NZS 3666.1—2011."
        ),
        "source": "AS/NZS 3666.1—2011",
        "source_page": "",
    },
]


def seed_knowledge_base() -> None:
    """Populate the knowledge base with seed cards if fewer than 5 cards exist."""
    existing = load_cards()
    if len(existing) >= 5:
        print(f"Knowledge base already has {len(existing)} cards — skipping seed.")
        return

    added = 0
    for card_data in SEED_CARDS:
        add_card(card_data)
        added += 1

    print(f"Seeded knowledge base with {added} cards.")


if __name__ == "__main__":
    seed_knowledge_base()
