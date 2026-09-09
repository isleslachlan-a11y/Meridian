"""
Meridian -- Calculator tools for the ReActAgent.

Each public calculator function is wrapped in a thin adapter that:
  1. Calls the calculator with validated arguments.
  2. Passes the result dict through the matching formatter.
  3. Returns a human-readable string directly to the agent.
  4. Catches exceptions and returns a structured error string so the agent
     can report the problem without crashing.

Tool description quality is critical -- the ReActAgent reads each description
to decide whether to invoke the tool. Descriptions answer three questions:
  - When should I use this tool? (trigger conditions)
  - What inputs does it need? (parameter contract)
  - What standard does it reference? (compliance context)

ALL_CALC_TOOLS is imported by agent/orchestrator.py and passed to ReActAgent.
"""

from __future__ import annotations

from llama_index.core.tools import FunctionTool

from calculators.hot_water import (
    calculate_storage_volume,
    calculate_tmv_requirement,
    format_hot_water_result,
)
from calculators.stormwater import (
    calculate_rational_method,
    format_stormwater_result,
    size_stormwater_pipe,
)
from calculators.as3500_pipe_sizing_ht import (
    format_result as format_pipe_ht_result,
    size_pipe_ht,
)
from calculators.as5149_refrigerant_charge_calculator import (
    calculate_refrigerant_charge_limit,
    format_result as format_refrigerant_result,
)
from calculators.ventilation_mechanical import (
    calculate_carpark_ventilation,
    calculate_multi_zone,
    format_ventilation_result,
)
from calculators.heat_load import (
    calculate_heat_load,
    format_result as format_heat_load_result,
)


# ── Tool adapter functions ────────────────────────────────────────────────────
# Each adapter wraps one calculator function, formats the result, and returns
# a string. Adapters are defined here (not imported from calculators/) so that
# the docstrings seen by FunctionTool describe parameters in agent-friendly
# terms, not engineering-library terms.


def _record_calc(tool_name: str, inputs: dict, result: dict) -> None:
    """Side-channel for the client's inline calculator card (Prompt 29 Phase
    3) -- local import to avoid a circular import with agent/orchestrator.py
    (which imports ALL_CALC_TOOLS from this module), matching the existing
    pattern in agent/direct_retriever.py for _record_retrieval()/
    _record_context_nodes(). Never raises -- a logging side-channel must
    never break a calculation.
    """
    try:
        from agent.orchestrator import _record_calculation
        _record_calculation(tool_name, inputs, result)
    except Exception:
        pass


def _tool_error(tool_name: str, exc: Exception) -> str:
    """Return a structured error string the agent can relay to the user."""
    return (
        f"[{tool_name}] Calculation failed: {exc}\n"
        "Please check your inputs and try again. "
        "If the problem persists, check that fixture types, material names, "
        "space types, and surface types are spelled correctly."
    )


# ── AS 1668.2 -- Multi-zone outdoor air ───────────────────────────────────────

def as1668_multi_zone_ventilation(zones: list) -> str:
    """Calculate outdoor air requirements for multiple occupied zones per AS 1668.2.

    Use this tool when the user asks to calculate outdoor air supply rates,
    check ventilation compliance for a floor plate with multiple space types,
    or determine total OA for an air handling unit serving several zones.

    ``zones`` must be a list of dicts. Each dict requires:
      - ``name`` (str): Zone label (e.g. "Open Plan Office")
      - ``space_type`` (str): AS 1668.2 space classification
      - ``floor_area_m2`` (float): Net floor area in m2
      - ``occupants`` (int, optional): If omitted, estimated from Table 2 density

    Valid space types include: office_open_plan, office_enclosed, meeting_room,
    reception, retail_general, restaurant_dining, gym, classroom, library,
    hospital_ward, guestroom, corridor, lobby_hotel.

    Returns a zone-by-zone outdoor air schedule with totals, governing criterion
    per zone (occupant-based vs area-based), and a compliance statement
    referencing AS 1668.2 Table 2 and Cl. 4.3.
    """
    try:
        result = calculate_multi_zone(zones=zones)
        _record_calc("as1668_multi_zone_ventilation", {"zones": zones}, result)
        return format_ventilation_result(result)
    except Exception as exc:
        return _tool_error("as1668_multi_zone_ventilation", exc)


