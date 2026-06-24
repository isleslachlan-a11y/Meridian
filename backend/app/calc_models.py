"""Pydantic request models for the calculator endpoints.

Field names, types and defaults mirror the underlying calculators/*.py
function signatures exactly (see CLAUDE.md "Calculator Standards Mapping")
so that ``calculate_x(**payload.model_dump())`` always matches. The
calculator functions themselves are not touched -- these models are a thin,
additive validation layer in front of them.
"""

from __future__ import annotations

from pydantic import BaseModel


class PipeSizingRequest(BaseModel):
    fixture_counts: dict[str, int]
    hm: float
    hs: float
    hx: float
    index_length_m: float


class ZoneInput(BaseModel):
    name: str
    space_type: str
    floor_area_m2: float
    occupants: int | None = None


class MultiZoneVentilationRequest(BaseModel):
    zones: list[ZoneInput]


class CarparkVentilationRequest(BaseModel):
    n1: int
    floor_area_m2: float
    parking_usage_factor_p: float | None = None
    usage_category: str | None = None
    special_vehicle_population: bool = False
    attendant_parking: bool = False


class HotWaterStorageRequest(BaseModel):
    occupancy_type: str
    num_persons: int


class TMVRequirementRequest(BaseModel):
    supply_temp_c: float
    outlet_type: str


class StormwaterFlowRequest(BaseModel):
    catchment_area_m2: float
    surface_type: str
    aep_percent: float
    time_of_concentration_min: float


class StormwaterPipeSizingRequest(BaseModel):
    design_flow_ls: float
    grade_percent: float
    material: str = "upvc"


class RefrigerantChargeRequest(BaseModel):
    actual_charge_kg: float
    refrigerant: str
    toxicity_class: str
    flammability_class: str
    location_class: str
    occupancy_variant_a1: str
    occupancy_variant_a2: str
    room_volume_m3: float
    floor_area_m2: float | None = None
    h0_location: str | None = None
    toxicity_limit_override: float | None = None
    lfl_override: float | None = None
    is_sealed_absorption: bool = False
    emergency_exits_available: bool = True


class HeatLoadRequest(BaseModel):
    summer_db: float | None = None
    summer_humidity_ratio: float | None = None
    summer_enthalpy: float | None = None
    winter_db: float | None = None
    winter_humidity_ratio: float | None = None
    internal_setpoint: float | None = None
    internal_humidity_ratio: float | None = None
    area: float = 50.0
    height: float = 3.0
    n_people: float = 5.0
    activity_type: str = "moderately_active_office"
    fresh_air_per_person: float = 10.0
    orientation: str = "N"
    glazing_area: float = 0.0
    u_window: float = 6.0
    shgc: float = 0.6
    solar_w_m2: float | None = None
    net_wall_area: float = 0.0
    u_wall: float = 0.8
    roof_area: float = 0.0
    u_roof_down: float = 0.5
    u_roof_up: float = 0.5
    ach: float = 0.5
    equipment_w_per_person: float = 120.0
    lighting_w_m2: float = 10.0
    t_off_coil: float | None = None
    bypass_factor: float | None = None
    solar_gains_dict: dict | None = None
    occupant_sensible_w_override: float | None = None
    occupant_latent_w_override: float | None = None
