"""
Meridian — Agent orchestrator.

Performance architecture (P13 + P14 optimisations):

  P13 — Foundation
    1. @st.cache_resource on index loading — once per server process.
    2. _retrieve_parallel() — asyncio.gather across all indexes.
    3. Mode-differentiated models: concise → Haiku, standard/detailed → Sonnet.
    4. _trim_history() — HISTORY_WINDOW cap on agent context.
    5. SHA-256 process-scoped query cache.
    6. run_query() generator — token streaming.

  P14 — Structural
    A. IVF-PQ FAISS + mmap: _load_index_faiss_mmap() bypasses 115 MB JSON load;
       _cached_load_indexes() tries FAISS first, falls back to SimpleVectorStore.
    B. Concise fast path: _run_concise_direct() skips ReAct entirely —
       parallel retrieval → single streaming Haiku call. First token ~1-2s.
    C. Standard reranking: make_knowledge_tool() applies CrossEncoder reranking
       and returns raw context (no internal LLM synthesis in the tool call).
       Removes ~1 Sonnet call per tool invocation; shrinks prompt before synthesis.
    D. Anthropic client timeout: concise path uses per-stream read timeout so
       the generator yields tokens as they arrive without blocking.

Run scripts/rebuild_indexes.py once to convert indexes to IVF-PQ FAISS.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import logging
import os
import queue
import re
import sys
import threading
import time
import warnings
from typing import Generator

from dotenv import load_dotenv
from llama_index.core.agent import ReActAgent
from llama_index.core.tools import FunctionTool, ToolMetadata

try:
    import streamlit as st
    _HAS_STREAMLIT = True
except ImportError:
    _HAS_STREAMLIT = False

from llama_index.llms.anthropic import Anthropic

from agent.prompts import SYSTEM_PROMPT
from agent.stage_events import StageEvent
from agent.tools import ALL_CALC_TOOLS
from config import get_config
from models import ModelRole, announce_resolved_models, resolve_model, resolve_model_key
from agent.state_detector import detect_state, is_ncc_query, STATE_NAMES as _STATE_NAMES
from rag.indexer import (
    CATEGORIES,
    _custom_node_cache,
    build_or_load_index,
    get_or_build_query_engine,
    load_all_indexes,
)

load_dotenv()

_LOG = logging.getLogger(__name__)
os.makedirs("logs", exist_ok=True)


# ── Anthropic prompt caching ───────────────────────────────────────────────────

def _patch_anthropic_prompt_caching() -> None:
    """Cache the ReActAgent's system prompt + tool descriptions across calls.

    The installed llama-index-llms-anthropic returns the formatted system
    message as a plain string from messages_to_anthropic_messages(), which the
    Anthropic SDK cannot attach cache_control to (only individual message
    content blocks support it via cache_idx, and the model allowlist for that
    is stale and excludes claude-sonnet-4-6 anyway).

    ReActChatFormatter embeds both SYSTEM_PROMPT (agent/prompts.py) and the
    tool descriptions into this single SYSTEM message via fmt_sys_header, and
    it is byte-identical across every iteration of every standard/detailed
    query. Wrapping it as a single ephemeral cache_control text block lets the
    second LLM call onward (within the cache TTL) hit the cache.

    Patches both the `utils` module attribute and the name `base.py` imported
    into its own namespace (`from .utils import messages_to_anthropic_messages`)
    -- base.py calls the latter binding directly. Only affects the LlamaIndex
    Anthropic wrapper used by the ReActAgent; the concise path and
    direct_retriever.py call the raw anthropic SDK directly and are unaffected.
    """
    try:
        from llama_index.llms.anthropic import base as _ant_base
        from llama_index.llms.anthropic import utils as _ant_utils
    except ImportError:
        return

    if getattr(_ant_utils, "_meridian_cache_patch_applied", False):
        return

    _orig = _ant_utils.messages_to_anthropic_messages

    def _patched(messages, cache_idx=None, model=None):
        anthropic_messages, system_prompt = _orig(messages, cache_idx, model)
        if isinstance(system_prompt, str) and system_prompt.strip():
            system_prompt = [{
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }]
        return anthropic_messages, system_prompt

    _ant_utils.messages_to_anthropic_messages = _patched
    _ant_base.messages_to_anthropic_messages = _patched
    _ant_utils._meridian_cache_patch_applied = True


_patch_anthropic_prompt_caching()


# ── Mode configs ────────────────────────────────────────────────────────────────

# Each mode config carries two timeout values that used to be a single
# "timeout_s" shared by both:
#   agent_budget_s   — the Workflow-internal budget passed to
#                       ReActAgent(timeout=...). This is how long the agent
#                       itself is allowed to run (tool calls + LLM calls).
#   drain_deadline_s — run_query()'s outer queue-drain deadline. Always
#                       computed as agent_budget_s + a fixed buffer so the
#                       outer loop cannot expire before (or at the same
#                       instant as) the agent's own internal timeout —
#                       previously both used the same value and raced,
#                       cutting off successful runs mid-synthesis.
#
# No "model" key here anymore -- these dicts previously carried a hardcoded
# model literal each, resolved once at import time. Model resolution now
# happens per call via models.resolve_model(ModelRole.REACT_SYNTHESIS, mode)
# at each actual usage site (build_agent(), run_query(),
# _run_concise_direct()) -- deliberately NOT cached into these dicts, so a
# future env-var override (models.py's Phase 5) is picked up the same way
# everywhere, without this module needing its own separate resolution path.
CONCISE_CONFIG: dict = {
    "max_tokens":        512,
    "max_iterations":    1,
    "top_k":             5,           # increased: merging reduces effective count
    "similarity_cutoff": 0.30,        # lowered: tables embed at 0.25-0.38
    "agent_budget_s":    8.0,
}
CONCISE_CONFIG["drain_deadline_s"] = CONCISE_CONFIG["agent_budget_s"] + 15.0

STANDARD_CONFIG: dict = {
    "max_tokens":        2048,
    "max_iterations":    3,      # reduced from 6 for performance; SIMPLE queries use direct path
    "top_k":             7,
    "similarity_cutoff": 0.35,
    "agent_budget_s":    150.0,  # 3 Sonnet calls × ~15s each + tool calls, with headroom
}
STANDARD_CONFIG["drain_deadline_s"] = STANDARD_CONFIG["agent_budget_s"] + 30.0

DETAILED_CONFIG: dict = {
    "max_tokens":        4096,
    "max_iterations":    12,
    "top_k":             8,
    "similarity_cutoff": 0.25,
    "agent_budget_s":    180.0,  # up to 12 iterations — needs headroom
}
DETAILED_CONFIG["drain_deadline_s"] = DETAILED_CONFIG["agent_budget_s"] + 30.0

_MODE_CONFIGS: dict[str, dict] = {
    "concise":  CONCISE_CONFIG,
    "standard": STANDARD_CONFIG,
    "detailed": DETAILED_CONFIG,
}

# Prefix injected at the start of what each knowledge base tool returns.
# Tells the agent to use ONLY retrieved text — prevents speculative synthesis.
STANDARD_SYNTHESIS_PREFIX = (
    "Relevant clause excerpts — answer using ONLY these, "
    "cite inline as [Standard Cl. X.X]:\n\n"
)

# System prompt for the concise direct path (not the ReActAgent system prompt).
# Instructs Haiku on table interpretation so table queries don't report
# "insufficient context" when the merged table chunk is present.
CONCISE_SYSTEM_PROMPT = (
    "You are Meridian, a specialist building services engineering assistant for "
    "Australian standards compliance. "
    "Answer using ONLY the clause and table excerpts provided below. "
    "When a Table excerpt is provided, read it carefully — the header row defines "
    "column meanings, and data rows contain the values. "
    "Cite every value inline using the format §X.X or Table X of [Standard]. "
    "If the excerpts contain a relevant table, extract and state the specific value "
    "from it rather than describing the table structure. "
    "If the excerpts genuinely do not contain enough information, say so in one "
    "sentence and name the specific table or clause the user should consult directly. "
    "Do not add preamble, do not repeat the question."
)

# ── History ──────────────────────────────────────────────────────────────────────

HISTORY_WINDOW = 6

_DISCLAIMER_MARKER_RE = re.compile(r"\n\n---\n+⚠", re.DOTALL)


def _trim_history(history: list[dict]) -> list[dict]:
    """Keep only the most recent HISTORY_WINDOW messages."""
    return history[-HISTORY_WINDOW:] if len(history) > HISTORY_WINDOW else history


def _clean_history(history: list[dict]) -> list[dict]:
    """Strip RESPONSE_DISCLAIMER from assistant messages for direct API calls.

    Removes appended disclaimer blocks so the Anthropic client doesn't see them
    as part of the conversation content. Also drops empty messages and enforces
    alternating roles (Anthropic API requirement).
    """
    cleaned = []
    for msg in history:
        content = msg.get("content", "")
        if msg["role"] == "assistant":
            # Drop everything from the disclaimer marker onward
            m = _DISCLAIMER_MARKER_RE.search(content)
            if m:
                content = content[: m.start()].rstrip()
        if not content.strip():
            continue
        cleaned.append({"role": msg["role"], "content": content})

    # Enforce alternating roles — drop consecutive same-role messages
    result: list[dict] = []
    for msg in cleaned:
        if result and result[-1]["role"] == msg["role"]:
            continue
        result.append(msg)

    return result


# ── Process-scoped query cache ─────────────────────────────────────────────────

_query_cache: dict[str, str] = {}


def _cache_key(query: str, mode: str, model_id: str) -> str:
    # model_id is part of the key -- see models.py's Phase 5 env-override
    # mechanism. Without it, a cached response from before an override was
    # applied (or after one was removed) would be served under the new
    # model's identity, silently misrepresenting which model actually
    # produced it. Two different resolved models for the same (mode, query)
    # must produce two distinct cache entries.
    return hashlib.sha256(
        f"{mode}:{model_id}:{query.strip().lower()}".encode()
    ).hexdigest()


def _get_cached(query: str, mode: str, model_id: str) -> str | None:
    return _query_cache.get(_cache_key(query, mode, model_id))


def _set_cached(query: str, mode: str, model_id: str, response: str) -> None:
    _query_cache[_cache_key(query, mode, model_id)] = response


# ── Agent cache ────────────────────────────────────────────────────────────────

_cached_agents: dict[str, ReActAgent] = {}

_current_mode: str = "standard"


def set_retrieval_mode(mode: str) -> None:
    """Update module-level mode read by all knowledge base FunctionTools."""
    global _current_mode
    if mode in _MODE_CONFIGS:
        _current_mode = mode


# ── Decision Retrieval -- module-level lookup context ──────────────────────
# Same module-global pattern as _current_mode above, for the identical
# reason (build_agent() caches one agent per mode across many queries, and
# FunctionTool.acall's sync_to_async executor thread doesn't propagate
# contextvars -- see "Per-query instrumentation" below). Set once per query
# by backend/app/query_logic.py's process_query(), via
# set_decision_lookup_context(), BEFORE calling into answer_fast_path()/
# answer_multi_doc()/run_query() -- never passed as an argument to any of
# those three. This is a deliberate, narrow exception to this module and
# direct_retriever.py otherwise remaining free of project-derived data: the
# value reaches ONLY _inject_decision_precedent_context() below (and its
# direct_retriever.py twin call sites), never retrieval, reranking, or the
# routing/synthesis-of-normative-content path -- see CLAUDE.md's "Decision
# Retrieval" section for the full boundary, and the permanent structural
# regression guard sitting alongside the older project-data inertness suite
# for the proof.
_current_decision_lookup_ctx: dict | None = None


def set_decision_lookup_context(tenant_id: str | None, ranking_context: dict | None) -> None:
    """tenant_id: the caller's RequestContext.tenant_id -- required for the
    lookup to run at all (None means "no tenant context available", e.g. a
    non-HTTP caller, and the injection becomes a no-op).

    ranking_context: the CURRENT query's own project attributes (client_id/
    ncc_building_classes/climate_zone/jurisdiction), already resolved by
    routers/query.py via get_project() -- this module never resolves or
    re-queries a project of its own. May be None (no project attached to
    this query) -- lookup and ranking still proceed, just with every
    candidate decision falling to the recency-only tier (see
    decision_retrieval_store._rank_key()'s own docstring)."""
    global _current_decision_lookup_ctx
    _current_decision_lookup_ctx = (
        {"tenant_id": tenant_id, "ranking_context": ranking_context}
        if tenant_id is not None
        else None
    )


# ── Per-query instrumentation ──────────────────────────────────────────────────
# Mirrors the _current_mode pattern above: a module-level collector for the
# single in-flight query, reset at the start of run_query(). FunctionTool.acall
# runs sync tool fns via loop.run_in_executor() (function_tool.py sync_to_async),
# which does not propagate contextvars or threading.local to the executor
# thread -- so a module global is the only channel that reaches search_fn /
# the calc tool wrappers from here.

_current_instrumentation: dict | None = None


def _new_instrumentation(model: str, model_key: str = "") -> dict:
    return {
        "retrieved_chunks": [],
        "context_nodes": [],
        "calculations": [],
        "tool_calls": [],
        "agent_iterations": 0,
        "model_synthesis": model,
        # models.py registry key for `model` above -- see QueryRecord's own
        # model_synthesis_key field docstring in utils/query_logger.py.
        "model_synthesis_key": model_key,
        "timings_ms": {"retrieval": 0.0, "agent_loop": None, "synthesis": None},
        "token_counts": {"input": None, "output": None, "cache_read": None, "cache_write": None},
        # Response animation (backed by real SSE stage events): an
        # append-only log of StageEvent-shaped dicts, populated live during
        # the ReAct loop by _instrument_tool()'s wrapped tool calls (which
        # run in run_query()'s worker thread) and drained by run_query()'s
        # own polling loop -- the same module-global-instrumentation
        # pattern already used for retrieved_chunks/tool_calls/calculations
        # above, chosen because build_agent() caches and reuses one agent
        # per mode across many queries, so a tool wrapper closure has no
        # way to reach any single query's own SSE plumbing directly.
        "stage_events": [],
        # Decision Retrieval -- keyed by decision id so a decision surfaced
        # across more than one ReAct tool call (each with its own set of
        # resolved clauses) is recorded once, not duplicated. Each value is
        # the full decision dict (question/decision/rationale/anchors/
        # project fields/created_at) plus "bucket" (synthesis/additional/
        # earlier_edition/needs_review) -- the first bucket a decision is
        # seen in wins; a decision's bucket is not expected to change within
        # one query. query_logic.py reads this via
        # get_decisions_surfaced_ids()/the full dict for query_log.jsonl's
        # decision_ids_surfaced field (Phase 1) and the "decisions" SSE
        # event (Phase 3).
        "decisions_surfaced": {},
        # Private bookkeeping (not part of the public instrumentation
        # contract read by query_log.jsonl/dual_logging.py) -- the
        # perf_counter() reference _record_stage() measures ts_ms against,
        # so every stage_events entry for a query shares one clock.
        "_stage_start_perf": time.perf_counter(),
    }


def get_query_instrumentation() -> dict | None:
    """Return the instrumentation collected during the most recent run_query() call.

    Call this once, immediately after fully draining the run_query() generator.
    """
    return _current_instrumentation


def reset_query_instrumentation(model: str, model_key: str = "") -> dict:
    """Start a fresh instrumentation collector for an in-flight query.

    run_query() calls this internally. The fast path (agent/direct_retriever.py
    answer_fast_path()) calls this directly, since it bypasses run_query() but
    still calls _record_retrieval() and needs get_query_instrumentation() to
    return a populated dict afterwards.
    """
    global _current_instrumentation
    _current_instrumentation = _new_instrumentation(model, model_key)
    return _current_instrumentation


def _record_context_nodes(nodes: list) -> None:
    """Record the exact, final chunk set used to build the LLM context for
    this query (or, for the agent route, one tool call within it) -- i.e.
    *after* rerank/table-injection/per-document-floor, not the raw retrieval
    hits _record_retrieval() sees.

    This is what backend/app/query_logic.py's "sources" SSE event (Prompt 29
    Phase 2) is built from, so it must match what the model actually saw
    (hard constraint #3) -- no surfacing unused search hits to the client as
    if they were cited. Deliberately a separate "context_nodes" key from
    "retrieved_chunks": that key's shape/semantics are untouched, so
    query_log.jsonl and everything that reads it (routing_report.py,
    error_analysis.py, etc.) is unaffected. is_normative/normative_uncertain
    are left as None when absent from a chunk's metadata (generic-pipeline
    chunks only ever get clause-level fields from a document-specific
    parser -- see rag/parsers/base.py) rather than defaulted, so the client
    can render "normativity unconfirmed" instead of guessing.
    """
    inst = _current_instrumentation
    if inst is None:
        return
    inst.setdefault("context_nodes", [])
    for n in nodes:
        node = getattr(n, "node", n)
        meta = getattr(node, "metadata", {}) or {}
        text = getattr(node, "text", "") or ""
        inst["context_nodes"].append({
            "chunk_id": getattr(node, "node_id", None),
            "document_id": meta.get("document_id") or meta.get("standard") or "",
            "clause_id": meta.get("clause_id") or "",
            "clause_title": meta.get("clause_title") or "",
            "section_title": meta.get("section_title") or "",
            "is_normative": meta.get("is_normative"),
            "normative_uncertain": meta.get("normative_uncertain"),
            "is_commentary": bool(meta.get("is_commentary", False)),
            "is_table": bool(meta.get("is_table", False)),
            "page_number": meta.get("page_number") or 0,
            "bbox": meta.get("bbox"),
            "score": getattr(n, "score", None),
            "text_snippet": text[:600],
        })


# ── Decision Retrieval -- firm-precedent context injection ─────────────────
# Same insertion shape as _inject_state_schedule_context() above: append a
# clearly-labelled block to an already-built context string, a fast no-op
# when nothing applies. Deliberately keyed on resolved clauses ONLY
# (document_id/clause_id pairs already sitting in `nodes`) -- no new
# retrieval, no corpus_gate involvement, no change to the retrieval/rerank
# pipeline itself. See backend/app/decision_retrieval_store.py for the
# lookup/ranking logic this wraps.

_DECISION_BLOCK_HEADER = (
    "[Firm Precedent -- informs, does not bind. These are the firm's own prior "
    "positions, not part of the corpus. Reference one only via its exact "
    "[decision:<id>] marker below, never by paraphrasing it as if it were a "
    "standard. Every normative requirement (\"must\", \"shall\", \"is required\") "
    "must still be supported by a normative clause citation above -- a decision "
    "citation alone is never sufficient support for a normative claim.]"
)


def _format_decision_block(decisions: list[dict]) -> str:
    parts = [_DECISION_BLOCK_HEADER]
    for d in decisions:
        parts.append(
            f"[decision:{d['id']}]\n"
            f"Question: {d['question']}\n"
            f"Firm position: {d['decision']}\n"
            f"Rationale: {d['rationale']}"
        )
    return "\n\n".join(parts)


def _resolved_clause_pairs_from_nodes(nodes: list) -> list[tuple[str, str]]:
    """Same document_id/clause_id derivation as _record_context_nodes() above
    -- deliberately not re-reading instrumentation["context_nodes"] (this
    runs once per tool call in the ReAct route, and re-deriving from the raw
    `nodes` list directly is simpler than diffing the accumulated
    instrumentation list). Deduped, empty clause_id/document_id pairs
    dropped."""
    seen: set[tuple[str, str]] = set()
    pairs: list[tuple[str, str]] = []
    for n in nodes:
        node = getattr(n, "node", n)
        meta = getattr(node, "metadata", {}) or {}
        document_id = meta.get("document_id") or meta.get("standard") or ""
        clause_id = meta.get("clause_id") or ""
        if not document_id or not clause_id:
            continue
        pair = (document_id, clause_id)
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)
    return pairs


