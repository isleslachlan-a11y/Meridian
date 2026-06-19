"""
hvac_calcs.py
=============
HVAC engineering calculations for a mixed-air cooling / dehumidification
system.  Implements:
 
  - Sensible / latent heat factors (RSHF, GSHF, ESHF)
  - Outdoor air heat loads (OATH, OASH, OALH)
  - Grand total heat (GTH)
  - Supply airflow from room sensible heat
  - Return and mixed-air states
  - Bypass factor
  - Coil leaving air state
  - Optional reheat
 
All values are in SI units (W, kJ/kg, m³/s, °C, kg_w/kg_da).
 
Reference: ASHRAE Handbook of Fundamentals 2021, Chapters 1 and 18.
"""
 
from __future__ import annotations
 
import warnings
from dataclasses import dataclass
from typing import Optional
 
from constants import RHO_CP_FACTOR, RHO_HFG_FACTOR, PATM_KPA
from psychrometrics import PsychrometricState
 
 
# ===========================================================================
# Result container
# ===========================================================================
 
@dataclass
class HVACResults:
    """
    Holds all intermediate and final HVAC calculation results.
 
    Quantities
    ----------
    rsh         : Room sensible heat load              [W]
    rlh         : Room latent heat load                [W]
    rshf        : Room sensible heat factor            [−]
    oash        : Outdoor air sensible heat            [W]
    oalh        : Outdoor air latent heat              [W]
    oath        : Outdoor air total heat               [W]
    gth         : Grand total heat                     [W]
    esh         : Effective sensible heat              [W]
    elh         : Effective latent heat                [W]
    eshf        : Effective sensible heat factor       [−]
    eshf_clamped: True if ESHF was out of range and clamped [bool]
    vs          : Supply airflow                       [m³/s]
    v_outdoor   : Outdoor (fresh) airflow              [m³/s]
    v_return    : Return airflow                       [m³/s]
    bf          : Coil bypass factor                   [−]
    outdoor     : Outdoor air state
    room        : Room (indoor) air state
    mixed       : Mixed air state (OA + RA)
    adp         : Apparatus dew point state
    leaving_coil: Air state leaving cooling coil
    supply      : Supply air state (after optional reheat)
    reheat_w    : Reheat added                         [W]  (0 if none)
    """
    rsh:           float = 0.0
    rlh:           float = 0.0
    rshf:          float = 0.0
    oash:          float = 0.0
    oalh:          float = 0.0
    oath:          float = 0.0
    gth:           float = 0.0
    esh:           float = 0.0
    elh:           float = 0.0
    eshf:          float = 0.0
    eshf_clamped:  bool  = False
    vs:            float = 0.0
    v_outdoor:     float = 0.0
    v_return:      float = 0.0
    bf:            float = 0.0
    outdoor:       Optional[PsychrometricState] = None
    room:          Optional[PsychrometricState] = None
    mixed:         Optional[PsychrometricState] = None
    adp:           Optional[PsychrometricState] = None
    leaving_coil:  Optional[PsychrometricState] = None
    supply:        Optional[PsychrometricState] = None
    reheat_w:      float = 0.0
 
 
# ===========================================================================
# Core HVAC calculation functions
# ===========================================================================
 
def calc_rshf(rsh: float, rlh: float) -> float:
    """
    Room Sensible Heat Factor.
 
        RSHF = RSH / (RSH + RLH)
 
    Parameters
    ----------
    rsh : Room sensible heat [W].
    rlh : Room latent heat   [W].
 
    Returns
    -------
    float : RSHF [0–1].
    """
    total = rsh + rlh
    return rsh / total if total > 0 else 1.0
 
 
