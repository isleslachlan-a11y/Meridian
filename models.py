"""Single source of truth for every Claude model ID used in this codebase.

## Why this exists

Model strings used to be scattered across `agent/orchestrator.py`,
`agent/direct_retriever.py`, `rag/router.py`, `services/calc_extraction.py`,
`rag/indexer.py`, and `utils/card_extractor.py` -- eight independent literals,
no shared source of truth, and (a real, separately-fixed bug this same audit
found) two call sites that resolved the wrong mode's config entirely. See
CLAUDE.md's "Model Registry" section for the full incident and the fail-loud
contract this module exists to enforce.

## Registry keys are version-explicit, on purpose

`"sonnet"`/`"opus"` are deliberately NOT valid keys here. A bare generation
name would silently repoint to whatever Anthropic calls "the current Sonnet"
the next time someone edits this file for an unrelated reason -- exactly the
kind of unmonitored drift this module exists to prevent. `"sonnet-4-6"` names
one fixed snapshot; moving a role to a newer generation is a deliberate,
reviewable edit to `MODE_MODEL_DEFAULTS`/`FIXED_ROLE_MODELS` below, never
automatic.

**Dateless IDs from the Claude 4.6 generation onward
(`claude-sonnet-4-6`, `claude-sonnet-5`, `claude-opus-5`) are themselves
fixed snapshots, not evergreen pointers -- they never silently improve.**
Pre-4.6 short aliases (e.g. `claude-sonnet-4-5`) DO float to the latest dated
snapshot for that minor version and carry their own retirement dates -- check
Anthropic's model deprecation page before assuming any ID here is permanent.

## Two independent configuration axes -- do not conflate them

- `MODE_MODEL_DEFAULTS` -- mode-DEPENDENT synthesis roles only
  (`DIRECT_RETRIEVAL_SYNTHESIS`, `REACT_SYNTHESIS`). One entry per
  `(mode, role)` pair, all three modes, both roles -- startup validation
  enforces completeness.
- `FIXED_ROLE_MODELS` -- mode-INVARIANT roles (`QUERY_CLASSIFIER`,
  `EXTRACTION`, `KNOWLEDGE_CARD_EXTRACTION`, `HYDE`, `REVIEW_DRAFTING`). `resolve_model()` still
  validates `mode` for these (an unknown mode always raises, regardless of
  role), but the mode value plays no part in resolution.

## Current defaults reproduce today's resolved model IDs exactly

This module is a refactor of eight existing literals, not a model upgrade.
`MODE_MODEL_DEFAULTS["detailed"]` deliberately still resolves to
`sonnet-4-6`, not `opus-5` -- bumping detailed-mode synthesis to Opus is a
future, separate, deliberate decision (see golden-set gap S4 in
`evals/golden_set.jsonl`), tested via the env-var override
(`MERIDIAN_MODEL__DETAILED__REACT_SYNTHESIS=opus-5`) before ever becoming a
new code default. The one deliberate BEHAVIOUR change in this refactor is
threading `mode` into `answer_fast_path()`/`answer_multi_doc()`
(`DIRECT_RETRIEVAL_SYNTHESIS`), which previously hardcoded `STANDARD_CONFIG`
regardless of actual mode -- see `agent/direct_retriever.py` and CLAUDE.md's
"Model Registry" section for that incident.

## Concise mode's REACT_SYNTHESIS entry exists for completeness, not reach

`MODE_MODEL_DEFAULTS["concise"][ModelRole.REACT_SYNTHESIS]` is populated
(`haiku-4-5`, matching `CONCISE_CONFIG["model"]`) even though concise mode
cannot structurally reach the ReAct agent path through any code path today --
confirmed directly in `backend/app/query_logic.py`'s `_resolve_route()`
(`if mode == "concise": return "concise", None, None, None`, checked BEFORE
the `force_route == "agent"` override) and `agent/orchestrator.py`'s
`run_query()` (the `mode == "concise"` branch calls `_run_concise_direct()`
and returns before the ReAct-agent code is ever reached). A hole in this
table for "unreachable today" would need special-casing `resolve_model()`'s
own completeness guarantee around a reachability fact that could change --
completeness of the table costs nothing and needs no such carve-out.
"""