def _record_decisions_surfaced(result) -> None:
    inst = _current_instrumentation
    if inst is None:
        return
    inst.setdefault("decisions_surfaced", {})
    for bucket_name, bucket in (
        ("synthesis", result.synthesis),
        ("additional", result.additional),
        ("earlier_edition", result.earlier_edition),
        ("needs_review", result.needs_review),
    ):
        for d in bucket:
            inst["decisions_surfaced"].setdefault(d["id"], {**d, "bucket": bucket_name})


def _inject_decision_precedent_context(nodes: list, main_context_str: str) -> tuple[str, str | None]:
    """Append a firm-precedent block to `main_context_str` when the query's
    resolved clauses match any of the tenant's own canonical, current-
    edition decisions.

    Returns (new_context_str, stage_outcome). stage_outcome is one of:
      - None -- a fast no-op: Decision Retrieval isn't engaged for this
        query (no tenant context) or there are no resolved clauses to key
        off. This is NOT a failure -- there was nothing to attempt, so
        direct_retriever.py's callers emit no "decision_lookup" stage event
        at all for this case (never a dangling/fabricated stage).
      - "completed" -- the lookup genuinely ran, whether or not any
        decisions matched.
      - "failed" -- the lookup raised. Logged LOUDLY to stderr (never
        silently swallowed) regardless of what the caller does with the
        returned outcome; `main_context_str` is always returned unchanged
        on failure -- this layer is additive and non-binding by
        construction, never a reason to fail the user's answer.

    direct_retriever.py's answer_fast_path()/answer_multi_doc() (both real
    generators with an existing yield point for this) turn a non-None
    outcome into a real StageEvent("decision_lookup", ...) pair.
    orchestrator.py's own search_fn() (NOT a generator -- a synchronous
    ReActAgent tool function) does not emit a separate stage event at all,
    by deliberate choice: folded into the surrounding tool call's own
    "retrieval" timing, the same precedent "reranking" already established
    for the identical reason (no separately observable boundary inside one
    synchronous tool call) -- see agent/stage_events.py's own comment.
    """
    ctx = _current_decision_lookup_ctx
    if ctx is None:
        return main_context_str, None

    pairs = _resolved_clause_pairs_from_nodes(nodes)
    if not pairs:
        return main_context_str, None

    try:
        from backend.app.decision_retrieval_store import lookup_canonical_decisions

        result = lookup_canonical_decisions(
            ctx["tenant_id"], pairs, ranking_context=ctx["ranking_context"], limit=3,
        )
    except Exception as exc:
        print(
            f"[decision_retrieval] lookup failed for tenant_id={ctx['tenant_id']!r} "
            f"({len(pairs)} resolved clause(s)): {exc}. Answer proceeds unaffected -- "
            f"this layer is additive and non-binding, never a reason to fail the query.",
            file=sys.stderr,
        )
        return main_context_str, "failed"

    _record_decisions_surfaced(result)

    if not result.synthesis:
        return main_context_str, "completed"

    return main_context_str + "\n\n---\n\n" + _format_decision_block(result.synthesis), "completed"


