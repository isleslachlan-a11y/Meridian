"""
Meridian — Corpus manifest schema (Prompt 30 Phase 1).

A corpus is a discipline body-of-knowledge: a set of standards, the
validated parsers for them, a golden set, calculators, and routing config.
It is validated once by a domain expert. Building services is one corpus;
a structural or conveyor discipline would be another. A corpus is NOT an
enterprise.

A tenant (an enterprise/firm) binds to one corpus and is modelled
separately (backend/app/context.py). corpus_id and tenant_id are
independent axes — a corpus must never be keyed to a single tenant, and a
tenant must never be modelled as a corpus. Do not collapse them.

This module only *names* the existing implicit-corpus surface mapped in
Prompt 30 Phase 0 (rag/indexer.py CATEGORIES, rag/router.py + agent/
direct_retriever.py routing, agent/tools.py ALL_CALC_TOOLS, evals/
golden_set.jsonl). It does not refactor any of that surface, and nothing
outside this module imports from CORPUS_REGISTRY yet — wiring runtime
serving code to read the manifest, externalising routing/indices per
corpus, and building a calculator registry are later prompts (see
CLAUDE.md "Out of scope" for Prompt 30).

Declarative, not behavioural: a CorpusManifest holds data (a status, a
version, and import-path *references* to existing code/data, expressed as
"module:object" strings — see resolve_ref()) and never executes engine
logic itself. Python dataclasses were chosen over a JSON/YAML manifest
file because several fields are inherently import-path pointers into this
codebase, not portable data — describing them as "module:object" strings
keeps them inspectable as plain text while letting resolve_ref() use the
language's own import system instead of reinventing one.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from enum import Enum
from typing import Any


class CorpusStatus(str, Enum):
    """draft -> validated -> production. No status may be skipped when
    promoting (enforced by the gate — Prompt 30 Phase 2, not this module)."""

    DRAFT = "draft"
    VALIDATED = "validated"
    PRODUCTION = "production"


@dataclass(frozen=True)
class IndexMaterializationSpec:
    """Names the recipe for materializing one index instance from this
    corpus's parser + standard-set definition — NOT a pointer to a single
    shared, already-materialized index. For copyright reasons, every
    binding (today: the one BSE tenant; later: every production tenant)
    must materialize its own index instance from its own licensed document
    copies — a corpus index must never be served as a shared parsed
    derivative across tenants.

    For BSE today, docs_root/index_root/categories resolve to exactly the
    existing config.py DOCS_DIR/INDEX_DIR and rag/indexer.py CATEGORIES,
    producing the single instance already on disk — behaviour-identical.
    The per-tenant materialization *build path* itself (actually running
    this recipe against a new tenant's own documents) is a separate, later
    production-onboarding prompt; this dataclass only has to be able to
    express the spec, not execute it.
    """

    docs_root: str
    index_root: str
    categories: tuple[str, ...]


@dataclass(frozen=True)
class CorpusManifest:
    """One discipline's declarative definition. All `*_ref` fields are
    "module:object" import-path strings into the existing codebase (see
    resolve_ref()) — for BSE they point at the surface mapped in Prompt 30
    Phase 0, unmodified.
    """

    corpus_id: str
    version: str
    title: str
    discipline: str
    status: CorpusStatus
    validator: str  # named domain expert who authored/signed off the golden set

    # Document/standard set + parser bindings.
    parser_registry_ref: str  # e.g. "rag.parsers:PARSER_REGISTRY"
    standard_metadata_ref: str  # e.g. "rag.metadata_map:STANDARD_METADATA"

    # Index materialization spec (not a shared singleton — see above).
    index_spec: IndexMaterializationSpec

    # Routing config pointer. For BSE this resolves to the Prompt 27 NCC
    # routing (rag/router.py + agent/direct_retriever.py) — untouched.
    routing_config_ref: str  # e.g. "rag.router:classify_query"

    # Calculator-module pointers.
    calculator_module_refs: tuple[str, ...]  # e.g. ("agent.tools:ALL_CALC_TOOLS",)

    # Golden-set validation — the existing scripts/run_evals.py harness.
    golden_set_path: str
    baseline_path: str

    # Project schema pointer (the discipline-specific fields a tenant's
    # projects carry — see backend/app/projects_store.py DISCIPLINES/
    # JURISDICTIONS/BUILDING_CLASSIFICATIONS for BSE's current schema).
    project_schema_ref: str

    notes: str = ""


def resolve_ref(ref: str) -> Any:
    """Resolve a "module.path:object_name" reference to the live object.

    Raises ImportError/AttributeError (loudly, no swallowing) if the
    reference is stale — this is the mechanism the Phase 2 gate and any
    future manifest-driven code use to prove a manifest's pointers are real
    instead of trusting the string.
    """
    module_path, _, attr = ref.partition(":")
    if not attr:
        raise ValueError(f"Invalid ref '{ref}' — expected 'module.path:object_name'")
    module = importlib.import_module(module_path)
    return getattr(module, attr)


CORPUS_REGISTRY: dict[str, CorpusManifest] = {}


def register_corpus(manifest: CorpusManifest) -> None:
    if manifest.corpus_id in CORPUS_REGISTRY:
        raise ValueError(f"corpus_id '{manifest.corpus_id}' is already registered")
    CORPUS_REGISTRY[manifest.corpus_id] = manifest


def get_corpus(corpus_id: str) -> CorpusManifest:
    try:
        return CORPUS_REGISTRY[corpus_id]
    except KeyError:
        raise KeyError(f"Unknown corpus_id: '{corpus_id}'") from None


# ── BSE — the one corpus this schema must be checked against ────────────────
# Every *_ref/path below names the pre-existing implicit-corpus surface
# mapped in Prompt 30 Phase 0; none of it is refactored by this manifest.

BSE_CORPUS = CorpusManifest(
    corpus_id="bse",
    version="1.0.0",
    title="Building Services Engineering (AU)",
    discipline="building_services",
    status=CorpusStatus.PRODUCTION,
    validator="Lachlan",
    parser_registry_ref="rag.parsers:PARSER_REGISTRY",
    standard_metadata_ref="rag.metadata_map:STANDARD_METADATA",
    index_spec=IndexMaterializationSpec(
        docs_root="documents",
        index_root="index_storage",
        categories=("standards", "design_guides", "firm_knowledge"),
    ),
    routing_config_ref="rag.router:classify_query",
    calculator_module_refs=("agent.tools:ALL_CALC_TOOLS",),
    golden_set_path="evals/golden_set.jsonl",
    baseline_path="evals/baseline.json",
    project_schema_ref="backend.app.projects_store",
    notes=(
        "The pre-existing single-corpus BSE engine, expressed declaratively. "
        "Status is production because this corpus has already been serving "
        "real users prior to this manifest existing — it is the one entry "
        "the schema must be checked against (Prompt 30 Phase 1). Nothing in "
        "rag/, agent/, calculators/, or backend/ reads from this manifest "
        "yet; that wiring is later-prompt scope."
    ),
)

register_corpus(BSE_CORPUS)
