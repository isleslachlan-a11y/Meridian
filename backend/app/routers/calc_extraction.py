"""POST /calculators/extract  — NL turn → ExtractionResult (no execution)
POST /calculators/execute  — confirmed inputs → calculator result

Two distinct endpoints, never collapsed into one. The extract step calls
the extraction model (Haiku) and returns provenance-annotated inputs for the
user to confirm. The execute step accepts the confirmed inputs, re-normalises
server-side, and calls the frozen calculator function.

Auth: same get_request_context() JWT+entitlement chain as every other
protected endpoint. Both endpoints honour the corpus entitlement — only
calculators registered under the corpus are reachable.

Invariants (do not break):
  - extract NEVER calls a calculator function.
  - execute NEVER calls the extraction model.
  - Normalisation runs server-side on every execute call; client values untrusted.
  - Missing required inputs → 422, not silent defaults.
  - Calculator not in corpus entitlement → 403.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from calculators.registry import available_specs, get_spec
from calculators.units import UnitConversionError
from corpus_gate import bind_corpus
from services.calc_extraction import (
    ExtractionResult,
    extract,
    get_fn_defaults,
    normalise_confirmed_inputs,
)
from utils.query_logger import log_calc_execute, log_calc_extract, new_query_id

router = APIRouter(prefix="/calculators", tags=["calc-extraction"])


# ── Request models ─────────────────────────────────────────────────────────────

class ExtractRequest(BaseModel):
    query_id: str | None = None   # caller may supply; generated here if absent
    turn_text: str
    recent_history: list[dict[str, Any]] = []


class ExecuteRequest(BaseModel):
    query_id: str | None = None   # supply to thread this execute back to its extract log entry
    calculator_id: str
    # Dimensional fields: {value: number, unit: string}
    # Enum / scalar fields: plain value
    # zones: [{space_type, floor_area: {value, unit}, n_people, ...}, ...]
    # fixture_counts: {fixture_type: count, ...}
    confirmed_inputs: dict[str, Any]


# ── /extract ──────────────────────────────────────────────────────────────────

@router.post("/extract")
def calc_extract(
    req: ExtractRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    """Extract calculator inputs from a natural-language chat turn.

    Makes one EXTRACTION_MODEL (Haiku) call against the corpus-entitled
    calculator tool schemas. Returns full provenance — every field carries
    source ("stated" | "default" | "missing") and needs_confirmation flags.
    Does NOT execute any calculator.

    Response shape:
      query_id            — echo or newly generated (for log threading)
      calculator_id       — matched calculator, or null if no match
      confidence          — 0.9 if a tool was called, 0.0 otherwise
      extractable         — true iff no missing_required and no ambiguous
      requires_confirmation — true if any field has needs_confirmation=True
      missing_required    — list of required field names not stated
      ambiguous           — [{field, reason}] for normalisation failures
      fields              — [{name, value, unit, normalised_value, source,
                              needs_confirmation}] for all spec params
    """
    query_id = req.query_id or new_query_id()

    # Reconstruct binding from ctx for available_specs(). bind_corpus() is
    # cheap (status lookup only); the gate already fired in get_request_context.
    binding = bind_corpus(ctx.corpus_id, ctx.binding_mode)

    result: ExtractionResult = extract(
        turn_text=req.turn_text,
        recent_history=req.recent_history,
        binding=binding,
    )

    d = result.to_dict()
    log_calc_extract(
        query_id=query_id,
        turn_text=req.turn_text,
        calculator_id=d["calculator_id"],
        confidence=d["confidence"],
        fields=d["fields"],
        requires_confirmation=d["requires_confirmation"],
        extractable=d["extractable"],
        missing_required=d["missing_required"],
        ambiguous=d["ambiguous"],
        user_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
        corpus_id=ctx.corpus_id,
    )

    return {"query_id": query_id, **d}


# ── /execute ──────────────────────────────────────────────────────────────────

@router.post("/execute")
def calc_execute(
    req: ExecuteRequest,
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    """Execute a calculator with confirmed inputs.

    Server-side re-normalisation (unit conversion) runs on every call;
    normalised_value fields from the client are never trusted. The
    calculator function is called byte-identically — no logic lives here.

    Errors:
      403 — calculator_id not entitled in this corpus
      404 — calculator_id unknown (shouldn't happen if 403 check passed)
      422 — unit conversion error, missing required param, or calc ValueError

    Response shape:
      query_id        — echo or newly generated
      calculator_id   — spec id
      standard        — e.g. "AS 3500.3:2021"
      method          — brief method description
      clause_ref      — citation string from the calculator result
      result_summary  — subset of result keyed by spec.result_summary_keys
      full_result     — complete dict returned by the calculator function
    """
    query_id = req.query_id or new_query_id()

    # Entitlement check — calculator must be registered for this corpus
    binding = bind_corpus(ctx.corpus_id, ctx.binding_mode)
    entitled_ids = {s.calculator_id for s in available_specs(binding)}
    if req.calculator_id not in entitled_ids:
        raise HTTPException(
            status_code=403,
            detail=f"Calculator '{req.calculator_id}' is not available in corpus '{ctx.corpus_id}'",
        )

    spec = get_spec(req.calculator_id)
    if spec is None:
        # belt-and-suspenders: shouldn't reach here if entitled_ids passed
        raise HTTPException(status_code=404, detail=f"Unknown calculator: {req.calculator_id}")

    # Server-side normalisation — raises UnitConversionError on any bad unit
    try:
        normalised = normalise_confirmed_inputs(spec, req.confirmed_inputs)
    except UnitConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Filter Nones so optional params fall through to the calculator's own defaults
    kwargs = {k: v for k, v in normalised.items() if v is not None}

    # Execute the frozen calculator — no logic here
    try:
        full_result = spec.fn(**kwargs)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result_summary = {
        k: full_result.get(k)
        for k in spec.result_summary_keys
        if k in full_result
    }

    # Eligibility warning — surface without hiding the result
    warnings: list[str] = []
    if full_result.get("eligible") is False:
        warnings.append(
            "Calculator returned eligible=False — review eligibility conditions in result"
        )

    fn_defaults = get_fn_defaults(spec)
    log_calc_execute(
        query_id=query_id,
        calculator_id=req.calculator_id,
        confirmed_inputs_raw=req.confirmed_inputs,
        fn_defaults=fn_defaults,
        result_summary=result_summary,
        warnings=warnings,
        user_id=ctx.user_id,
        tenant_id=ctx.tenant_id,
        corpus_id=ctx.corpus_id,
    )

    return {
        "query_id": query_id,
        "calculator_id": req.calculator_id,
        "standard": spec.standard,
        "method": spec.method,
        "clause_ref": full_result.get("clause_ref"),
        "result_summary": result_summary,
        "warnings": warnings,
        "full_result": full_result,
    }