def _record_retrieval(nodes: list, elapsed_s: float, retriever_label: str = "automerge_fusion") -> None:
    """Record retrieved chunk metadata and accumulate retrieval timing."""
    inst = _current_instrumentation
    if inst is None:
        return
    for n in nodes:
        node = getattr(n, "node", n)
        meta = getattr(node, "metadata", {}) or {}
        src = meta.get("standard") or os.path.basename(meta.get("source_file", "")) or "unknown"
        inst["retrieved_chunks"].append({
            "chunk_id": getattr(node, "node_id", None),
            "source_doc": src,
            "score": n.score,
            "retriever": retriever_label,
        })
    inst["timings_ms"]["retrieval"] += elapsed_s * 1000


def _record_calculation(tool_name: str, inputs: dict, result: dict) -> None:
    """Record one calculator tool call's inputs and result dict (Prompt 29
    Phase 3) -- for the client's inline calculator card. The formatted
    string the calc tool adapter returns to the agent (agent/tools.py) is
    completely unchanged by this; it's a pure side-channel, called only
    from those adapters (never from the knowledge-base tools), right after
    each `calculate_*()` call and before the result is formatted to a
    string. Every calculator result dict already carries a `clause_ref` key
    by convention (see "Adding a New Calculator" in CLAUDE.md), so no
    additional citation bookkeeping is needed here.
    """
    inst = _current_instrumentation
    if inst is None:
        return
    inst.setdefault("calculations", [])
    inst["calculations"].append({
        "tool_name": tool_name,
        "inputs": inputs,
        "result": result,
    })


def _record_tool_call(tool_name: str, duration_ms: float) -> None:
    inst = _current_instrumentation
    if inst is None:
        return
    inst["tool_calls"].append({"tool_name": tool_name, "duration_ms": round(duration_ms, 1)})