# ── AS 1668.2 -- Carpark ventilation ─────────────────────────────────────────

def as1668_carpark_ventilation(
    n1: int,
    floor_area_m2: float,
    parking_usage_factor_p: float | None = None,
    usage_category: str | None = None,
    special_vehicle_population: bool = False,
    attendant_parking: bool = False,
) -> str:
    """Calculate minimum carpark ventilation per AS 1668.2-2012 Cl. 4.4.3 (simple method).

    Use this tool when the user asks about carpark ventilation rates or how
    much supply/exhaust air (L/s) is required for a basement carpark.

    Cl. 4.4.3 is a bounded ALTERNATIVE to the detailed method (Cl. 4.4.4),
    not a general formula -- it is valid ONLY for car parks with 40 or fewer
    spaces, no special vehicle population, and no attendant parking. If any
    of those conditions is not met, this tool returns an "out of scope"
    result (no airflow number) directing to the detailed method instead of
    a (wrong) figure.

    ``n1`` is the number of parking spaces in the zone/level (Cl. 4.3.2).
    ``floor_area_m2`` is the area of the zone/level in m2.
    ``parking_usage_factor_p`` is the parking usage factor P from AS 1668.2-2012
    Table 4.1, supplied directly -- takes priority over ``usage_category`` when
    both are given.
    ``usage_category`` looks P up from Table 4.1 when ``parking_usage_factor_p``
    is not supplied directly. One of: ``residential`` (P=0.3), ``commercial``
    (P=0.5), ``retail_food_drink`` (P=0.7), ``entertainment_sports`` (P=1.0),
    ``vehicle_depots`` (P=2.4 -- only where vehicles are left idling for a
    significant period; the result will include a caveat if a lower figure
    might apply instead). At least one of ``parking_usage_factor_p`` /
    ``usage_category`` must be supplied.
    ``special_vehicle_population`` / ``attendant_parking`` set to True when
    either condition applies -- each independently disqualifies the simple
    method regardless of ``n1``.

    Returns, when eligible: the minimum airflow in L/s as the greatest of
    (a) 400 x n1 x P, (b) 2000, (c) 2.5 x A, with the governing term and the
    resolved P/category shown, referencing AS 1668.2-2012 Cl. 4.4.3. Carpark
    ventilation under this standard is expressed in L/s, not as an
    air-change rate -- report it that way. If ``usage_category`` resolved to
    ``vehicle_depots``, relay the caveat about idling vehicles to the user
    rather than treating P=2.4 as a silent default.
    """
    try:
        result = calculate_carpark_ventilation(
            n1=n1,
            floor_area_m2=floor_area_m2,
            parking_usage_factor_p=parking_usage_factor_p,
            usage_category=usage_category,
            special_vehicle_population=special_vehicle_population,
            attendant_parking=attendant_parking,
        )
        _record_calc("as1668_carpark_ventilation", {
            "n1": n1,
            "floor_area_m2": floor_area_m2,
            "parking_usage_factor_p": parking_usage_factor_p,
            "usage_category": usage_category,
            "special_vehicle_population": special_vehicle_population,
            "attendant_parking": attendant_parking,
        }, result)
        return format_ventilation_result(result)
    except Exception as exc:
        return _tool_error("as1668_carpark_ventilation", exc)


# ── AS 3500.4 -- Hot water storage ───────────────────────────────────────────

