"""
Meridian -- Calculator Library page.
Structured form-based interface for all engineering calculators.
Each calculator occupies its own tab with input form, metric results,
calculation working expander, and download button.
"""

from __future__ import annotations

import datetime
import os

import streamlit as st

st.set_page_config(
    page_title="Calculator Library -- Meridian",
    page_icon="⚙",
    layout="wide",
)

# ── Lazy imports from calculator modules ──────────────────────────────────────
# Deferred so the page loads even if a calculator has an issue.

from calculators.ventilation_mechanical import (
    OCCUPANCY_RATES,
    VENTILATION_RATES,
    calculate_multi_zone,
    format_ventilation_result,
)
from calculators.hot_water import (
    DEMAND_RATES,
    TMV_RULES,
    calculate_storage_volume,
    calculate_tmv_requirement,
    format_hot_water_result,
)
from calculators.as3500_pipe_sizing_ht import (
    DISPLAY_NAMES as PIPE_HT_DISPLAY_NAMES,
    FIXTURE_UNITS as PIPE_HT_FIXTURE_UNITS,
    format_result as format_pipe_ht_result,
    size_pipe_ht,
)
from calculators.as5149_refrigerant_charge_calculator import (
    A1_VARIANT_DESCRIPTIONS,
    A2_VARIANT_DESCRIPTIONS,
    H0_BY_LOCATION,
    LFL_LOOKUP,
    REFRIGERANT_DATA,
    calculate_refrigerant_charge_limit,
    format_result as format_refrigerant_result,
)
from calculators.stormwater import (
    RUNOFF_COEFFICIENTS,
    calculate_rational_method,
    format_stormwater_result,
    size_stormwater_pipe,
)
from calculators.heat_load import (
    ACTIVITY_TYPES,
    DEFAULT_BF,
    DEFAULT_OFF_COIL_TEMP,
    DEFAULT_SUMMER_DB,
    DEFAULT_WINTER_DB,
    DEFAULT_INTERNAL_SETPOINT,
    ORIENTATIONS,
    SOLAR_GAINS_BRISBANE,
    calculate_heat_load,
    enthalpy_moist_air,
    format_result as format_heat_load_result,
    humidity_ratio_from_rh,
)

# Location design conditions database — graceful degradation if xlsx missing
try:
    from calculators.location_data import (
        LOCATION_DB as _LOCATION_DB,
        get_design_conditions as _get_location_dc,
        list_locations as _list_locations,
        nearest_capital_name as _nearest_capital_name,
    )
    _LOCATION_DATA_OK = len(_LOCATION_DB) > 0
except Exception:
    _LOCATION_DATA_OK = False
    _LOCATION_DB: dict = {}
    def _list_locations() -> list: return []
    def _get_location_dc(k: str) -> dict: return {}
    def _nearest_capital_name(state: str) -> str: return "Brisbane"

# ── hvac_psych — sys.path manipulation for bare internal imports ──────────────
import sys as _sys
_hvac_psych_dir = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "calculators", "hvac_psych")
)
if _hvac_psych_dir not in _sys.path:
    _sys.path.insert(0, _hvac_psych_dir)

try:
    from hvac_calcs import run_hvac_calculations, HVACResults
    from psychrometrics import (
        wet_bulb_from_w as _wet_bulb_from_w,
        rh_from_w as _rh_from_w,
    )
    import importlib.util as _importlib_util
    _utils_spec = _importlib_util.spec_from_file_location(
        "_hvac_psych_utils",
        os.path.join(_hvac_psych_dir, "utils.py"),
    )
    _hvac_utils_mod = _importlib_util.module_from_spec(_utils_spec)
    _utils_spec.loader.exec_module(_hvac_utils_mod)
    _validate_hvac_inputs = _hvac_utils_mod.validate_inputs
    _HVAC_PSYCH_OK = True
except Exception as _hvac_import_err:
    _HVAC_PSYCH_OK = False
    run_hvac_calculations = None  # type: ignore
    HVACResults = None  # type: ignore
    _wet_bulb_from_w = None  # type: ignore
    _rh_from_w = None  # type: ignore
    _validate_hvac_inputs = None  # type: ignore

# ── Human-readable labels ─────────────────────────────────────────────────────

_SPACE_LABELS: dict[str, str] = {
    k: k.replace("_", " ").title()
    for k in OCCUPANCY_RATES
    if not VENTILATION_RATES[k].special  # exclude carpark / kitchen_commercial
}

_DEMAND_LABELS: dict[str, str] = {
    "residential_apartment": "Residential Apartment",
    "residential_house":     "Residential House",
    "office":                "Office",
    "restaurant_per_meal":   "Restaurant (per meal)",
    "hotel_guestroom":       "Hotel (per guestroom)",
    "hospital_per_bed":      "Hospital (per bed)",
    "school_per_student":    "School (per student)",
}

_DEMAND_UNIT: dict[str, str] = {
    "residential_apartment": "persons",
    "residential_house":     "persons",
    "office":                "persons",
    "restaurant_per_meal":   "meals/day",
    "hotel_guestroom":       "rooms",
    "hospital_per_bed":      "beds",
    "school_per_student":    "students",
}

_OUTLET_LABELS: dict[str, str] = {
    k: k.replace("_", " ").title() for k in TMV_RULES
}

_SURFACE_LABELS: dict[str, str] = {
    k: k.replace("_", " ").title() for k in RUNOFF_COEFFICIENTS
}

_AEP_OPTIONS: list[str] = ["1% AEP (1 in 100)", "10% AEP (1 in 10)"]
_AEP_VALUES: dict[str, float] = {"1% AEP (1 in 100)": 1.0, "10% AEP (1 in 10)": 10.0}


# ── Session state ─────────────────────────────────────────────────────────────