# Response animation (backed by real SSE stage events). Knowledge-base tool
# names all end in this suffix (see make_knowledge_tool() below) -- used to
# classify a wrapped tool call as "retrieval" vs "calculation" without
# hardcoding the three knowledge-tool names or all ten calc-tool names
# separately. Any tool NOT ending in this suffix is, today, one of
# ALL_CALC_TOOLS (agent/tools.py) -- there is no third category of agent
# tool as of this prompt.
_KNOWLEDGE_TOOL_SUFFIX = "_knowledge_base"


def _record_stage(stage: str, transition: str) -> None:
    """Append one StageEvent-shaped dict to the in-flight query's
    instrumentation. Called from _instrument_tool()'s wrapped tool
    invocations (running inside run_query()'s worker thread) -- run_query()
    itself polls stage_events and yields StageEvent objects interleaved
    with tokens; see that function's drain loop.

    A module-global write from a background thread, same as
    _record_tool_call()/_record_retrieval() above -- list.append() is
    atomic under the GIL, and _current_instrumentation is reset fresh at
    the start of every run_query() call, so there is no cross-query
    leakage to guard against here either.
    """
    inst = _current_instrumentation
    if inst is None:
        return
    ts_ms = (time.perf_counter() - inst["_stage_start_perf"]) * 1000
    # Constructing StageEvent here (not just appending a raw dict) means an
    # unrecognised stage/transition raises immediately, in the thread that
    # produced it, per Phase 1's fail-loud requirement -- never silently
    # queued for a later consumer to discover.
    from agent.stage_events import StageEvent  # local import: avoids a module-load-time cycle risk

    event = StageEvent(stage, transition, ts_ms)
    inst["stage_events"].append({"stage": event.stage, "transition": event.transition, "ts_ms": event.ts_ms})


def _accumulate_token_usage(raw: object) -> None:
    """Best-effort extraction of token/cache usage from an AgentStream.raw dict.

    `raw` is dict(r) of an Anthropic SSE event (see llms/anthropic/base.py
    stream_chat). The LlamaIndex Anthropic wrapper consumes message_start
    internally (to seed input_tokens) but only ever yields a chat response
    -- and therefore raw=dict(r) -- for message_delta. That event's usage
    object carries input_tokens, output_tokens, cache_read_input_tokens and
    cache_creation_input_tokens for the call that just finished. Accumulated
    across every LLM call in the query. Never raises.
    """
    inst = _current_instrumentation
    if inst is None or not isinstance(raw, dict):
        return
    try:
        if raw.get("type") != "message_delta":
            return
        usage = raw.get("usage")
        if usage is None:
            return
        token_counts = inst["token_counts"]
        for field, key in (
            ("input_tokens", "input"),
            ("output_tokens", "output"),
            ("cache_read_input_tokens", "cache_read"),
            ("cache_creation_input_tokens", "cache_write"),
        ):
            value = getattr(usage, field, None)
            if value is not None:
                token_counts[key] = (token_counts.get(key) or 0) + value
    except Exception:
        pass


# ── Part A — FAISS mmap loading ────────────────────────────────────────────────

def _load_index_faiss_mmap(index_dir: str, faiss_path: str, id_map_path: str):
    """Load a FAISS IVF-PQ index with memory-mapping.

    Memory-mapping means the OS pages in only the cells accessed at query time,
    so startup is near-instant regardless of index size.

    Args:
        index_dir:   LlamaIndex persist directory (contains docstore.json, etc.)
        faiss_path:  Path to faiss.index binary.
        id_map_path: Path to faiss_id_map.json (str(faiss_int_id) → node_id).

    Returns:
        VectorStoreIndex backed by the mmap'd FAISS index.
    """
    import faiss as _faiss
    from llama_index.core import StorageContext, load_index_from_storage
    from llama_index.vector_stores.faiss import FaissVectorStore

    # Memory-map: zero copy, pages loaded on access
    raw_index = _faiss.read_index(faiss_path, _faiss.IO_FLAG_MMAP)
    raw_index.nprobe = 16

    with open(id_map_path, encoding="utf-8") as f:
        id_map: dict = json.load(f)

    faiss_store = FaissVectorStore(faiss_index=raw_index)
    # Restore the int-ID → string-node-ID mapping used by the store's query path
    faiss_store._faiss_id_to_doc_id = {int(k): v for k, v in id_map.items()}

    # Provide the FaissVectorStore explicitly so StorageContext does NOT read
    # default__vector_store.json (the 115 MB JSON file we're replacing).
    storage_ctx = StorageContext.from_defaults(
        vector_store=faiss_store,
        persist_dir=index_dir,
    )
    return load_index_from_storage(storage_ctx)


# ── Index loading ──────────────────────────────────────────────────────────────

def _load_indexes_with_faiss_fallback() -> dict:
    """Load all indexes. Prefers FAISS mmap when available, else SimpleVectorStore JSON."""
    result: dict = {}
    for category, (docs_dir, index_dir) in CATEGORIES.items():
        faiss_path = os.path.join(index_dir, "faiss.index")
        id_map_path = os.path.join(index_dir, "faiss_id_map.json")

        if os.path.exists(faiss_path) and os.path.exists(id_map_path):
            try:
                result[category] = _load_index_faiss_mmap(index_dir, faiss_path, id_map_path)
                print(f"  [{category}] Loaded via FAISS mmap (fast path)")
                continue
            except Exception as exc:
                print(f"  [{category}] FAISS load failed ({exc}), falling back to JSON")

        # Standard path: loads from SimpleVectorStore JSON
        result[category] = build_or_load_index(docs_dir, index_dir)

    loaded = [k for k, v in result.items() if v is not None]
    empty  = [k for k, v in result.items() if v is None]
    if loaded:
        print(f"Indexes ready: {', '.join(loaded)}")
    if empty:
        print(f"No documents yet for: {', '.join(empty)}")
    return result


if _HAS_STREAMLIT:
    @st.cache_resource
    def _cached_load_indexes() -> dict:
        """Load all three indexes once per Streamlit server process.

        Tries FAISS mmap (fast, ~1s) first; falls back to SimpleVectorStore JSON
        (~45s) when scripts/rebuild_indexes.py has not been run yet.
        """
        return _load_indexes_with_faiss_fallback()
else:
    _cached_load_indexes = _load_indexes_with_faiss_fallback  # type: ignore[assignment]


# ── Part C — Cross-encoder reranker ───────────────────────────────────────────

_reranker_instance = None
_reranker_lock = threading.Lock()


def _get_reranker():
    """Return a shared CrossEncoder instance, loading it lazily on first call."""
    global _reranker_instance
    if _reranker_instance is None:
        with _reranker_lock:
            if _reranker_instance is None:
                try:
                    from sentence_transformers import CrossEncoder
                    _reranker_instance = CrossEncoder(
                        "cross-encoder/ms-marco-MiniLM-L-6-v2"
                    )
                    print("Reranker loaded: cross-encoder/ms-marco-MiniLM-L-6-v2")
                except (ImportError, Exception) as exc:
                    _LOG.warning(
                        "Cross-encoder reranker unavailable — sentence-transformers "
                        "CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2') failed to "
                        "load (%s: %s). _rerank() will fall back to plain truncation on "
                        "BOTH the ReAct agent path and the fast path.",
                        type(exc).__name__, exc,
                    )
                    _reranker_instance = None  # stays None; fallback handles it
    return _reranker_instance


def _rerank(query: str, nodes: list, keep_top_n: int = 4) -> list:
    """Re-score retrieved nodes with a cross-encoder; return top N.

    Falls back to simple truncation if sentence-transformers is not installed
    or the reranker fails. Never raises.
    """
    if not nodes:
        return nodes

    reranker = _get_reranker()
    if reranker is None:
        return nodes[:keep_top_n]

    try:
        pairs = [(query, n.node.get_content()) for n in nodes]
        scores = reranker.predict(pairs)
        for node, score in zip(nodes, scores):
            node.score = float(score)
        return sorted(nodes, key=lambda n: n.score or 0.0, reverse=True)[:keep_top_n]
    except Exception as exc:
        _LOG.warning("Cross-encoder reranking call failed (%s) — using truncation", exc)
        return nodes[:keep_top_n]


# ── State schedule injection ───────────────────────────────────────────────────