def as3500_hot_water_storage(
    occupancy_type: str,
    num_persons: int,
) -> str:
    """Size a hot water storage system per AS 3500.4 Cl. 4.2.

    Use this tool when the user asks to determine the required hot water
    storage volume, size a storage heater, or calculate daily hot water demand
    for a building.

    ``occupancy_type`` must be one of: residential_apartment, residential_house,
    office, restaurant_per_meal, hotel_guestroom, hospital_per_bed,
    school_per_student.

    ``num_persons`` is the count appropriate to the occupancy type: persons for
    residential/office, meals for restaurant, rooms for hotel, beds for
    hospital, students for school.

    Returns daily demand (L/day), recommended storage volume (L), the 0.8
    recovery factor per Cl. 4.2, and a note on minimum storage temperature
    (>=60 deg C) for Legionella control.
    """
    try:
        result = calculate_storage_volume(
            occupancy_type=occupancy_type,
            num_persons=num_persons,
        )
        _record_calc("as3500_hot_water_storage", {
            "occupancy_type": occupancy_type,
            "num_persons": num_persons,
        }, result)
        return format_hot_water_result(result)
    except Exception as exc:
        return _tool_error("as3500_hot_water_storage", exc)


# ── AS 3500.4 -- TMV requirement ─────────────────────────────────────────────

def as3500_tmv_requirement(
    supply_temp_c: float,
    outlet_type: str,
) -> str:
    """Check whether a thermostatic mixing valve (TMV) is required, and the
    maximum allowable outlet temperature, per PCA B2D5 (NCC 2022 Volume Three).

    Use this tool when the user asks whether a TMV is needed for a specific
    outlet, what maximum outlet temperature is permitted for a bathroom,
    aged-care, or health-care facility, whether storage temperature complies
    with Legionella control requirements, or which AS 4032 TMV standard applies.

    ``supply_temp_c`` is the hot water storage or supply temperature in deg C.
    ``outlet_type`` must be one of: general_residential, general_commercial,
    healthcare_ward (aged-care residential / health-care patient-care),
    early_childhood (early-childhood / school outlets used by children),
    laundry_commercial, dishwasher_commercial, kitchen_prep, hand_washing_public.

    Returns whether a TMV is required, the maximum permitted outlet temperature
    (50 deg C general; 45 deg C for aged-care residential, health-care
    patient-care, early-childhood/school, and designated accessible
    facilities), a Legionella risk flag if storage is below 60 deg C, and
    relevant state variation notes. The outlet temperature limit is cited to
    PCA B2D5 (NCC 2022 Volume Three) -- AS/NZS 3500.4 Cl. 1.11.1 is only the
    deferral pointer to that limit, not its source; the limit must not be
    attributed to AS/NZS 3500.4 Cl. 10.2 (storage delivery temperature, a
    different requirement) or Cl. 3.3 (TMV installation, no temperature).
    """
    try:
        result = calculate_tmv_requirement(
            supply_temp_c=supply_temp_c,
            outlet_type=outlet_type,
        )
        _record_calc("as3500_tmv_requirement", {
            "supply_temp_c": supply_temp_c,
            "outlet_type": outlet_type,
        }, result)
        return format_hot_water_result(result)
    except Exception as exc:
        return _tool_error("as3500_tmv_requirement", exc)


# ── AS 3500.3 -- Stormwater flow ─────────────────────────────────────────────

def as3500_stormwater_flow(
    catchment_area_m2: float,
    surface_type: str,
    aep_percent: float,
    time_of_concentration_min: float,
) -> str:
    """Calculate peak stormwater flow using the Rational Method per AS 3500.3.

    Use this tool when the user asks to calculate design stormwater flows,
    determine the peak runoff from a roof or paved area, or establish the
    design flow for sizing a stormwater drain or downpipe.

    ``catchment_area_m2`` is the total area draining to the point of interest.
    ``surface_type`` must be one of: roof_metal, roof_tile, concrete_paving,
    asphalt, gravel, lawn_flat, lawn_steep, garden_bed, bushland.
    ``aep_percent`` is 1.0 (1% AEP, 1-in-100 year) or 10.0 (10% AEP,
    1-in-10 year).
    ``time_of_concentration_min`` is the time of concentration in minutes
    (typically 5 min for small roof catchments, longer for larger areas).

    Returns design flow Q (L/s), runoff coefficient C, rainfall intensity I
    (mm/hr), and working per Q = C x I x A / 360 [AS 3500.3 Cl. 3.2].
    Note: tabulated intensities are representative Sydney values -- advise
    the user to obtain site-specific IFD data from the BoM portal.
    """
    try:
        result = calculate_rational_method(
            catchment_area_m2=catchment_area_m2,
            surface_type=surface_type,
            aep_percent=aep_percent,
            time_of_concentration_min=time_of_concentration_min,
        )
        _record_calc("as3500_stormwater_flow", {
            "catchment_area_m2": catchment_area_m2,
            "surface_type": surface_type,
            "aep_percent": aep_percent,
            "time_of_concentration_min": time_of_concentration_min,
        }, result)
        return format_stormwater_result(result)
    except Exception as exc:
        return _tool_error("as3500_stormwater_flow", exc)