def _init_session_state() -> None:
    defaults: dict = {
        # Tab 2 -- ventilation zones
        "vent_zones": [{"name": "Zone 1", "space_type": "office_open_plan",
                        "floor_area_m2": 100.0, "occupants": None}],
        "vent_result": None,
        # Tab 3 -- hot water results
        "hw_storage_result": None,
        "hw_tmv_result": None,
        # Tab 4 -- stormwater results
        "sw_flow_result": None,
        "sw_pipe_result": None,
        # Tab 7 -- AS 3500.1 head-table pipe sizing
        "pipe_ht_result": None,
        "pipe_ht_error": None,
        # Tab 8 -- AS 5149 refrigerant charge
        "refrigerant_result": None,
        "refrigerant_error": None,
        # Tab 9 -- Heat load estimation (multi-room)
        "heat_load_design_conditions": None,   # dict; None until first tab render
        "heat_load_rooms":             None,   # list[dict]; None until first tab render
        "heat_load_results":           None,   # list[dict] | None
        "heat_load_location":          None,   # selected location key (str | None)
        "heat_load_location_defaults": {},     # autofilled values for override detection
        "heat_load_solar_gains":       None,   # solar gains dict for selected location
        "heat_load_has_solar_data":    True,   # False → fallback solar from nearest capital
        "heat_load_ahu_groups":        None,   # list of AHU group dicts; None = not yet initialised
        "heat_load_psychro_results":   None,   # list of HVACResults | None per group, or None
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


# ── Shared helpers ─────────────────────────────────────────────────────────────

def _download_btn(label: str, text: str, filename: str, key: str) -> None:
    st.download_button(
        label=label,
        data=text.encode("utf-8"),
        file_name=filename,
        mime="text/plain",
        key=key,
    )


# ── Tab 2: AS 1668.2 Ventilation ─────────────────────────────────────────────

def _tab_ventilation() -> None:
    st.subheader("AS 1668.2 \u2014 Mechanical Ventilation Outdoor Air")
    st.caption("Design OA = max(person-based, area-based) per Cl. 4.3 | "
               "Office: 10 L/s/person + 0.5 L/s/m\u00b2 [Table 2]")

    # Zone management
    col_hdr, col_btn = st.columns([4, 1])
    with col_hdr:
        st.markdown("**Zone Schedule**  [AS 1668.2 Table 2 / Cl. 4.3]")
    with col_btn:
        if st.button("+ Add Zone", key="vent_add_zone"):
            n = len(st.session_state.vent_zones) + 1
            st.session_state.vent_zones.append(
                {"name": f"Zone {n}", "space_type": "office_open_plan",
                 "floor_area_m2": 100.0, "occupants": None}
            )
            st.rerun()

    space_type_options = list(_SPACE_LABELS.keys())

    zones_to_remove: list[int] = []
    for i, zone in enumerate(st.session_state.vent_zones):
        with st.container(border=True):
            zc1, zc2, zc3, zc4, zc5 = st.columns([2, 2, 1.5, 1.5, 0.5])
            with zc1:
                zone["name"] = st.text_input(
                    "Zone Name", value=zone["name"], key=f"vent_name_{i}"
                )
            with zc2:
                zone["space_type"] = st.selectbox(
                    "Space Type",
                    options=space_type_options,
                    index=space_type_options.index(zone["space_type"])
                    if zone["space_type"] in space_type_options else 0,
                    format_func=lambda k: _SPACE_LABELS[k],
                    key=f"vent_stype_{i}",
                )
            with zc3:
                zone["floor_area_m2"] = st.number_input(
                    "Floor Area (m\u00b2)",
                    min_value=1.0,
                    max_value=50000.0,
                    value=float(zone["floor_area_m2"]),
                    step=10.0,
                    key=f"vent_area_{i}",
                )
            with zc4:
                override = st.number_input(
                    "Override Occupants",
                    min_value=0,
                    max_value=10000,
                    value=0,
                    step=1,
                    key=f"vent_occ_{i}",
                    help="Leave 0 to use AS 1668.2 Table 2 default density",
                )
                zone["occupants"] = int(override) if override > 0 else None
            with zc5:
                st.markdown("<br>", unsafe_allow_html=True)
                if len(st.session_state.vent_zones) > 1:
                    if st.button("✕", key=f"vent_del_{i}", help="Remove zone"):
                        zones_to_remove.append(i)

    if zones_to_remove:
        for idx in sorted(zones_to_remove, reverse=True):
            st.session_state.vent_zones.pop(idx)
        st.rerun()

    st.divider()

    if st.button("Calculate All Zones", type="primary", key="vent_calc_btn"):
        try:
            zones_input = [
                {
                    "name": z["name"],
                    "space_type": z["space_type"],
                    "floor_area_m2": z["floor_area_m2"],
                    "occupants": z["occupants"],
                }
                for z in st.session_state.vent_zones
            ]
            st.session_state.vent_result = calculate_multi_zone(zones_input)
        except Exception as exc:
            st.error(str(exc))
            st.session_state.vent_result = None

    result = st.session_state.vent_result
    if result is None:
        return

    # Summary metrics
    mc1, mc2, mc3 = st.columns(3)
    mc1.metric("Total OA", f"{result['total_oa_ls']:.1f} L/s")
    mc2.metric("Total Floor Area", f"{result['total_floor_area_m2']:.0f} m\u00b2")
    mc3.metric("Weighted OA Intensity", f"{result['weighted_oa_per_m2']:.3f} L/s/m\u00b2")

    # Zone table
    if result["zone_results"]:
        import pandas as pd
        rows = [
            {
                "Zone": z.get("zone_name", ""),
                "Space Type": z["space_type"].replace("_", " ").title(),
                "Area (m\u00b2)": z["floor_area_m2"],
                "Persons": z["occupants"],
                "Occupant OA (L/s)": z["occupant_oa_ls"],
                "Area OA (L/s)": z["area_oa_ls"],
                "Design OA (L/s)": z["design_oa_ls"],
                "Governs": z["governing_criterion"],
            }
            for z in result["zone_results"]
        ]
        df = pd.DataFrame(rows)
        st.dataframe(df, use_container_width=True, hide_index=True)

    if result["skipped_zones"]:
        with st.expander(f"{len(result['skipped_zones'])} zone(s) excluded (special method required)"):
            for s in result["skipped_zones"]:
                st.caption(s)

    # Warnings from individual zones
    for z in result["zone_results"]:
        if z.get("high_density_warning"):
            st.warning(f"{z.get('zone_name', z['space_type'])}: {z['high_density_warning']}")

    formatted = format_ventilation_result(result)
    with st.expander("Calculation Working"):
        st.text(formatted)

    _download_btn(
        "Download Calculation Note (.txt)",
        formatted,
        "meridian_ventilation.txt",
        key="vent_dl",
    )


# ── Tab 3: AS 3500.4 Hot Water ────────────────────────────────────────────────

def _tab_hot_water() -> None:
    st.subheader("AS 3500.4 \u2014 Hot Water Storage Sizing & TMV Requirements")
    st.caption("Storage \u2265 60\u00b0C for Legionella control | TMV per Cl. 6.5 / SA HB 39")

    col_a, col_b = st.columns([1, 1], gap="large")

    with col_a:
        st.markdown("**Storage Sizing**  [AS 3500.4 Cl. 4.2]")
        occ_keys = list(_DEMAND_LABELS.keys())
        occ_type = st.selectbox(
            "Occupancy Type",
            options=occ_keys,
            format_func=lambda k: _DEMAND_LABELS[k],
            key="hw_occ_type",
        )
        unit_label = _DEMAND_UNIT[occ_type]
        num_units = st.number_input(
            f"Number of {unit_label}",
            min_value=1,
            max_value=10000,
            value=10,
            step=1,
            key="hw_num_units",
        )

        st.divider()
        st.markdown("**TMV Requirement**  [AS 3500.4 Cl. 6.5 / SA HB 39]")
        supply_temp = st.number_input(
            "Hot Water Supply Temperature (\u00b0C)",
            min_value=20.0,
            max_value=95.0,
            value=65.0,
            step=1.0,
            key="hw_supply_temp",
        )
        outlet_keys = list(_OUTLET_LABELS.keys())
        outlet_type = st.selectbox(
            "Outlet Type",
            options=outlet_keys,
            format_func=lambda k: _OUTLET_LABELS[k],
            key="hw_outlet_type",
        )

        if st.button("Calculate", type="primary", key="hw_calc_btn"):
            try:
                st.session_state.hw_storage_result = calculate_storage_volume(occ_type, num_units)
                st.session_state.hw_tmv_result = calculate_tmv_requirement(supply_temp, outlet_type)
            except Exception as exc:
                st.error(str(exc))
                st.session_state.hw_storage_result = None
                st.session_state.hw_tmv_result = None

    with col_b:
        sr = st.session_state.hw_storage_result
        tr = st.session_state.hw_tmv_result

        if sr is None and tr is None:
            st.info("Configure inputs and click **Calculate**.")
            return

        if sr:
            st.markdown("**Storage Result**")
            sm1, sm2 = st.columns(2)
            sm1.metric("Daily Demand", f"{sr['daily_demand_l']:.0f} L/day")
            sm2.metric("Storage Volume", f"{sr['storage_volume_l']:.0f} L")
            st.caption(
                f"Recovery factor: {sr['recovery_factor']} \u00d7 daily demand "
                f"[AS 3500.4 Cl. 4.2]"
            )
            st.info(
                f"Storage must be maintained \u2265 {sr['min_storage_temp_c']:.0f}\u00b0C "
                "to control Legionella [AS 3500.4].",
                icon="ℹ️",
            )

        st.divider()

        if tr:
            st.markdown("**TMV Result**")
            if tr["legionella_risk"]:
                st.error(
                    f"Storage at {tr['supply_temp_c']}\u00b0C is BELOW 60\u00b0C minimum "
                    "required for Legionella control [AS 3500.4]. Increase storage temperature.",
                    icon="⚠️",
                )
            if tr["tmv_required"]:
                st.warning(
                    f"**TMV REQUIRED** \u2014 {_OUTLET_LABELS[outlet_type]}. "
                    f"Maximum outlet temperature: **{tr['max_outlet_temp_c']}\u00b0C** "
                    f"[AS 3500.4 Cl. 6.5].",
                    icon="🔴",
                )
            else:
                st.success(
                    f"TMV not required for {_OUTLET_LABELS[outlet_type]}. "
                    f"Supply at {tr['supply_temp_c']}\u00b0C is within limits.",
                    icon="✅",
                )
            if tr["state_note"]:
                st.caption(f"State note: {tr['state_note']}")

        if sr and tr:
            combined = format_hot_water_result(sr) + "\n\n" + format_hot_water_result(tr)
            with st.expander("Calculation Working"):
                st.text(combined)
            _download_btn(
                "Download Calculation Note (.txt)",
                combined,
                "meridian_hot_water.txt",
                key="hw_dl",
            )


# ── Tab 4: AS 3500.3 Stormwater ───────────────────────────────────────────────

def _tab_stormwater() -> None:
    st.subheader("AS 3500.3 \u2014 Stormwater Rational Method & Pipe Sizing")
    st.caption("Q = C \u00d7 I \u00d7 A / 360  [AS 3500.3 Cl. 3.2] | "
               "Pipe sizing by Manning's equation [Section 4]")

    col_in, col_out = st.columns([1, 1], gap="large")

    with col_in:
        catchment_area = st.number_input(
            "Catchment Area (m\u00b2)",
            min_value=1.0,
            max_value=500000.0,
            value=500.0,
            step=10.0,
            key="sw_area",
        )
        surface_keys = list(RUNOFF_COEFFICIENTS.keys())
        surface_type = st.selectbox(
            "Surface Type",
            options=surface_keys,
            format_func=lambda k: _SURFACE_LABELS[k],
            key="sw_surface",
        )
        st.caption(
            f"Runoff coefficient C = {RUNOFF_COEFFICIENTS[surface_type]} "
            "[AS 3500.3 Table 3.1]"
        )
        aep_choice = st.selectbox(
            "Design Storm AEP",
            options=_AEP_OPTIONS,
            key="sw_aep",
        )
        tc = st.number_input(
            "Time of Concentration (min)",
            min_value=2.0,
            max_value=120.0,
            value=5.0,
            step=1.0,
            key="sw_tc",
            help="Typically 5 min for small roof catchments. "
                 "Use inlet time + pipe travel time for larger catchments.",
        )
        grade = st.number_input(
            "Pipe Grade (%)",
            min_value=0.1,
            max_value=20.0,
            value=1.0,
            step=0.1,
            key="sw_grade",
            help="Hydraulic gradient as a percentage (1.0 = 1 in 100 fall)",
        )
        pipe_material = st.selectbox(
            "Pipe Material",
            options=["upvc", "concrete", "cast_iron"],
            format_func=str.upper,
            key="sw_mat",
        )

        if st.button("Calculate", type="primary", key="sw_calc_btn"):
            aep_val = _AEP_VALUES[aep_choice]
            try:
                st.session_state.sw_flow_result = calculate_rational_method(
                    catchment_area_m2=catchment_area,
                    surface_type=surface_type,
                    aep_percent=aep_val,
                    time_of_concentration_min=tc,
                )
                st.session_state.sw_pipe_result = size_stormwater_pipe(
                    design_flow_ls=st.session_state.sw_flow_result["Q_ls"],
                    grade_percent=grade,
                    material=pipe_material,
                )
            except Exception as exc:
                st.error(str(exc))
                st.session_state.sw_flow_result = None
                st.session_state.sw_pipe_result = None

    with col_out:
        fr = st.session_state.sw_flow_result
        pr = st.session_state.sw_pipe_result

        if fr is None:
            st.info("Configure catchment parameters and click **Calculate**.")
            st.markdown(
                "**Key formula:**\n\n"
                "$$Q = \\frac{C \\times I \\times A}{360}$$\n\n"
                "where Q is in L/s, I in mm/hr, A in m\u00b2."
            )
            return

        fm1, fm2 = st.columns(2)
        fm1.metric("Rainfall Intensity", f"{fr['I_mm_per_hr']} mm/hr",
                   help=f"{fr['aep_percent']}% AEP, {fr['selected_duration_min']} min duration")
        fm2.metric("Design Flow", f"{fr['Q_ls']:.2f} L/s")

        if pr:
            pm1, pm2, pm3 = st.columns(3)
            pm1.metric("Selected Pipe", f"DN{pr['selected_diameter_mm']}")
            pm2.metric("Pipe Capacity", f"{pr['capacity_ls']:.2f} L/s")
            pm3.metric("Velocity", f"{pr['velocity_ms']:.3f} m/s")

            st.divider()
            utilisation = fr["Q_ls"] / pr["capacity_ls"] * 100
            if pr["compliant"]:
                st.success(
                    f"DN{pr['selected_diameter_mm']} {pipe_material.upper()} **COMPLIES** "
                    f"\u2014 capacity {pr['capacity_ls']:.2f} L/s > design flow {fr['Q_ls']:.2f} L/s "
                    f"({utilisation:.0f}% utilisation) [AS 3500.3 Section 4].",
                    icon="✅",
                )
            else:
                st.warning(
                    f"No standard size at {grade}% grade can carry {fr['Q_ls']:.2f} L/s. "
                    "Increase pipe grade or contact engineer for non-standard solution.",
                    icon="⚠️",
                )

        st.caption(
            "\u26a0\ufe0f Tabulated intensities are representative Sydney values. "
            "Obtain site-specific IFD data from the BoM IFD portal for project submissions."
        )

        combined = format_stormwater_result(fr)
        if pr:
            combined += "\n\n" + format_stormwater_result(pr)

        with st.expander("Calculation Working"):
            st.text(combined)

        _download_btn(
            "Download Calculation Note (.txt)",
            combined,
            "meridian_stormwater.txt",
            key="sw_dl",
        )


# ── Tab 5: AS 1668.4 Natural Ventilation ─────────────────────────────────────

def _tab_natural_ventilation() -> None:
    st.subheader("AS 1668.4\u20142012 \u2014 Natural Ventilation")
    st.caption("Simple Procedure (Cl. 3.4) \u2014 minimum openable window areas")

    # Check for HTML tool
    html_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "AS1668_4_Ventilation_Calculator.html"
    )
    if os.path.isfile(html_path):
        st.markdown(
            f"[\U0001f4c4 Open AS 1668.4 Calculator (HTML)]({html_path})"
        )
    else:
        st.info(
            "The AS 1668.4 Natural Ventilation Calculator is available as a standalone "
            "HTML tool. Add **AS1668_4_Ventilation_Calculator.html** to the project root "
            "to enable the link here.",
            icon="ℹ️",
        )

    st.divider()
    st.markdown("**Quick Reference \u2014 Simple Procedure Key Formulae**")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown(
            "**Safety factors by building class** [AS 1668.4 Cl. 3.4]:\n\n"
            "| Class | Factor |\n|---|---|\n"
            "| 1, 2, 4 | 5% |\n"
            "| 5\u20139 | 10% |\n"
            "| Classroom <16 yrs | 12.5% |"
        )
    with col2:
        st.markdown(
            "**Arrangement formulae** [AS 1668.4 Cl. 3.2]:\n\n"
            "**Direct** (Cl. 3.2.1): A\u2099\u2091\u209c \u2265 sf \u00d7 A\u1D63\u1D52\u1D52\u1D6d\n\n"
            "**Borrowed** (Cl. 3.2.2): A\u1D62\u207f\u209c = 2 \u00d7 sf \u00d7 A_B; "
            "A\u1D49\u2093\u209c = sf \u00d7 (A_A + A_B)\n\n"
            "**Flowthrough** (Cl. 3.2.3): each external \u2265 sf \u00d7 total combined area"
        )

    st.divider()
    st.markdown("**Inline Quick Estimate**")
    qe1, qe2, qe3 = st.columns(3)
    with qe1:
        room_area = st.number_input(
            "Room Floor Area (m\u00b2)",
            min_value=1.0, max_value=5000.0, value=20.0, step=1.0, key="nv_area",
        )
    with qe2:
        bldg_class = st.selectbox(
            "Building Class",
            options=["Class 1/2/4 (5%)", "Class 5-9 (10%)", "Classroom <16yrs (12.5%)"],
            key="nv_class",
        )
    with qe3:
        arrangement = st.selectbox(
            "Arrangement", options=["Direct", "Borrowed", "Flowthrough"], key="nv_arr"
        )

    sf_map = {"Class 1/2/4 (5%)": 0.05, "Class 5-9 (10%)": 0.10, "Classroom <16yrs (12.5%)": 0.125}
    sf = sf_map[bldg_class]

    if arrangement == "Direct":
        req_ext = sf * room_area
        st.metric("Required External Opening Area", f"{req_ext:.2f} m\u00b2",
                  help=f"= {sf*100:.1f}% \u00d7 {room_area} m\u00b2 [AS 1668.4 Cl. 3.4]")
    elif arrangement == "Borrowed":
        area_b_val = st.number_input(
            "Area of Room B (m\u00b2)", min_value=1.0, value=10.0, step=1.0, key="nv_areab"
        )
        req_int = 2 * sf * area_b_val
        req_ext = sf * (room_area + area_b_val)
        bc1, bc2 = st.columns(2)
        bc1.metric("Required Internal Opening (A\u1D62\u207f\u209c)", f"{req_int:.2f} m\u00b2")
        bc2.metric("Required External Opening (A\u1D49\u2093\u209c)", f"{req_ext:.2f} m\u00b2")
    else:  # Flowthrough
        total_area = room_area
        req_each = sf * total_area
        st.metric("Required Opening Area (each end)", f"{req_each:.2f} m\u00b2",
                  help=f"Each external opening \u2265 {sf*100:.1f}% \u00d7 {total_area} m\u00b2")

    st.caption(
        "This is a simplified quick estimate only. Use the full HTML calculator or "
        "refer to AS 1668.4\u20142012 Cl. 3.4 for the complete procedure including "
        "corrections for obstructions and stack effect."
    )