def _inject_state_schedule_context(
    query: str,
    main_body_nodes: list,
    main_context_str: str,
) -> str:
    """Append relevant NCC state schedule context to the main body context string.

    Three outcomes:
      - State detected + NCC clauses retrieved + matching state variations exist:
          appends the state-specific variation text, clearly labelled.
      - No state detected + NCC clauses retrieved + variations exist:
          appends a one-line notice listing which clauses have state amendments.
      - Non-NCC content or no variations found:
          returns main_context_str unchanged.

    Runs on every standards_knowledge_base tool call; is a fast no-op for
    non-NCC queries (is_ncc_query returns False immediately).
    """
    from llama_index.core.schema import NodeWithScore

    # Extract clause IDs from the retrieved main-body nodes
    retrieved_clause_ids: list[str] = []
    for node in main_body_nodes:
        raw = getattr(node, "node", node)
        meta = getattr(raw, "metadata", {})
        cid = meta.get("clause_id", "")
        if cid:
            retrieved_clause_ids.append(cid)

    # Fast exit: not an NCC query (e.g. AS 1668.2 or design guide content)
    if not is_ncc_query(retrieved_clause_ids):
        return main_context_str

    state = detect_state(query)

    # All NCC nodes from the custom cache; filter to state schedule only
    ncc_nodes = _custom_node_cache.get("NCC 2022 Volume One", [])
    state_schedule_nodes = [
        n for n in ncc_nodes
        if getattr(n, "metadata", {}).get("is_state_schedule", False)
    ]

    def _clause_matches(base: str) -> bool:
        """Return True if `base` is relevant to at least one retrieved clause."""
        if not base:
            return False
        return any(
            base in cid or cid.startswith(base[:4])
            for cid in retrieved_clause_ids
        )

    if state:
        # Collect state variations that match retrieved clauses
        matching: list = []
        for node in state_schedule_nodes:
            meta = getattr(node, "metadata", {})
            if meta.get("state") != state:
                continue
            if _clause_matches(meta.get("modifies_clause", "")):
                matching.append(node)

        if matching:
            state_name = _STATE_NAMES.get(state, state)
            # Wrap TextNode objects as NodeWithScore for _build_context_string
            matching_nws = [NodeWithScore(node=n, score=0.9) for n in matching]
            state_context = _build_context_string(matching_nws, char_budget=8000)
            state_header = (
                f"[{state_name} ({state}) State Schedule Variations]\n"
                f"The following clauses are modified for {state_name}. "
                f"These variations apply instead of the main body provisions "
                f"above for projects in {state_name}.\n"
            )
            return main_context_str + "\n\n---\n\n" + state_header + state_context

    else:
        # No state detected — list which retrieved clauses have state amendments
        varying_clauses: set[str] = set()
        for node in state_schedule_nodes:
            meta = getattr(node, "metadata", {})
            base = meta.get("modifies_clause", "")
            if _clause_matches(base):
                varying_clauses.add(base)

        if varying_clauses:
            clause_list = ", ".join(sorted(varying_clauses))
            notice = (
                "\n\n---\n\n"
                "[State and Territory Variations]\n"
                f"State or territory-specific variations exist for: {clause_list}. "
                "Mention your state or territory in your query "
                "(e.g. 'in Queensland' or 'NSW project') to receive "
                "jurisdiction-specific requirements."
            )
            return main_context_str + notice

    return main_context_str


# ── Knowledge base tool definitions ───────────────────────────────────────────

_KB_TOOL_METADATA: dict[str, ToolMetadata] = {
    "standards": ToolMetadata(
        name="standards_knowledge_base",
        description=(
            "Search NCC Volumes 1 and 3, AS 3500 series, AS 1668 series, AS/NZS 3666.1 "
            "and other Australian/NZ standards for compliance requirements, clause numbers, "
            "DTS provisions, and deemed-to-satisfy criteria. "
            "Use this tool for any question of the form 'is this allowed', "
            "'what does the standard say', 'what is the minimum requirement', "
            "'which clause covers', or 'does this comply with'."
        ),
    ),
    "design_guides": ToolMetadata(
        name="design_guides_knowledge_base",
        description=(
            "Search AIRAH DA manuals (DA09, DA17, DA19, DA20), CIBSE Guides (A, B, C, F, G, H), "
            "and BSRIA design guides for engineering methodology, sizing rules of thumb, "
            "best-practice design approaches, and performance benchmarks. "
            "Use this tool for 'how should I design', 'what is the recommended approach', "
            "'what rule of thumb applies', or 'what does CIBSE / AIRAH recommend' questions."
        ),
    ),
    "firm_knowledge": ToolMetadata(
        name="firm_knowledge_base",
        description=(
            "Search firm-specific rules of thumb, lessons learned from past projects, "
            "preferred equipment configurations, and internal design standards. "
            "Use this tool when the question involves preferred practice, firm defaults, "
            "past project experience, or internal quality requirements."
        ),
    ),
}


def make_knowledge_tool(
    index,
    index_dir: str,
    tool_name: str,
    description: str,
) -> FunctionTool:
    """Create a FunctionTool that resolves its retrieval pipeline at call time.

    For standard/detailed modes: retrieves → reranks → returns raw context.
    This skips the internal LLM synthesis call inside the query engine (~5-15s
    per tool call for Sonnet), letting the ReActAgent synthesize from raw chunks.

    For concise mode: falls through to the full query engine's own internal
    synthesis (not normally reached — concise mode uses _run_concise_direct,
    bypassing the agent and this tool entirely; kept for completeness/direct
    testing only).

    Model-registry note: get_or_build_query_engine()'s RetrieverQueryEngine is
    built WITHOUT an explicit llm= — its internal synthesis call (only reached
    below, never on the retrieve+rerank path above) implicitly reads
    LlamaIndex's global Settings.llm, which is permanently pinned to
    ModelRole.HYDE (see rag/indexer.py) for the whole process lifetime. That
    is fine for concise mode, since ModelRole.HYDE and concise's own
    ModelRole.REACT_SYNTHESIS both default to the same model today — but it
    is NOT the mode-resolved ReActAgent model, so this path must never be
    reached as a silent standard/detailed fallback: a detailed-mode
    ModelRole.REACT_SYNTHESIS override (e.g. opus-5 via Phase 5's env
    mechanism) would otherwise have one tool call in the middle of an agent
    run silently synthesize on the unrelated, un-overridden HyDE model
    instead. Standard/detailed therefore surface a retrieval error instead of
    falling through to engine.query() below.
    """
    def search_fn(query: str) -> str:
        engine = get_or_build_query_engine(index, index_dir, mode=_current_mode)
        if engine is None:
            return "Knowledge base not available."

        # Standard / detailed: retrieve → rerank → raw context (no tool-internal LLM call)
        if _current_mode in ("standard", "detailed"):
            try:
                retriever = getattr(engine, "_retriever", None)
                if retriever is None:
                    retriever = getattr(engine, "retriever", None)
                if retriever is not None:
                    _t0 = time.perf_counter()
                    nodes = retriever.retrieve(query)
                    nodes = _rerank(query, nodes, keep_top_n=4)
                    _record_retrieval(nodes, time.perf_counter() - _t0, retriever_label="automerge_fusion")
                    _record_context_nodes(nodes)

                    context_parts = []
                    for n in nodes:
                        std  = n.node.metadata.get("standard", "")
                        src  = n.node.metadata.get("source_file", "unknown")
                        pg   = n.node.metadata.get("page_number", "")
                        ref  = std or os.path.basename(src) or "unknown"
                        pg_s = f" p.{pg}" if pg else ""
                        context_parts.append(
                            f"[{ref}{pg_s}]\n{n.node.get_content()}"
                        )

                    if context_parts:
                        main_context = (
                            STANDARD_SYNTHESIS_PREFIX
                            + "\n\n---\n\n".join(context_parts)
                        )
                        main_context = _inject_state_schedule_context(
                            query=query,
                            main_body_nodes=nodes,
                            main_context_str=main_context,
                        )
                        # Outcome deliberately discarded here -- no separate
                        # stage event for the ReAct route, see this
                        # function's own docstring.
                        main_context, _decision_stage_outcome = _inject_decision_precedent_context(
                            nodes=nodes,
                            main_context_str=main_context,
                        )
                        return main_context
                    return "No relevant clauses found in this knowledge base."
            except Exception as exc:
                # Do NOT fall through to engine.query() below -- that path
                # implicitly synthesizes on Settings.llm (the HyDE model),
                # not the mode-resolved ReActAgent model. See this
                # function's own docstring "Model-registry note" above.
                print(f"  Rerank path failed ({exc}) — reporting retrieval error, not falling back to engine.query()")
                return f"Retrieval error: {exc}"

        # Concise only (not normally reached — see docstring above): full
        # synthesised query, using Settings.llm/ModelRole.HYDE. Deliberately
        # the one place in this codebase where that is acceptable.
        try:
            result = engine.query(query)
            return str(result)
        except Exception as exc:
            return f"Retrieval error: {exc}"

    search_fn.__name__ = tool_name
    search_fn.__doc__ = description

    return FunctionTool.from_defaults(
        fn=search_fn,
        name=tool_name,
        description=description,
    )