from __future__ import annotations

import os
import sys
from enum import Enum


class ModelRole(Enum):
    """One member per logical role a model is resolved for. Adding a new
    call site to this codebase means adding a role here first, never a bare
    literal at the call site."""

    QUERY_CLASSIFIER = "query_classifier"
    DIRECT_RETRIEVAL_SYNTHESIS = "direct_retrieval_synthesis"
    REACT_SYNTHESIS = "react_synthesis"
    EXTRACTION = "extraction"
    KNOWLEDGE_CARD_EXTRACTION = "knowledge_card_extraction"
    HYDE = "hyde"
    REVIEW_DRAFTING = "review_drafting"


MODES: tuple[str, ...] = ("concise", "standard", "detailed")

# ── The registry ────────────────────────────────────────────────────────────
# Registry key -> concrete Claude API model ID. The ONLY place a model ID
# literal may appear in this codebase -- see scripts/check_no_literal_models.py
# (Phase 2) for the enforcement mechanism.
MODEL_REGISTRY: dict[str, str] = {
    "haiku-4-5": "claude-haiku-4-5-20251001",
    "sonnet-4-6": "claude-sonnet-4-6",
    "sonnet-5": "claude-sonnet-5",
    "opus-5": "claude-opus-5",
}

# Sampling parameters (temperature/top_p/top_k) are deprecated from Claude
# Opus 4.7 onward -- the API returns 400 on any non-default value, and
# anthropic Python SDK v1.0+ removes them from the request type entirely
# (TypeError at call time, before any network round trip -- see
# requirements.txt's own pin comment). True only for registry keys on a
# pre-4.7 model generation. Startup validation (below) refuses to let
# DETERMINISTIC_SAMPLING_ROLES resolve to a key where this is False --
# pointing the classifier or extraction role at a 4.7+ model must fail at
# boot, not surface as a runtime 400 the first time someone asks a question.
ACCEPTS_SAMPLING_PARAMS: dict[str, bool] = {
    "haiku-4-5": True,
    "sonnet-4-6": True,
    "sonnet-5": False,
    "opus-5": False,
}

# Roles whose own call sites pass temperature=0 for deterministic output
# (rag/router.py's routing classification, services/calc_extraction.py's
# structured tool-call extraction) -- see CLAUDE.md's "Model Registry"
# section for why removing temperature=0 there was explicitly rejected
# rather than attempted in this pass. REVIEW_DRAFTING (services/
# calc_review_drafting.py, Review Capture) joined this set for the same
# reason EXTRACTION did: it is a structured tool-call output (question/
# decision/rationale via a fixed schema), not free prose, and its own
# call site raises on a second consecutive malformed response rather than
# retrying indefinitely -- deterministic tool-shape output makes that
# retry meaningful (a genuinely malformed call is more likely to be a real
# problem, not sampling noise), same reasoning as EXTRACTION.
DETERMINISTIC_SAMPLING_ROLES: frozenset[ModelRole] = frozenset(
    {ModelRole.QUERY_CLASSIFIER, ModelRole.EXTRACTION, ModelRole.REVIEW_DRAFTING}
)

