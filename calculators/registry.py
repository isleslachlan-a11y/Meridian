"""
Meridian — Calculator registry.

Single source of truth for the extraction pass and the execute endpoint.
Each CalculatorSpec:
  - names the underlying deterministic calculator function (imported from calculators/)
  - lists every parameter with its type, unit, allowed values, and range
  - generates an Anthropic tool-use schema for the extraction model
  - declares which result-dict keys to include in query_log summaries

Design invariants (do not erode):
  - The extraction model maps language → typed inputs only. This module
    declares the schema for that mapping. No calculation logic lives here.
  - available_specs(binding) returns only what the given CorpusBinding is
    entitled to. The entitlement decision is made by corpus_gate.bind_corpus()
    before this module is called; the binding is the proof.
  - Dimensional fields use {value, unit} in the tool schema so the model
    reports the user's stated unit verbatim without converting. Conversion
    happens in calculators/units.py normalise_inputs(), server-side, never
    inside the extraction model.
  - Do NOT modify any calculation logic inside calculators/*.py. Calculator
    functions are frozen IP; this registry only points at them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from corpus_gate import CorpusBinding


# ── ParamSpec ─────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ParamSpec:
    """One parameter of a calculator function."""

    name: str
    python_type: str           # "float" | "int" | "str" | "bool" | "dict" | "list"
    description: str
    required: bool
    unit: str | None = None    # canonical target unit; None = dimensionless or enum
    accepted_units: tuple[str, ...] = ()  # extra units the normaliser can convert from
    allowed_values: tuple[str, ...] | None = None  # JSON Schema enum (strings only)
    min_value: float | None = None
    max_value: float | None = None
    include_in_extraction: bool = True   # False → omit from tool schema (advanced overrides)


# ── CalculatorSpec ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class CalculatorSpec:
    """Complete self-describing specification for one calculator function."""

    calculator_id: str
    display_name: str
    standard: str
    method: str
    fn: Callable[..., dict]
    params: tuple[ParamSpec, ...]
    result_summary_keys: tuple[str, ...]   # subset of result keys for query_log

    def to_tool_schema(self) -> dict:
        """Return an Anthropic tool-use schema dict for the extraction pass.

        Dimensional fields (unit is not None) emit a {value, unit} object so
        the model reports the user's stated unit verbatim. Enum fields emit a
        string schema with 'enum' constraint. Params with
        include_in_extraction=False are omitted.
        """
        properties: dict[str, Any] = {}
        required_names: list[str] = []

        for p in self.params:
            if not p.include_in_extraction:
                continue
            properties[p.name] = _param_to_schema(p)
            if p.required:
                required_names.append(p.name)

        return {
            "name": self.calculator_id,
            "description": f"{self.display_name} [{self.standard}]. {self.method}",
            "input_schema": {
                "type": "object",
                "properties": properties,
                "required": required_names,
            },
        }

    def get_param(self, name: str) -> ParamSpec | None:
        for p in self.params:
            if p.name == name:
                return p
        return None


# ── Schema helpers ────────────────────────────────────────────────────────────

def _param_to_schema(p: ParamSpec) -> dict[str, Any]:
    """Produce a JSON Schema fragment for one ParamSpec."""

    # Enum (string with allowed values)
    if p.allowed_values is not None:
        return {
            "type": "string",
            "enum": list(p.allowed_values),
            "description": p.description,
        }

    # Dimensional: {value, unit} object
    if p.unit is not None:
        all_units = [p.unit] + list(p.accepted_units)
        # min_value/max_value are in the TARGET unit. When the user states a
        # value in a different unit (e.g. °F when the target is °C), the raw
        # value may validly exceed these bounds — applying them here would cause
        # the model to reject or mangle user-stated values like "149°F".
        # Range validation happens server-side after normalisation, not here.
        value_schema: dict[str, Any] = {
            "type": "number",
            "description": "Numeric magnitude",
        }
        return {
            "type": "object",
            "description": p.description,
            "properties": {
                "value": value_schema,
                "unit": {
                    "type": "string",
                    "enum": all_units,
                    "description": (
                        f"Unit as stated by the user. "
                        f"Target unit expected by the calculator: {p.unit}"
                    ),
                },
            },
            "required": ["value", "unit"],
        }

    # Structural fields
    if p.name == "fixture_counts":
        return _fixture_counts_schema(p)
    if p.name == "zones":
        return _zones_schema(p)

    # Scalar (bool, int, float, dimensionless float)
    type_map = {
        "int":   "integer",
        "bool":  "boolean",
        "float": "number",
        "str":   "string",
    }
    json_type = type_map.get(p.python_type, "string")
    schema: dict[str, Any] = {"type": json_type, "description": p.description}
    if p.python_type in ("int", "float") and p.min_value is not None:
        schema["minimum"] = p.min_value
    if p.python_type in ("int", "float") and p.max_value is not None:
        schema["maximum"] = p.max_value
    return schema


def _fixture_counts_schema(p: ParamSpec) -> dict[str, Any]:
    """Schema for fixture_counts: object with one optional integer per fixture type."""
    from calculators.as3500_pipe_sizing_ht import DISPLAY_NAMES, FIXTURE_UNITS
    return {
        "type": "object",
        "description": p.description,
        "properties": {
            key: {
                "type": "integer",
                "minimum": 0,
                "description": DISPLAY_NAMES.get(key, key),
            }
            for key in FIXTURE_UNITS
        },
    }


def _zones_schema(p: ParamSpec) -> dict[str, Any]:
    """Schema for the zones list in the multi-zone ventilation calculator."""
    from calculators.ventilation_mechanical import VENTILATION_RATES
    valid_space_types = sorted(
        k for k, v in VENTILATION_RATES.items() if not v.special
    )
    return {
        "type": "array",
        "description": p.description,
        "minItems": 1,
        "items": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Zone label (e.g. 'Open Plan Office Level 3')",
                },
                "space_type": {
                    "type": "string",
                    "enum": valid_space_types,
                    "description": "AS 1668.2 Table 2 space classification",
                },
                "floor_area": {
                    "type": "object",
                    "description": "Net floor area of the zone",
                    "properties": {
                        "value": {"type": "number", "minimum": 0},
                        "unit": {
                            "type": "string",
                            "enum": ["m2", "ft2"],
                            "description": "Target unit: m2",
                        },
                    },
                    "required": ["value", "unit"],
                },
                "occupants": {
                    "type": "integer",
                    "minimum": 0,
                    "description": (
                        "Number of occupants. Omit to use AS 1668.2 Table 2 "
                        "default density for the space type."
                    ),
                },
            },
            "required": ["name", "space_type", "floor_area"],
        },
    }


# ── Registry store ────────────────────────────────────────────────────────────

_REGISTRY: dict[str, CalculatorSpec] = {}

# Maps corpus_id → ordered list of calculator_ids available for that corpus.
# Entitlement (which calculators a corpus has) is declared here.
# Permission (whether this binding may access them) is already proven by the
# CorpusBinding passed to available_specs().
_CORPUS_CALCULATORS: dict[str, list[str]] = {
    "bse": [
        "as3500_pipe_sizing",
        "as1668_multi_zone_ventilation",
        "as1668_carpark_ventilation",
        "as3500_hot_water_storage",
        "as3500_tmv_requirement",
        "as3500_stormwater_flow",
        "as3500_stormwater_pipe_sizing",
        "as5149_refrigerant_charge",
        "heat_load",
    ],
}


def _register(spec: CalculatorSpec) -> None:
    if spec.calculator_id in _REGISTRY:
        raise ValueError(
            f"calculator_id '{spec.calculator_id}' is already registered"
        )
    _REGISTRY[spec.calculator_id] = spec


def get_spec(calculator_id: str) -> CalculatorSpec:
    """Look up a CalculatorSpec by id. Raises KeyError on unknown id."""
    try:
        return _REGISTRY[calculator_id]
    except KeyError:
        raise KeyError(
            f"Unknown calculator_id: '{calculator_id}'. "
            f"Registered: {sorted(_REGISTRY)}"
        ) from None


def available_specs(binding: CorpusBinding) -> list[CalculatorSpec]:
    """Return the CalculatorSpecs the given CorpusBinding is entitled to.

    The entitlement decision has already been made by corpus_gate.bind_corpus(),
    which produced the CorpusBinding. This function maps binding.corpus_id to
    its registered calculator list and raises KeyError if no calculators are
    registered for that corpus.
    """
    ids = _CORPUS_CALCULATORS.get(binding.corpus_id)
    if ids is None:
        raise KeyError(
            f"No calculators registered for corpus '{binding.corpus_id}'. "
            f"Registered corpora: {sorted(_CORPUS_CALCULATORS)}"
        )
    return [get_spec(cid) for cid in ids]


# ── Spec definitions ──────────────────────────────────────────────────────────
# One CalculatorSpec per entry point. Registration order matches
# _CORPUS_CALCULATORS["bse"] above.

# ── AS 3500.1 — Water main pipe sizing ───────────────────────────────────────

from calculators.as3500_pipe_sizing_ht import FIXTURE_UNITS, size_pipe_ht  # noqa: E402

_register(CalculatorSpec(
    calculator_id="as3500_pipe_sizing",
    display_name="Water Main Pipe Sizing",
    standard="AS 3500.1—2021",
    method=(
        "Pressure drop table method: loading units → demand flow (L/s) → "
        "pressure drop budget Hm−Hs−Hx → pipe DN selection."
    ),
    fn=size_pipe_ht,
    params=(
        ParamSpec(
            name="fixture_counts",
            python_type="dict",
            description=(
                "Number of each fixture type served by the pipe run. "
                "Valid keys: " + ", ".join(sorted(FIXTURE_UNITS)) + ". "
                "Omit fixture types not present."
            ),
            required=True,
        ),
        ParamSpec(
            name="hm",
            python_type="float",
            description=(
                "Mains head available at the connection point (Hm). "
                "Typical range 200–500 kPa from the water authority."
            ),
            required=True,
            unit="m",
            accepted_units=("kPa", "ft"),
            min_value=0.0,
        ),
        ParamSpec(
            name="hs",
            python_type="float",
            description=(
                "Height of the highest fixture outlet above the connection "
                "point (Hs). Positive upward."
            ),
            required=True,
            unit="m",
            accepted_units=("ft",),
            min_value=0.0,
        ),
        ParamSpec(
            name="hx",
            python_type="float",
            description=(
                "Minimum residual head required at the highest fixture outlet "
                "(Hx). Typically 50 kPa / 5 m head [AS 3500.1 Cl. 3.3.2]."
            ),
            required=True,
            unit="m",
            accepted_units=("kPa", "ft"),
            min_value=0.0,
        ),
        ParamSpec(
            name="index_length_m",
            python_type="float",
            description=(
                "Measured pipe run length to the highest/most-disadvantaged "
                "fixture. The calculator multiplies by 1.5 internally "
                "[AS 3500.1] — do not pre-multiply."
            ),
            required=True,
            unit="m",
            accepted_units=("ft",),
            min_value=0.0,
        ),
    ),
    result_summary_keys=(
        "selected_dn", "demand_flow_lps", "pump_required", "pressure_drop_m",
    ),
))


# ── AS 1668.2 — Multi-zone outdoor air schedule ───────────────────────────────

from calculators.ventilation_mechanical import calculate_multi_zone  # noqa: E402

_register(CalculatorSpec(
    calculator_id="as1668_multi_zone_ventilation",
    display_name="Multi-Zone Outdoor Air Schedule",
    standard="AS 1668.2-2012",
    method=(
        "Per-zone OA = max(L/s/person × occupants, L/s/m² × area) "
        "[Table 2, Cl. 4.3]. Totals across all zones."
    ),
    fn=calculate_multi_zone,
    params=(
        ParamSpec(
            name="zones",
            python_type="list",
            description=(
                "List of ventilation zones. Each zone requires: name (str), "
                "space_type (AS 1668.2 Table 2 classification), floor_area "
                "({value, unit}). Optional: occupants (int — omit to use the "
                "Table 2 default density for the space type)."
            ),
            required=True,
        ),
    ),
    result_summary_keys=("total_oa_ls", "zone_count", "total_floor_area_m2"),
))


# ── AS 1668.2 — Carpark ventilation (simple method) ──────────────────────────

from calculators.ventilation_mechanical import TABLE_4_1, calculate_carpark_ventilation  # noqa: E402

_register(CalculatorSpec(
    calculator_id="as1668_carpark_ventilation",
    display_name="Carpark Ventilation — Simple Method",
    standard="AS 1668.2-2012",
    method=(
        "Cl. 4.4.3 simple method: greatest of 400×n1×P, 2000 L/s, 2.5×A. "
        "Valid for ≤40 spaces, no special vehicle population, no attendant parking."
    ),
    fn=calculate_carpark_ventilation,
    params=(
        ParamSpec(
            name="n1",
            python_type="int",
            description=(
                "Number of parking spaces in the zone or level being assessed."
            ),
            required=True,
            min_value=0,
        ),
        ParamSpec(
            name="floor_area_m2",
            python_type="float",
            description="Floor area of the carpark zone or level.",
            required=True,
            unit="m2",
            accepted_units=("ft2",),
            min_value=0.0,
        ),
        ParamSpec(
            name="usage_category",
            python_type="str",
            description=(
                "Parking usage category from AS 1668.2-2012 Table 4.1. "
                "Used to look up P when parking_usage_factor_p is not given directly."
            ),
            required=False,
            allowed_values=tuple(sorted(TABLE_4_1)),
        ),
        ParamSpec(
            name="parking_usage_factor_p",
            python_type="float",
            description=(
                "Parking usage factor P from Table 4.1, supplied directly. "
                "Takes priority over usage_category when both are given."
            ),
            required=False,
            min_value=0.0,
        ),
        ParamSpec(
            name="special_vehicle_population",
            python_type="bool",
            description=(
                "True if the carpark serves a special vehicle population "
                "(e.g. emergency vehicles). Disqualifies the simple method."
            ),
            required=False,
        ),
        ParamSpec(
            name="attendant_parking",
            python_type="bool",
            description=(
                "True if attendant (valet) parking is used. "
                "Disqualifies the simple method."
            ),
            required=False,
        ),
    ),
    result_summary_keys=("eligible", "design_oa_ls", "governing_option"),
))


# ── AS 3500.4 — Hot water storage sizing ──────────────────────────────────────

from calculators.hot_water import DEMAND_RATES, calculate_storage_volume  # noqa: E402

_register(CalculatorSpec(
    calculator_id="as3500_hot_water_storage",
    display_name="Hot Water Storage Sizing",
    standard="AS/NZS 3500.4-2021",
    method=(
        "Cl. 4.2: daily demand from occupancy-type table × recovery factor "
        "→ minimum storage volume."
    ),
    fn=calculate_storage_volume,
    params=(
        ParamSpec(
            name="occupancy_type",
            python_type="str",
            description=(
                "Building/space classification for hot water demand rate. "
                "For 'restaurant_per_meal', num_persons means meal covers. "
                "For 'hospital_per_bed', it means beds. "
                "For 'school_per_student', it means students."
            ),
            required=True,
            allowed_values=tuple(sorted(DEMAND_RATES)),
        ),
        ParamSpec(
            name="num_persons",
            python_type="int",
            description=(
                "Number of persons, rooms, beds, meal covers, or students — "
                "the unit depends on occupancy_type (see description)."
            ),
            required=True,
            min_value=1,
        ),
    ),
    result_summary_keys=("storage_volume_l", "daily_demand_l", "min_storage_temp_c"),
))


# ── PCA B2D5 / AS 3500.4 — TMV requirement check ─────────────────────────────

from calculators.hot_water import TMV_RULES, calculate_tmv_requirement  # noqa: E402

_register(CalculatorSpec(
    calculator_id="as3500_tmv_requirement",
    display_name="TMV Requirement and Outlet Temperature Check",
    standard="PCA B2D5 (NCC 2022 Volume Three) via AS/NZS 3500.4-2021 Cl. 1.11.1",
    method=(
        "Determine whether a thermostatic mixing valve is required and the "
        "maximum allowable outlet temperature for the outlet classification."
    ),
    fn=calculate_tmv_requirement,
    params=(
        ParamSpec(
            name="supply_temp_c",
            python_type="float",
            description=(
                "Hot water storage or supply temperature at the TMV inlet. "
                "Minimum required: 60 °C for legionella control [AS 3500.4 Cl. 10.2]."
            ),
            required=True,
            unit="degC",
            accepted_units=("degF", "K"),
            min_value=0.0,
            max_value=100.0,
        ),
        ParamSpec(
            name="outlet_type",
            python_type="str",
            description="Outlet classification — determines maximum allowable outlet temperature.",
            required=True,
            allowed_values=tuple(sorted(TMV_RULES)),
        ),
    ),
    result_summary_keys=("tmv_required", "max_outlet_temp_c", "legionella_risk"),
))


# ── AS 3500.3 — Stormwater flow (Rational Method) ────────────────────────────

from calculators.stormwater import RUNOFF_COEFFICIENTS, calculate_rational_method  # noqa: E402

_register(CalculatorSpec(
    calculator_id="as3500_stormwater_flow",
    display_name="Stormwater Peak Flow — Rational Method",
    standard="AS 3500.3",
    method=(
        "Q (L/s) = C × I (mm/hr) × A (m²) / 360. "
        "Rainfall intensity from representative Sydney IFD values — "
        "obtain site-specific BoM IFD data for project work."
    ),
    fn=calculate_rational_method,
    params=(
        ParamSpec(
            name="catchment_area_m2",
            python_type="float",
            description="Total catchment area draining to the point of interest.",
            required=True,
            unit="m2",
            accepted_units=("ha", "ft2"),
            min_value=0.0,
        ),
        ParamSpec(
            name="surface_type",
            python_type="str",
            description="Surface classification for runoff coefficient C [AS 3500.3 Table 3.1].",
            required=True,
            allowed_values=tuple(sorted(RUNOFF_COEFFICIENTS)),
        ),
        ParamSpec(
            name="aep_percent",
            python_type="float",
            description=(
                "Design storm annual exceedance probability as a percentage. "
                "Use 1.0 for 1% AEP (1-in-100 year) or 10.0 for 10% AEP "
                "(1-in-10 year). Report the percentage value directly."
            ),
            required=True,
            min_value=0.0,
            max_value=100.0,
        ),
        ParamSpec(
            name="time_of_concentration_min",
            python_type="float",
            description=(
                "Time of concentration (tc). Typically 5 min for small roof "
                "catchments; larger for composite or larger catchments."
            ),
            required=True,
            unit="min",
            accepted_units=("h", "hr"),
            min_value=0.0,
        ),
    ),
    result_summary_keys=("Q_ls", "C", "I_mm_per_hr", "selected_duration_min"),
))


# ── AS 3500.3 — Stormwater pipe sizing ───────────────────────────────────────

from calculators.stormwater import MANNING_N, size_stormwater_pipe  # noqa: E402

_register(CalculatorSpec(
    calculator_id="as3500_stormwater_pipe_sizing",
    display_name="Stormwater Pipe Sizing",
    standard="AS 3500.3 Section 4",
    method=(
        "Manning's equation: select minimum standard DN "
        "(100/150/200/225/300/375/450 mm) whose full-bore capacity "
        "exceeds the design flow."
    ),
    fn=size_stormwater_pipe,
    params=(
        ParamSpec(
            name="design_flow_ls",
            python_type="float",
            description="Peak design flow rate, typically the output of the Rational Method.",
            required=True,
            unit="l/s",
            accepted_units=("m3/h", "m3/s"),
            min_value=0.0,
        ),
        ParamSpec(
            name="grade_percent",
            python_type="float",
            description=(
                "Available hydraulic gradient expressed as a percentage "
                "(e.g. 1.0 = 1% = 1 in 100 fall). Report as percentage."
            ),
            required=True,
            min_value=0.0,
        ),
        ParamSpec(
            name="material",
            python_type="str",
            description=(
                "Pipe material for Manning's roughness coefficient n. "
                "Default: upvc."
            ),
            required=False,
            allowed_values=tuple(sorted(MANNING_N)),
        ),
    ),
    result_summary_keys=("selected_diameter_mm", "capacity_ls", "velocity_ms", "compliant"),
))


# ── AS 5149.1 — Refrigerant charge limit ─────────────────────────────────────

from calculators.as5149_refrigerant_charge_calculator import (  # noqa: E402
    A1_VARIANT_DESCRIPTIONS,
    A2_VARIANT_DESCRIPTIONS,
    H0_BY_LOCATION,
    REFRIGERANT_DATA,
    calculate_refrigerant_charge_limit,
)

_register(CalculatorSpec(
    calculator_id="as5149_refrigerant_charge",
    display_name="Refrigerant Charge Limit Check",
    standard="AS 5149.1 Appendix A",
    method=(
        "Table A.1 toxicity limit + Table A.2 flammability limit → "
        "governing charge limit (kg). Formulae A.4/A.5 for occupied spaces."
    ),
    fn=calculate_refrigerant_charge_limit,
    params=(
        ParamSpec(
            name="actual_charge_kg",
            python_type="float",
            description="Actual system refrigerant charge.",
            required=True,
            unit="kg",
            accepted_units=("g", "t", "lb"),
            min_value=0.0,
        ),
        ParamSpec(
            name="refrigerant",
            python_type="str",
            description="Refrigerant designation (ASHRAE 34).",
            required=True,
            allowed_values=tuple(sorted(REFRIGERANT_DATA)),
        ),
        ParamSpec(
            name="toxicity_class",
            python_type="str",
            description="ASHRAE 34 toxicity class (A = lower, B = higher).",
            required=True,
            allowed_values=("A", "B"),
        ),
        ParamSpec(
            name="flammability_class",
            python_type="str",
            description=(
                "ASHRAE 34 flammability class. "
                "2L = lower flammability; 2 = flammable; 3 = highly flammable."
            ),
            required=True,
            allowed_values=("1", "2L", "2", "3"),
        ),
        ParamSpec(
            name="location_class",
            python_type="str",
            description=(
                "AS 5149.1 location class. "
                "I = machinery room; II = outside; III = passage/stairway; "
                "IV = occupied space."
            ),
            required=True,
            allowed_values=("I", "II", "III", "IV"),
        ),
        ParamSpec(
            name="occupancy_variant_a1",
            python_type="str",
            description="Table A.1 occupancy variant for toxicity assessment.",
            required=True,
            allowed_values=tuple(sorted(A1_VARIANT_DESCRIPTIONS)),
        ),
        ParamSpec(
            name="occupancy_variant_a2",
            python_type="str",
            description="Table A.2 occupancy variant for flammability assessment.",
            required=True,
            allowed_values=tuple(sorted(A2_VARIANT_DESCRIPTIONS)),
        ),
        ParamSpec(
            name="room_volume_m3",
            python_type="float",
            description="Volume of the machinery room or occupied space.",
            required=True,
            unit="m3",
            min_value=0.0,
        ),
        ParamSpec(
            name="floor_area_m2",
            python_type="float",
            description="Floor area of the space — required for Formula A.4.",
            required=False,
            unit="m2",
            accepted_units=("ft2",),
            min_value=0.0,
        ),
        ParamSpec(
            name="h0_location",
            python_type="str",
            description="Release location height for Formulae A.4/A.5.",
            required=False,
            allowed_values=tuple(sorted(H0_BY_LOCATION)),
        ),
        ParamSpec(
            name="is_sealed_absorption",
            python_type="bool",
            description="True if the system uses sealed absorption technology.",
            required=False,
        ),
        ParamSpec(
            name="emergency_exits_available",
            python_type="bool",
            description="True if emergency exits are available from the space.",
            required=False,
        ),
        ParamSpec(
            name="toxicity_limit_override",
            python_type="float",
            description="Override for the toxicity limit (kg/m³) — advanced use only.",
            required=False,
            include_in_extraction=False,
        ),
        ParamSpec(
            name="lfl_override",
            python_type="float",
            description=(
                "Lower flammability limit (kg/m³) override — required for "
                "refrigerants with no tabulated LFL (e.g. R407C, R744, R410A, R1234yf)."
            ),
            required=False,
            include_in_extraction=False,
        ),
    ),
    result_summary_keys=(
        "compliant", "refrigerant_charge_limit_kg",
        "table_a1_limit_kg", "table_a2_limit_kg",
    ),
))


# ── AIRAH DA09 — Room heat load estimation ───────────────────────────────────

from calculators.heat_load import ACTIVITY_TYPES, ORIENTATIONS, calculate_heat_load  # noqa: E402

_register(CalculatorSpec(
    calculator_id="heat_load",
    display_name="Room Heat Load Estimation",
    standard="AIRAH DA09 Section 9 / ASHRAE Fundamentals",
    method=(
        "Sensible + latent heat components: solar gain, glazing conduction, "
        "wall, roof, infiltration, occupants, equipment, lighting, outside air. "
        "Returns RSH, RLH, RSHF, and supply air flow."
    ),
    fn=calculate_heat_load,
    params=(
        ParamSpec(
            name="area",
            python_type="float",
            description="Conditioned floor area of the room or zone.",
            required=True,
            unit="m2",
            accepted_units=("ft2",),
            min_value=0.0,
        ),
        ParamSpec(
            name="height",
            python_type="float",
            description="Floor-to-ceiling height. Default: 3.0 m.",
            required=False,
            unit="m",
            accepted_units=("ft",),
            min_value=0.0,
        ),
        ParamSpec(
            name="n_people",
            python_type="float",
            description="Number of occupants. Default: 0.",
            required=False,
            min_value=0.0,
        ),
        ParamSpec(
            name="activity_type",
            python_type="str",
            description="Occupant activity level for sensible/latent heat output (ASHRAE).",
            required=False,
            allowed_values=tuple(sorted(ACTIVITY_TYPES)),
        ),
        ParamSpec(
            name="fresh_air_per_person",
            python_type="float",
            description="Outside air rate per person. Default: 10.0 L/s/person.",
            required=False,
            unit="l/s/person",
            min_value=0.0,
        ),
        ParamSpec(
            name="orientation",
            python_type="str",
            description="Primary glazing orientation for solar irradiance lookup.",
            required=False,
            allowed_values=tuple(ORIENTATIONS),
        ),
        ParamSpec(
            name="glazing_area",
            python_type="float",
            description="Total glazing area (window/curtain-wall). Default: 0.",
            required=False,
            unit="m2",
            accepted_units=("ft2",),
            min_value=0.0,
        ),
        ParamSpec(
            name="u_window",
            python_type="float",
            description=(
                "Window U-value. Default: 6.0 W/(m²·K) (single glazing). "
                "Typical double-glazed: 2.8 W/(m²·K)."
            ),
            required=False,
            unit="w/m2k",
            min_value=0.0,
        ),
        ParamSpec(
            name="shgc",
            python_type="float",
            description="Solar heat gain coefficient (0–1). Default: 0.6.",
            required=False,
            min_value=0.0,
            max_value=1.0,
        ),
        ParamSpec(
            name="net_wall_area",
            python_type="float",
            description="External wall area excluding glazing. Default: 0.",
            required=False,
            unit="m2",
            accepted_units=("ft2",),
            min_value=0.0,
        ),
        ParamSpec(
            name="u_wall",
            python_type="float",
            description="Wall U-value. Default: 0.8 W/(m²·K).",
            required=False,
            unit="w/m2k",
            min_value=0.0,
        ),
        ParamSpec(
            name="roof_area",
            python_type="float",
            description="Roof area for heat gain/loss calculation. Default: 0.",
            required=False,
            unit="m2",
            accepted_units=("ft2",),
            min_value=0.0,
        ),
        ParamSpec(
            name="u_roof_down",
            python_type="float",
            description="Roof U-value downward (summer heat gain path). Default: 0.5 W/(m²·K).",
            required=False,
            unit="w/m2k",
            min_value=0.0,
        ),
        ParamSpec(
            name="u_roof_up",
            python_type="float",
            description="Roof U-value upward (winter heat loss path). Default: 0.5 W/(m²·K).",
            required=False,
            unit="w/m2k",
            min_value=0.0,
        ),
        ParamSpec(
            name="ach",
            python_type="float",
            description="Infiltration rate (air changes per hour). Default: 0.5.",
            required=False,
            min_value=0.0,
        ),
        ParamSpec(
            name="equipment_w_per_person",
            python_type="float",
            description="Equipment heat gain per person. Default: 120 W/person.",
            required=False,
            unit="w/person",
            min_value=0.0,
        ),
        ParamSpec(
            name="lighting_w_m2",
            python_type="float",
            description="Lighting power density. Default: 10 W/m².",
            required=False,
            unit="w/m2",
            min_value=0.0,
        ),
        ParamSpec(
            name="summer_db",
            python_type="float",
            description=(
                "Summer design dry-bulb temperature (outside). "
                "Default: 32.0 °C."
            ),
            required=False,
            unit="degC",
            accepted_units=("degF",),
        ),
        ParamSpec(
            name="winter_db",
            python_type="float",
            description=(
                "Winter design dry-bulb temperature (outside). "
                "Default: 7.0 °C."
            ),
            required=False,
            unit="degC",
            accepted_units=("degF",),
        ),
        ParamSpec(
            name="internal_setpoint",
            python_type="float",
            description="Internal design temperature. Default: 23.0 °C.",
            required=False,
            unit="degC",
            accepted_units=("degF",),
        ),
        # Advanced overrides — excluded from the extraction schema
        ParamSpec(
            name="t_off_coil",
            python_type="float",
            description="Off-coil (supply air) temperature override. Default: 12.0 °C.",
            required=False,
            unit="degC",
            accepted_units=("degF",),
            include_in_extraction=False,
        ),
        ParamSpec(
            name="bypass_factor",
            python_type="float",
            description="Coil bypass factor override. Default: 0.15.",
            required=False,
            include_in_extraction=False,
        ),
        ParamSpec(
            name="solar_w_m2",
            python_type="float",
            description=(
                "Solar irradiance W/m² direct override. When not supplied, "
                "looked up from AIRAH data by orientation."
            ),
            required=False,
            unit="w/m2",
            include_in_extraction=False,
        ),
        ParamSpec(
            name="solar_gains_dict",
            python_type="dict",
            description="Full orientation → W/m² dict override.",
            required=False,
            include_in_extraction=False,
        ),
        ParamSpec(
            name="occupant_sensible_w_override",
            python_type="float",
            description="Override sensible heat per occupant (W).",
            required=False,
            include_in_extraction=False,
        ),
        ParamSpec(
            name="occupant_latent_w_override",
            python_type="float",
            description="Override latent heat per occupant (W).",
            required=False,
            include_in_extraction=False,
        ),
    ),
    result_summary_keys=(
        "room_sensible_heat_kW", "room_latent_heat_kW", "room_total_heat_kW",
        "rshf", "supply_air_flow_Ls",
    ),
))
