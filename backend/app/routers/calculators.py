"""Thin wrappers over the frozen calculators/*.py engine -- one endpoint per
calculator (Phase 1 spec). No calculation logic lives here; every endpoint
just validates input shape via Pydantic and calls straight through.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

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
def pipe_sizing(req: PipeSizingRequest) -> dict:
    return _run(size_pipe_ht, **req.model_dump())


@router.post("/ventilation/multi-zone")
def ventilation_multi_zone(req: MultiZoneVentilationRequest) -> dict:
    return _run(calculate_multi_zone, zones=[z.model_dump() for z in req.zones])


@router.post("/ventilation/carpark")
def ventilation_carpark(req: CarparkVentilationRequest) -> dict:
    return _run(calculate_carpark_ventilation, **req.model_dump())


@router.post("/hot-water/storage")
def hot_water_storage(req: HotWaterStorageRequest) -> dict:
    return _run(calculate_storage_volume, **req.model_dump())


@router.post("/hot-water/tmv")
def hot_water_tmv(req: TMVRequirementRequest) -> dict:
    return _run(calculate_tmv_requirement, **req.model_dump())


@router.post("/stormwater/flow")
def stormwater_flow(req: StormwaterFlowRequest) -> dict:
    return _run(calculate_rational_method, **req.model_dump())


@router.post("/stormwater/pipe-sizing")
def stormwater_pipe_sizing(req: StormwaterPipeSizingRequest) -> dict:
    return _run(size_stormwater_pipe, **req.model_dump())


@router.post("/refrigerant-charge")
def refrigerant_charge(req: RefrigerantChargeRequest) -> dict:
    return _run(calculate_refrigerant_charge_limit, **req.model_dump())


@router.post("/heat-load")
def heat_load(req: HeatLoadRequest) -> dict:
    # Several fields mirror calculate_heat_load()'s own concrete (non-None)
    # defaults -- exclude_none so an omitted field falls through to the
    # calculator's own default instead of being overridden with None.
    return _run(calculate_heat_load, **req.model_dump(exclude_none=True))