# ── Mode-dependent synthesis roles ──────────────────────────────────────────
MODE_MODEL_DEFAULTS: dict[str, dict[ModelRole, str]] = {
    "concise": {
        # DIRECT_RETRIEVAL_SYNTHESIS is likewise unreachable in concise mode
        # today (fast_path/multi_doc routing is standard/detailed-only, see
        # rag/router.py) -- populated for the same completeness reasoning as
        # REACT_SYNTHESIS above, matching CONCISE_CONFIG's own model.
        ModelRole.DIRECT_RETRIEVAL_SYNTHESIS: "haiku-4-5",
        ModelRole.REACT_SYNTHESIS: "haiku-4-5",
    },
    "standard": {
        ModelRole.DIRECT_RETRIEVAL_SYNTHESIS: "sonnet-4-6",
        ModelRole.REACT_SYNTHESIS: "sonnet-4-6",
    },
    "detailed": {
        # Deliberately still sonnet-4-6, not opus-5 -- see this module's own
        # docstring ("Current defaults reproduce today's resolved model IDs
        # exactly").
        ModelRole.DIRECT_RETRIEVAL_SYNTHESIS: "sonnet-4-6",
        ModelRole.REACT_SYNTHESIS: "sonnet-4-6",
    },
}

# ── Mode-invariant roles ─────────────────────────────────────────────────────
FIXED_ROLE_MODELS: dict[ModelRole, str] = {
    ModelRole.QUERY_CLASSIFIER: "haiku-4-5",
    ModelRole.EXTRACTION: "haiku-4-5",
    # utils/card_extractor.py -- Knowledge Hub AI card extraction. Deliberately
    # NOT merged with EXTRACTION (services/calc_extraction.py) -- the two do
    # unrelated things (document -> structured knowledge cards vs. NL turn ->
    # calculator params) and happen to share the word "extraction" only.
    ModelRole.KNOWLEDGE_CARD_EXTRACTION: "sonnet-4-6",
    # rag/indexer.py's LlamaIndex Settings.llm (HyDE query rewriting).
    # Resolved from this registry at IMPORT TIME, fixed for the process's
    # lifetime -- LlamaIndex reads Settings.llm as a global at module load,
    # before any request/mode context exists, so this is structurally unlike
    # every other role here, which resolves fresh per call. An env override
    # (Phase 5) targeting HYDE therefore only takes effect on the next
    # process restart, never mid-session -- documented, not a bug.
    ModelRole.HYDE: "sonnet-4-6",
    # services/calc_review_drafting.py -- Review Capture's "draft a decision
    # from this review comment" call. Deliberately NOT merged with EXTRACTION
    # despite both being Haiku structured-tool-call roles: EXTRACTION parses
    # existing NL into calculator params (a narrow, closed value space);
    # REVIEW_DRAFTING generates new prose (question/decision/rationale text)
    # from a comment plus chain context -- an unrelated job that happens to
    # share "the model reads text and returns structured output" as a shape,
    # same "two roles, one shared word, kept separate" reasoning
    # KNOWLEDGE_CARD_EXTRACTION's own comment above already gives.
    ModelRole.REVIEW_DRAFTING: "haiku-4-5",
}


class ModelResolutionError(Exception):
    """Raised by resolve_model()/resolve_model_key() or startup validation on
    any unrecognised mode, role, or override key. Never caught and silently
    downgraded anywhere in this codebase -- the entire point of this module
    is that a bad model configuration halts the process instead of silently
    resolving to some other model."""


def _resolve_registry_key(role: ModelRole, mode: str, override: str | None = None) -> str:
    """Validates mode/role/override and returns the REGISTRY KEY (e.g.
    "sonnet-4-6"), not the concrete model ID. resolve_model() wraps this to
    return the ID; resolve_model_key() returns this directly -- callers that
    need the key itself for logging (query_log.jsonl's registry-key field,
    Phase 4) call that rather than reverse-looking-up a key from a model ID,
    which would be fragile if two keys ever pointed at the same ID.
    """
    if mode not in MODES:
        raise ModelResolutionError(f"Unknown mode {mode!r}. Valid modes: {MODES}.")
    if not isinstance(role, ModelRole):
        raise ModelResolutionError(f"Unknown role {role!r} -- must be a ModelRole member.")

    if override is not None:
        if override not in MODEL_REGISTRY:
            raise ModelResolutionError(
                f"Override {override!r} is not a registry key. "
                f"Valid keys: {sorted(MODEL_REGISTRY)}."
            )
        return override

    # Phase 5: environment-sourced override, consulted after an explicit
    # per-call override (still highest priority, unchanged above) but before
    # the hardcoded code default below -- see "Environment-variable model
    # overrides" further down this module.
    if role in FIXED_ROLE_MODELS:
        if role in _ENV_FIXED_OVERRIDES:
            return _ENV_FIXED_OVERRIDES[role]
        return FIXED_ROLE_MODELS[role]

    if (mode, role) in _ENV_MODE_OVERRIDES:
        return _ENV_MODE_OVERRIDES[(mode, role)]

    try:
        return MODE_MODEL_DEFAULTS[mode][role]
    except KeyError:
        raise ModelResolutionError(
            f"No default model configured for role {role!r} in mode {mode!r}."
        ) from None


