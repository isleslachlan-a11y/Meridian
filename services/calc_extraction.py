"""
Meridian — Calculator extraction service.

extract(turn_text, recent_history, binding) → ExtractionResult

Makes a single claude-haiku call with the entitled calculator tool schemas,
parses the structured response, fills module defaults for unstated optional
parameters, runs unit normalisation server-side, and returns full provenance
for every field. No arithmetic is performed here — no computed value is
returned by this service.

Invariants (enforced throughout, do not break):
  - The extraction model never emits a computed value.
  - The extraction model never performs unit conversion — it reports the
    user's stated unit verbatim.
  - extract() never auto-executes a calculator. Extraction and execution
    are separate endpoints.
  - Missing required inputs are reported as missing, never invented or
    defaulted to a value not in the module's own function signature.
  - Normalisation errors surface in ambiguous[], never raise out of extract().
  - Non-stated fields carry needs_confirmation=True regardless of source.
"""

from __future__ import annotations

import inspect
import os
from dataclasses import dataclass, field
from typing import Any

import anthropic

from calculators.registry import CalculatorSpec, ParamSpec, available_specs
from calculators.units import UnitConversionError, convert
from corpus_gate import CorpusBinding
from models import ModelRole, resolve_model

# When the model calls a tool it signals clear calculation intent — treat this
# as 0.9 confidence. No tool call → 0.0. The same 0.8 threshold used by the
# query router applies here: anything below defers to standards-path handling.
_CONFIDENCE_WHEN_TOOL_CALLED: float = 0.9
_CONFIDENCE_THRESHOLD: float = 0.8

# Max recent-history turns to include in the extraction prompt. More context
# helps with pronoun resolution ("size it for 30 spaces") but adds tokens.
_HISTORY_TURNS = 3

_SYSTEM_PROMPT = """\
You are a parameter extraction assistant for Meridian's engineering calculators.
Your ONLY task is to identify whether the user's turn contains a clear intent to
run a specific engineering calculation, and if so, to extract the exact parameter
values they stated.

Follow these rules exactly:
1. Select AT MOST ONE calculator tool per response.
2. Populate ONLY fields you can directly support from the user's words.
3. For every dimensional quantity (areas, flow rates, temperatures, pressures,
   masses, durations, etc.), report the VALUE and UNIT exactly as the user stated
   — do NOT convert, scale, round, or change units.
4. Do NOT invent values. Do NOT estimate. Do NOT fill in values the user did not
   state — leave them absent from the tool call entirely.
5. Do NOT compute any intermediate or final result. Your output is inputs only.
6. If the user's turn is a standards-lookup question rather than a calculation
   request, or if more than one calculator could match without a clear winner,
   do NOT call any tool.
7. If the user states a value in a unit not listed in the field's enum, choose
   the closest valid unit — never omit a clearly stated value because of a minor
   unit-spelling variant (e.g. "litres/sec" → "l/s").\
"""


# ── Result types ──────────────────────────────────────────────────────────────

@dataclass
class FieldResult:
    """Provenance record for one calculator parameter."""
    name: str
    value: Any = None
    unit: str | None = None             # unit as stated; None for non-dimensional fields
    normalised_value: Any = None        # converted to target unit, or None on error
    source: str = "missing"             # "stated" | "default" | "missing"
    needs_confirmation: bool = True     # True for every source != "stated"
    # Spec guidance — populated from ParamSpec so the client confirmation card
    # can render labels, unit selectors, and range hints without fabricating
    # values client-side (hard constraint: no client-side computation).
    description: str = ""
    python_type: str = "str"
    required: bool = False
    target_unit: str | None = None          # canonical target unit (= ParamSpec.unit)
    unit_options: list = field(default_factory=list)   # [target_unit] + accepted_units
    allowed_values: list | None = None      # enum choices; None for non-enum params
    min_value: float | None = None
    max_value: float | None = None
    default_value: Any = None               # Python function-signature default, if any


@dataclass
class AmbiguousField:
    field: str
    reason: str