def calc_outdoor_air_heat(
        outdoor: PsychrometricState,
        room:    PsychrometricState,
        v_outdoor: float,
        patm_kpa: float = PATM_KPA,
) -> tuple[float, float, float]:
    """
    Outdoor air sensible, latent, and total heat loads [W].
 
        OASH  = RHO_CP_FACTOR  [W·s/(m³·K)] × Vo [m³/s] × (T_oa − T_room) [K]
        OALH  = RHO_HFG_FACTOR [W·s/m³]     × Vo [m³/s] × (W_oa − W_room) [kg/kg]
        OATH  = OASH + OALH
 
    Both factors are imported from constants so the unit basis is consistent
    with calc_supply_airflow and calc_effective_sensible_heat throughout the
    codebase.  OASH or OALH can be negative when the outdoor condition is
    cooler/drier than the room — the caller should interpret this accordingly.
 
    Parameters
    ----------
    outdoor   : Outdoor air psychrometric state.
    room      : Room air psychrometric state.
    v_outdoor : Outdoor airflow [m³/s].
    patm_kpa  : Atmospheric pressure [kPa] (reserved for future density calc).
 
    Returns
    -------
    (oash, oalh, oath) all in [W].
    """
    oash = RHO_CP_FACTOR  * v_outdoor * (outdoor.tdb - room.tdb)
    oalh = RHO_HFG_FACTOR * v_outdoor * (outdoor.w   - room.w)
    oath = oash + oalh
    return oash, oalh, oath
 
 
def calc_supply_airflow(rsh: float,
                        t_room: float,
                        t_supply: float) -> float:
    """
    Supply airflow from the room sensible heat equation.
 
        RSH = RHO_CP_FACTOR × Vs × (T_room − T_supply)
        ⟹ Vs = RSH / (RHO_CP_FACTOR × (T_room − T_supply))
 
    Parameters
    ----------
    rsh      : Room sensible heat [W].
    t_room   : Room dry-bulb temperature [°C].
    t_supply : Supply air dry-bulb temperature [°C].
 
    Returns
    -------
    float : Supply airflow [m³/s] (always positive).
    """
    delta_t = t_room - t_supply
    if abs(delta_t) < 0.1:
        delta_t = 0.1   # prevent division by near-zero
    vs = rsh / (RHO_CP_FACTOR * delta_t)
    return max(vs, 0.001)    # minimum 1 L/s
 
 
def mixed_air_state(
        outdoor:   PsychrometricState,
        room:      PsychrometricState,
        v_outdoor: float,
        v_supply:  float,
        patm_kpa:  float = PATM_KPA,
) -> PsychrometricState:
    """
    Mass-weighted mixing of outdoor (fresh) and return air.
 
    The outdoor fraction is:
        x = V_outdoor / V_supply
 
    Mixed properties:
        T_mix = x × T_oa + (1−x) × T_room
        W_mix = x × W_oa + (1−x) × W_room
 
    Parameters
    ----------
    outdoor   : Outdoor air state.
    room      : Room (return) air state.
    v_outdoor : Outdoor airflow [m³/s].
    v_supply  : Total supply airflow [m³/s].
    patm_kpa  : Atmospheric pressure [kPa].
 
    Returns
    -------
    PsychrometricState : Mixed air state.
    """
    x = min(v_outdoor / v_supply, 1.0)   # outdoor fraction (0–1)
    x = max(x, 0.0)
 
    t_mix = x * outdoor.tdb + (1.0 - x) * room.tdb
    w_mix = x * outdoor.w   + (1.0 - x) * room.w
    w_mix = max(w_mix, 0.0)
 
    return PsychrometricState.from_db_w("Mixed Air", t_mix, w_mix, patm_kpa)
 
 
def calc_effective_sensible_heat(
        rsh: float, rlh: float, oash: float, oalh: float, bf: float
) -> tuple[float, float, float, bool]:
    """
    Effective sensible heat, effective latent heat, and bypass-corrected ESHF.
 
    Only the coil-contact fraction (1 - BF) of the outdoor air load is fully
    processed; the bypassed fraction BF passes through untreated.  The ESHF
    therefore uses BF-weighted outdoor loads:
 
        ESH  = RSH + BF × OASH
        ELH  = RLH + BF × OALH
        ESHF = ESH / (ESH + ELH)
             = (RSH + BF·OASH) / (RSH + BF·OASH + RLH + BF·OALH)
 
    This is the formulation from ASHRAE Handbook of Fundamentals 2021,
    Chapter 18 (Nonresidential Cooling Load Calculations).
 
    ESHF is clamped to [0.50, 0.99] to keep the ADP solver well-conditioned.
    Values outside this range indicate an unusual operating point (e.g. very
    cold outdoor air making OASH negative, or near-zero latent load).  A
    warning is issued and the clamped flag is returned so the caller can
    surface it to the user.
 
    Parameters
    ----------
    rsh  : Room sensible heat [W].
    rlh  : Room latent heat [W].
    oash : Outdoor air sensible heat [W].
    oalh : Outdoor air latent heat [W].
    bf   : Coil bypass factor [0–1].
 
    Returns
    -------
    (esh, elh, eshf, clamped)
    """
    bf = max(0.0, min(1.0, bf))
 
    esh = rsh + bf * oash
    elh = rlh + bf * oalh
 
    raw_eshf = esh / (esh + elh) if (esh + elh) != 0.0 else 1.0
 
    clamped = not (0.50 <= raw_eshf <= 0.99)
    if clamped:
        warnings.warn(
            f"ESHF = {raw_eshf:.4f} is outside [0.50, 0.99] — clamping. "
            "Check outdoor air loads: OASH may be negative (cold outdoor air) "
            "or latent load may be near zero.",
            RuntimeWarning,
            stacklevel=3,
        )
 
    eshf = max(0.50, min(0.99, raw_eshf))
    return esh, elh, eshf, clamped
 
 