def resolve_model(role: ModelRole, mode: str, override: str | None = None) -> str:
    """Return the concrete Claude API model ID string for this role/mode.

    Never returns None, never passes through caller input unchecked -- the
    return value is always a value actually present in MODEL_REGISTRY.

    override, if given, must be a registry KEY (e.g. "opus-5"), never a raw
    model ID string -- an override not present in MODEL_REGISTRY raises.
    This is the structural enforcement that keeps a request body from ever
    supplying an arbitrary model string: the only thing that can flow
    through `override` is a name this module already knows about.
    """
    return MODEL_REGISTRY[_resolve_registry_key(role, mode, override)]


def resolve_model_key(role: ModelRole, mode: str, override: str | None = None) -> str:
    """Same resolution as resolve_model(), but returns the registry key
    ("sonnet-4-6") instead of the concrete model ID -- for logging and the
    startup announcement, where the human-readable key is what an operator
    actually wants to see."""
    return _resolve_registry_key(role, mode, override)


def _validate_registry(
    *,
    registry: dict[str, str] = MODEL_REGISTRY,
    mode_defaults: dict[str, dict[ModelRole, str]] = MODE_MODEL_DEFAULTS,
    fixed_roles: dict[ModelRole, str] = FIXED_ROLE_MODELS,
    accepts_sampling: dict[str, bool] = ACCEPTS_SAMPLING_PARAMS,
    deterministic_roles: frozenset[ModelRole] = DETERMINISTIC_SAMPLING_ROLES,
) -> None:
    """Startup validation -- fails at import, not at first request. Checked:
      1. Every MODE_MODEL_DEFAULTS/FIXED_ROLE_MODELS value is a real
         registry key (resolves to a real model ID).
      2. Every ModelRole member is covered for every mode -- either via
         FIXED_ROLE_MODELS (mode-invariant) or MODE_MODEL_DEFAULTS (all
         three modes present).
      3. Every ACCEPTS_SAMPLING_PARAMS key is a real registry key, and every
         registry key has an ACCEPTS_SAMPLING_PARAMS entry (no silent
         "assume True" for a key nobody classified).
      4. DETERMINISTIC_SAMPLING_ROLES (QUERY_CLASSIFIER, EXTRACTION) resolve,
         via their FIXED_ROLE_MODELS entry, to a key where
         ACCEPTS_SAMPLING_PARAMS is True -- pointing either at a 4.7+ model
         must fail at boot, never as a runtime 400 the first time a real
         request hits rag/router.py or services/calc_extraction.py.

    All five inputs default to this module's own real globals -- the
    keyword-only parameters exist so tests/test_models.py can exercise this
    logic against a deliberately-broken registry without constructing a
    second copy of this whole module on disk.
    """
    for role_key, key in fixed_roles.items():
        if key not in registry:
            raise ModelResolutionError(
                f"FIXED_ROLE_MODELS[{role_key!r}] = {key!r} is not in MODEL_REGISTRY."
            )

    for mode, role_map in mode_defaults.items():
        if mode not in MODES:
            raise ModelResolutionError(
                f"MODE_MODEL_DEFAULTS has an entry for unknown mode {mode!r}."
            )
        for role_key, key in role_map.items():
            if key not in registry:
                raise ModelResolutionError(
                    f"MODE_MODEL_DEFAULTS[{mode!r}][{role_key!r}] = {key!r} "
                    f"is not in MODEL_REGISTRY."
                )

    mode_dependent_roles = {ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, ModelRole.REACT_SYNTHESIS}
    for role in ModelRole:
        if role in fixed_roles:
            continue
        if role not in mode_dependent_roles:
            raise ModelResolutionError(
                f"ModelRole.{role.name} is covered by neither FIXED_ROLE_MODELS "
                f"nor the known mode-dependent role set -- add it to one."
            )
        for mode in MODES:
            if role not in mode_defaults.get(mode, {}):
                raise ModelResolutionError(
                    f"ModelRole.{role.name} has no MODE_MODEL_DEFAULTS entry for "
                    f"mode {mode!r}."
                )

    registry_keys = set(registry)
    sampling_keys = set(accepts_sampling)
    if registry_keys != sampling_keys:
        raise ModelResolutionError(
            "MODEL_REGISTRY and ACCEPTS_SAMPLING_PARAMS key sets differ -- "
            f"in registry only: {sorted(registry_keys - sampling_keys)}; "
            f"in sampling map only: {sorted(sampling_keys - registry_keys)}."
        )

    for role in deterministic_roles:
        key = fixed_roles.get(role)
        if key is None:
            raise ModelResolutionError(
                f"ModelRole.{role.name} is in DETERMINISTIC_SAMPLING_ROLES but has "
                f"no FIXED_ROLE_MODELS entry."
            )
        if not accepts_sampling[key]:
            raise ModelResolutionError(
                f"ModelRole.{role.name} (deterministic sampling required) resolves "
                f"to registry key {key!r}, which does not accept sampling "
                f"parameters (ACCEPTS_SAMPLING_PARAMS[{key!r}] = False). This role "
                f"passes temperature=0 at its call site and would get a runtime "
                f"400/TypeError -- fix the registry mapping, not the call site."
            )