# ── AS 3500.3 -- Stormwater pipe sizing ──────────────────────────────────────

def as3500_stormwater_pipe_sizing(
    design_flow_ls: float,
    grade_percent: float,
    material: str = "upvc",
) -> str:
    """Select the minimum standard stormwater pipe size using Manning's equation.

    Use this tool after calculating design stormwater flow to find the minimum
    pipe diameter that can carry that flow, or when the user asks to size a
    stormwater drain, soakage pipe, or surface channel.

    ``design_flow_ls`` is the peak design flow in L/s, typically the output of
    the as3500_stormwater_flow tool.
    ``grade_percent`` is the available hydraulic gradient as a percentage
    (e.g. 1.0 = 1 in 100 fall).
    ``material`` is the pipe material: upvc (default, n=0.011), concrete
    (n=0.013), or cast_iron (n=0.014).

    Returns selected DN, full-bore capacity (L/s), velocity (m/s), grade, and
    utilisation percentage, calculated by Manning's equation [AS 3500.3 Section 4].
    """
    try:
        result = size_stormwater_pipe(
            design_flow_ls=design_flow_ls,
            grade_percent=grade_percent,
            material=material,
        )
        _record_calc("as3500_stormwater_pipe_sizing", {
            "design_flow_ls": design_flow_ls,
            "grade_percent": grade_percent,
            "material": material,
        }, result)
        return format_stormwater_result(result)
    except Exception as exc:
        return _tool_error("as3500_stormwater_pipe_sizing", exc)


# ── AS 1668.4 -- Natural ventilation (stub) ───────────────────────────────────

def as1668_natural_ventilation(
    room_area_m2: float,
    building_class: str,
    arrangement: str,
) -> str:
    """Calculate minimum opening areas for natural ventilation per AS 1668.4--2012.

    Use this tool when the user asks whether a room can be naturally ventilated,
    what window opening area is required under AS 1668.4, or to check compliance
    with the Simple Procedure (Cl. 3.4) for direct, borrowed, or flowthrough
    ventilation arrangements.

    ``room_area_m2`` is the net floor area of the room in m2.
    ``building_class`` is the NCC building classification (e.g. "1", "2", "5").
    ``arrangement`` is one of: direct (Cl. 3.2.1), borrowed (Cl. 3.2.2),
    flowthrough (Cl. 3.2.3).

    Returns required external and internal opening areas with safety factors
    per AS 1668.4--2012 Cl. 3.4.
    """
    return (
        "[as1668_natural_ventilation] This calculator is not yet implemented in "
        "the current version of Meridian. "
        "The AS 1668.4--2012 Simple Procedure will be available in a future release. "
        "In the meantime, the key requirements are:\n"
        "  - Direct ventilation (Cl. 3.2.1): openable area >= safety_factor x floor_area\n"
        "  - Borrowed ventilation (Cl. 3.2.2): internal opening = 2 x sf x area_B; "
        "external = sf x (area_A + area_B)\n"
        "  - Flowthrough (Cl. 3.2.3): each external opening >= sf x total combined area\n"
        "  - Safety factors: Class 1/2/4 = 5%, Class 5-9 = 10%, Classroom <16yrs = 12.5%\n"
        "Search the standards knowledge base for AS 1668.4 Cl. 3.4 for the complete table."
    )


# ── AS 3500.1 — Pipe sizing (pressure drop table method) ─────────────────────