def calc_bypass_factor(
        t_leaving: float,
        t_mixed:   float,
        t_adp:     float,
) -> float:
    """
    Coil bypass factor.
 
        BF = (T_leaving − T_adp) / (T_mixed − T_adp)
 
    Parameters
    ----------
    t_leaving : Leaving coil dry-bulb [°C].
    t_mixed   : Mixed air (entering coil) dry-bulb [°C].
    t_adp     : Apparatus dew point [°C].
 
    Returns
    -------
    float : Bypass factor [0–1].
    """
    denom = t_mixed - t_adp
    if abs(denom) < 0.01:
        return 0.1   # fallback for near-zero denominator
    bf = (t_leaving - t_adp) / denom
    return max(0.0, min(1.0, bf))
 
 
def coil_leaving_state(
        adp:      PsychrometricState,
        mixed:    PsychrometricState,
        bf:       float,
        patm_kpa: float = PATM_KPA,
) -> PsychrometricState:
    """
    Air state leaving the cooling coil, calculated from the bypass factor.
 
    The leaving-coil condition lies on the straight line between the
    mixed-air state and the ADP on the saturation curve:
 
        T_leaving = T_adp + BF × (T_mixed − T_adp)
        W_leaving = W_adp + BF × (W_mixed − W_adp)
 
    Parameters
    ----------
    adp      : Apparatus dew point state (at 100 % RH).
    mixed    : Mixed (entering-coil) air state.
    bf       : Bypass factor [0–1].
 
    Returns
    -------
    PsychrometricState : Leaving-coil air state.
    """
    bf = max(0.0, min(1.0, bf))
    t_lc = adp.tdb + bf * (mixed.tdb - adp.tdb)
    w_lc = adp.w   + bf * (mixed.w   - adp.w)
    w_lc = max(w_lc, 0.0)
    return PsychrometricState.from_db_w("Leaving Coil", t_lc, w_lc, patm_kpa)
 
 
def apply_reheat(
        leaving_coil: PsychrometricState,
        vs:           float,
        t_supply:     float,
        patm_kpa:     float = PATM_KPA,
) -> tuple[PsychrometricState, float]:
    """
    Apply sensible-only reheat from the leaving-coil state to t_supply.
 
    If t_supply ≤ leaving-coil dry-bulb, no reheat is needed and the
    leaving-coil state is returned unchanged with reheat_w = 0.
 
    Reheat power [W]:
        Q_reheat = RHO_CP_FACTOR × Vs × (T_supply − T_lc)
 
    This uses the same volumetric factor as the rest of the system, so the
    result is in consistent watts.  Humidity ratio is constant across reheat.
 
    Parameters
    ----------
    leaving_coil : Leaving-coil state.
    vs           : Supply airflow [m³/s] — needed for power calculation.
    t_supply     : Desired supply dry-bulb temperature [°C].
    patm_kpa     : Atmospheric pressure [kPa].
 
    Returns
    -------
    (supply_state, reheat_watts)
        supply_state  : PsychrometricState at supply conditions.
        reheat_watts  : Reheat added [W] (0 if no reheat needed).
    """
    if t_supply > leaving_coil.tdb:
        supply = PsychrometricState.from_db_w(
            "Supply Air", t_supply, leaving_coil.w, patm_kpa
        )
        reheat_w = RHO_CP_FACTOR * vs * (t_supply - leaving_coil.tdb)
    else:
        supply = PsychrometricState.from_db_w(
            "Supply Air", leaving_coil.tdb, leaving_coil.w, patm_kpa
        )
        reheat_w = 0.0
 
    return supply, reheat_w
 
 
