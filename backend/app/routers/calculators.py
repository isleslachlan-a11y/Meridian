"""Thin wrappers over the frozen calculators/*.py engine -- one endpoint per
calculator (Phase 1 spec). No calculation logic lives here; every endpoint
just validates input shape via Pydantic and calls straight through.

Every route requires `Depends(get_request_context)` (added for the
tester-login prompt, hard constraint #2: "FastAPI verifies the JWT on
every protected call (/query, /calculators/*, /feedback)"). Previously
this router had NO auth dependency at all -- every endpoint, including
/execute, succeeded for an unauthenticated caller. `ctx` isn't consumed by
any handler yet (calculators are pure functions with no per-tenant
logging/instrumentation pipeline the way /query has); it's required purely
to make the JWT verification + entitlement + corpus-gate chain run before
the calculation, matching /query and /feedback.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from backend.app.calc_models import (
    CarparkVentilationRequest,
    HeatLoadRequest,
    HotWaterStorageRequest,
    MultiZoneVentilationRequest,
    PipeSizingRequest,
    RefrigerantChargeRequest,
    StormwaterFlowRequest,
    StormwaterPipeSizingRequest,
    TMVRequirementRequest,
)
from calculators.as3500_pipe_sizing_ht import size_pipe_ht
from calculators.as5149_refrigerant_charge_calculator import calculate_refrigerant_charge_limit
from calculators.heat_load import calculate_heat_load
from calculators.hot_water import calculate_storage_volume, calculate_tmv_requirement
from calculators.stormwater import calculate_rational_method, size_stormwater_pipe
from calculators.ventilation_mechanical import calculate_carpark_ventilation, calculate_multi_zone

router = APIRouter(prefix="/calculators", tags=["calculators"])


def _run(fn, **kwargs) -> dict:
    try:
        return fn(**kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/pipe-sizing")
def pipe_sizing(req: PipeSizingRequest, ctx: RequestContext = Depends(get_request_context)) -> dict:
    return _run(size_pipe_ht, **req.model_dump())


@router.post("/ventilation/multi-zone")
def ventilation_multi_zone(
    req: MultiZoneVentilationRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    return _run(calculate_multi_zone, zones=[z.model_dump() for z in req.zones])


@router.post("/ventilation/carpark")
def ventilation_carpark(
    req: CarparkVentilationRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    return _run(calculate_carpark_ventilation, **req.model_dump())


@router.post("/hot-water/storage")
def hot_water_storage(
    req: HotWaterStorageRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    return _run(calculate_storage_volume, **req.model_dump())


@router.post("/hot-water/tmv")
def hot_water_tmv(req: TMVRequirementRequest, ctx: RequestContext = Depends(get_request_context)) -> dict:
    return _run(calculate_tmv_requirement, **req.model_dump())


@router.post("/stormwater/flow")
def stormwater_flow(req: StormwaterFlowRequest, ctx: RequestContext = Depends(get_request_context)) -> dict:
    return _run(calculate_rational_method, **req.model_dump())


@router.post("/stormwater/pipe-sizing")
def stormwater_pipe_sizing(
    req: StormwaterPipeSizingRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    return _run(size_stormwater_pipe, **req.model_dump())


@router.post("/refrigerant-charge")
def refrigerant_charge(
    req: RefrigerantChargeRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    return _run(calculate_refrigerant_charge_limit, **req.model_dump())


@router.post("/heat-load")
def heat_load(req: HeatLoadRequest, ctx: RequestContext = Depends(get_request_context)) -> dict:
    # Several fields mirror calculate_heat_load()'s own concrete (non-None)
    # defaults -- exclude_none so an omitted field falls through to the
    # calculator's own default instead of being overridden with None.
    return _run(calculate_heat_load, **req.model_dump(exclude_none=True))


class ExecuteRequest(BaseModel):
    calculator_id: str
    inputs: dict[str, Any]


@router.post("/execute")
def execute_calculator(req: ExecuteRequest, ctx: RequestContext = Depends(get_request_context)) -> dict:
    """Execute a calculator from confirmed, user-reviewed extraction inputs.

    Accepts the same {value, unit} field format that the extraction service
    returns. Normalises server-side (never trusts client-computed values),
    then calls the deterministic calculator function. Maps calculator_id →
    spec → function; raises 404 on unknown id, 422 on normalisation failure.
    """
    from calculators.registry import get_spec
    from services.calc_extraction import normalise_confirmed_inputs

    try:
        spec = get_spec(req.calculator_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown calculator: '{req.calculator_id}'")

    try:
        normalised = normalise_confirmed_inputs(spec, req.inputs)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return _run(spec.fn, **normalised)


@router.get("/meta")
def calculators_meta(ctx: RequestContext = Depends(get_request_context)) -> dict:
    """Read-only option lists sourced directly from the engine's own
    constants -- lets the frontend populate dropdowns (fixture types, space
    types, occupancy/outlet types, etc.) without hardcoding a second copy
    that could drift from calculators/*.py. No calculation logic here.
    """
    from calculators.as3500_pipe_sizing_ht import DISPLAY_NAMES as PIPE_FIXTURE_DISPLAY_NAMES
    from calculators.as5149_refrigerant_charge_calculator import (
        A1_VARIANT_DESCRIPTIONS,
        A2_VARIANT_DESCRIPTIONS,
        H0_BY_LOCATION,
        REFRIGERANT_DATA,
    )
    from calculators.heat_load import ACTIVITY_TYPES, ORIENTATIONS
    from calculators.hot_water import DEMAND_RATES, TMV_RULES
    from calculators.stormwater import RUNOFF_COEFFICIENTS
    from calculators.ventilation_mechanical import TABLE_4_1, VENTILATION_RATES

    return {
        "pipe_fixture_types": PIPE_FIXTURE_DISPLAY_NAMES,
        "ventilation_space_types": sorted(VENTILATION_RATES.keys()),
        "carpark_usage_categories": list(TABLE_4_1.keys()),
        "hot_water_occupancy_types": sorted(DEMAND_RATES.keys()),
        "tmv_outlet_types": sorted(TMV_RULES.keys()),
        "stormwater_surface_types": sorted(RUNOFF_COEFFICIENTS.keys()),
        "refrigerants": sorted(REFRIGERANT_DATA.keys()),
        "refrigerant_toxicity_classes": ["A", "B"],
        "refrigerant_flammability_classes": ["1", "2L", "2", "3"],
        "refrigerant_location_classes": ["I", "II", "III", "IV"],
        "refrigerant_occupancy_variants_a1": A1_VARIANT_DESCRIPTIONS,
        "refrigerant_occupancy_variants_a2": A2_VARIANT_DESCRIPTIONS,
        "refrigerant_h0_locations": list(H0_BY_LOCATION.keys()),
        "heat_load_activity_types": list(ACTIVITY_TYPES.keys()),
        "heat_load_orientations": ORIENTATIONS,
    }