def pipe_ht_tool_fn(
    fixture_counts: dict,
    hm: float,
    hs: float,
    hx: float,
    index_length_m: float,
) -> str:
    """Size a water main using the AS 3500.1 pressure drop table method.

    Use this tool when the user provides mains head (Hm), highest fixture height
    (Hs), minimum outlet head (Hx), and a pipe run length, and asks to determine
    the pipe DN using the pressure drop table approach per AS 3500.1.

    ``fixture_counts`` must be a dict mapping fixture type to integer count.
    Valid keys: water_closet, basin_standard, bath, shower, sink_standard,
    sink_aerated, dishwasher, washing_machine, water_heater, hose_tap_20mm,
    hose_tap_15mm.

    ``hm`` is the minimum mains head available at the connection point [m head].
    ``hs`` is the height of the highest fixture outlet above the connection [m].
    ``hx`` is the minimum head required at the fixture outlet [m].
    ``index_length_m`` is the index pipe run length in metres (multiplied by
    1.5 internally per AS 3500.1 — do not pre-multiply).

    Returns the selected pipe DN [mm], demand flow [L/s], available pressure
    drop [m], and whether a pump is required per AS 3500.1—2021 Tables 3.1/3.2.
    """
    try:
        result = size_pipe_ht(
            fixture_counts=fixture_counts,
            hm=hm,
            hs=hs,
            hx=hx,
            index_length_m=index_length_m,
        )
        _record_calc("as3500_pipe_sizing_ht", {
            "fixture_counts": fixture_counts,
            "hm": hm,
            "hs": hs,
            "hx": hx,
            "index_length_m": index_length_m,
        }, result)
        return format_pipe_ht_result(result)
    except Exception as exc:
        return _tool_error("as3500_pipe_sizing_ht", exc)


# ── AS 5149.1 — Refrigerant charge limit ─────────────────────────────────────

def refrigerant_tool_fn(
    actual_charge_kg: float,
    refrigerant: str,
    toxicity_class: str,
    flammability_class: str,
    location_class: str,
    occupancy_variant_a1: str,
    occupancy_variant_a2: str,
    room_volume_m3: float,
    floor_area_m2: float = None,
    h0_location: str = None,
    is_sealed_absorption: bool = False,
    emergency_exits_available: bool = True,
) -> str:
    """Check refrigerant charge compliance per AS 5149.1 Appendix A.

    Use this tool when the user asks to determine the maximum allowable
    refrigerant charge for a system installation, check compliance of an
    existing charge, or assess Table A.1 and Table A.2 charge limits for a
    given refrigerant, occupancy, and location classification.

    ``actual_charge_kg``: actual system refrigerant charge in kg.
    ``refrigerant``: one of R22, R134a, R407C, R410A, R744, R32, R1234yf.
    ``toxicity_class``: A or B.
    ``flammability_class``: 1, 2L, 2, or 3. Note: classes 1 and 3 have
    incomplete table data — a KeyError will be returned for those cases.
    ``location_class``: I, II, III, or IV.
    ``occupancy_variant_a1``: Table A.1 variant key — one of: A, B_upper,
    B_low_density, B_other, C_upper, C_low_density, C_other.
    ``occupancy_variant_a2``: Table A.2 variant key — one of: A_human_comfort,
    A_other, B_human_comfort, B_other, C_human_comfort, C_low_density,
    C_other, C_other_below_ground, C_other_above_ground.
    ``room_volume_m3``: volume of the machinery room or occupied space [m³].
    ``floor_area_m2``: floor area [m²] — required for Formula A.4 (optional).
    ``h0_location``: release location height for A.4/A.5 — one of: floor (0.6 m),
    window (1.0 m), wall (1.8 m), ceiling (2.2 m).

    Returns Table A.1 and A.2 limits, governing charge limit [kg], intermediate
    values M1/M2/M3 and Formula A.4/A.5, and COMPLIANT/NOT COMPLIANT status.
    Note: R407C, R744, R410A, R1234yf have no LFL value — an lfl_override must
    be supplied for flammability calculations involving those refrigerants.
    """
    try:
        result = calculate_refrigerant_charge_limit(
            actual_charge_kg=actual_charge_kg,
            refrigerant=refrigerant,
            toxicity_class=toxicity_class,
            flammability_class=flammability_class,
            location_class=location_class,
            occupancy_variant_a1=occupancy_variant_a1,
            occupancy_variant_a2=occupancy_variant_a2,
            room_volume_m3=room_volume_m3,
            floor_area_m2=floor_area_m2,
            h0_location=h0_location,
            is_sealed_absorption=is_sealed_absorption,
            emergency_exits_available=emergency_exits_available,
        )
        _record_calc("as5149_refrigerant_charge", {
            "actual_charge_kg": actual_charge_kg,
            "refrigerant": refrigerant,
            "toxicity_class": toxicity_class,
            "flammability_class": flammability_class,
            "location_class": location_class,
            "occupancy_variant_a1": occupancy_variant_a1,
            "occupancy_variant_a2": occupancy_variant_a2,
            "room_volume_m3": room_volume_m3,
            "floor_area_m2": floor_area_m2,
            "h0_location": h0_location,
            "is_sealed_absorption": is_sealed_absorption,
            "emergency_exits_available": emergency_exits_available,
        }, result)
        return format_refrigerant_result(result)
    except Exception as exc:
        return _tool_error("as5149_refrigerant_charge", exc)