@dataclass
class ExtractionResult:
    """Full provenance result from a single extraction pass."""
    calculator_id: str | None
    display_name: str | None           # human-readable name from CalculatorSpec
    confidence: float
    fields: list[FieldResult]
    missing_required: list[str]
    ambiguous: list[AmbiguousField]
    requires_confirmation: bool
    extractable: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "calculator_id": self.calculator_id,
            "display_name": self.display_name,
            "confidence": self.confidence,
            "fields": [
                {
                    "name": f.name,
                    "value": f.value,
                    "unit": f.unit,
                    "normalised_value": f.normalised_value,
                    "source": f.source,
                    "needs_confirmation": f.needs_confirmation,
                    # Spec guidance for the confirmation card
                    "description": f.description,
                    "python_type": f.python_type,
                    "required": f.required,
                    "target_unit": f.target_unit,
                    "unit_options": f.unit_options,
                    "allowed_values": f.allowed_values,
                    "min_value": f.min_value,
                    "max_value": f.max_value,
                    "default_value": f.default_value,
                }
                for f in self.fields
            ],
            "missing_required": self.missing_required,
            "ambiguous": [
                {"field": a.field, "reason": a.reason} for a in self.ambiguous
            ],
            "requires_confirmation": self.requires_confirmation,
            "extractable": self.extractable,
        }


# ── Extraction helpers ────────────────────────────────────────────────────────

def _get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))


def get_fn_defaults(spec: CalculatorSpec) -> dict[str, Any]:
    """Return the module-level default values from the calculator function's
    Python signature. These values are already in the calculator's expected
    units (they are the literal defaults in the source code)."""
    sig = inspect.signature(spec.fn)
    return {
        name: param.default
        for name, param in sig.parameters.items()
        if param.default is not inspect.Parameter.empty
    }


def _normalise_single(p: ParamSpec, raw: Any) -> Any:
    """Normalise one field value to the unit the calculator expects.

    Handles:
    - Dimensional ({value, unit} object): converts via units.convert().
    - zones (list): converts each zone's floor_area {value, unit} →
      floor_area_m2 (the key calculate_multi_zone() expects).
    - fixture_counts (dict): integer counts, no unit — pass through.
    - Scalar/enum: pass through.

    Raises UnitConversionError on any unit problem so the caller can add
    the field to ambiguous[].
    """
    if p.name == "fixture_counts":
        return raw

    if p.name == "zones":
        out = []
        for i, zone in enumerate(raw):
            if not isinstance(zone, dict):
                raise UnitConversionError(
                    f"zones[{i}] must be an object, got: {type(zone).__name__}"
                )
            z = dict(zone)
            if "floor_area" in z:
                fa = z.pop("floor_area")
                if not isinstance(fa, dict) or "value" not in fa or "unit" not in fa:
                    raise UnitConversionError(
                        f"zones[{i}].floor_area must be {{value, unit}}, got: {fa!r}"
                    )
                z["floor_area_m2"] = convert(float(fa["value"]), fa["unit"], "m2")
            out.append(z)
        return out

    if p.unit is not None:
        if not isinstance(raw, dict) or "value" not in raw or "unit" not in raw:
            raise UnitConversionError(
                f"Field '{p.name}' (target unit: {p.unit}) must be "
                f"{{value, unit}}, got: {raw!r}"
            )
        return convert(float(raw["value"]), raw["unit"], p.unit)

    # Scalar/enum — apply type coercion for int params (model may return float)
    if p.python_type == "int" and isinstance(raw, float) and raw == int(raw):
        return int(raw)
    return raw


def _field_spec_guidance(p: ParamSpec, fn_defaults: dict[str, Any]) -> dict[str, Any]:
    """Extract the ParamSpec metadata the client card needs for each field."""
    unit_opts = [p.unit] + list(p.accepted_units) if p.unit is not None else []
    return {
        "description": p.description,
        "python_type": p.python_type,
        "required": p.required,
        "target_unit": p.unit,
        "unit_options": unit_opts,
        "allowed_values": list(p.allowed_values) if p.allowed_values is not None else None,
        "min_value": p.min_value,
        "max_value": p.max_value,
        "default_value": fn_defaults.get(p.name),
    }