def _instrument_tool(tool: FunctionTool) -> FunctionTool:
    """Wrap a tool's fn/async_fn to record {tool_name, duration_ms} via _record_tool_call.

    Applied to every agent tool (knowledge bases + calculators) in build_agent()
    so agent_iterations / tool_calls reflect every tool invocation regardless
    of which path the ReAct loop calls it through.
    """
    name = tool.metadata.get_name()
    orig_fn = tool.fn
    orig_async_fn = tool.async_fn
    # Response animation: which stage this tool's calls represent. Derived
    # from the existing knowledge-base tool naming convention, not a new
    # per-tool annotation -- see _KNOWLEDGE_TOOL_SUFFIX's own comment.
    stage = "retrieval" if name.endswith(_KNOWLEDGE_TOOL_SUFFIX) else "calculation"

    def timed_fn(*args, **kwargs):
        t0 = time.perf_counter()
        _record_stage(stage, "started")
        try:
            return orig_fn(*args, **kwargs)
        finally:
            _record_tool_call(name, (time.perf_counter() - t0) * 1000)
            _record_stage(stage, "completed")

    async def timed_async_fn(*args, **kwargs):
        t0 = time.perf_counter()
        _record_stage(stage, "started")
        try:
            return await orig_async_fn(*args, **kwargs)
        finally:
            _record_tool_call(name, (time.perf_counter() - t0) * 1000)
            _record_stage(stage, "completed")

    tool._fn = timed_fn
    tool._async_fn = timed_async_fn
    return tool


# ── Parallel retrieval (async) ─────────────────────────────────────────────────

async def _retrieve_parallel(
    query: str,
    indexes: dict,
    top_k: int,
    similarity_cutoff: float,
) -> dict[str, list]:
    """Query all loaded indexes concurrently via asyncio.gather.

    Uses AutoMergingRetriever so that table header + data rows are reassembled
    into their parent clause context before filtering.
    """
    async def _query_one(key: str, index) -> tuple[str, list]:
        from llama_index.core.retrievers import AutoMergingRetriever
        base_retriever = index.as_retriever(similarity_top_k=top_k)
        retriever = AutoMergingRetriever(
            base_retriever, index.storage_context, verbose=False
        )
        nodes = await asyncio.to_thread(retriever.retrieve, query)
        # score is None on merged parent nodes — keep them unconditionally
        filtered = [n for n in nodes if n.score is None or n.score >= similarity_cutoff]
        return key, filtered

    tasks = [_query_one(k, v) for k, v in indexes.items() if v is not None]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    return {key: nodes for key, nodes in results if not isinstance(nodes, Exception)}


# ── Part B — Sync parallel retrieval ──────────────────────────────────────────

def _retrieve_parallel_sync(
    query: str,
    indexes: dict,
    top_k: int,
    similarity_cutoff: float,
) -> dict[str, list]:
    """Parallel retrieval using ThreadPoolExecutor (safe in sync generator context).

    Uses AutoMergingRetriever so that table header + data rows are reassembled
    into their parent clause context before filtering.
    """
    def _query_one(args: tuple) -> tuple[str, list]:
        category, index = args
        if index is None:
            return category, []
        try:
            from llama_index.core.retrievers import AutoMergingRetriever
            base_retriever = index.as_retriever(similarity_top_k=top_k)
            retriever = AutoMergingRetriever(
                base_retriever, index.storage_context, verbose=False
            )
            nodes = retriever.retrieve(query)
            # score is None on merged parent nodes — keep them unconditionally
            return category, [
                n for n in nodes
                if n.score is None or n.score >= similarity_cutoff
            ]
        except Exception:
            return category, []

    with concurrent.futures.ThreadPoolExecutor() as executor:
        futures = {
            executor.submit(_query_one, (k, v)): k
            for k, v in indexes.items()
        }
        results = {}
        for future in concurrent.futures.as_completed(futures):
            category, nodes = future.result()
            results[category] = nodes

    return results


# ── Part B — Anthropic client (Part D: with streaming timeout) ────────────────

if _HAS_STREAMLIT:
    @st.cache_resource
    def _get_anthropic_client():
        """Cached Anthropic client with per-stream read timeout."""
        import anthropic as _ant
        return _ant.Anthropic(
            api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            timeout=_ant.Timeout(
                connect=5.0,
                read=10.0,   # max seconds between tokens (not total response time)
                write=5.0,
                pool=5.0,
            ),
        )
else:
    def _get_anthropic_client():
        import anthropic as _ant
        return _ant.Anthropic(
            api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            timeout=_ant.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0),
        )


# ── Context builder (P16 — table-aware) ───────────────────────────────────────

_TABLE_RE = re.compile(r"\bTable\s+\d+|\bFigure\s+\d+")


def _build_context_string(nodes: list, char_budget: int = 4000) -> str:
    """Build context string from retrieved (and auto-merged) nodes.

    Labels table-containing chunks explicitly so Haiku knows it has a full
    table versus a partial prose excerpt.

    Args:
        nodes:       NodeWithScore list sorted by score descending.
        char_budget: Maximum characters of node text to include in total.
    """
    parts: list[str] = []
    remaining = char_budget

    for node in nodes:
        text      = node.node.get_content()
        std       = (node.node.metadata.get("standard", "")
                     or node.node.metadata.get("document_id", ""))
        src       = node.node.metadata.get("source_file", "unknown")
        pg        = node.node.metadata.get("page_number", "")
        clause_id = node.node.metadata.get("clause_id", "")
        score     = node.score

        ref       = std or os.path.basename(src) or "unknown"
        clause_s  = f" Cl. {clause_id}" if clause_id else ""
        pg_s      = f" p.{pg}" if pg else ""
        score_s   = f"{score:.2f}" if score is not None else "merged"

        # Detect tabular content: Table N heading, pipe columns, or dense tabs
        is_table = bool(
            _TABLE_RE.search(text)
            or text.count("|") > 3
            or text.count("\t") > 5
        )
        content_type = "Table excerpt" if is_table else "Clause excerpt"

        if len(text) > remaining:
            text = text[:remaining] + " [truncated]"
            remaining = 0
        else:
            remaining -= len(text)

        label = f"[{ref}{clause_s}{pg_s} — {content_type} (score={score_s})]"
        parts.append(f"{label}\n{text}")

        if remaining <= 0:
            break

    return "\n\n---\n\n".join(parts) if parts else "No relevant clauses retrieved."


# ── Retrieval miss detection (P16) ─────────────────────────────────────────────

MISS_PATTERNS = re.compile(
    r"excerpts provided are insufficient"
    r"|do not contain"
    r"|cannot answer"
    r"|not enough information"
    r"|excerpts do not"
    r"|not found in the",
    re.IGNORECASE,
)


def _log_retrieval_miss(query: str, nodes: list) -> None:
    """Log queries where retrieved context was insufficient for an answer.

    Writes to logs/retrieval_misses.log. Helps identify which queries need
    better index coverage without surfacing anything to the user.
    """
    try:
        os.makedirs("logs", exist_ok=True)
        with open("logs/retrieval_misses.log", "a", encoding="utf-8") as f:
            f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}]\n")
            f.write(f"Query: {query}\n")
            f.write(f"Chunks retrieved: {len(nodes)}\n")
            for i, n in enumerate(nodes):
                src    = n.node.metadata.get("standard", n.node.metadata.get("source_file", "?"))
                pg     = n.node.metadata.get("page_number", "?")
                score  = n.score
                score_s = f"{score:.3f}" if score is not None else "merged"
                f.write(f"  [{i}] score={score_s}  {src} p.{pg}\n")
                f.write(f"       {n.node.get_content()[:120].strip()}\n")
    except OSError:
        pass