# ── AIRAH DA09 — Heat load estimation ────────────────────────────────────────

def heat_load_tool_fn(
    area: float,
    height: float = 3.0,
    n_people: float = 0.0,
    activity_type: str = "moderately_active_office",
    fresh_air_per_person: float = 10.0,
    orientation: str = "N",
    glazing_area: float = 0.0,
    u_window: float = 6.0,
    shgc: float = 0.6,
    net_wall_area: float = 0.0,
    u_wall: float = 0.8,
    roof_area: float = 0.0,
    u_roof_down: float = 0.5,
    u_roof_up: float = 0.5,
    ach: float = 0.5,
    equipment_w_per_person: float = 120.0,
    lighting_w_m2: float = 10.0,
    summer_db: float = 32.0,
    winter_db: float = 7.0,
    internal_setpoint: float = 23.0,
    t_off_coil: float = 12.0,
) -> str:
    """Calculate sensible and latent heat loads for a single room or zone per AIRAH DA09.

    Use this tool when the user asks to calculate building cooling loads, heat gains,
    heating loads, heat loss, supply air flow rate, or room load density for a space.
    Also use for sensible heat factor (SHF/RSHF) calculations.

    Required: ``area`` (m²) — conditioned floor area of the room.

    Key inputs with defaults:
      ``height``               floor-to-ceiling height in m (default 3.0)
      ``n_people``             number of occupants (default 0)
      ``activity_type``        occupant activity — one of: seated_rest_day, seated_rest_night,
                               seated_very_light, moderately_active_office (default),
                               standing_light_walking, sedentary_work, light_bench_work, athletics
      ``fresh_air_per_person`` outside air per person in L/s (default 10.0)
      ``orientation``          glazing orientation: N, NE, E, SE, S, SW, W, NW (default N)
      ``glazing_area``         total glazing area in m² (default 0)
      ``u_window``             window U-value in W/m²·K (default 6.0 single glass)
      ``shgc``                 solar heat gain coefficient (default 0.6)
      ``net_wall_area``        external wall area excluding glazing in m² (default 0)
      ``u_wall``               wall U-value in W/m²·K (default 0.8)
      ``roof_area``            roof area in m² (default 0)
      ``u_roof_down``          roof U-value downward / summer in W/m²·K (default 0.5)
      ``lighting_w_m2``        lighting power density in W/m² (default 10.0)
      ``equipment_w_per_person`` equipment load in W/person (default 120.0)
      ``summer_db``            summer design dry bulb in °C (default 32.0 — Brisbane)
      ``winter_db``            winter design dry bulb in °C (default 7.0 — Brisbane)
      ``internal_setpoint``    internal design temperature in °C (default 23.0)

    Returns: RSH (kW), RLH (kW), total heat gain (kW), heat loss (kW), RSHF,
    supply air flow (L/s), outside air (L/s), and a full component breakdown
    with methodology note referencing AIRAH DA09 Section 9.
    """
    try:
        result = calculate_heat_load(
            area=area,
            height=height,
            n_people=n_people,
            activity_type=activity_type,
            fresh_air_per_person=fresh_air_per_person,
            orientation=orientation,
            glazing_area=glazing_area,
            u_window=u_window,
            shgc=shgc,
            net_wall_area=net_wall_area,
            u_wall=u_wall,
            roof_area=roof_area,
            u_roof_down=u_roof_down,
            u_roof_up=u_roof_up,
            ach=ach,
            equipment_w_per_person=equipment_w_per_person,
            lighting_w_m2=lighting_w_m2,
            summer_db=summer_db,
            winter_db=winter_db,
            internal_setpoint=internal_setpoint,
            t_off_coil=t_off_coil,
        )
        _record_calc("heat_load_calculator", {
            "area": area,
            "height": height,
            "n_people": n_people,
            "activity_type": activity_type,
            "fresh_air_per_person": fresh_air_per_person,
            "orientation": orientation,
            "glazing_area": glazing_area,
            "u_window": u_window,
            "shgc": shgc,
            "net_wall_area": net_wall_area,
            "u_wall": u_wall,
            "roof_area": roof_area,
            "u_roof_down": u_roof_down,
            "u_roof_up": u_roof_up,
            "ach": ach,
            "equipment_w_per_person": equipment_w_per_person,
            "lighting_w_m2": lighting_w_m2,
            "summer_db": summer_db,
            "winter_db": winter_db,
            "internal_setpoint": internal_setpoint,
            "t_off_coil": t_off_coil,
        }, result)
        return format_heat_load_result(result)
    except Exception as exc:
        return _tool_error("heat_load_calculator", exc)


