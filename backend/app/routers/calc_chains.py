"""POST /chains, GET /chains/{id}, POST /chains/{id}/steps -- Calculation
Chain (Phases 2-4). Additive: does not touch POST /calculators/extract or
POST /calculators/execute (compute steps call the same underlying functions
those routes use, in-process -- see calc_chain_store.py's module docstring).
"""
from __future__ import annotations

import inspect
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.calc_chain_store import (
    ChainAlreadyFinalizedError,
    ChainNotFoundError,
    OrdinalContinuityError,
    UnknownCalculatorError,
    add_compute_step,
    add_decision_step,
    add_input_step,
    create_chain,
    finalize_chain,
    get_chain_with_steps,
)
from backend.app.context import RequestContext, get_request_context
from backend.app.projects_store import get_project
from corpus_gate import bind_corpus

router = APIRouter(tags=["calc_chains"])


class ChainCreate(BaseModel):
    title: str
    # Workspace project reconciliation Phase 4 -- optional, same
    # tenant-ownership check as POST /query's project_id (see routers/
    # query.py). Persistence-only: never read by anything in agent/rag/
    # services/calculators -- see tests/test_project_id_inertness.py.
    project_id: str | None = None


@router.post("/chains", status_code=201)
def create_chain_route(req: ChainCreate, ctx: RequestContext = Depends(get_request_context)) -> dict:
    if not req.title.strip():
        raise HTTPException(status_code=422, detail="title is required")
    if req.project_id is not None:
        project = get_project(req.project_id)
        if project is None or project.get("tenant_id") != ctx.tenant_id:
            raise HTTPException(status_code=404, detail="project not found")
    return create_chain(
        tenant_id=ctx.tenant_id, corpus_id=ctx.corpus_id, title=req.title.strip(),
        project_id=req.project_id,
    )


@router.get("/chains/calculator-specs")
def calculator_specs_route(ctx: RequestContext = Depends(get_request_context)) -> list[dict]:
    """Read-only calculator schema listing for the compute-step authoring
    UI (Phase 4) -- NOT the extraction path. No LLM call, no natural-
    language interpretation anywhere in this handler: field metadata comes
    straight from calculators.registry.available_specs() (the same registry
    POST /calculators/execute already uses), and each param's "default"
    (used to mirror the stated/default/missing badge language the
    extraction confirmation UI already established, without extraction
    itself) is read via plain Python introspection of the calculator
    function's own signature -- inspect.signature(spec.fn) -- never an
    LLM-derived value. This is a schema listing, not a second compute path.

    Registered BEFORE GET /chains/{chain_id} below -- both share the
    "/chains/<one segment>" path shape, and FastAPI matches routes in
    registration order, so this must come first or "calculator-specs"
    would be swallowed as a chain_id.
    """
    from calculators.registry import available_specs

    binding = bind_corpus(ctx.corpus_id, ctx.binding_mode)
    specs = available_specs(binding)

    result = []
    for spec in specs:
        sig = inspect.signature(spec.fn)
        params = []
        for p in spec.params:
            py_param = sig.parameters.get(p.name)
            has_default = py_param is not None and py_param.default is not inspect.Parameter.empty
            default_value = py_param.default if has_default else None
            params.append({
                "name": p.name,
                "python_type": p.python_type,
                "description": p.description,
                "required": p.required,
                "unit": p.unit,
                "accepted_units": list(p.accepted_units),
                "allowed_values": list(p.allowed_values) if p.allowed_values else None,
                "min_value": p.min_value,
                "max_value": p.max_value,
                "has_default": has_default,
                "default_value": default_value,
            })
        result.append({
            "calculator_id": spec.calculator_id,
            "display_name": spec.display_name,
            "standard": spec.standard,
            "method": spec.method,
            "params": params,
        })
    return result


@router.get("/chains/{chain_id}")
def get_chain_route(chain_id: str, ctx: RequestContext = Depends(get_request_context)) -> dict:
    try:
        return get_chain_with_steps(chain_id, ctx.tenant_id)
    except ChainNotFoundError:
        raise HTTPException(status_code=404, detail="chain not found")


class StepCreate(BaseModel):
    ordinal: int
    step_type: Literal["input", "compute", "decision"]
    # input
    value: str | None = None
    unit: str | None = None
    document_id: str | None = None
    clause_id: str | None = None
    # compute
    calculator_id: str | None = None
    inputs: dict | None = None
    # decision
    narrative: str | None = None


@router.post("/chains/{chain_id}/steps", status_code=201)
def add_step_route(
    chain_id: str, req: StepCreate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    try:
        if req.step_type == "input":
            return add_input_step(
                chain_id, ctx.tenant_id, req.ordinal, req.value, req.unit,
                req.document_id, req.clause_id,
            )
        if req.step_type == "compute":
            if not req.calculator_id:
                raise HTTPException(status_code=422, detail="calculator_id is required for a compute step")
            return add_compute_step(chain_id, ctx.tenant_id, req.ordinal, req.calculator_id, req.inputs or {})
        # decision
        if not req.narrative or not req.narrative.strip():
            raise HTTPException(status_code=422, detail="narrative is required for a decision step")
        return add_decision_step(chain_id, ctx.tenant_id, req.ordinal, req.narrative.strip())
    except ChainNotFoundError:
        raise HTTPException(status_code=404, detail="chain not found")
    except UnknownCalculatorError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 -- e.g. UnitConversionError from normalise_confirmed_inputs
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/chains/{chain_id}/finalize")
def finalize_chain_route(chain_id: str, ctx: RequestContext = Depends(get_request_context)) -> dict:
    """Freezes the chain -- validates ordinal continuity first. Does NOT
    write into public.knowledge_cards (deferred, see CLAUDE.md's
    "Calculation Chain" section). Calling this on an already-finalized
    chain is a 409, not a no-op -- finalize is not idempotent; use the
    fork-on-edit behaviour in POST /chains/{id}/steps to get a new version.
    """
    try:
        return finalize_chain(chain_id, ctx.tenant_id)
    except ChainNotFoundError:
        raise HTTPException(status_code=404, detail="chain not found")
    except ChainAlreadyFinalizedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except OrdinalContinuityError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