def _build_field_results(
    spec: CalculatorSpec,
    stated_inputs: dict[str, Any],
    fn_defaults: dict[str, Any],
) -> tuple[list[FieldResult], list[AmbiguousField]]:
    """Build the FieldResult list and ambiguous list for one extraction.

    For each param in spec.params:
      - Model stated it  → source="stated", try normalise → normalised_value
      - Not stated, fn default exists → source="default", normalised_value=default
      - Not stated, no fn default → source="missing"

    fields includes ALL params (including include_in_extraction=False) so the
    execute endpoint sees the full picture. The extraction model only sees the
    in-schema params, so advanced override params always come back as default
    or missing from this pass.
    """
    fields: list[FieldResult] = []
    ambiguous: list[AmbiguousField] = []

    for p in spec.params:
        raw = stated_inputs.get(p.name)  # None if model didn't state it
        guidance = _field_spec_guidance(p, fn_defaults)

        if raw is not None:
            fr = FieldResult(
                name=p.name,
                value=raw,
                unit=(raw.get("unit") if isinstance(raw, dict) and p.unit is not None else None),
                source="stated",
                needs_confirmation=False,
                **guidance,
            )
            try:
                fr.normalised_value = _normalise_single(p, raw)
            except (UnitConversionError, Exception) as exc:
                ambiguous.append(AmbiguousField(field=p.name, reason=str(exc)))
                # normalised_value stays None
            fields.append(fr)

        elif p.name in fn_defaults:
            default_val = fn_defaults[p.name]
            fr = FieldResult(
                name=p.name,
                value=default_val,
                unit=p.unit,  # defaults are already in the target unit
                normalised_value=default_val,
                source="default",
                needs_confirmation=True,
                **guidance,
            )
            fields.append(fr)

        else:
            fr = FieldResult(
                name=p.name,
                value=None,
                unit=None,
                normalised_value=None,
                source="missing",
                needs_confirmation=True,
                **guidance,
            )
            fields.append(fr)

    return fields, ambiguous


def _build_user_msg(
    turn_text: str, recent_history: list[dict[str, str]]
) -> list[dict[str, Any]]:
    """Build the messages list for the extraction call.

    Prepends up to _HISTORY_TURNS recent exchange pairs for pronoun context,
    then appends the current turn. The model only sees text — no SSE events,
    no sources, no calculations from prior turns.
    """
    messages: list[dict[str, Any]] = []
    # Keep only the last _HISTORY_TURNS message pairs
    trimmed = recent_history[-(2 * _HISTORY_TURNS):]
    for msg in trimmed:
        role = msg.get("role", "user")
        if role in ("user", "assistant"):
            messages.append({"role": role, "content": str(msg.get("content", ""))})
    # Ensure we end on a user turn (Anthropic API: last message must be user)
    if messages and messages[-1]["role"] == "assistant":
        # append the new turn after the assistant message
        pass
    messages.append({"role": "user", "content": turn_text})
    return messages


# ── Public entry point ────────────────────────────────────────────────────────