_validate_registry()


# ── Environment-variable model overrides (Phase 5) ─────────────────────────
#
# Config-sourced override for any role, without touching code or restarting
# with a code change. Values MUST be registry keys (e.g. "opus-5"), never a
# raw model ID -- the same enforcement resolve_model()'s own per-call
# `override` parameter already applies, just sourced from the environment
# instead of a caller-supplied argument. Unset uses the code default
# (MODE_MODEL_DEFAULTS/FIXED_ROLE_MODELS); an invalid key, an invalid
# mode/role segment, or a deterministic-sampling-role override pointed at a
# non-sampling-capable model all fail HERE, at import time -- never on
# whatever request happens to be first to resolve that role.
#
# Naming, two forms:
#   Mode-dependent role (DIRECT_RETRIEVAL_SYNTHESIS, REACT_SYNTHESIS):
#     MERIDIAN_MODEL__{MODE}__{ROLE}, e.g.
#     MERIDIAN_MODEL__DETAILED__REACT_SYNTHESIS=opus-5
#   Fixed role (QUERY_CLASSIFIER, EXTRACTION, KNOWLEDGE_CARD_EXTRACTION,
#   HYDE, REVIEW_DRAFTING) -- no mode segment, since mode plays no part in
#   resolving a fixed role and requiring one would be misleading:
#     MERIDIAN_MODEL__{ROLE}, e.g. MERIDIAN_MODEL__QUERY_CLASSIFIER=sonnet-4-6
#
# HYDE is resolved at rag/indexer.py's IMPORT TIME (see FIXED_ROLE_MODELS'
# own comment on HYDE above) -- an env override targeting it therefore only
# takes effect on the next process restart, never mid-session, same
# documented behaviour as changing the code default would have.
#
# Server access is the authorisation boundary for this mechanism today --
# there is no operator endpoint, no JWT role check, no UI. Both are
# deliberately deferred to the admin portal's platform-staff role, not built
# in this pass.
_ENV_VAR_PREFIX = "MERIDIAN_MODEL__"