# ── Tab 6: DA09 Psychrometrics ────────────────────────────────────────────────

def _tab_psychrometrics() -> None:
    st.subheader("AIRAH DA09 \u2014 Psychrometrics & Cooling Load")
    st.caption("Carrier Simplified Method \u2014 AIRAH DA09 Section 9")

    html_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "DA09_Psychrometric_Calculator.html"
    )
    if os.path.isfile(html_path):
        st.markdown(
            f"[\U0001f4c4 Open DA09 Psychrometric Calculator (HTML)]({html_path})"
        )
    else:
        st.info(
            "The DA09 Psychrometric Calculator is available as a standalone HTML tool. "
            "Add **DA09_Psychrometric_Calculator.html** to the project root to enable "
            "the link here.",
            icon="ℹ️",
        )

    st.divider()
    st.markdown("**Quick Reference \u2014 Carrier Simplified Method Key Equations**")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown(
            "**Load equations** [AIRAH DA09 Sect. 9]:\n\n"
            "- ERSH = Eq. 4 (Effective Room Sensible Heat, W)\n"
            "- ERLH = Eq. 5 (Effective Room Latent Heat, W)\n"
            "- ESHF = ERSH / (ERSH + ERLH)  [Eq. 26]\n"
            "- L/s\u209a\u2095 = Eq. 36 (Dehumidified air quantity)\n\n"
            "**Key air-side constants:**\n\n"
            "- Sensible: OASH = **1.20** \u00d7 L/s \u00d7 \u0394T\n"
            "- Latent: OALH = **3.0** \u00d7 L/s \u00d7 \u0394\u03c9 (g/kg)"
        )
    with col2:
        st.markdown(
            "**Psychrometric properties:**\n\n"
            "Saturation pressure via ASHRAE Magnus equation.\n\n"
            "Humidity ratio via Sprung psychrometer formula.\n\n"
            "**Case detection thresholds:**\n\n"
            "| Case | Condition |\n|---|---|\n"
            "| General cooling | Normal |\n"
            "| High latent | ADP < 5\u00b0C |\n"
            "| Reheat | ESHF < 0.65 |\n"
            "| 100% OA | No return air |"
        )

    st.divider()
    st.markdown("**Quick Sensible Heat Estimate**")

    pc1, pc2, pc3 = st.columns(3)
    with pc1:
        flow_ls = st.number_input(
            "Supply Air Flow (L/s)",
            min_value=1.0, max_value=100000.0, value=500.0, step=10.0, key="da09_flow",
        )
    with pc2:
        delta_t = st.number_input(
            "\u0394T Supply vs Room (\u00b0C)",
            min_value=0.1, max_value=30.0, value=10.0, step=0.5, key="da09_dt",
        )
    with pc3:
        delta_w = st.number_input(
            "\u0394\u03c9 Moisture Difference (g/kg)",
            min_value=0.0, max_value=20.0, value=5.0, step=0.5, key="da09_dw",
        )

    sensible_w = 1.20 * flow_ls * delta_t
    latent_w = 3.0 * flow_ls * delta_w
    total_w = sensible_w + latent_w
    eshf = sensible_w / total_w if total_w > 0 else 1.0

    rm1, rm2, rm3, rm4 = st.columns(4)
    rm1.metric("Sensible Capacity", f"{sensible_w / 1000:.2f} kW",
               help="1.20 \u00d7 L/s \u00d7 \u0394T")
    rm2.metric("Latent Capacity", f"{latent_w / 1000:.2f} kW",
               help="3.0 \u00d7 L/s \u00d7 \u0394\u03c9")
    rm3.metric("Total Capacity", f"{total_w / 1000:.2f} kW")
    rm4.metric("ESHF", f"{eshf:.3f}",
               help="Effective Sensible Heat Factor = Sensible / Total")

    if delta_w > 0:
        if eshf < 0.65:
            st.warning(
                f"ESHF = {eshf:.3f} < 0.65 \u2014 reheat may be required. "
                "Use the full DA09 HTML calculator to determine ADP and leaving conditions.",
                icon="⚠️",
            )
        elif latent_w > 0 and (latent_w / 1000) > 0:
            st.info(
                f"ESHF = {eshf:.3f}. "
                "Use the full DA09 HTML calculator for ADP, leaving dry bulb (LDB/EDB), "
                "and dehumidified air quantity per DA09 Eqs. 31, 32 and 36.",
                icon="ℹ️",
            )

    st.caption(
        "Quick estimate only. Constants: sensible = 1.20 W/(L/s\u00b7K), "
        "latent = 3.0 W/(L/s\u00b7g/kg). Full Carrier Simplified Method in DA09 HTML tool."
    )


# ── Tab 7: AS 3500.1 Pipe Sizing (Pressure Drop Table) ───────────────────────