# ── Tool instantiation ────────────────────────────────────────────────────────

_MULTI_ZONE_VENT_TOOL = FunctionTool.from_defaults(
    fn=as1668_multi_zone_ventilation,
    name="as1668_multi_zone_ventilation",
    description=as1668_multi_zone_ventilation.__doc__,
)

_CARPARK_VENT_TOOL = FunctionTool.from_defaults(
    fn=as1668_carpark_ventilation,
    name="as1668_carpark_ventilation",
    description=as1668_carpark_ventilation.__doc__,
)

_HOT_WATER_STORAGE_TOOL = FunctionTool.from_defaults(
    fn=as3500_hot_water_storage,
    name="as3500_hot_water_storage",
    description=as3500_hot_water_storage.__doc__,
)

_TMV_TOOL = FunctionTool.from_defaults(
    fn=as3500_tmv_requirement,
    name="as3500_tmv_requirement",
    description=as3500_tmv_requirement.__doc__,
)

_STORMWATER_FLOW_TOOL = FunctionTool.from_defaults(
    fn=as3500_stormwater_flow,
    name="as3500_stormwater_flow",
    description=as3500_stormwater_flow.__doc__,
)

_STORMWATER_PIPE_TOOL = FunctionTool.from_defaults(
    fn=as3500_stormwater_pipe_sizing,
    name="as3500_stormwater_pipe_sizing",
    description=as3500_stormwater_pipe_sizing.__doc__,
)

_NATURAL_VENT_TOOL = FunctionTool.from_defaults(
    fn=as1668_natural_ventilation,
    name="as1668_natural_ventilation",
    description=as1668_natural_ventilation.__doc__,
)

_PIPE_HT_TOOL = FunctionTool.from_defaults(
    fn=pipe_ht_tool_fn,
    name="as3500_pipe_sizing_ht",
    description=pipe_ht_tool_fn.__doc__,
)

_REFRIGERANT_TOOL = FunctionTool.from_defaults(
    fn=refrigerant_tool_fn,
    name="as5149_refrigerant_charge",
    description=refrigerant_tool_fn.__doc__,
)

_HEAT_LOAD_TOOL = FunctionTool.from_defaults(
    fn=heat_load_tool_fn,
    name="heat_load_calculator",
    description=heat_load_tool_fn.__doc__,
)