def run_hvac_calculations(
        outdoor_tdb:  float,
        outdoor_twb:  float,
        indoor_tdb:   float,
        indoor_rh:    float,   # 0–100 %
        rsh:          float,   # W
        rlh:          float,   # W
        v_outdoor_ls: float,   # L/s
        bf:           float,   # bypass factor [0–1]
        adp_state:    Optional[PsychrometricState] = None,
        t_supply_reheat: Optional[float] = None,   # °C, None = no reheat
        patm_kpa:     float = PATM_KPA,
) -> HVACResults:
    """
    Master function: runs the complete HVAC calculation sequence.
 
    Calculation order
    -----------------
    1.  Outdoor and room psychrometric states
    2.  RSHF
    3.  Outdoor airflow conversion (L/s → m³/s)
    4.  Outdoor air heat loads (OASH, OALH, OATH)  — uses RHO_CP/HFG constants
    5.  Grand total heat (GTH)
    6.  Effective sensible heat and ESHF  — clamped + flagged if out of range
    7.  ADP  — anchored at converged mixed-air state (more accurate than room)
    8.  Iterative solve: Vs ↔ mixed-air ↔ leaving-coil temperature
    9.  Final mixed-air, leaving-coil, and supply states
    10. Optional reheat via apply_reheat()
    11. Return airflow
 
    Parameters
    ----------
    outdoor_tdb      : Outdoor dry-bulb temperature [°C].
    outdoor_twb      : Outdoor wet-bulb temperature [°C].
    indoor_tdb       : Indoor dry-bulb temperature [°C].
    indoor_rh        : Indoor relative humidity [%].
    rsh              : Room sensible heat [W].
    rlh              : Room latent heat   [W].
    v_outdoor_ls     : Outdoor ventilation airflow [L/s].
    bf               : Coil bypass factor [0–1].
    adp_state        : Pre-computed ADP state (from solver).  When None, a
                       rough estimate is used; pass the solver result for the
                       accurate two-pass calculation done in gui.py.
    t_supply_reheat  : If provided and > leaving-coil DB, reheat is applied to
                       reach this supply temperature [°C].  None = no reheat.
    patm_kpa         : Atmospheric pressure [kPa].
 
    Returns
    -------
    HVACResults
    """
    res = HVACResults(rsh=rsh, rlh=rlh)
 
    # ------------------------------------------------------------------
    # 1. Psychrometric states for outdoor and room air
    # ------------------------------------------------------------------
    res.outdoor = PsychrometricState.from_db_wb(
        "Outdoor Air", outdoor_tdb, outdoor_twb, patm_kpa
    )
    res.room = PsychrometricState.from_db_rh(
        "Room Air", indoor_tdb, indoor_rh / 100.0, patm_kpa
    )
 
    # ------------------------------------------------------------------
    # 2. RSHF
    # ------------------------------------------------------------------
    res.rshf = calc_rshf(rsh, rlh)
 
    # ------------------------------------------------------------------
    # 3. Convert outdoor airflow: L/s → m³/s
    # ------------------------------------------------------------------
    res.v_outdoor = max(v_outdoor_ls / 1000.0, 0.0)
 
    # ------------------------------------------------------------------
    # 4. Outdoor air heat components (W — uses RHO_CP/HFG constants)
    # ------------------------------------------------------------------
    res.oash, res.oalh, res.oath = calc_outdoor_air_heat(
        res.outdoor, res.room, res.v_outdoor, patm_kpa
    )
 
    # ------------------------------------------------------------------
    # 5. Grand total heat
    # ------------------------------------------------------------------
    res.gth = rsh + rlh + res.oath
 
    # ------------------------------------------------------------------
    # 6. Effective SH/LH and ESHF  (clamped to [0.50, 0.99])
    # ------------------------------------------------------------------
    res.esh, res.elh, res.eshf, res.eshf_clamped = calc_effective_sensible_heat(
        rsh, rlh, res.oash, res.oalh, bf
    )
 
    # ------------------------------------------------------------------
    # 7. ADP — injected from solver when available.
    # The ADP is re-solved after the iterative loop below using the
    # converged mixed-air state as the anchor (Step 7b), which is more
    # accurate than anchoring at the room state.  When adp_state is None
    # we use a rough estimate to seed the loop.
    # ------------------------------------------------------------------
    if adp_state is not None:
        res.adp = adp_state
    else:
        from psychrometrics import humidity_ratio_from_rh
        t_adp_est = indoor_tdb - 10.0
        w_adp_est = humidity_ratio_from_rh(t_adp_est, 1.0, patm_kpa)
        res.adp = PsychrometricState.from_db_w(
            "ADP", t_adp_est, w_adp_est, patm_kpa
        )
 
    # ------------------------------------------------------------------
    # 8. Bypass factor
    # ------------------------------------------------------------------
    res.bf = bf
 
    # ------------------------------------------------------------------
    # Iterative solve: Vs ↔ mixed-air ↔ leaving-coil temperature
    #
    # Vs depends on T_lc, T_lc depends on the mixed-air state, and the
    # mixed-air state depends on Vs.  We iterate to convergence
    # (typically 3–6 steps).
    #
    # Seed: estimate T_lc directly from ADP + BF using room air as a
    # stand-in for mixed air on the first pass.
    # ------------------------------------------------------------------
    t_lc_seed = res.adp.tdb + bf * (indoor_tdb - res.adp.tdb)
    vs = calc_supply_airflow(rsh, indoor_tdb, t_lc_seed)
    vs = max(vs, res.v_outdoor + 0.001)   # Vs must be at least the OA flow
 
    for _ in range(20):
        vs_prev = vs
 
        mixed = mixed_air_state(
            res.outdoor, res.room, res.v_outdoor, vs, patm_kpa
        )
        lc = coil_leaving_state(res.adp, mixed, bf, patm_kpa)
        vs = calc_supply_airflow(rsh, indoor_tdb, lc.tdb)
        vs = max(vs, res.v_outdoor + 0.001)
 
        if abs(vs - vs_prev) < 1e-6:
            break
 
    # ------------------------------------------------------------------
    # 7b. Re-solve ADP anchored at the converged mixed-air state.
    #
    # The ESHF line is more correctly drawn from the mixed-air point
    # rather than the room-air point, because the coil processes mixed
    # air, not return air.  This matters when the outdoor air fraction
    # is high.  We only do this when adp_state was NOT pre-supplied
    # (i.e. we are in the first pass from gui.py); on the second pass
    # the gui supplies the already-correct solver result.
    # ------------------------------------------------------------------
    if adp_state is None:
        from solver import solve_adp
        try:
            res.adp = solve_adp(
                room=mixed,          # anchor at mixed air, not room air
                eshf=res.eshf,
                patm_kpa=patm_kpa,
            )
            # One refinement pass with the corrected ADP
            lc = coil_leaving_state(res.adp, mixed, bf, patm_kpa)
            vs = calc_supply_airflow(rsh, indoor_tdb, lc.tdb)
            vs = max(vs, res.v_outdoor + 0.001)
        except Exception:
            pass   # keep the estimate if solver fails
 
    # ------------------------------------------------------------------
    # 9. Commit final states
    # ------------------------------------------------------------------
    res.vs = vs
    res.mixed = mixed_air_state(
        res.outdoor, res.room, res.v_outdoor, res.vs, patm_kpa
    )
    res.leaving_coil = coil_leaving_state(res.adp, res.mixed, bf, patm_kpa)
 
    # ------------------------------------------------------------------
    # 10. Optional reheat
    # ------------------------------------------------------------------
    if t_supply_reheat is not None:
        res.supply, res.reheat_w = apply_reheat(
            res.leaving_coil, res.vs, t_supply_reheat, patm_kpa
        )
    else:
        res.supply = PsychrometricState.from_db_w(
            "Supply Air", res.leaving_coil.tdb, res.leaving_coil.w, patm_kpa
        )
        res.reheat_w = 0.0
 
    # ------------------------------------------------------------------
    # 11. Return airflow
    # ------------------------------------------------------------------
    res.v_return = max(res.vs - res.v_outdoor, 0.0)
 
    return res