def _tab_pipe_sizing_ht() -> None:
    st.subheader("🔧 AS 3500.1 Pipe Sizing — Pressure Drop Table Method")
    st.caption(
        "Standard: AS 3500.1—2021 | Method: Loading units → demand flow → pressure drop table | "
        "Index length multiplied ×1.5 internally"
    )

    col_in, col_out = st.columns([1, 1], gap="large")

    with col_in:
        st.markdown("**Fixture Schedule**  [AS 3500.1 Table 3.1]")
        fixture_counts: dict[str, int] = {}
        fc1, fc2 = st.columns(2)
        keys = list(PIPE_HT_FIXTURE_UNITS.keys())
        half = (len(keys) + 1) // 2
        for i, fk in enumerate(keys):
            col = fc1 if i < half else fc2
            with col:
                val = col.number_input(
                    PIPE_HT_DISPLAY_NAMES.get(fk, fk),
                    min_value=0, max_value=500, value=0, step=1,
                    key=f"pipe_ht_fx_{fk}",
                )
            if val > 0:
                fixture_counts[fk] = val

        st.divider()
        st.markdown("**Pressure Parameters**")
        pc1, pc2 = st.columns(2)
        with pc1:
            hm = st.number_input(
                "Hm — Mains Head Available (m)",
                min_value=0.0, max_value=200.0, value=25.0, step=0.5,
                key="pipe_ht_hm",
                help="Minimum available head at the service connection point",
            )
            hx = st.number_input(
                "Hx — Min Head at Outlet (m)",
                min_value=0.0, max_value=50.0, value=10.0, step=0.5,
                key="pipe_ht_hx",
                help="Minimum head required at the furthest/highest fixture outlet",
            )
        with pc2:
            hs = st.number_input(
                "Hs — Fixture Height (m)",
                min_value=0.0, max_value=100.0, value=3.0, step=0.5,
                key="pipe_ht_hs",
                help="Height of the highest fixture outlet above connection point",
            )
            index_length = st.number_input(
                "Index Length (m)",
                min_value=1.0, max_value=300.0, value=50.0, step=1.0,
                key="pipe_ht_length",
                help="Pipe run length before ×1.5 factor is applied internally",
            )

        st.caption(
            f"Pressure drop = Hm − Hs − Hx = "
            f"{hm:.1f} − {hs:.1f} − {hx:.1f} = "
            f"**{hm - hs - hx:.1f} m**"
        )

        if st.button("Calculate", key="calc_pipe_ht", type="primary"):
            if not fixture_counts:
                st.warning("Enter at least one fixture count above zero.")
            else:
                try:
                    st.session_state.pipe_ht_result = size_pipe_ht(
                        fixture_counts=fixture_counts,
                        hm=hm, hs=hs, hx=hx,
                        index_length_m=index_length,
                    )
                    st.session_state.pipe_ht_error = None
                except Exception as exc:
                    st.session_state.pipe_ht_result = None
                    st.session_state.pipe_ht_error = str(exc)

    with col_out:
        if st.session_state.get("pipe_ht_error"):
            st.error(f"Calculation error: {st.session_state.pipe_ht_error}")

        elif st.session_state.get("pipe_ht_result"):
            result = st.session_state.pipe_ht_result

            if result["pump_required"]:
                st.error(
                    "⚠ **PUMP REQUIRED** — available pressure drop "
                    f"({result['pressure_drop_m']:.2f} m) is below the 5 m minimum "
                    "for gravity supply. A pressure-boosting system is required.",
                    icon="🔴",
                )
            else:
                dn = result.get("selected_dn")
                m1, m2, m3 = st.columns(3)
                m1.metric("Total FU", f"{result['total_loading_units']:.2f}")
                m2.metric("Design Flow", f"{result['demand_flow_lps']:.3f} L/s")
                m3.metric(
                    "Selected Pipe Size",
                    f"DN {dn}" if dn else "Not found",
                )

                st.divider()

                if dn:
                    st.success(
                        f"**DN {dn}** selected from the "
                        f"{result['selected_pressure_drop_table_m']} m head table, "
                        f"{result['selected_length_column_m']} m length column.",
                        icon="✅",
                    )
                else:
                    st.warning(
                        "No standard DN found for this demand flow at the available pressure drop. "
                        "Increase inlet pressure, reduce fixture count, or use a booster pump.",
                        icon="⚠️",
                    )

                st.caption(
                    f"Available pressure drop: {result['pressure_drop_m']:.2f} m | "
                    f"Adjusted index length: {result['inputs']['adjusted_index_length_m']:.1f} m"
                )

            st.divider()
            with st.expander("Calculation Working"):
                st.text(format_pipe_ht_result(result))

            st.download_button(
                label="Download Calculation Note",
                data=format_pipe_ht_result(result),
                file_name=f"pipe_ht_{datetime.date.today().strftime('%Y%m%d')}.txt",
                mime="text/plain",
                key="download_pipe_ht",
            )
        else:
            st.info("Enter fixture counts and pressure parameters, then click **Calculate**.")


# ── Tab 8: AS 5149 Refrigerant Charge ────────────────────────────────────────

def _tab_refrigerant_charge() -> None:
    st.subheader("❄️ AS 5149 Refrigerant Charge Limit")
    st.caption(
        "Standard: AS 5149.1 Appendix A | "
        "Table A.1 (toxicity) and Table A.2 (flammability) charge limits"
    )
    st.info(
        "**Known gaps:** Flammability classes 1 and 3 are not yet fully implemented. "
        "Refrigerants R407C, R744, R410A, R1234yf have no LFL data — enable the "
        "LFL override below when using these refrigerants with Table A.2.",
        icon="ℹ️",
    )

    col_in, col_out = st.columns([1, 1], gap="large")

    with col_in:
        # ── Refrigerant and charge ──────────────────────────────────────────
        st.markdown("**Refrigerant & System**")
        rc1, rc2 = st.columns(2)
        with rc1:
            refrigerant = st.selectbox(
                "Refrigerant",
                options=list(REFRIGERANT_DATA.keys()),
                key="ref_refrigerant",
            )
        with rc2:
            actual_charge = st.number_input(
                "Actual Charge (kg)",
                min_value=0.01, max_value=10000.0, value=5.0, step=0.1,
                key="ref_charge",
            )

        # LFL warning for refrigerants without lookup data
        if LFL_LOOKUP.get(refrigerant) is None:
            st.warning(
                f"No LFL value available for {refrigerant}. "
                "Enable the LFL override below to complete flammability calculations.",
                icon="⚠️",
            )

        # ── Room geometry ───────────────────────────────────────────────────
        st.divider()
        st.markdown("**Room Geometry**")
        rg1, rg2 = st.columns(2)
        with rg1:
            room_volume = st.number_input(
                "Room Volume (m³)",
                min_value=1.0, max_value=100000.0, value=100.0, step=5.0,
                key="ref_room_vol",
            )
        with rg2:
            floor_area_input = st.number_input(
                "Floor Area (m²) — optional, for Formula A.4",
                min_value=0.0, max_value=50000.0, value=0.0, step=1.0,
                key="ref_floor_area",
                help="Leave 0 to skip Formula A.4/A.5 calculation",
            )
        floor_area = floor_area_input if floor_area_input > 0 else None

        h0_location = None
        if floor_area is not None:
            h0_location = st.selectbox(
                "Release Location (for h₀ in Formula A.4/A.5)",
                options=list(H0_BY_LOCATION.keys()),
                format_func=lambda k: f"{k.capitalize()} (h₀ = {H0_BY_LOCATION[k]:.1f} m)",
                key="ref_h0_location",
            )

        # ── Classification ──────────────────────────────────────────────────
        st.divider()
        st.markdown("**Classification**")
        cl1, cl2, cl3 = st.columns(3)
        with cl1:
            toxicity_class = st.selectbox(
                "Toxicity Class", ["A", "B"], key="ref_tox_class"
            )
        with cl2:
            flammability_class = st.selectbox(
                "Flammability Class", ["1", "2L", "2", "3"], key="ref_flamm_class",
                help="Classes 1 and 3 have incomplete table data",
            )
        with cl3:
            location_class = st.selectbox(
                "Location Class", ["I", "II", "III", "IV"], key="ref_loc_class"
            )

        if flammability_class in ("1", "3"):
            st.warning(
                f"Flammability class {flammability_class} has incomplete Table A.2 data. "
                "The calculation may raise an error.",
                icon="⚠️",
            )

        # ── Occupancy variants ──────────────────────────────────────────────
        st.divider()
        st.markdown("**Occupancy Classification**")
        a1_keys = list(A1_VARIANT_DESCRIPTIONS.keys())
        occupancy_a1 = st.selectbox(
            "Table A.1 Occupancy Variant",
            options=a1_keys,
            format_func=lambda k: A1_VARIANT_DESCRIPTIONS[k],
            key="ref_a1_variant",
        )
        a2_keys = list(A2_VARIANT_DESCRIPTIONS.keys())
        occupancy_a2 = st.selectbox(
            "Table A.2 Occupancy Variant",
            options=a2_keys,
            format_func=lambda k: A2_VARIANT_DESCRIPTIONS[k],
            key="ref_a2_variant",
        )

        # ── Optional overrides ──────────────────────────────────────────────
        st.divider()
        with st.expander("Advanced — Overrides & System Flags"):
            use_lfl_override = st.checkbox(
                "Override LFL value", key="ref_lfl_override_cb"
            )
            lfl_override = None
            if use_lfl_override:
                lfl_override = st.number_input(
                    "LFL Override (kg/m³)",
                    min_value=0.001, max_value=10.0, value=0.300, step=0.001,
                    key="ref_lfl_override_val",
                )

            use_tox_override = st.checkbox(
                "Override toxicity limit (default: RCL)", key="ref_tox_override_cb"
            )
            tox_override = None
            if use_tox_override:
                tox_override = st.number_input(
                    "Toxicity Limit Override (kg/m³)",
                    min_value=0.001, max_value=10.0,
                    value=float(REFRIGERANT_DATA[refrigerant]["rcl"]),
                    step=0.001,
                    key="ref_tox_override_val",
                )

            col_b1, col_b2 = st.columns(2)
            with col_b1:
                is_sealed = st.checkbox(
                    "Sealed absorption system", key="ref_sealed"
                )
            with col_b2:
                emergency_exits = st.checkbox(
                    "Emergency exits available", value=True, key="ref_exits"
                )

        if st.button("Calculate", key="calc_refrigerant", type="primary"):
            try:
                st.session_state.refrigerant_result = calculate_refrigerant_charge_limit(
                    actual_charge_kg=actual_charge,
                    refrigerant=refrigerant,
                    toxicity_class=toxicity_class,
                    flammability_class=flammability_class,
                    location_class=location_class,
                    occupancy_variant_a1=occupancy_a1,
                    occupancy_variant_a2=occupancy_a2,
                    room_volume_m3=room_volume,
                    floor_area_m2=floor_area,
                    h0_location=h0_location,
                    toxicity_limit_override=tox_override,
                    lfl_override=lfl_override,
                    is_sealed_absorption=is_sealed,
                    emergency_exits_available=emergency_exits,
                )
                st.session_state.refrigerant_error = None
            except Exception as exc:
                st.session_state.refrigerant_result = None
                st.session_state.refrigerant_error = str(exc)

    with col_out:
        if st.session_state.get("refrigerant_error"):
            st.error(
                f"Calculation error: {st.session_state.refrigerant_error}"
            )

        elif st.session_state.get("refrigerant_result"):
            result = st.session_state.refrigerant_result

            compliant = result["compliant"]
            limit_str = result["refrigerant_charge_limit"]

            rm1, rm2 = st.columns(2)
            rm1.metric("Actual Charge", f"{result['inputs']['actual_charge_kg']:.3f} kg")
            rm2.metric("Charge Limit", limit_str)

            st.divider()

            if limit_str == "No charge restriction":
                st.success(
                    "**No charge restriction** applies for this combination of "
                    "refrigerant, occupancy, and location class.",
                    icon="✅",
                )
            elif compliant:
                st.success(
                    f"**COMPLIANT** — actual charge "
                    f"{result['inputs']['actual_charge_kg']:.3f} kg "
                    f"≤ limit {limit_str}.",
                    icon="✅",
                )
            else:
                exc_kg = result.get("exceedance_kg")
                st.error(
                    f"**NOT COMPLIANT** — charge exceeds limit by "
                    f"{exc_kg:.3f} kg. Reduce system charge or reassess "
                    "occupancy / location classification.",
                    icon="🔴",
                )

            # Intermediate values table
            st.divider()
            st.caption("Charge limits by table")
            lim1, lim2 = st.columns(2)
            lim1.metric("Table A.1 (toxicity)", result["table_a1_limit"])
            lim2.metric("Table A.2 (flammability)", result["table_a2_limit"])

            if result.get("a4_max_charge_kg") is not None:
                st.caption(
                    f"Formula A.4 max charge: {result['a4_max_charge_kg']:.3f} kg | "
                    f"Formula A.5 min area: {result.get('a5_min_floor_area_m2', '-'):.3f} m²"
                )

            with st.expander("Calculation Working"):
                st.text(format_refrigerant_result(result))

            st.download_button(
                label="Download Calculation Note",
                data=format_refrigerant_result(result),
                file_name=(
                    f"refrigerant_charge_"
                    f"{datetime.date.today().strftime('%Y%m%d')}.txt"
                ),
                mime="text/plain",
                key="download_refrigerant",
            )
        else:
            st.info(
                "Select refrigerant and classification, then click **Calculate**."
            )