# ── Part B — Concise direct path ───────────────────────────────────────────────

def _run_concise_direct(
    query: str,
    history: list[dict],
    client,
    nodes_out: list | None = None,
) -> Generator["str | StageEvent", None, None]:
    """Concise fast path: AutoMergingRetriever → single streaming Haiku call.

    Bypasses the ReActAgent entirely. Uses AutoMergingRetriever so table headers
    and data rows are reassembled before the context is sent to Haiku.

    Args:
        query:     Clean user question (no injected instructions).
        history:   Trimmed + cleaned message history.
        client:    Cached anthropic.Anthropic instance.
        nodes_out: Optional mutable list; populated with all retrieved nodes so
                   the caller can inspect them for miss logging.
    """
    from agent.stage_events import StageEvent

    cfg = CONCISE_CONFIG

    # Parallel retrieval through AutoMergingRetriever across all loaded indexes
    indexes = _cached_load_indexes()
    _t0 = time.perf_counter()
    yield StageEvent("retrieval", "started", (time.perf_counter() - _t0) * 1000)
    raw_results = _retrieve_parallel_sync(
        query, indexes, cfg["top_k"], cfg["similarity_cutoff"]
    )
    yield StageEvent("retrieval", "completed", (time.perf_counter() - _t0) * 1000)

    # Flatten and sort — merged parent nodes (score=None) sort last
    all_nodes: list = []
    for nodes in raw_results.values():
        all_nodes.extend(nodes)
    all_nodes.sort(key=lambda n: n.score if n.score is not None else -1.0, reverse=True)
    _record_retrieval(all_nodes, time.perf_counter() - _t0, retriever_label="automerge_fusion")

    # Expose nodes to caller for miss logging
    if nodes_out is not None:
        nodes_out.extend(all_nodes)

    context_str = _build_context_string(all_nodes, char_budget=4000)

    messages = [
        *history,
        {
            "role": "user",
            "content": f"Clause excerpts:\n\n{context_str}\n\nQuestion: {query}",
        },
    ]

    # Single streaming Haiku call — tokens yield immediately
    # _run_concise_direct() is only ever called for mode="concise" (see
    # run_query()'s own Part B branch) -- ModelRole.REACT_SYNTHESIS's
    # concise-mode entry is haiku-4-5, matching CONCISE_CONFIG's own
    # (now-removed) hardcoded model literal exactly.
    yield StageEvent("synthesis", "started", (time.perf_counter() - _t0) * 1000)
    with client.messages.stream(
        model=resolve_model(ModelRole.REACT_SYNTHESIS, "concise"),
        max_tokens=cfg["max_tokens"],
        system=CONCISE_SYSTEM_PROMPT,
        messages=messages,
    ) as stream:
        for text in stream.text_stream:
            yield text
        yield StageEvent("synthesis", "completed", (time.perf_counter() - _t0) * 1000)

        try:
            usage = stream.get_final_message().usage
            inst = _current_instrumentation
            if inst is not None and usage is not None:
                tc = inst["token_counts"]
                tc["input"] = (tc.get("input") or 0) + (usage.input_tokens or 0)
                tc["output"] = (tc.get("output") or 0) + (usage.output_tokens or 0)
                tc["cache_read"] = (tc.get("cache_read") or 0) + (usage.cache_read_input_tokens or 0)
                tc["cache_write"] = (tc.get("cache_write") or 0) + (usage.cache_creation_input_tokens or 0)
        except Exception:
            pass


# ── Timeout logging ────────────────────────────────────────────────────────────

def _log_timeout(query: str, mode: str, elapsed: float) -> None:
    try:
        with open("logs/timeout.log", "a", encoding="utf-8") as f:
            f.write(
                f"{time.strftime('%Y-%m-%dT%H:%M:%S')} | mode={mode} | "
                f"elapsed={elapsed:.1f}s | query={query[:120]}\n"
            )
    except OSError:
        pass


# ── Agent build ────────────────────────────────────────────────────────────────

def build_agent(mode: str = "standard") -> ReActAgent:
    """Build and return the Meridian ReActAgent for the given mode.

    Caches in _cached_agents[mode]. Index loading is fast if FAISS is present.
    """
    global _cached_agents
    if mode in _cached_agents:
        return _cached_agents[mode]

    # Direct indexing, not .get(mode, STANDARD_CONFIG) -- an unrecognised
    # mode must raise here, not silently resolve as "standard" before
    # resolve_model() below ever sees it (that .get() fallback used to
    # defeat resolve_model()'s own fail-loud guarantee at the one call site
    # feeding it a mode value).
    cfg = _MODE_CONFIGS[mode]
    model_id = resolve_model(ModelRole.REACT_SYNTHESIS, mode)

    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise EnvironmentError(
            "ANTHROPIC_API_KEY is not set. "
            "Add it to your .env file and restart the application."
        )

    try:
        indexes = _cached_load_indexes()
        tools: list = []

        for category, index in indexes.items():
            if index is None:
                warnings.warn(
                    f"No documents indexed for '{category}'. "
                    f"The '{_KB_TOOL_METADATA[category].name}' tool will not be available.",
                    stacklevel=2,
                )
                continue
            meta = _KB_TOOL_METADATA[category]
            index_dir = CATEGORIES[category][1]
            tools.append(
                make_knowledge_tool(
                    index=index,
                    index_dir=index_dir,
                    tool_name=meta.name,
                    description=meta.description,
                )
            )

        tools.extend(ALL_CALC_TOOLS)
        tools = [_instrument_tool(t) for t in tools]

        if not tools:
            warnings.warn("No tools available — agent answers from base training only.", stacklevel=2)

        llm = Anthropic(
            model=model_id,
            api_key=api_key,
            max_tokens=cfg["max_tokens"],
        )

        # LlamaIndex 0.14: ReActAgent is a Workflow-based agent.
        # max_iterations is passed to run(), not the constructor.
        # timeout is the Workflow-level safety net (raises WorkflowTimeoutError).
        agent = ReActAgent(
            tools=tools,
            llm=llm,
            system_prompt=SYSTEM_PROMPT,
            verbose=True,
            streaming=True,
            early_stopping_method="generate",
            timeout=cfg["agent_budget_s"],
        )

        _cached_agents[mode] = agent
        print(
            f"Agent [{mode}] built: model={model_id} "
            f"agent_budget_s={cfg['agent_budget_s']}s max_tokens={cfg['max_tokens']}"
        )
        return agent

    except EnvironmentError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Failed to build Meridian agent [{mode}]: {exc}") from exc


# ── Warm-up ────────────────────────────────────────────────────────────────────

def warm_up() -> None:
    """Pre-populate resource cache on process startup.

    Called from both backend/app/main.py's FastAPI lifespan() and
    streamlit_app/pages/01_Standards_Specialist.py's own startup path -- the
    one shared process-startup hook both surfaces already have, which is why
    models.py's announce_resolved_models() (Phase 5: log the fully resolved
    (mode, role) -> model ID table, including any active env overrides) is
    called from here rather than needing a second call site per surface.
    Model config VALIDATION already happened earlier and unconditionally, at
    models.py's own import time (transitively, via this module's `from
    models import ...` at the top) -- this call is for the log line only.

    Triggers index loading (fast if FAISS present, else standard JSON).
    Builds the standard-mode agent in a background daemon thread.
    """
    announce_resolved_models()
    _cached_load_indexes()

    def _build_standard() -> None:
        try:
            build_agent("standard")
        except Exception as exc:
            print(f"  warm_up: standard agent build failed: {exc}")

    thread = threading.Thread(target=_build_standard, daemon=True)
    thread.start()
    print("warm_up: index cache populated; standard agent building in background.")


# ── run_query ──────────────────────────────────────────────────────────────────