# The only mode-dependent roles that exist -- see MODE_MODEL_DEFAULTS above.
_MODE_DEPENDENT_ROLE_NAMES: dict[str, ModelRole] = {
    ModelRole.DIRECT_RETRIEVAL_SYNTHESIS.name: ModelRole.DIRECT_RETRIEVAL_SYNTHESIS,
    ModelRole.REACT_SYNTHESIS.name: ModelRole.REACT_SYNTHESIS,
}
_FIXED_ROLE_NAMES: dict[str, ModelRole] = {role.name: role for role in FIXED_ROLE_MODELS}


def _parse_env_overrides(
    environ: dict[str, str] | None = None,
) -> tuple[dict[tuple[str, ModelRole], str], dict[ModelRole, str]]:
    """Parse MERIDIAN_MODEL__* environment variables into
    (mode_dependent_overrides, fixed_role_overrides). Values are returned
    exactly as given (stripped of surrounding whitespace only) -- this
    function does NOT check them against MODEL_REGISTRY; that is
    _validate_env_overrides()'s job, kept separate so tests can exercise
    parsing and validation independently, same reasoning as
    _validate_registry()'s own keyword-only parameters above.

    Raises ModelResolutionError immediately on a MERIDIAN_MODEL__* variable
    whose MODE or ROLE segment doesn't match a real mode/role -- a typo'd
    variable name silently doing nothing would be exactly the kind of
    unmonitored drift this whole module exists to prevent; it must fail the
    same way a bad value does, not be ignored as "not for us."
    """
    environ = os.environ if environ is None else environ
    mode_overrides: dict[tuple[str, ModelRole], str] = {}
    fixed_overrides: dict[ModelRole, str] = {}

    for var_name, raw_value in environ.items():
        if not var_name.startswith(_ENV_VAR_PREFIX):
            continue
        suffix = var_name[len(_ENV_VAR_PREFIX):]
        value = raw_value.strip()
        parts = suffix.split("__")

        if len(parts) == 2:
            mode_str, role_str = parts
            mode = mode_str.lower()
            if mode not in MODES:
                raise ModelResolutionError(
                    f"{var_name!r}: {mode_str!r} is not a valid mode. Valid modes "
                    f"(uppercased): {[m.upper() for m in MODES]}."
                )
            if role_str not in _MODE_DEPENDENT_ROLE_NAMES:
                raise ModelResolutionError(
                    f"{var_name!r}: {role_str!r} is not a mode-dependent role. "
                    f"Valid mode-dependent roles: {sorted(_MODE_DEPENDENT_ROLE_NAMES)}. "
                    f"(Fixed roles use MERIDIAN_MODEL__{{ROLE}}, no mode segment.)"
                )
            mode_overrides[(mode, _MODE_DEPENDENT_ROLE_NAMES[role_str])] = value
        elif len(parts) == 1:
            role_str = parts[0]
            if role_str not in _FIXED_ROLE_NAMES:
                raise ModelResolutionError(
                    f"{var_name!r}: {role_str!r} is not a fixed role. Valid fixed "
                    f"roles: {sorted(_FIXED_ROLE_NAMES)}. (Mode-dependent roles use "
                    f"MERIDIAN_MODEL__{{MODE}}__{{ROLE}}.)"
                )
            fixed_overrides[_FIXED_ROLE_NAMES[role_str]] = value
        else:
            raise ModelResolutionError(
                f"{var_name!r} does not match MERIDIAN_MODEL__{{ROLE}} or "
                f"MERIDIAN_MODEL__{{MODE}}__{{ROLE}}."
            )

    return mode_overrides, fixed_overrides