# ── Main ──────────────────────────────────────────────────────────────────────

# ── Tab 9: Heat Load Estimation (multi-room) ───────────────────────────────────

_ACTIVITY_LABELS: dict[str, str] = {k: v["label"] for k, v in ACTIVITY_TYPES.items()}


def _default_hl_design_conditions() -> dict:
    """Project-level design condition defaults (Brisbane 1% BOM values)."""
    return {
        "summer_db":        float(DEFAULT_SUMMER_DB),
        "summer_rh_pct":    60.0,   # ≈ 0.01794 kg/kg at 32 °C
        "winter_db":        float(DEFAULT_WINTER_DB),
        "winter_rh_pct":    50.0,   # ≈ 0.00309 kg/kg at 7 °C
        "internal_setpoint": float(DEFAULT_INTERNAL_SETPOINT),
        "internal_rh_pct":  50.0,   # ≈ 0.0087 kg/kg at 23 °C
        "t_off_coil":       float(DEFAULT_OFF_COIL_TEMP),
        "bypass_factor":    float(DEFAULT_BF),
    }


def _default_hl_room(name: str) -> dict:
    """New room dict with default values. Assigns a unique widget-key ID."""
    if "_hl_room_uid" not in st.session_state:
        st.session_state._hl_room_uid = 0
    st.session_state._hl_room_uid += 1
    return {
        "id":                     str(st.session_state._hl_room_uid),
        "name":                          name,
        "area":                          80.0,
        "height":                        3.0,
        "n_people":                      8,
        "activity_type":                 "moderately_active_office",
        "fresh_air_per_person":          10.0,
        "occupant_sensible_w_override":  float(ACTIVITY_TYPES["moderately_active_office"]["sensible_w"]),
        "occupant_latent_w_override":    float(ACTIVITY_TYPES["moderately_active_office"]["latent_w"]),
        "occupant_w_user_modified":      False,
        "orientation":            "N",
        "glazing_area":           0.0,
        "u_window":               3.21,
        "shgc":                   0.4,
        "net_wall_area":          0.0,
        "u_wall":                 0.8,
        "roof_area":              80.0,
        "u_roof_down":            0.5,
        "u_roof_up":              0.5,
        "ach":                    0.5,
        "equipment_w_per_person": 120.0,
        "lighting_w_m2":          10.0,
    }