# Priority order: most commonly used tools first.
# The ReActAgent does not use order for selection, but it aids readability
# and any future ordered-search implementations.
ALL_CALC_TOOLS: list[FunctionTool] = [
    _PIPE_HT_TOOL,               # AS 3500.1 -- pipe sizing (pressure drop table)
    _MULTI_ZONE_VENT_TOOL,       # AS 1668.2 -- multi-zone OA
    _CARPARK_VENT_TOOL,          # AS 1668.2 -- carpark ventilation
    _HOT_WATER_STORAGE_TOOL,     # AS 3500.4 -- storage sizing
    _TMV_TOOL,                   # AS 3500.4 -- TMV requirement
    _STORMWATER_FLOW_TOOL,       # AS 3500.3 -- rational method
    _STORMWATER_PIPE_TOOL,       # AS 3500.3 -- pipe sizing
    _NATURAL_VENT_TOOL,          # AS 1668.4 -- natural ventilation (stub)
    _REFRIGERANT_TOOL,           # AS 5149.1 -- refrigerant charge limit
    _HEAT_LOAD_TOOL,             # AIRAH DA09 -- room heat load estimation
]


# ── Helper ────────────────────────────────────────────────────────────────────

def describe_available_tools() -> str:
    """Return a formatted summary of all available calculator tools.

    Intended for use when the user asks "what can you calculate?" or
    "what tools do you have?". The agent can call this directly or the
    Streamlit UI can surface it as a help panel.

    Returns:
        A multi-line string listing each tool name, the standard it covers,
        and a one-line description of its purpose.
    """
    _TOOL_SUMMARIES: list[tuple[str, str, str]] = [
        (
            "as3500_pipe_sizing_ht",
            "AS 3500.1--2021",
            "Size water mains via pressure drop table (Hm − Hs − Hx method).",
        ),
        (
            "as1668_multi_zone_ventilation",
            "AS 1668.2",
            "Calculate outdoor air requirements for multiple occupied zones.",
        ),
        (
            "as1668_carpark_ventilation",
            "AS 1668.2-2012 Cl. 4.4.3",
            "Calculate minimum carpark ventilation in L/s (simple method, <=40 spaces).",
        ),
        (
            "as3500_hot_water_storage",
            "AS 3500.4 Cl. 4.2",
            "Size hot water storage volume from occupancy type and number of units.",
        ),
        (
            "as3500_tmv_requirement",
            "PCA B2D5",
            "Check whether a TMV is required and the maximum outlet temperature.",
        ),
        (
            "as3500_stormwater_flow",
            "AS 3500.3 Cl. 3.2",
            "Calculate peak stormwater flow via the Rational Method (Q = CiA/360).",
        ),
        (
            "as3500_stormwater_pipe_sizing",
            "AS 3500.3 Section 4",
            "Select minimum stormwater pipe DN using Manning's equation.",
        ),
        (
            "as1668_natural_ventilation",
            "AS 1668.4--2012 Cl. 3.4",
            "Calculate natural ventilation opening areas (stub -- coming soon).",
        ),
    ]

    lines: list[str] = [
        "## Meridian Calculator Tools",
        "",
        f"{'Tool':<38} {'Standard':<26} {'Purpose'}",
        "-" * 100,
    ]
    for name, standard, purpose in _TOOL_SUMMARIES:
        lines.append(f"{name:<38} {standard:<26} {purpose}")

    lines += [
        "",
        f"Total: {len(ALL_CALC_TOOLS)} tools available.",
        "All tools return formatted calculation notes with clause references.",
    ]
    return "\n".join(lines)


# ── Verification entry point ──────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 70)
    print("Meridian -- Calculator Tool Registry")
    print(f"{len(ALL_CALC_TOOLS)} tools registered in ALL_CALC_TOOLS")
    print("=" * 70)

    for tool in ALL_CALC_TOOLS:
        print(f"\n[{tool.metadata.name}]")
        # Print first two non-empty lines of description as a preview
        desc_lines = [ln.strip() for ln in tool.metadata.description.splitlines() if ln.strip()]
        preview = " ".join(desc_lines[:2])
        if len(preview) > 120:
            preview = preview[:117] + "..."
        print(f"  {preview}")

    print()
    print("=" * 70)
    print(describe_available_tools())