def _validate_env_overrides(
    mode_overrides: dict[tuple[str, ModelRole], str],
    fixed_overrides: dict[ModelRole, str],
    *,
    registry: dict[str, str] = MODEL_REGISTRY,
    accepts_sampling: dict[str, bool] = ACCEPTS_SAMPLING_PARAMS,
    deterministic_roles: frozenset[ModelRole] = DETERMINISTIC_SAMPLING_ROLES,
) -> None:
    """Fails loud at import time (not first request) on:
      1. An override value that isn't a real registry key.
      2. An override targeting a DETERMINISTIC_SAMPLING_ROLES role (the
         classifier/extraction) that resolves to a key not accepting
         sampling params -- the exact rule _validate_registry() already
         applies to the hardcoded FIXED_ROLE_MODELS defaults, extended here
         to cover an env override of the same role. Explicit Phase 5
         requirement: "the startup sampling-params validation also applies
         to env overrides."

    registry/accepts_sampling/deterministic_roles default to this module's
    own real globals -- keyword-only for the same testability reasoning as
    _validate_registry()'s identical parameters.
    """
    for (mode, role), key in mode_overrides.items():
        if key not in registry:
            raise ModelResolutionError(
                f"MERIDIAN_MODEL__{mode.upper()}__{role.name}={key!r} is not a "
                f"registry key. Valid keys: {sorted(registry)}."
            )

    for role, key in fixed_overrides.items():
        if key not in registry:
            raise ModelResolutionError(
                f"MERIDIAN_MODEL__{role.name}={key!r} is not a registry key. "
                f"Valid keys: {sorted(registry)}."
            )
        if role in deterministic_roles and not accepts_sampling.get(key, False):
            raise ModelResolutionError(
                f"MERIDIAN_MODEL__{role.name}={key!r} points ModelRole.{role.name} "
                f"(deterministic sampling required) at a model that does not accept "
                f"sampling parameters (ACCEPTS_SAMPLING_PARAMS[{key!r}] = "
                f"{accepts_sampling.get(key)!r}). This role passes temperature=0 at "
                f"its call site and would get a runtime 400/TypeError -- point the "
                f"override at a sampling-capable model instead."
            )


_ENV_MODE_OVERRIDES, _ENV_FIXED_OVERRIDES = _parse_env_overrides()
_validate_env_overrides(_ENV_MODE_OVERRIDES, _ENV_FIXED_OVERRIDES)

_models_announced = False


def announce_resolved_models() -> None:
    """Log the fully resolved (mode, role) -> model ID table once, at a
    level that appears in production logs -- same convention as db.py's
    announce_mode(). Call this explicitly at process startup
    (agent/orchestrator.py's warm_up(), shared by backend/app/main.py's
    FastAPI lifespan() and Streamlit's own startup path -- see warm_up()'s
    own docstring); never called automatically at import time, since
    printing on every bare `import models` (including every test run and
    disposable script) would be noise, not a startup announcement.

    Idempotent: safe to call more than once (e.g. warm_up() invoked twice in
    one process), but only logs on the first call per process -- same
    reasoning as announce_mode().
    """
    global _models_announced
    if _models_announced:
        return
    print("[models] Resolved model table:", file=sys.stderr)
    for role in ModelRole:
        if role in FIXED_ROLE_MODELS:
            key = resolve_model_key(role, "standard")  # mode ignored for a fixed role
            note = " (env override)" if role in _ENV_FIXED_OVERRIDES else ""
            print(f"  {role.name:<26} (fixed):    {key:<12} -> {MODEL_REGISTRY[key]}{note}", file=sys.stderr)
    for role in (ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, ModelRole.REACT_SYNTHESIS):
        for mode in MODES:
            key = resolve_model_key(role, mode)
            note = " (env override)" if (mode, role) in _ENV_MODE_OVERRIDES else ""
            print(f"  {role.name:<26} [{mode:<8}]: {key:<12} -> {MODEL_REGISTRY[key]}{note}", file=sys.stderr)
    _models_announced = True