def _tab_heat_load() -> None:
    st.subheader("🌡️ Heat Load Estimation — Multi-Room")

    # Dynamic solar-data note — shows which city's gains are active
    _loc_key_hdr = st.session_state.get("heat_load_location")
    if _loc_key_hdr and _LOCATION_DATA_OK:
        _city_hdr   = _loc_key_hdr.split(" (")[0]
        _state_hdr  = _LOCATION_DB.get(_loc_key_hdr, {}).get("state", "")
        _has_sol    = st.session_state.get("heat_load_has_solar_data", True)
        if _has_sol:
            _solar_note = f"Solar data: {_city_hdr} (AIRAH Technical Handbook)"
        else:
            _cap_hdr    = _nearest_capital_name(_state_hdr)
            _solar_note = (
                f"Solar data: {_cap_hdr} (AIRAH Technical Handbook) "
                f"— estimated for {_city_hdr}"
            )
    else:
        _solar_note = "Solar data: Brisbane (AIRAH Technical Handbook)"

    st.caption(
        f"Method: AIRAH DA09 Section 9 | "
        f"{_solar_note} | "
        "Design conditions entered once and applied to every room"
    )

    # ── Lazy-initialise session state ──────────────────────────────────────────
    if st.session_state.heat_load_design_conditions is None:
        st.session_state.heat_load_design_conditions = _default_hl_design_conditions()
    if st.session_state.heat_load_rooms is None:
        st.session_state.heat_load_rooms = [_default_hl_room("Room 1")]

    dc    = st.session_state.heat_load_design_conditions
    rooms = st.session_state.heat_load_rooms

    # ── Project Design Conditions ─────────────────────────────────────────────
    st.markdown("**Project Design Conditions**")
    st.caption("Entered once — applied to every room in the schedule below.")

    # ── Location selector ──────────────────────────────────────────────────────
    if _LOCATION_DATA_OK:
        _BLANK = "— Select location (optional) —"
        _loc_opts = [_BLANK] + _list_locations()

        _sel_raw: str = st.selectbox(
            "Design location",
            options=_loc_opts,
            index=0,
            key="hl_location_select",
            help=(
                "Select an AIRAH reference site to autofill summer/winter design "
                "conditions. All values remain fully editable after selection. "
                "Use the search box to filter by city name."
            ),
            format_func=lambda opt: (
                f"  {opt[3:].upper()}"   # state headers: indent + uppercase = visually distinct
                if opt.startswith("── ")
                else opt
            ),
        )

        _committed = st.session_state.get("heat_load_location")

        if _sel_raw.startswith("── "):
            # Snap back to the last valid choice so the header is never "committed"
            st.session_state["hl_location_select"] = _committed if _committed is not None else _BLANK
            st.rerun()

        elif _sel_raw == _BLANK:
            if _committed is not None:
                # User explicitly cleared the location
                st.session_state.heat_load_location = None
                st.session_state.heat_load_location_defaults = {}
                st.session_state.heat_load_solar_gains = None
                st.session_state.heat_load_has_solar_data = True
                st.rerun()

        elif _sel_raw != _committed:
            # New valid location — autofill design conditions
            _loc_dc = _get_location_dc(_sel_raw)
            dc.update({
                "summer_db":    _loc_dc["summer_db"],
                "summer_rh_pct": _loc_dc["summer_rh_pct"],
                "winter_db":    _loc_dc["winter_db"],
                "winter_rh_pct": _loc_dc["winter_rh_pct"],
            })
            # Directly set widget session state so number_inputs re-render with new values
            st.session_state["hl_dc_summer_db"]  = _loc_dc["summer_db"]
            st.session_state["hl_dc_summer_rh"]  = _loc_dc["summer_rh_pct"]
            st.session_state["hl_dc_winter_db"]  = _loc_dc["winter_db"]
            st.session_state["hl_dc_winter_rh"]  = _loc_dc["winter_rh_pct"]
            # Store defaults for override detection
            st.session_state.heat_load_location_defaults = {
                "summer_db":    _loc_dc["summer_db"],
                "summer_rh_pct": _loc_dc["summer_rh_pct"],
                "winter_db":    _loc_dc["winter_db"],
                "winter_rh_pct": _loc_dc["winter_rh_pct"],
            }
            st.session_state.heat_load_location     = _sel_raw
            st.session_state.heat_load_solar_gains  = _loc_dc["solar_gains"]
            st.session_state.heat_load_has_solar_data = _loc_dc["has_solar_data"]
            st.rerun()

        # Fallback solar warning
        if (not st.session_state.get("heat_load_has_solar_data", True)
                and st.session_state.get("heat_load_location")):
            st.warning(
                "Solar gains estimated from nearest capital city. "
                "Review before use."
            )

        # Solar gains display — two rows of four orientations
        _sg = st.session_state.get("heat_load_solar_gains")
        if _sg:
            st.caption("Solar gains (W/m²) — applied to all rooms")
            _orientations = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
            _sg_r1 = st.columns(4)
            for _j, _or in enumerate(_orientations[:4]):
                _sg_r1[_j].metric(_or, f"{int(_sg.get(_or, 0))}")
            _sg_r2 = st.columns(4)
            for _j, _or in enumerate(_orientations[4:]):
                _sg_r2[_j].metric(_or, f"{int(_sg.get(_or, 0))}")

        # Source-period caption — shows which dataset is active for this location
        if _committed and _committed in _LOCATION_DB:
            _sp = _LOCATION_DB[_committed].get("source_period", "")
            _sp_labels = {
                "2000-2021":    "Design conditions: 2000–2021 data",
                "1990-onwards": "Design conditions: 1990–onwards data",
                "pre-1990":     "Design conditions: Pre-1990 data",
            }
            if _sp in _sp_labels:
                st.caption(_sp_labels[_sp])

        st.divider()

    # ── Climate and internal inputs ────────────────────────────────────────────
    _defaults  = st.session_state.get("heat_load_location_defaults", {})
    _loc_label = (st.session_state.get("heat_load_location") or "").split(" (")[0]

    cdc1, cdc2, cdc3 = st.columns(3)

    with cdc1:
        st.markdown("*Summer (outdoor)*")
        dc["summer_db"] = st.number_input(
            "Summer DB (°C)",
            min_value=20.0, max_value=50.0, step=0.5,
            value=dc["summer_db"],
            help="Summer design dry bulb — Brisbane 1% BOM value: 32.0 °C",
            key="hl_dc_summer_db",
        )
        if _defaults.get("summer_db") is not None and abs(dc["summer_db"] - _defaults["summer_db"]) > 0.05:
            st.caption(f"⚠ Modified from {_loc_label} default ({_defaults['summer_db']:.1f} °C)")
        dc["summer_rh_pct"] = st.number_input(
            "Summer RH (%)",
            min_value=10.0, max_value=100.0, step=1.0,
            value=dc["summer_rh_pct"],
            help="Relative humidity — autofilled from AIRAH wet bulb data",
            key="hl_dc_summer_rh",
        )
        if _defaults.get("summer_rh_pct") is not None and abs(dc["summer_rh_pct"] - _defaults["summer_rh_pct"]) > 0.15:
            st.caption(f"⚠ Modified from {_loc_label} default ({_defaults['summer_rh_pct']:.1f} %)")

    with cdc2:
        st.markdown("*Winter (outdoor)*")
        dc["winter_db"] = st.number_input(
            "Winter DB (°C)",
            min_value=-10.0, max_value=20.0, step=0.5,
            value=dc["winter_db"],
            help="Winter design dry bulb — Brisbane 1% BOM value: 7.0 °C",
            key="hl_dc_winter_db",
        )
        if _defaults.get("winter_db") is not None and abs(dc["winter_db"] - _defaults["winter_db"]) > 0.05:
            st.caption(f"⚠ Modified from {_loc_label} default ({_defaults['winter_db']:.1f} °C)")
        dc["winter_rh_pct"] = st.number_input(
            "Winter RH (%)",
            min_value=10.0, max_value=100.0, step=1.0,
            value=dc["winter_rh_pct"],
            help="Winter relative humidity — AIRAH dataset: 80 % for all Australian sites",
            key="hl_dc_winter_rh",
        )
        if _defaults.get("winter_rh_pct") is not None and abs(dc["winter_rh_pct"] - _defaults["winter_rh_pct"]) > 0.15:
            st.caption(f"⚠ Modified from {_loc_label} default ({_defaults['winter_rh_pct']:.1f} %)")

    with cdc3:
        st.markdown("*Internal & system*")
        dc["internal_setpoint"] = st.number_input(
            "Internal setpoint (°C)",
            min_value=15.0, max_value=30.0, step=0.5,
            value=dc["internal_setpoint"],
            key="hl_dc_setpoint",
        )
        dc["internal_rh_pct"] = st.number_input(
            "Internal RH (%)",
            min_value=20.0, max_value=80.0, step=1.0,
            value=dc["internal_rh_pct"],
            help="Typically 50 % RH in commercial buildings",
            key="hl_dc_internal_rh",
        )

    sp1, sp2, _, _ = st.columns(4)
    with sp1:
        dc["t_off_coil"] = st.number_input(
            "Off-coil temp (°C)",
            min_value=5.0, max_value=20.0, step=0.5,
            value=dc["t_off_coil"],
            help="Cooling coil leaving air temperature",
            key="hl_dc_toc",
        )
    with sp2:
        dc["bypass_factor"] = st.number_input(
            "Bypass factor",
            min_value=0.01, max_value=0.50, step=0.01,
            value=dc["bypass_factor"],
            help="Coil bypass factor — typical range 0.10–0.20",
            key="hl_dc_bf",
        )

    # Computed ω reference — reassurance for engineers who know the raw values
    try:
        s_omega = humidity_ratio_from_rh(dc["summer_db"],        dc["summer_rh_pct"] / 100)
        w_omega = humidity_ratio_from_rh(dc["winter_db"],        dc["winter_rh_pct"] / 100)
        i_omega = humidity_ratio_from_rh(dc["internal_setpoint"], dc["internal_rh_pct"] / 100)
        st.caption(
            f"Computed ω — summer: {s_omega:.4f} kg/kg · "
            f"winter: {w_omega:.4f} kg/kg · "
            f"internal: {i_omega:.4f} kg/kg"
        )
    except Exception:
        pass

    st.divider()

    # ── Room Schedule ──────────────────────────────────────────────────────────
    hdr_col, add_col = st.columns([5, 1])
    with hdr_col:
        st.markdown("**Room Schedule**")
    with add_col:
        if st.button("+ Add Room", key="hl_add_room", use_container_width=True):
            n = len(rooms) + 1
            rooms.append(_default_hl_room(f"Room {n}"))
            st.session_state.heat_load_results = None
            st.rerun()

    activity_keys = list(_ACTIVITY_LABELS.keys())
    rooms_to_remove: list[int] = []
    rooms_to_duplicate: list[int] = []

    for i, room in enumerate(rooms):
        rid = room["id"]
        with st.expander(room["name"], expanded=True):

            # Room name — editable label at the top of each card
            room["name"] = st.text_input(
                "Room name",
                value=room["name"],
                key=f"hl_rm_{rid}_name",
            )

            st.divider()

            # Geometry & Occupancy ─────────────────────────────────────────────
            st.markdown("*Geometry & Occupancy*")
            gc1, gc2, gc3, gc4 = st.columns(4)
            with gc1:
                room["area"] = st.number_input(
                    "Floor area (m²)",
                    min_value=1.0, max_value=50000.0, step=5.0,
                    value=float(room["area"]),
                    help="Conditioned floor area",
                    key=f"hl_rm_{rid}_area",
                )
            with gc2:
                room["height"] = st.number_input(
                    "Height (m)",
                    min_value=0.5, max_value=20.0, step=0.1,
                    value=float(room["height"]),
                    key=f"hl_rm_{rid}_height",
                )
            with gc3:
                room["n_people"] = st.number_input(
                    "Occupants",
                    min_value=0, max_value=5000, step=1,
                    value=int(room["n_people"]),
                    key=f"hl_rm_{rid}_people",
                )
            with gc4:
                room["fresh_air_per_person"] = st.number_input(
                    "Fresh air (L/s/person)",
                    min_value=0.0, max_value=50.0, step=1.0,
                    value=float(room["fresh_air_per_person"]),
                    help="AS 1668.2 Table 2: office = 10 L/s/person",
                    key=f"hl_rm_{rid}_fa",
                )

            act_idx = (
                activity_keys.index(room["activity_type"])
                if room["activity_type"] in activity_keys else 0
            )
            _prev_act = room["activity_type"]
            room["activity_type"] = st.selectbox(
                "Occupant activity",
                options=activity_keys,
                index=act_idx,
                format_func=lambda k: _ACTIVITY_LABELS[k],
                help="Sets W/person from AIRAH Technical Handbook",
                key=f"hl_rm_{rid}_act",
            )

            # Activity type changed → reset overrides to new defaults
            if room["activity_type"] != _prev_act:
                _new_act = ACTIVITY_TYPES.get(room["activity_type"], {})
                room["occupant_sensible_w_override"] = float(_new_act.get("sensible_w", 75))
                room["occupant_latent_w_override"]   = float(_new_act.get("latent_w", 55))
                room["occupant_w_user_modified"]     = False
                st.session_state[f"hl_rm_{rid}_sens_override"] = room["occupant_sensible_w_override"]
                st.session_state[f"hl_rm_{rid}_lat_override"]  = room["occupant_latent_w_override"]
                st.rerun()

            # W/person override inputs
            _act_def = ACTIVITY_TYPES.get(room["activity_type"], {})
            _def_s   = float(_act_def.get("sensible_w", 75))
            _def_l   = float(_act_def.get("latent_w", 55))
            _act_lbl = _act_def.get("label", room["activity_type"])

            oc1, oc2 = st.columns(2)
            with oc1:
                _new_s = st.number_input(
                    "Sensible heat — occupants (W/person)",
                    min_value=0.0, max_value=500.0, step=1.0,
                    value=float(room["occupant_sensible_w_override"]),
                    help="Autofilled from activity type. Edit to override.",
                    key=f"hl_rm_{rid}_sens_override",
                )
                if _new_s != room["occupant_sensible_w_override"]:
                    room["occupant_w_user_modified"] = True
                room["occupant_sensible_w_override"] = _new_s
                if abs(_new_s - _def_s) > 0.05:
                    st.caption(f"⚠ Modified from {_act_lbl} default ({_def_s:.0f} W/person)")

            with oc2:
                _new_l = st.number_input(
                    "Latent heat — occupants (W/person)",
                    min_value=0.0, max_value=500.0, step=1.0,
                    value=float(room["occupant_latent_w_override"]),
                    help=(
                        "Autofilled from activity type. Edit to override. "
                        "Note: some activity types have zero latent load."
                    ),
                    key=f"hl_rm_{rid}_lat_override",
                )
                if _new_l != room["occupant_latent_w_override"]:
                    room["occupant_w_user_modified"] = True
                room["occupant_latent_w_override"] = _new_l
                if abs(_new_l - _def_l) > 0.05:
                    st.caption(f"⚠ Modified from {_act_lbl} default ({_def_l:.0f} W/person)")

            st.divider()

            # Envelope ─────────────────────────────────────────────────────────
            st.markdown("*Envelope*")
            ec_left, ec_right = st.columns(2)

            with ec_left:
                st.markdown("Glazing")
                gl1, gl2 = st.columns(2)
                with gl1:
                    orient_idx = (
                        ORIENTATIONS.index(room["orientation"])
                        if room["orientation"] in ORIENTATIONS else 0
                    )
                    room["orientation"] = st.selectbox(
                        "Orientation",
                        options=ORIENTATIONS,
                        index=orient_idx,
                        help="Glazing face — Brisbane solar irradiances applied",
                        key=f"hl_rm_{rid}_orient",
                    )
                    room["glazing_area"] = st.number_input(
                        "Glazing area (m²)",
                        min_value=0.0, max_value=5000.0, step=0.5,
                        value=float(room["glazing_area"]),
                        key=f"hl_rm_{rid}_glazing",
                    )
                with gl2:
                    room["u_window"] = st.number_input(
                        "Window U-value (W/m²·K)",
                        min_value=0.0, max_value=10.0, step=0.1,
                        value=float(room["u_window"]),
                        help="Single=6.02 · Double=3.21 · Single+blind=3.07",
                        key=f"hl_rm_{rid}_uwin",
                    )
                    room["shgc"] = st.number_input(
                        "SHGC",
                        min_value=0.0, max_value=1.0, step=0.01,
                        value=float(room["shgc"]),
                        help="Clear glass ≈0.6 · tinted/coated ≈0.3–0.4",
                        key=f"hl_rm_{rid}_shgc",
                    )
                solar_irr = SOLAR_GAINS_BRISBANE.get(room["orientation"], 0.0)
                st.caption(
                    f"Brisbane solar irradiance ({room['orientation']}): {solar_irr:.0f} W/m²"
                )

            with ec_right:
                st.markdown("External walls & roof")
                wl1, wl2 = st.columns(2)
                with wl1:
                    room["net_wall_area"] = st.number_input(
                        "Net wall area (m²)",
                        min_value=0.0, max_value=5000.0, step=1.0,
                        value=float(room["net_wall_area"]),
                        help="Gross wall area minus glazing area",
                        key=f"hl_rm_{rid}_warea",
                    )
                    room["u_wall"] = st.number_input(
                        "Wall U-value (W/m²·K)",
                        min_value=0.0, max_value=10.0, step=0.05,
                        value=float(room["u_wall"]),
                        help="Cavity brick≈1.6 · Concrete block≈2.4 · Insulated frame≈0.4",
                        key=f"hl_rm_{rid}_uwall",
                    )
                with wl2:
                    room["roof_area"] = st.number_input(
                        "Roof area (m²)",
                        min_value=0.0, max_value=50000.0, step=5.0,
                        value=float(room["roof_area"]),
                        help="Enter 0 if no roof exposure (intermediate floor)",
                        key=f"hl_rm_{rid}_rarea",
                    )
                    room["u_roof_down"] = st.number_input(
                        "Roof U-value summer (W/m²·K)",
                        min_value=0.0, max_value=10.0, step=0.05,
                        value=float(room["u_roof_down"]),
                        help="Downward heat flow — metal deck insulated ≈0.4–0.6",
                        key=f"hl_rm_{rid}_uroofdn",
                    )
                    room["u_roof_up"] = st.number_input(
                        "Roof U-value winter (W/m²·K)",
                        min_value=0.0, max_value=10.0, step=0.05,
                        value=float(room["u_roof_up"]),
                        help="Upward heat flow for winter heat loss",
                        key=f"hl_rm_{rid}_uroofup",
                    )

            st.divider()

            # Internal Loads ───────────────────────────────────────────────────
            st.markdown("*Internal Loads*")
            il1, il2, il3 = st.columns(3)
            with il1:
                room["lighting_w_m2"] = st.number_input(
                    "Lighting (W/m²)",
                    min_value=0.0, max_value=100.0, step=1.0,
                    value=float(room["lighting_w_m2"]),
                    help="Typical office: 10 W/m²",
                    key=f"hl_rm_{rid}_lighting",
                )
            with il2:
                room["equipment_w_per_person"] = st.number_input(
                    "Equipment (W/person)",
                    min_value=0.0, max_value=1000.0, step=10.0,
                    value=float(room["equipment_w_per_person"]),
                    help="Typical office: 120 W/person",
                    key=f"hl_rm_{rid}_equip",
                )
            with il3:
                room["ach"] = st.number_input(
                    "Infiltration (ACH)",
                    min_value=0.0, max_value=5.0, step=0.1,
                    value=float(room["ach"]),
                    help="Typical commercial: 0.5 ACH",
                    key=f"hl_rm_{rid}_ach",
                )

            st.divider()

            # Room action buttons ──────────────────────────────────────────────
            btn_c1, btn_c2, _ = st.columns([1, 1, 5])
            with btn_c1:
                if st.button("⊕ Duplicate", key=f"hl_dup_{rid}"):
                    rooms_to_duplicate.append(i)
            with btn_c2:
                if len(rooms) > 1:
                    if st.button("✕ Remove", key=f"hl_del_{rid}"):
                        rooms_to_remove.append(i)

    # Deferred mutations — process after the loop so widget reads are complete
    if rooms_to_remove:
        for idx in sorted(rooms_to_remove, reverse=True):
            rooms.pop(idx)
        st.session_state.heat_load_results = None
        st.rerun()

    if rooms_to_duplicate:
        src_idx = rooms_to_duplicate[0]
        copy_room = {k: v for k, v in rooms[src_idx].items()}
        # New unique ID → Streamlit initialises widgets from value= (the copied dict)
        if "_hl_room_uid" not in st.session_state:
            st.session_state._hl_room_uid = 0
        st.session_state._hl_room_uid += 1
        copy_room["id"] = str(st.session_state._hl_room_uid)
        copy_room["name"] = copy_room["name"] + " (copy)"
        rooms.insert(src_idx + 1, copy_room)
        st.session_state.heat_load_results = None
        st.rerun()

    # ── Calculate All Rooms ────────────────────────────────────────────────────
    st.divider()
    col_calc, col_reset = st.columns([3, 1])
    with col_calc:
        calc_pressed = st.button(
            "Calculate All Rooms",
            key="hl_calc_all",
            type="primary",
            use_container_width=True,
        )
    with col_reset:
        if st.button("Reset Results", key="hl_reset", use_container_width=True):
            st.session_state.heat_load_results = None
            st.rerun()

    if calc_pressed:
        dc = st.session_state.heat_load_design_conditions
        try:
            summer_omega = humidity_ratio_from_rh(dc["summer_db"], dc["summer_rh_pct"] / 100)
            summer_h     = enthalpy_moist_air(dc["summer_db"], summer_omega)
            winter_omega = humidity_ratio_from_rh(dc["winter_db"], dc["winter_rh_pct"] / 100)
            internal_omega = humidity_ratio_from_rh(
                dc["internal_setpoint"], dc["internal_rh_pct"] / 100
            )
        except Exception as exc:
            st.error(f"Design conditions error: {exc}")
            return

        _solar_dict = st.session_state.get("heat_load_solar_gains")  # None → Brisbane fallback

        all_results: list[dict] = []
        for room in rooms:
            try:
                r = calculate_heat_load(
                    summer_db=dc["summer_db"],
                    summer_humidity_ratio=summer_omega,
                    summer_enthalpy=summer_h,
                    winter_db=dc["winter_db"],
                    winter_humidity_ratio=winter_omega,
                    internal_setpoint=dc["internal_setpoint"],
                    internal_humidity_ratio=internal_omega,
                    area=room["area"],
                    height=room["height"],
                    n_people=float(room["n_people"]),
                    activity_type=room["activity_type"],
                    fresh_air_per_person=room["fresh_air_per_person"],
                    orientation=room["orientation"],
                    glazing_area=room["glazing_area"],
                    u_window=room["u_window"],
                    shgc=room["shgc"],
                    net_wall_area=room["net_wall_area"],
                    u_wall=room["u_wall"],
                    roof_area=room["roof_area"],
                    u_roof_down=room["u_roof_down"],
                    u_roof_up=room["u_roof_up"],
                    ach=room["ach"],
                    equipment_w_per_person=room["equipment_w_per_person"],
                    lighting_w_m2=room["lighting_w_m2"],
                    t_off_coil=dc["t_off_coil"],
                    bypass_factor=dc["bypass_factor"],
                    solar_gains_dict=_solar_dict,
                    occupant_sensible_w_override=room.get("occupant_sensible_w_override"),
                    occupant_latent_w_override=room.get("occupant_latent_w_override"),
                )
                all_results.append({"room_name": room["name"], "result": r, "error": None})
            except Exception as exc:
                all_results.append({"room_name": room["name"], "result": None, "error": str(exc)})

        st.session_state.heat_load_results = all_results
        st.session_state.heat_load_psychro_results = None

    # ── Results ───────────────────────────────────────────────────────────────
    if not st.session_state.heat_load_results:
        return

    all_results = st.session_state.heat_load_results
    st.divider()
    st.subheader("Results")

    # Per-room expanders
    for entry in all_results:
        room_name = entry["room_name"]
        result    = entry["result"]
        error     = entry["error"]

        with st.expander(room_name, expanded=False):
            if error:
                st.error(f"Calculation error: {error}")
                continue

            mc1, mc2, mc3, mc4 = st.columns(4)
            mc1.metric("RSH",           f"{result['room_sensible_heat_kW']:.2f} kW")
            mc2.metric("RLH",           f"{result['room_latent_heat_kW']:.2f} kW")
            mc3.metric("Total cooling", f"{result['room_total_heat_kW']:.2f} kW")
            mc4.metric("Heat loss",     f"{result['room_heat_loss_kW']:.2f} kW")

            mc5, mc6, mc7, mc8 = st.columns(4)
            mc5.metric("RSHF",         f"{result['rshf']:.3f}")
            mc6.metric("Supply air",   f"{result['supply_air_flow_Ls']:.0f} L/s")
            mc7.metric("Outside air",  f"{result['outside_air_Ls']:.0f} L/s")
            mc8.metric("Density",      f"{result['load_density_W_m2']:.0f} W/m²")

            for w in result.get("warnings", []):
                st.warning(w)

            inter = result.get("intermediates", {})
            with st.expander("Component Breakdown"):
                import pandas as pd
                breakdown_rows = [
                    ("Solar & glazing gain (kW)",        inter.get("solar_and_glazing_gain_kW", 0)),
                    ("Wall heat gain (kW)",              inter.get("wall_heat_gain_kW", 0)),
                    ("Roof heat gain (kW)",              inter.get("roof_heat_gain_kW", 0)),
                    ("Infiltration sensible gain (kW)",  inter.get("infiltration_sensible_gain_kW", 0)),
                    ("Occupant sensible gain (kW)",      inter.get("occupant_sensible_gain_kW", 0)),
                    ("Equipment gain (kW)",              inter.get("equipment_gain_kW", 0)),
                    ("Lighting gain (kW)",               inter.get("lighting_gain_kW", 0)),
                    ("——————", "——————"),
                    ("Infiltration latent gain (kW)",    inter.get("infiltration_latent_gain_kW", 0)),
                    ("Occupant latent gain (kW)",        inter.get("occupant_latent_gain_kW", 0)),
                    ("—— Winter losses ——", "——"),
                    ("Glazing heat loss (kW)",           inter.get("glazing_heat_loss_kW", 0)),
                    ("Wall heat loss (kW)",              inter.get("wall_heat_loss_kW", 0)),
                    ("Roof heat loss (kW)",              inter.get("roof_heat_loss_kW", 0)),
                    ("Infiltration heat loss (kW)",      inter.get("infiltration_heat_loss_kW", 0)),
                    ("—— OA plant sizing ——", "——"),
                    ("OA total load (kW)",               inter.get("oa_total_load_kW", 0)),
                    ("OA sensible load (kW)",            inter.get("oa_sensible_load_kW", 0)),
                    ("OA latent load (kW)",              inter.get("oa_latent_load_kW", 0)),
                ]
                df = pd.DataFrame(breakdown_rows, columns=["Component", "Value"])
                st.dataframe(df, use_container_width=True, hide_index=True)

            with st.expander("Full Calculation Working"):
                st.text(format_heat_load_result(result))

    # ── Outside air callout ────────────────────────────────────────────────────
    valid = [e for e in all_results if e["result"] is not None]
    if not valid:
        return

    total_oa = sum(e["result"]["outside_air_Ls"] for e in valid)
    st.metric(
        "Total outside air",
        f"{total_oa:.0f} L/s",
        help=(
            "Sum of all room outside air flows [AS 1668.2 Table 2]. "
            "Direct input to the DA09 plant OA sizing step."
        ),
    )

    # ── Project summary table ──────────────────────────────────────────────────
    import pandas as pd

    rows: list[dict] = []
    for entry in valid:
        r = entry["result"]
        rows.append({
            "Room":               entry["room_name"],
            "Area (m²)":          r["inputs"]["area_m2"],
            "RSH (kW)":           r["room_sensible_heat_kW"],
            "RLH (kW)":           r["room_latent_heat_kW"],
            "Total cooling (kW)": r["room_total_heat_kW"],
            "Heat loss (kW)":     r["room_heat_loss_kW"],
            "Supply air (L/s)":   r["supply_air_flow_Ls"],
            "OA (L/s)":           r["outside_air_Ls"],
            "Density (W/m²)":     r["load_density_W_m2"],
        })

    t_area   = sum(r["Area (m²)"]          for r in rows)
    t_rsh    = round(sum(r["RSH (kW)"]           for r in rows), 3)
    t_rlh    = round(sum(r["RLH (kW)"]           for r in rows), 3)
    t_cool   = round(sum(r["Total cooling (kW)"] for r in rows), 3)
    t_loss   = round(sum(r["Heat loss (kW)"]     for r in rows), 3)
    t_supply = round(sum(r["Supply air (L/s)"]   for r in rows), 1)
    t_oa     = round(sum(r["OA (L/s)"]           for r in rows), 1)
    avg_dens = round(t_cool * 1000 / t_area, 1) if t_area > 0 else 0.0

    rows.append({
        "Room":               "TOTALS",
        "Area (m²)":          t_area,
        "RSH (kW)":           t_rsh,
        "RLH (kW)":           t_rlh,
        "Total cooling (kW)": t_cool,
        "Heat loss (kW)":     t_loss,
        "Supply air (L/s)":   t_supply,
        "OA (L/s)":           t_oa,
        "Density (W/m²)":     avg_dens,  # project average: total kW / total m²
    })

    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    # Download — all rooms in one file
    combined_text = "\n\n".join(
        f"=== {e['room_name']} ===\n{format_heat_load_result(e['result'])}"
        for e in valid
    )
    _download_btn(
        "⬇ Download All Calculation Notes",
        combined_text,
        f"heat_load_project_{datetime.date.today().strftime('%Y%m%d')}.txt",
        "download_heat_load_all",
    )
    _render_psychro_analysis()