def run_query(
    full_query: str,
    mode: str = "standard",
    clean_query: str = "",
    history: list[dict] | None = None,
) -> Generator["str | StageEvent", None, None]:
    """Yield response tokens, interleaved with StageEvent objects at real
    retrieval/reranking/calculation/synthesis transitions (response
    animation prompt) -- callers must isinstance()-check before treating a
    yielded item as text. Concise mode's own retrieval/synthesis boundaries
    are instrumented directly in _run_concise_direct() and passed through
    here untouched; the ReAct path's retrieval/calculation stage events are
    recorded by _instrument_tool()'s wrapped tool calls (running in the
    worker thread below) into the shared per-query instrumentation, and
    drained by this function's own polling loop alongside token_queue --
    see that loop for why (build_agent() caches one agent per mode across
    many queries, so a tool wrapper has no per-query queue to push into
    directly).

    Routing:
      concise  → _run_concise_direct() (Part B — bypasses ReAct, ~3-5s)
      standard → ReActAgent with reranking knowledge tools (Part C, ~8-15s)
      detailed → ReActAgent full depth (~20-30s)

    Args:
        full_query:  Assembled query (context + mode instruction + history string).
                     Used verbatim for standard/detailed agent calls.
        mode:        "concise", "standard", or "detailed".
        clean_query: Raw user question (no injected text). Used as cache key
                     and as the query for the concise direct path.
        history:     Message history list[{"role", "content"}]. Used by the
                     concise direct path for conversation context.
    """
    global _current_instrumentation

    cache_key_query = clean_query or full_query
    # Direct indexing -- see build_agent()'s identical comment for why the
    # old .get(mode, STANDARD_CONFIG) fallback was removed.
    cfg = _MODE_CONFIGS[mode]
    react_model_id = resolve_model(ModelRole.REACT_SYNTHESIS, mode)
    react_model_key = resolve_model_key(ModelRole.REACT_SYNTHESIS, mode)
    _current_instrumentation = _new_instrumentation(react_model_id, react_model_key)

    # ── Cache hit ──────────────────────────────────────────────────────────────
    # react_model_id doubles as the cache-key model for every branch below
    # (concise direct, and the ReAct agent path) -- both resolve
    # ModelRole.REACT_SYNTHESIS for this exact mode, computed once above.
    cached = _get_cached(cache_key_query, mode, react_model_id)
    if cached is not None:
        yield cached
        return

    # ── Part B: Concise direct path ────────────────────────────────────────────
    if mode == "concise":
        clean = clean_query or full_query
        trimmed = _clean_history(_trim_history(history or []))
        full_response = ""
        retrieved_nodes: list = []   # populated by _run_concise_direct for miss logging
        start = time.time()
        timed_out = False

        try:
            from agent.stage_events import StageEvent

            client = _get_anthropic_client()
            for token in _run_concise_direct(clean, trimmed, client, nodes_out=retrieved_nodes):
                if isinstance(token, StageEvent):
                    # Pass through untouched -- not response text, must not
                    # be accumulated into full_response or counted toward
                    # the timeout deadline's "no progress" case below.
                    yield token
                    continue
                full_response += token
                yield token
                if time.time() - start > cfg["drain_deadline_s"]:
                    timed_out = True
                    yield "\n\n⚠ Response timed out. Try rephrasing or switching to Standard mode."
                    break
        except Exception as exc:
            yield f"Error (concise path): {exc}"
            return

        if timed_out:
            _log_timeout(clean, "concise", time.time() - start)
            return

        # Detect retrieval misses — don't cache, log for index quality review
        if full_response and MISS_PATTERNS.search(full_response):
            _log_retrieval_miss(clean, retrieved_nodes)
            return   # not cached: a miss today may succeed after re-indexing

        if full_response:
            _set_cached(cache_key_query, "concise", react_model_id, full_response)
        return

    # ── Standard / Detailed: ReActAgent path ──────────────────────────────────
    set_retrieval_mode(mode)

    try:
        agent = build_agent(mode)
    except Exception as exc:
        yield f"Agent initialisation failed: {exc}"
        return

    full_response = ""
    timed_out = False
    start = time.time()

    # Queue-based streaming: agent runs in a worker thread, tokens flow via queue.
    # This ensures the timeout fires correctly even before the first token arrives,
    # regardless of whether stream_chat or the sync chat() fallback is used.
    token_queue: queue.Queue = queue.Queue()
    _SENTINEL = object()
    error_box: list = [None]

    def _agent_worker() -> None:
        # LlamaIndex 0.14: ReActAgent is a Workflow. Run it async in a fresh
        # event loop (safe — this thread has no existing event loop).
        try:
            from llama_index.core.agent.workflow.base_agent import (
                AgentInput,
                AgentOutput,
                AgentStream,
            )

            async def _run_and_stream() -> None:
                max_iter = cfg.get("max_iterations")
                run_kwargs = {"user_msg": full_query}
                if max_iter is not None:
                    run_kwargs["max_iterations"] = max_iter
                print(f"  [agent:{mode}] calling agent.run(user_msg=..., max_iterations={max_iter})")
                agent_loop_t0 = time.perf_counter()
                iter_count = 0
                iter_start = agent_loop_t0
                handler = agent.run(**run_kwargs)
                streamed = 0
                async for event in handler.stream_events():
                    if isinstance(event, AgentInput):
                        iter_count += 1
                        iter_start = time.perf_counter()
                        if _current_instrumentation is not None:
                            _current_instrumentation["agent_iterations"] = iter_count
                    elif isinstance(event, AgentStream):
                        _accumulate_token_usage(event.raw)
                        delta = event.delta or ""
                        if delta:
                            token_queue.put(delta)
                            streamed += 1
                result = await handler
                print(f"  [agent:{mode}] completed — {streamed} streaming tokens")
                if _current_instrumentation is not None:
                    now = time.perf_counter()
                    _current_instrumentation["agent_iterations"] = iter_count
                    _current_instrumentation["timings_ms"]["agent_loop"] = (now - agent_loop_t0) * 1000
                    _current_instrumentation["timings_ms"]["synthesis"] = (now - iter_start) * 1000
                # If the LLM streamed no tokens (non-streaming mode), put the
                # full response text as a single token so the UI shows something.
                if streamed == 0:
                    resp_text = ""
                    if isinstance(result, AgentOutput):
                        resp_text = result.response or ""
                    if not resp_text:
                        resp_text = str(result)
                    if resp_text:
                        token_queue.put(resp_text)

            asyncio.run(_run_and_stream())

        except Exception as exc:
            import traceback
            print(f"  [agent:{mode}] exception: {exc}")
            traceback.print_exc()
            error_box[0] = exc
        finally:
            token_queue.put(_SENTINEL)

    worker = threading.Thread(target=_agent_worker, daemon=True)
    worker.start()

    # Response animation: cursor into _current_instrumentation["stage_events"]
    # -- _instrument_tool()'s wrapped calls append to that list from inside
    # the worker thread above as real retrieval/calculation tool calls
    # start and finish. Drained here, on this same polling loop that
    # already drains token_queue, rather than pushed through the queue
    # itself -- the queue is a per-call local, but build_agent() caches and
    # reuses one agent per mode across many queries, so the tool wrapper
    # that records these has no reference to any single query's queue to
    # push into. Bounded by this loop's own ~1s poll granularity, same as
    # every token already is.
    _stage_cursor = 0

    def _drain_new_stage_events() -> "list[StageEvent]":
        nonlocal _stage_cursor
        from agent.stage_events import StageEvent as _SE

        inst = _current_instrumentation
        if inst is None:
            return []
        raw = inst.get("stage_events") or []
        new = raw[_stage_cursor:]
        _stage_cursor = len(raw)
        return [_SE(e["stage"], e["transition"], e["ts_ms"]) for e in new]

    deadline = start + cfg["drain_deadline_s"]
    while True:
        for stage_event in _drain_new_stage_events():
            yield stage_event
        remaining = deadline - time.time()
        if remaining <= 0:
            timed_out = True
            yield "\n\n⚠ Response timed out. Your query has been logged for review."
            break
        try:
            token = token_queue.get(timeout=min(remaining, 1.0))
        except queue.Empty:
            continue
        if token is _SENTINEL:
            if error_box[0] is not None:
                yield f"Error during agent query: {error_box[0]}"
            break
        full_response += token
        yield token

    # Flush any stage events recorded after the last drain but before the
    # worker signalled completion (e.g. the final tool call's "completed"
    # event, appended just before _SENTINEL is queued) -- otherwise the
    # loop's `break` above could drop the very last one or two events.
    for stage_event in _drain_new_stage_events():
        yield stage_event

    if timed_out:
        _log_timeout(cache_key_query, mode, time.time() - start)
        return

    if full_response:
        _set_cached(cache_key_query, mode, react_model_id, full_response)