def extract(
    turn_text: str,
    recent_history: list[dict[str, str]],
    binding: CorpusBinding,
    mode: str = "standard",
) -> ExtractionResult:
    """Extract calculator inputs from a natural-language chat turn.

    Makes one EXTRACTION model call with the entitled calculator tool schemas.
    The model identifies the matching calculator (if any) and reports stated
    parameter values verbatim. This function then:
      - fills module defaults for unstated optional params (source="default")
      - marks genuinely missing required params (source="missing")
      - normalises stated dimensional values to the calculator's target units
      - collects normalisation failures as ambiguous entries

    mode: "concise" | "standard" | "detailed" -- threaded through only so
    models.resolve_model() can validate it. ModelRole.EXTRACTION is a FIXED
    (mode-invariant) role, same as QUERY_CLASSIFIER -- see rag/router.py's
    classify_query() for the identical pattern.

    Returns an ExtractionResult with full provenance. Never raises — all
    errors are surfaced in the result fields (ambiguous, missing_required).
    """
    specs = available_specs(binding)
    tool_schemas = [s.to_tool_schema() for s in specs]

    messages = _build_user_msg(turn_text, recent_history)

    try:
        client = _get_client()
        response = client.messages.create(
            model=resolve_model(ModelRole.EXTRACTION, mode),
            max_tokens=1024,
            temperature=0,
            system=[
                {
                    "type": "text",
                    "text": _SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            tools=tool_schemas,
            tool_choice={"type": "auto"},
            messages=messages,
        )
    except Exception as exc:
        # API failure → return no-match result (conservative)
        return ExtractionResult(
            calculator_id=None,
            display_name=None,
            confidence=0.0,
            fields=[],
            missing_required=[],
            ambiguous=[AmbiguousField(field="__api__", reason=str(exc))],
            requires_confirmation=False,
            extractable=False,
        )

    # Parse tool use from response
    calculator_id: str | None = None
    stated_inputs: dict[str, Any] = {}
    for block in response.content:
        if getattr(block, "type", "") == "tool_use":
            calculator_id = block.name
            stated_inputs = dict(block.input or {})
            break

    if calculator_id is None or _CONFIDENCE_WHEN_TOOL_CALLED < _CONFIDENCE_THRESHOLD:
        # No tool call (or below-threshold — structural defence, won't trigger
        # with _CONFIDENCE_WHEN_TOOL_CALLED=0.9 and threshold=0.8)
        return ExtractionResult(
            calculator_id=None,
            display_name=None,
            confidence=0.0,
            fields=[],
            missing_required=[],
            ambiguous=[],
            requires_confirmation=False,
            extractable=False,
        )

    # Find the matching spec
    spec = next((s for s in specs if s.calculator_id == calculator_id), None)
    if spec is None:
        return ExtractionResult(
            calculator_id=None,
            display_name=None,
            confidence=0.0,
            fields=[],
            missing_required=[],
            ambiguous=[AmbiguousField(
                field="__registry__",
                reason=(
                    f"Model called unknown tool '{calculator_id}'. "
                    f"Available: {[s.calculator_id for s in specs]}"
                ),
            )],
            requires_confirmation=False,
            extractable=False,
        )

    fn_defaults = get_fn_defaults(spec)
    fields, ambiguous = _build_field_results(spec, stated_inputs, fn_defaults)

    # Determine missing_required: required params still at source="missing"
    missing_required = [
        f.name for f in fields if f.source == "missing"
        and (spec.get_param(f.name) and spec.get_param(f.name).required)  # type: ignore[union-attr]
    ]

    requires_confirmation = any(f.needs_confirmation for f in fields) or bool(ambiguous)
    extractable = not missing_required and not ambiguous

    return ExtractionResult(
        calculator_id=calculator_id,
        display_name=spec.display_name,
        confidence=_CONFIDENCE_WHEN_TOOL_CALLED,
        fields=fields,
        missing_required=missing_required,
        ambiguous=ambiguous,
        requires_confirmation=requires_confirmation,
        extractable=extractable,
    )


def normalise_confirmed_inputs(
    spec: CalculatorSpec, confirmed_inputs: dict[str, Any]
) -> dict[str, Any]:
    """Normalise a complete set of confirmed inputs for calculator execution.

    The execute endpoint calls this server-side, never trusting the client
    to have normalised. Raises UnitConversionError loudly on any problem —
    the endpoint maps this to 422.

    confirmed_inputs uses the same {value, unit} format as the extraction
    tool call: dimensional fields are objects, enums are strings, etc.
    """
    result: dict[str, Any] = {}
    for p in spec.params:
        if p.name not in confirmed_inputs:
            continue
        raw = confirmed_inputs[p.name]
        result[p.name] = _normalise_single(p, raw)
    return result