def _render_psychro_analysis() -> None:
    """Psychrometric analysis section rendered below heat load results."""
    st.divider()
    st.subheader("Psychrometric Analysis")

    if not _HVAC_PSYCH_OK:
        st.error(
            "hvac_psych module could not be loaded. "
            "Check that calculators/hvac_psych/ is present and scipy is installed."
        )
        return

    hl_results = st.session_state.heat_load_results
    if not hl_results:
        st.info("Run 'Calculate all rooms' above to enable psychrometric analysis.")
        return

    dc    = st.session_state.heat_load_design_conditions
    rooms = st.session_state.heat_load_rooms

    # ── Lazy-initialise AHU groups ─────────────────────────────────────────
    if not st.session_state.heat_load_ahu_groups:
        st.session_state.heat_load_ahu_groups = [
            {
                "name":            "AHU 1",
                "room_keys":       [],
                "bf":              float(dc["bypass_factor"]),
                "t_supply_reheat": None,
            }
        ]
    groups     = st.session_state.heat_load_ahu_groups
    room_names = [r["name"] for r in rooms]

    # ── Header + Add AHU ──────────────────────────────────────────────────
    hdr_c, add_c = st.columns([4, 1])
    with hdr_c:
        st.markdown("**AHU Groups**")
    with add_c:
        if st.button("+ Add AHU", key="psychro_add_ahu"):
            n = len(groups) + 1
            groups.append(
                {
                    "name":            f"AHU {n}",
                    "room_keys":       [],
                    "bf":              float(dc["bypass_factor"]),
                    "t_supply_reheat": None,
                }
            )
            st.rerun()

    # ── Duplicate-room warning ────────────────────────────────────────────
    _room_cnt: dict[int, int] = {}
    for _g in groups:
        for _idx in _g["room_keys"]:
            _room_cnt[_idx] = _room_cnt.get(_idx, 0) + 1
    _dup = {i for i, c in _room_cnt.items() if c > 1}
    if _dup:
        _dup_names = [room_names[i] for i in sorted(_dup) if i < len(room_names)]
        st.warning(
            f"Room(s) assigned to multiple AHU groups: {', '.join(_dup_names)}. "
            "Loads will be counted in each assigned AHU."
        )

    # ── AHU group cards ───────────────────────────────────────────────────
    _groups_to_remove: list[int] = []

    for gi, grp in enumerate(groups):
        with st.expander(grp["name"], expanded=True):
            grp["name"] = st.text_input(
                "AHU name",
                value=grp["name"],
                key=f"psychro_ahu_name_{gi}",
            )

            _defaults = [room_names[i] for i in grp["room_keys"] if i < len(room_names)]
            _selected = st.multiselect(
                "Assigned rooms",
                options=room_names,
                default=_defaults,
                key=f"psychro_ahu_rooms_{gi}",
            )
            grp["room_keys"] = [room_names.index(n) for n in _selected]

            grp["bf"] = st.number_input(
                "Bypass factor",
                min_value=0.05,
                max_value=0.30,
                step=0.01,
                value=float(grp["bf"]),
                key=f"psychro_ahu_bf_{gi}",
                help="Coil bypass factor [0.05–0.30]. AIRAH DA09.",
            )

            _reheat_on = st.checkbox(
                "Apply reheat",
                value=grp["t_supply_reheat"] is not None,
                key=f"psychro_ahu_reheat_cb_{gi}",
            )
            if _reheat_on:
                _rh_val = grp["t_supply_reheat"] if grp["t_supply_reheat"] is not None else 16.0
                grp["t_supply_reheat"] = st.number_input(
                    "Supply temperature after reheat (°C)",
                    min_value=10.0,
                    max_value=30.0,
                    step=0.5,
                    value=float(_rh_val),
                    key=f"psychro_ahu_reheat_t_{gi}",
                )
            else:
                grp["t_supply_reheat"] = None

            if len(groups) > 1:
                if st.button("Remove", key=f"psychro_ahu_remove_{gi}"):
                    _groups_to_remove.append(gi)

    if _groups_to_remove:
        for _ri in sorted(_groups_to_remove, reverse=True):
            groups.pop(_ri)
        st.rerun()

    # ── Run psychrometric analysis ────────────────────────────────────────
    st.divider()
    if st.button("Run psychrometric analysis", type="primary", key="psychro_run_btn"):
        try:
            _s_omega     = humidity_ratio_from_rh(dc["summer_db"], dc["summer_rh_pct"] / 100)
            _outdoor_twb = _wet_bulb_from_w(dc["summer_db"], _s_omega)
            _i_omega     = humidity_ratio_from_rh(dc["internal_setpoint"], dc["internal_rh_pct"] / 100)
            _indoor_rh   = _rh_from_w(dc["internal_setpoint"], _i_omega) * 100.0
        except Exception as exc:
            st.error(f"Design conditions error: {exc}")
            return

        _new_results: list = []
        for gi, grp in enumerate(groups):
            _label = grp["name"]

            if not grp["room_keys"]:
                st.warning(f"{_label}: No rooms assigned — skipping.")
                _new_results.append(None)
                continue

            _rsh_w = 0.0
            _rlh_w = 0.0
            _oa_ls = 0.0
            for _ri in grp["room_keys"]:
                if _ri < len(hl_results):
                    _entry = hl_results[_ri]
                    if _entry["result"] is not None:
                        _rsh_w += _entry["result"]["room_sensible_heat_kW"] * 1000.0
                        _rlh_w += _entry["result"]["room_latent_heat_kW"]   * 1000.0
                        _oa_ls += _entry["result"]["outside_air_Ls"]

            if _rsh_w <= 0:
                st.error(
                    f"{_label}: Aggregated RSH = {_rsh_w:.1f} W — must be > 0. "
                    "Check heat load results for assigned rooms."
                )
                _new_results.append(None)
                continue

            _errs = _validate_hvac_inputs(
                outdoor_tdb=dc["summer_db"],
                outdoor_twb=_outdoor_twb,
                indoor_tdb=dc["internal_setpoint"],
                indoor_rh=_indoor_rh,
                rsh=_rsh_w,
                rlh=_rlh_w,
                v_outdoor_ls=_oa_ls,
            )
            if _errs:
                for _e in _errs:
                    st.error(f"{_label}: {_e}")
                _new_results.append(None)
                continue

            try:
                _res = run_hvac_calculations(
                    outdoor_tdb=dc["summer_db"],
                    outdoor_twb=_outdoor_twb,
                    indoor_tdb=dc["internal_setpoint"],
                    indoor_rh=_indoor_rh,
                    rsh=_rsh_w,
                    rlh=_rlh_w,
                    v_outdoor_ls=_oa_ls,
                    bf=grp["bf"],
                    adp_state=None,
                    t_supply_reheat=grp["t_supply_reheat"],
                )
                _new_results.append(_res)
            except Exception as exc:
                st.error(f"{_label}: Calculation failed — {exc}")
                _new_results.append(None)

        st.session_state.heat_load_psychro_results = _new_results

    # ── Display results ───────────────────────────────────────────────────
    _psychro = st.session_state.heat_load_psychro_results
    if not _psychro:
        return

    import pandas as pd

    for gi, _res in enumerate(_psychro):
        if gi >= len(groups):
            break
        _lbl = groups[gi]["name"]

        with st.expander(_lbl, expanded=True):
            if _res is None:
                st.info("No result — see messages above.")
                continue

            # Primary metrics — Row 1
            r1c1, r1c2, r1c3, r1c4 = st.columns(4)
            r1c1.metric("RSH",  f"{_res.rsh  / 1000:.2f} kW")
            r1c2.metric("RLH",  f"{_res.rlh  / 1000:.2f} kW")
            r1c3.metric("GTH",  f"{_res.gth  / 1000:.2f} kW")
            r1c4.metric("RSHF", f"{_res.rshf:.3f}")

            # Row 2
            r2c1, r2c2, r2c3, r2c4 = st.columns(4)
            r2c1.metric("ESHF",       f"{_res.eshf:.3f}")
            r2c2.metric("Supply air", f"{_res.vs        * 1000:.0f} L/s")
            r2c3.metric("OA",         f"{_res.v_outdoor * 1000:.0f} L/s")
            r2c4.metric("Return air", f"{_res.v_return  * 1000:.0f} L/s")

            if _res.eshf_clamped:
                st.warning(
                    "ESHF was outside [0.50, 0.99] and has been clamped. "
                    "Review outdoor air loads — OASH may be negative "
                    "(cold outdoor conditions) or latent load near zero."
                )

            # Psychrometric state points
            _state_rows = [
                {
                    "State":     _sl,
                    "DB (°C)":   f"{_ss.tdb:.1f}",
                    "WB (°C)":   f"{_ss.twb:.1f}",
                    "RH (%)":    f"{_ss.rh * 100:.1f}",
                    "ω (g/kg)":  f"{_ss.w * 1000:.2f}",
                    "h (kJ/kg)": f"{_ss.h:.1f}",
                }
                for _sl, _ss in [
                    ("Outdoor Air",  _res.outdoor),
                    ("Room Air",     _res.room),
                    ("Mixed Air",    _res.mixed),
                    ("ADP",          _res.adp),
                    ("Leaving Coil", _res.leaving_coil),
                    ("Supply Air",   _res.supply),
                ]
                if _ss is not None
            ]
            if _state_rows:
                st.dataframe(
                    pd.DataFrame(_state_rows),
                    use_container_width=True,
                    hide_index=True,
                )

            if _res.reheat_w > 0:
                st.metric("Reheat", f"{_res.reheat_w / 1000:.2f} kW")

            oa1, oa2, oa3 = st.columns(3)
            oa1.metric("OASH", f"{_res.oash / 1000:.2f} kW")
            oa2.metric("OALH", f"{_res.oalh / 1000:.2f} kW")
            oa3.metric("OATH", f"{_res.oath / 1000:.2f} kW")


def main() -> None:
    _init_session_state()

    st.title("\u2699 Calculator Library")
    st.caption("AS/NZS Standards \u00b7 AIRAH \u00b7 Structured calculation with printable output")

    tabs = st.tabs([
        "🔧 AS 3500.1 Pipe Sizing",
        "AS 1668.2 Ventilation",
        "AS 3500.4 Hot Water",
        "AS 3500.3 Stormwater",
        "AS 1668.4 Natural Vent",
        "DA09 Psychrometrics",
        "❄️ AS 5149 Refrigerant Charge",
        "🌡️ Heat Load Estimation",
    ])

    with tabs[0]:
        _tab_pipe_sizing_ht()

    with tabs[1]:
        _tab_ventilation()

    with tabs[2]:
        _tab_hot_water()

    with tabs[3]:
        _tab_stormwater()

    with tabs[4]:
        _tab_natural_ventilation()

    with tabs[5]:
        _tab_psychrometrics()

    with tabs[6]:
        _tab_refrigerant_charge()

    with tabs[7]:
        _tab_heat_load()


main()
