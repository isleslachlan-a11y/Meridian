"""
Meridian — Fast path and multi-document path for router-classified queries.

Two single-shot (no ReAct loop) generators live here:

  answer_fast_path()  — "fast_path" route. Single document family, single
    retrieval round, one streamed Sonnet synthesis call. Targets ~8-15s vs
    ~30-120s for the full ReActAgent path.

  answer_multi_doc()  — "multi_doc" route. Two or more documents KNOWN UP
    FRONT from the query (rag.router.classify_query()'s target_documents),
    retrieved in PARALLEL with a per-document floor guaranteed in the
    reranked context, then one streamed Sonnet synthesis call. Targets
    ~15-20s for cross-document queries that would otherwise need the full
    agent. Reuses every fast-path primitive below (retrieval helpers,
    _rerank, table injection, INSUFFICIENT_CONTEXT escape, instrumentation)
    rather than duplicating them.

See rag/router.py for the three-way routing decision and
agent/orchestrator.py run_query() for the ReActAgent path both of these fall
back to.

answer_fast_path() retrieval is two concurrent sub-paths, both run on every call:

  custom_bm25 path (only when the router or _detect_document_id() identifies
  a custom-parsed document, e.g. "AS 1668.2-2012"):
    BM25Retriever over that document's flat ParsedChunk nodes
    (rag.indexer.get_custom_retriever). No AutoMerging, no vector fusion.

  automerge_fusion path (always run, across all three category indexes):
    The same AutoMerging + BM25 QueryFusionRetriever pipeline used by
    make_knowledge_tool() in the ReActAgent — retriever.retrieve() only,
    no internal LLM synthesis call.

Results from both paths are deduplicated by node_id, reranked with the
cross-encoder, and table chunks are injected via metadata + keyword scoring
(BM25 cannot retrieve pipe-delimited table text reliably).

If the synthesis call responds with the literal token INSUFFICIENT_CONTEXT,
or no relevant context is retrieved at all, FastPathEscalate (answer_fast_path)
or MultiDocEscalate (answer_multi_doc) is raised so the caller can
transparently fall back to run_query() with the full ReActAgent.
"""

from __future__ import annotations

import concurrent.futures
import re
import time
from typing import Generator

from agent.prompts import GROUNDING_INSTRUCTION
from agent.stage_events import StageEvent
from rag.router import RouteDecision

DIRECT_FORMAT_PROMPT = (
    "You are Meridian, a specialist building services engineering assistant for "
    "Australian standards compliance. "
    "Answer using ONLY the clause and table excerpts provided below. "
    "Cite every value inline as [Standard Cl. X.X.X] or [Standard Table X]. "
    "For a direct factual lookup: 2-4 sentences maximum — lead with the answer. "
    "No preamble, no section headers, do not repeat the question.\n\n"
    "If the excerpts are RELEVANT but only partially answer the question, answer "
    "what you can and name the specific clause or table the engineer should "
    "consult for the rest.\n\n"
    "If the excerpts are NOT RELEVANT to the question at all, respond with "
    "EXACTLY the single word INSUFFICIENT_CONTEXT and nothing else — no "
    "punctuation, no explanation."
)

_INSUFFICIENT_MARKER = "INSUFFICIENT_CONTEXT"


class FastPathEscalate(Exception):
    """Signals that the fast path cannot answer — caller should fall back to
    run_query() with the full ReActAgent.

    Raised when:
      - No indexes are loaded.
      - No relevant context survives retrieval + reranking.
      - The synthesis call responds with the literal INSUFFICIENT_CONTEXT marker.
    """


class MultiDocEscalate(Exception):
    """Signals that the multi_doc path cannot answer — caller should fall back to
    run_query() with the full ReActAgent.

    Raised under the same conditions as FastPathEscalate. This is the multi-hop
    signal for the multi_doc tier: it fires when a query that looked
    parallelisable at routing time turns out, once the model actually reads
    the retrieved context, to need a dependency that wasn't known up front
    (i.e. it was actually sequential and should have been "agent").

    In every case nothing has been yielded yet — the caller can fall back to
    run_query() transparently, the same way it does for FastPathEscalate.
    """


# Per-document floor — at least this many reranked chunks from EACH target
# document are guaranteed to survive into the multi_doc synthesis context.
# Without this, a naive global top-N rerank can let one document's chunks
# crowd out another's, and the "cross-document" answer silently becomes
# single-document.
MULTI_DOC_PER_DOC_FLOOR: int = 3

# Total reranked chunks admitted into the multi_doc synthesis context, after
# the per-document floor is satisfied. Remaining slots (budget - floor*n_docs)
# are filled by global rerank score across all candidates (any document,
# including non-target design-guide context).
MULTI_DOC_TOTAL_BUDGET: int = 14

_MULTI_DOC_CHAR_BUDGET: int = 12000
_MULTI_DOC_CHAR_BUDGET_WITH_TABLES: int = 20000

# Chars buffered before yielding the first token, long enough to recognise
# the INSUFFICIENT_CONTEXT marker (20 chars) with margin.
_MULTI_DOC_BUFFER_CHARS: int = 30

MULTI_DOC_FORMAT_PROMPT = (
    "You are Meridian, a specialist building services engineering assistant for "
    "Australian standards compliance. You have been given excerpts from MULTIPLE "
    "documents/standards to answer a single cross-document question. "
    "Cite every value inline as [Standard Cl. X.X.X] or [Standard Table X], naming "
    "the specific document each citation comes from. "
    "Address EACH relevant document explicitly: state what each one requires, then "
    "explicitly say where they agree, differ, or how one relates to (e.g. defers to, "
    "cross-references) the other. Do NOT blend sources into a single unattributed "
    "statement — the engineer must be able to tell which document each fact came "
    "from. Keep the answer proportionate — do not pad with repeated caveats.\n\n"
    "If the excerpts are RELEVANT but only partially answer the question, answer "
    "what you can and name the specific clause or table the engineer should "
    "consult for the rest.\n\n"
    "If answering accurately requires a document not in the provided context, or "
    "the context is insufficient to answer the cross-document question, respond "
    "with EXACTLY the single word INSUFFICIENT_CONTEXT and nothing else — no "
    "punctuation, no explanation."
)


# Query expansion rules: append domain-specific terms that appear in indexed chunk
# text to improve BM25 recall. Only the first matching rule is applied.
_QUERY_EXPANSIONS: list[tuple[re.Pattern, str]] = [
    (
        re.compile(
            r"(office|open\s+plan|commercial).{0,40}"
            r"(ventilation|outdoor\s+air|airflow|oa\s+rate)",
            re.IGNORECASE,
        ),
        "office areas Table A1 occupancy outdoor airflow rate L/s person "
        "minimum effective outdoor airflow rates commercial spaces",
    ),
    (
        re.compile(
            r"(car\s*park|parking|garage|vehicle).{0,40}"
            r"(ventilation|exhaust|airflow)",
            re.IGNORECASE,
        ),
        "car park ventilation exhaust Section 4 carbon monoxide",
    ),
    (
        re.compile(
            r"(isolation|operating|sterile|hospital|health).{0,40}"
            r"(ventilation|airflow|rate)",
            re.IGNORECASE,
        ),
        "isolation room outdoor air rate Section 5 healthcare",
    ),
    (
        re.compile(
            r"(recircul|recycle|return\s+air).{0,40}"
            r"(ventilation|system|enclosure)",
            re.IGNORECASE,
        ),
        "recirculated air enclosure multiple zones Clause 2.8",
    ),
]

# Map query substrings to document_id values in _custom_node_cache.
# Order matters — first match wins. Keep patterns specific.
# Used as a fallback when the router did not return a target_documents entry.
_DOCUMENT_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"1668\.2|1668_2", re.IGNORECASE), "AS 1668.2-2012"),
    (re.compile(r"1668\.4|1668_4", re.IGNORECASE), "AS 1668.4-2012"),
    # Vol Three before Vol One — "ncc.*vol.*3" must not fall through to the NCC Vol One pattern
    (re.compile(r'ncc.*vol.*3|ncc_vol3|plumbing\s+code\s+of\s+australia|\bpca\b', re.IGNORECASE), "NCC 2022 Volume Three"),
    # Carve-out: disability-access in Class 1b / 10a / 10b-pool stays Vol One —
    # must be checked before the Vol Two class-signal pattern below.
    (re.compile(
        r'(class\s*1b|class\s*10a|class\s*10b.{0,40}pool).{0,60}(access|disabilit)|'
        r'(access|disabilit).{0,60}(class\s*1b|class\s*10a|class\s*10b.{0,40}pool)',
        re.IGNORECASE,
    ), "NCC 2022 Volume One"),
    # Vol Two class signal — Class 1/10 buildings or the structure type named
    # directly. Must be checked before the bare \bncc\b fallback in the Vol
    # One pattern below, which would otherwise misroute these queries.
    (re.compile(
        r'class\s*1(?!\d)|class\s*10[abc]?\b|\bhouse\b|\bdwelling\b|\btownhouse\b|'
        r'\bcarport\b|\bshed\b|\bgarage\b|private\s+bushfire\s+shelter',
        re.IGNORECASE,
    ), "NCC 2022 Volume Two"),
    (re.compile(r'ncc.*vol.*1|ncc_vol1|ncc_2022|\bncc\b', re.IGNORECASE), "NCC 2022 Volume One"),
    (re.compile(r'airah.{0,20}handbook', re.IGNORECASE),
     "AIRAH Technical Handbook 4th Edition"),
    # More specific compound terms (3500.2/3/4) are checked before the generic
    # "water services" pattern (3500.1) — "heated water services"/"hot water"
    # would otherwise match the "water services" substring in 3500.1 first.
    (re.compile(r"3500\.?_?2\b|sanitary\s*plumbing", re.IGNORECASE), "AS/NZS 3500.2:2021"),
    (re.compile(r"3500\.?_?3\b|stormwater", re.IGNORECASE), "AS/NZS 3500.3:2021"),
    (re.compile(r"3500\.?_?4\b|heated\s*water|hot\s*water", re.IGNORECASE), "AS/NZS 3500.4:2021"),
    (re.compile(r"3500\.?_?1\b|water\s*services", re.IGNORECASE), "AS/NZS 3500.1:2021"),
]


def _expand_query(query: str) -> str:
    """Append domain-specific terms to improve BM25 recall.

    Checks query against known patterns and appends relevant terms that appear
    in the indexed chunk text. Only the first matching rule is applied.
    Returns the original query unchanged when no rule matches.
    """
    for pattern, expansion in _QUERY_EXPANSIONS:
        if pattern.search(query):
            return f"{query} {expansion}"
    return query


def _detect_document_id(query: str) -> str | None:
    """Detect if the query references a known custom-parsed document.

    Returns the document_id string if found, else None.
    Matching is case-insensitive substring; returns the first match.
    """
    for pattern, doc_id in _DOCUMENT_PATTERNS:
        if pattern.search(query):
            return doc_id
    return None


def _retrieve_fast_path_parallel(
    expanded_query: str,
    indexes: dict,
    document_id: str | None,
) -> list:
    """Run custom_bm25 (if applicable) and automerge_fusion retrieval concurrently.

    automerge_fusion runs across every loaded category index regardless of
    document_id — the router's document detection is a hint, not a hard
    filter, and design-guide context is often relevant alongside a standard.

    Each retriever call is timed and recorded via _record_retrieval() with its
    retriever_label ("custom_bm25" or "automerge_fusion") so routing_report.py
    can break down retrieval cost and chunk provenance per route.

    Returns a deduplicated (by node_id) list of NodeWithScore objects.
    """
    from agent.orchestrator import _record_retrieval
    from rag.indexer import CATEGORIES, _custom_node_cache, get_custom_retriever, get_or_build_query_engine

    def _custom_task() -> list:
        retriever = get_custom_retriever(document_id, top_k=12)
        if retriever is None:
            return []
        t0 = time.perf_counter()
        nodes = retriever.retrieve(expanded_query)
        _record_retrieval(nodes, time.perf_counter() - t0, retriever_label="custom_bm25")
        print(f"  [fast_path] custom_bm25: {len(nodes)} nodes for '{document_id}'")
        return list(nodes)

    def _fusion_task(category: str, index) -> list:
        if index is None:
            return []
        try:
            index_dir = CATEGORIES[category][1]
            engine = get_or_build_query_engine(
                index, index_dir, mode="standard", use_hyde=False, top_k_override=12,
            )
            retriever = getattr(engine, "_retriever", None) or getattr(engine, "retriever", None)
            if retriever is None:
                return []
            t0 = time.perf_counter()
            nodes = retriever.retrieve(expanded_query)
            _record_retrieval(nodes, time.perf_counter() - t0, retriever_label="automerge_fusion")
            print(f"  [fast_path] automerge_fusion[{category}]: {len(nodes)} nodes")
            return list(nodes)
        except Exception as exc:
            print(f"  [fast_path] automerge_fusion[{category}] failed: {exc}")
            return []

    all_nodes: list = []
    with concurrent.futures.ThreadPoolExecutor() as executor:
        futures = []
        if document_id and document_id in _custom_node_cache:
            futures.append(executor.submit(_custom_task))
        for category, index in indexes.items():
            futures.append(executor.submit(_fusion_task, category, index))

        for future in concurrent.futures.as_completed(futures):
            all_nodes.extend(future.result())

    # Dedup by node_id — both sub-paths can surface the same custom-parsed
    # chunk (it is indexed in the vector store AND cached for BM25). Keep
    # whichever copy scored higher.
    deduped: dict[str, object] = {}
    for n in all_nodes:
        node = getattr(n, "node", n)
        node_id = getattr(node, "node_id", None)
        if node_id is None:
            deduped[f"_anon_{id(n)}"] = n
            continue
        existing = deduped.get(node_id)
        if existing is None:
            deduped[node_id] = n
        else:
            existing_score = existing.score if existing.score is not None else -1.0
            new_score = n.score if n.score is not None else -1.0
            if new_score > existing_score:
                deduped[node_id] = n

    return list(deduped.values())


def _get_table_candidates(
    query: str,
    document_id: str,
    top_n: int = 4,
) -> list:
    """Retrieve table nodes from the custom node cache using metadata filtering.

    BM25 cannot reliably retrieve table chunks because their text is
    pipe-delimited cell data rather than natural language. This bypasses BM25
    and injects table nodes directly into the candidate set before reranking.

    Strategy:
        1. Filter _custom_node_cache[document_id] to nodes where is_table=True
        2. Score each table node by keyword overlap between query and the
           table's title + summary prefix text (first 500 chars)
        3. Return the top_n scoring table nodes as NodeWithScore objects

    Args:
        query:       Original (unexpanded) user query.
        document_id: e.g. "AS 1668.2-2012"
        top_n:       Maximum table nodes to inject.

    Returns:
        List of NodeWithScore objects, empty if no table nodes found.
    """
    from rag.indexer import _custom_node_cache
    from llama_index.core.schema import NodeWithScore

    nodes = _custom_node_cache.get(document_id, [])
    if not nodes:
        return []

    table_nodes = []
    for node in nodes:
        raw_node = getattr(node, "node", node)
        meta = getattr(raw_node, "metadata", {})
        if meta.get("is_table", False):
            table_nodes.append(raw_node)

    if not table_nodes:
        return []

    query_tokens = set(re.sub(r'[^\w\s]', ' ', query.lower()).split())
    stopwords = {
        'what', 'is', 'the', 'for', 'does', 'require', 'a', 'an',
        'in', 'of', 'to', 'and', 'or', 'under', 'as', 'how', 'much',
        'rate', 'ventilation', 'air', 'minimum',
    }
    query_tokens -= stopwords

    query_lower = query.lower()
    scored = []
    for node in table_nodes:
        meta = getattr(node, "metadata", {})
        table_title = meta.get("table_title", "")
        table_id = meta.get("table_id", "")
        text_sample = f"{table_id} {table_title} {node.get_content()[:300]}".lower()
        text_tokens = set(re.sub(r'[^\w\s]', ' ', text_sample).split())
        overlap = len(query_tokens & text_tokens)

        # Penalise mismatched air-type tables to avoid injecting exhaust tables
        # for outdoor-air queries and vice versa
        table_label = f"{table_id} {table_title}".lower()
        if ("outdoor" in query_lower or "supply" in query_lower
                or "oa" in query_lower):
            if "exhaust" in table_label:
                overlap = max(0, overlap - 5)
        if "exhaust" in query_lower:
            if "exhaust" not in table_label:
                overlap = max(0, overlap - 5)

        scored.append((overlap, node))

    scored.sort(key=lambda x: x[0], reverse=True)
    results = []
    for overlap, node in scored[:top_n]:
        if overlap > 0:
            results.append(NodeWithScore(node=node, score=0.5))

    print(f"  [fast_path] table injection: {len(results)} table candidates "
          f"for '{document_id}'")
    return results


def answer_fast_path(
    query: str,
    route_decision: RouteDecision,
    raw_history: list[dict],
    mode: str = "standard",
) -> Generator[str, None, None]:
    """Single-pass retrieval + Sonnet streaming for router-classified fast_path queries.

    Resets the per-query instrumentation collector (agent.orchestrator
    reset_query_instrumentation) so retrieved chunks and token usage recorded
    here are visible via get_query_instrumentation() exactly as they are for
    run_query().

    Args:
        query:          Clean user question (no injected mode or grounding text).
        route_decision: The RouteDecision from rag.router.classify_query() —
                         target_documents (if any) takes priority over
                         _detect_document_id() for selecting the custom_bm25
                         document.
        raw_history:    Prior conversation messages EXCLUDING the current
                         query. Will be trimmed and cleaned internally.
        mode:           "concise" | "standard" | "detailed" -- previously NOT
                         a parameter of this function at all; it silently
                         always used STANDARD_CONFIG regardless of the
                         caller's real mode (a real, pre-existing bug found
                         during the model-registry audit -- see CLAUDE.md's
                         "Model Registry" section). Threading this through
                         means a detailed-mode fast_path query now correctly
                         gets DETAILED_CONFIG's max_tokens (4096, not 2048)
                         and models.resolve_model()'s detailed-mode
                         DIRECT_RETRIEVAL_SYNTHESIS resolution -- a real,
                         deliberate, golden-set-visible behaviour change,
                         not a side effect of the refactor.

    Yields:
        Streaming response tokens (str) from Sonnet, interleaved with
        StageEvent objects at the real retrieval/reranking/synthesis
        transitions (response animation prompt) -- callers (query_logic.py)
        must check isinstance() before treating a yielded item as text.
        This is additive: nothing about what gets retrieved, reranked, or
        synthesized changes; StageEvent is a pure observation emitted at
        boundaries that already existed in this function's control flow.

    Raises:
        FastPathEscalate: No indexes loaded, no relevant context retrieved,
                           or the synthesis call reported INSUFFICIENT_CONTEXT.
                           In every case nothing has been yielded yet — the
                           caller can fall back to run_query() transparently.
    """
    from agent.orchestrator import (
        _MODE_CONFIGS,
        _build_context_string,
        _cached_load_indexes,
        _clean_history,
        _get_anthropic_client,
        _inject_decision_precedent_context,
        _inject_state_schedule_context,
        _rerank,
        _trim_history,
        get_query_instrumentation,
        reset_query_instrumentation,
    )
    from models import ModelRole, resolve_model, resolve_model_key

    _stage_t0 = time.perf_counter()

    def _ts_ms() -> float:
        return (time.perf_counter() - _stage_t0) * 1000

    # Direct indexing -- an unrecognised mode must raise here, same reasoning
    # as agent/orchestrator.py's own Gap A fix (see that module's comments).
    cfg = _MODE_CONFIGS[mode]
    model_id = resolve_model(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, mode)
    model_key = resolve_model_key(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, mode)
    reset_query_instrumentation(model_id, model_key)

    indexes = _cached_load_indexes()
    if not any(v is not None for v in indexes.values()):
        raise FastPathEscalate("No indexes loaded — cannot perform fast-path retrieval")

    # Expand for retrieval only — original query is kept for the LLM message
    expanded_query = _expand_query(query)

    document_id = route_decision.target_documents[0] if route_decision.target_documents else None
    if document_id is None:
        document_id = _detect_document_id(query)
    print(f"[fast_path] document_id: {document_id}")

    yield StageEvent("retrieval", "started", _ts_ms())
    all_nodes = _retrieve_fast_path_parallel(expanded_query, indexes, document_id)
    yield StageEvent("retrieval", "completed", _ts_ms())

    # Rerank candidates with cross-encoder. Table injection happens AFTER this —
    # the cross-encoder has a 512-token window (~2,000 chars) so large table
    # chunks score on their header only and get dropped. Injected tables bypass
    # the cross-encoder entirely.
    yield StageEvent("reranking", "started", _ts_ms())
    all_nodes = _rerank(query, all_nodes, keep_top_n=12)
    yield StageEvent("reranking", "completed", _ts_ms())
    all_nodes.sort(
        key=lambda n: n.score if n.score is not None else -1.0,
        reverse=True,
    )

    def _is_table(n) -> bool:
        return getattr(getattr(n, "node", n), "metadata", {}).get("is_table", False)

    # Inject table candidates after reranking — selected by metadata filter +
    # keyword scoring, not cross-encoder. Dedup by node_id.
    if document_id:
        table_candidates = _get_table_candidates(query, document_id, top_n=3)
        if table_candidates:
            existing_ids = {
                getattr(getattr(n, "node", n), "node_id", "")
                for n in all_nodes
            }
            for tc in table_candidates:
                tc_id = getattr(getattr(tc, "node", tc), "node_id", "")
                if tc_id not in existing_ids:
                    all_nodes.append(tc)
                    existing_ids.add(tc_id)

    # Prioritise table nodes — place injected tables first so char_budget
    # is consumed by table content before prose clauses
    all_nodes = [n for n in all_nodes if _is_table(n)] + \
                [n for n in all_nodes if not _is_table(n)]

    # Use a larger budget when table chunks are present — table content can
    # exceed 10,000 chars and must not be truncated before the relevant row
    has_tables = any(_is_table(n) for n in all_nodes)
    char_budget = 16000 if has_tables else 8000

    from agent.orchestrator import _record_context_nodes
    _record_context_nodes(all_nodes)

    context_str = _build_context_string(all_nodes, char_budget=char_budget)
    if context_str == "No relevant clauses retrieved.":
        raise FastPathEscalate("No relevant context retrieved")

    context_str = _inject_state_schedule_context(
        query=query,
        main_body_nodes=all_nodes,
        main_context_str=context_str,
    )
    _decision_lookup_start_ms = _ts_ms()
    context_str, _decision_stage_outcome = _inject_decision_precedent_context(
        nodes=all_nodes,
        main_context_str=context_str,
    )
    if _decision_stage_outcome is not None:
        # Genuine before/after timestamps -- _decision_lookup_start_ms was
        # captured BEFORE the call above, this one after, so the reported
        # duration is real, not fabricated. None (a no-op -- no tenant
        # context, or no resolved clauses) emits nothing at all rather than
        # a dangling/fabricated stage -- see _inject_decision_precedent_
        # context()'s own docstring.
        yield StageEvent("decision_lookup", "started", _decision_lookup_start_ms)
        yield StageEvent("decision_lookup", _decision_stage_outcome, _ts_ms())

    history = _clean_history(_trim_history(raw_history))

    client = _get_anthropic_client()
    messages = [
        *history,
        {
            "role": "user",
            "content": f"Clause excerpts:\n\n{context_str}\n\nQuestion: {query}",
        },
    ]

    yield StageEvent("synthesis", "started", _ts_ms())
    with client.messages.stream(
        model=model_id,
        max_tokens=cfg["max_tokens"],
        system=DIRECT_FORMAT_PROMPT + "\n\n" + GROUNDING_INSTRUCTION,
        messages=messages,
    ) as stream:
        text_iter = iter(stream.text_stream)

        # Buffer enough of the response to recognise the INSUFFICIENT_CONTEXT
        # escape hatch before yielding anything to the caller.
        buffer = ""
        for chunk in text_iter:
            buffer += chunk
            if len(buffer) >= len(_INSUFFICIENT_MARKER):
                break

        if buffer.strip().upper().startswith(_INSUFFICIENT_MARKER):
            for _ in text_iter:
                pass  # drain so the stream context manager closes cleanly
            # No "synthesis completed" here -- synthesis was interrupted by
            # the escape hatch, not finished. The caller escalates to the
            # agent path, which emits its own fresh stage events.
            raise FastPathEscalate("Synthesis reported INSUFFICIENT_CONTEXT")

        yield buffer
        for chunk in text_iter:
            yield chunk
        yield StageEvent("synthesis", "completed", _ts_ms())

        try:
            usage = stream.get_final_message().usage
            inst = get_query_instrumentation()
            if inst is not None and usage is not None:
                tc = inst["token_counts"]
                tc["input"] = (tc.get("input") or 0) + (usage.input_tokens or 0)
                tc["output"] = (tc.get("output") or 0) + (usage.output_tokens or 0)
                tc["cache_read"] = (tc.get("cache_read") or 0) + (usage.cache_read_input_tokens or 0)
                tc["cache_write"] = (tc.get("cache_write") or 0) + (usage.cache_creation_input_tokens or 0)
        except Exception:
            pass


# ── Multi-document path (router "multi_doc" route) ────────────────────────────

def _retrieve_multi_doc_parallel(
    expanded_query: str,
    indexes: dict,
    target_documents: list[str],
) -> list:
    """Run custom_bm25 for EACH target document, plus automerge_fusion once per
    category index, all concurrently.

    automerge_fusion is not document-scoped in this codebase (it searches the
    whole category index, same as answer_fast_path()) so it is reused as-is —
    running it once per category, not once per target document, avoids firing
    the identical category-wide query N times for no benefit. custom_bm25 IS
    inherently document-scoped (get_custom_retriever(document_id)), so it runs
    once per target document that has a custom parser. Every retrieved chunk
    carries its source document in metadata (the same "standard" field
    _record_retrieval already reads), which is what _apply_per_document_floor()
    uses afterwards to enforce the floor — no further scoping is needed here.

    Returns a deduplicated (by node_id) list of NodeWithScore objects.
    """
    from agent.orchestrator import _record_retrieval
    from rag.indexer import CATEGORIES, _custom_node_cache, get_custom_retriever, get_or_build_query_engine

    def _custom_task(document_id: str) -> list:
        retriever = get_custom_retriever(document_id, top_k=12)
        if retriever is None:
            return []
        t0 = time.perf_counter()
        nodes = retriever.retrieve(expanded_query)
        _record_retrieval(nodes, time.perf_counter() - t0, retriever_label="custom_bm25")
        print(f"  [multi_doc] custom_bm25: {len(nodes)} nodes for '{document_id}'")
        return list(nodes)

    def _fusion_task(category: str, index) -> list:
        if index is None:
            return []
        try:
            index_dir = CATEGORIES[category][1]
            engine = get_or_build_query_engine(
                index, index_dir, mode="standard", use_hyde=False, top_k_override=12,
            )
            retriever = getattr(engine, "_retriever", None) or getattr(engine, "retriever", None)
            if retriever is None:
                return []
            t0 = time.perf_counter()
            nodes = retriever.retrieve(expanded_query)
            _record_retrieval(nodes, time.perf_counter() - t0, retriever_label="automerge_fusion")
            print(f"  [multi_doc] automerge_fusion[{category}]: {len(nodes)} nodes")
            return list(nodes)
        except Exception as exc:
            print(f"  [multi_doc] automerge_fusion[{category}] failed: {exc}")
            return []

    all_nodes: list = []
    with concurrent.futures.ThreadPoolExecutor() as executor:
        futures = []
        seen_custom: set[str] = set()
        for document_id in target_documents:
            if document_id in _custom_node_cache and document_id not in seen_custom:
                seen_custom.add(document_id)
                futures.append(executor.submit(_custom_task, document_id))
        for category, index in indexes.items():
            futures.append(executor.submit(_fusion_task, category, index))

        for future in concurrent.futures.as_completed(futures):
            all_nodes.extend(future.result())

    # Dedup by node_id — both sub-paths can surface the same custom-parsed
    # chunk. Keep whichever copy scored higher.
    deduped: dict[str, object] = {}
    for n in all_nodes:
        node = getattr(n, "node", n)
        node_id = getattr(node, "node_id", None)
        if node_id is None:
            deduped[f"_anon_{id(n)}"] = n
            continue
        existing = deduped.get(node_id)
        if existing is None:
            deduped[node_id] = n
        else:
            existing_score = existing.score if existing.score is not None else -1.0
            new_score = n.score if n.score is not None else -1.0
            if new_score > existing_score:
                deduped[node_id] = n

    return list(deduped.values())


def _node_document(n) -> str:
    """Return the source document label for a retrieved node.

    Mirrors the "standard" field _record_retrieval() and _build_context_string()
    already read — set on every indexed chunk (custom-parsed and generic alike).
    """
    node = getattr(n, "node", n)
    meta = getattr(node, "metadata", {}) or {}
    return meta.get("standard") or meta.get("document_id") or ""


def _node_id_of(n) -> str:
    node = getattr(n, "node", n)
    node_id = getattr(node, "node_id", None)
    return node_id if node_id is not None else f"_anon_{id(n)}"


def _apply_per_document_floor(
    reranked_nodes_desc: list,
    target_documents: list[str],
    per_doc_floor: int = MULTI_DOC_PER_DOC_FLOOR,
    total_budget: int = MULTI_DOC_TOTAL_BUDGET,
) -> list:
    """Guarantee at least `per_doc_floor` reranked chunks from EACH target
    document survive into the synthesis context; fill remaining slots up to
    `total_budget` by global rerank score.

    This is the critical correctness step for the multi_doc tier: a naive
    global top-N rerank can let one document's chunks (the one whose chunks
    happen to score slightly higher against the cross-encoder) crowd out
    another's entirely, silently turning a cross-document answer into a
    single-document one. Per-document selection runs first and is exempt from
    crowding; only the leftover slots are awarded by pure global score.

    Args:
        reranked_nodes_desc: Nodes already scored and sorted descending by
                              the cross-encoder (see _rerank with an
                              untruncated keep_top_n).
        target_documents:    Document labels from RouteDecision.target_documents.
        per_doc_floor:       Minimum chunks guaranteed per target document
                              (if that many exist in reranked_nodes_desc).
        total_budget:        Maximum total chunks returned.

    Returns:
        A list of nodes, per-document floor satisfied first (in
        target_documents order), then filled by global score. Never exceeds
        total_budget. If a target document has fewer than per_doc_floor
        candidates, only what exists is included for it (no error).
    """
    selected: list = []
    selected_ids: set[str] = set()

    for doc in target_documents:
        doc_nodes = [n for n in reranked_nodes_desc if _node_document(n) == doc]
        for n in doc_nodes[:per_doc_floor]:
            nid = _node_id_of(n)
            if nid not in selected_ids:
                selected.append(n)
                selected_ids.add(nid)

    for n in reranked_nodes_desc:
        if len(selected) >= total_budget:
            break
        nid = _node_id_of(n)
        if nid not in selected_ids:
            selected.append(n)
            selected_ids.add(nid)

    return selected[:total_budget]


def answer_multi_doc(
    query: str,
    route_decision: RouteDecision,
    raw_history: list[dict],
    mode: str = "standard",
) -> Generator[str, None, None]:
    """Single-pass PARALLEL multi-document retrieval + Sonnet streaming for
    router-classified multi_doc queries.

    For queries where 2+ documents are known up front (route_decision.
    target_documents) and no retrieval depends on another's result —
    see rag/router.py for the parallelisable-vs-sequential distinction that
    decides fast_path vs multi_doc vs agent. Reuses every fast-path primitive
    (retrieval helpers, _rerank, table injection, instrumentation reset,
    INSUFFICIENT_CONTEXT escape) rather than duplicating them; the only new
    logic is parallel-per-document retrieval and the per-document floor in
    _apply_per_document_floor().

    Args:
        query:          Clean user question (no injected mode or grounding text).
        route_decision: The RouteDecision from rag.router.classify_query() —
                         target_documents MUST contain every document this
                         query needs (the router's contract for multi_doc).
        raw_history:    Prior conversation messages EXCLUDING the current
                         query. Will be trimmed and cleaned internally.
        mode:           See answer_fast_path()'s identical parameter -- same
                         previously-missing-entirely bug, same fix.

    Yields:
        Streaming response tokens (str) from Sonnet, interleaved with
        StageEvent objects at real stage transitions -- see
        answer_fast_path()'s identical note for the full reasoning.

    Raises:
        MultiDocEscalate: No indexes loaded, no relevant context retrieved,
                           or the synthesis call reported INSUFFICIENT_CONTEXT
                           (the multi-hop signal — the query turned out to
                           need a dependency not knowable up front). In every
                           case nothing has been yielded yet — the caller can
                           fall back to run_query() transparently.
    """
    from agent.orchestrator import (
        _MODE_CONFIGS,
        _build_context_string,
        _cached_load_indexes,
        _clean_history,
        _get_anthropic_client,
        _inject_decision_precedent_context,
        _inject_state_schedule_context,
        _rerank,
        _trim_history,
        get_query_instrumentation,
        reset_query_instrumentation,
    )
    from models import ModelRole, resolve_model, resolve_model_key

    _stage_t0 = time.perf_counter()

    def _ts_ms() -> float:
        return (time.perf_counter() - _stage_t0) * 1000

    cfg = _MODE_CONFIGS[mode]
    model_id = resolve_model(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, mode)
    model_key = resolve_model_key(ModelRole.DIRECT_RETRIEVAL_SYNTHESIS, mode)
    reset_query_instrumentation(model_id, model_key)

    indexes = _cached_load_indexes()
    if not any(v is not None for v in indexes.values()):
        raise MultiDocEscalate("No indexes loaded — cannot perform multi-doc retrieval")

    target_documents = route_decision.target_documents
    print(f"[multi_doc] target_documents: {target_documents}")

    # Expand for retrieval only — original query is kept for the LLM message
    expanded_query = _expand_query(query)

    yield StageEvent("retrieval", "started", _ts_ms())
    all_nodes = _retrieve_multi_doc_parallel(expanded_query, indexes, target_documents)
    yield StageEvent("retrieval", "completed", _ts_ms())

    # Rerank the FULL candidate pool (no truncation yet) so the per-document
    # floor below can select from every candidate, not just a pre-truncated
    # global top-N that may have already dropped one document's best chunks.
    yield StageEvent("reranking", "started", _ts_ms())
    all_nodes = _rerank(query, all_nodes, keep_top_n=max(len(all_nodes), 1))
    yield StageEvent("reranking", "completed", _ts_ms())
    all_nodes.sort(
        key=lambda n: n.score if n.score is not None else -1.0,
        reverse=True,
    )

    all_nodes = _apply_per_document_floor(all_nodes, target_documents)

    def _is_table(n) -> bool:
        return getattr(getattr(n, "node", n), "metadata", {}).get("is_table", False)

    # Inject table candidates per target document — selected by metadata
    # filter + keyword scoring, not cross-encoder (same rationale as
    # answer_fast_path: the cross-encoder's 512-token window drops large
    # table chunks to their header). Smaller top_n per document than the
    # single-document fast path since the shared budget covers more docs.
    existing_ids = {_node_id_of(n) for n in all_nodes}
    for document_id in target_documents:
        for tc in _get_table_candidates(query, document_id, top_n=2):
            tc_id = _node_id_of(tc)
            if tc_id not in existing_ids:
                all_nodes.append(tc)
                existing_ids.add(tc_id)

    # Prioritise table nodes — place injected tables first so char_budget
    # is consumed by table content before prose clauses
    all_nodes = [n for n in all_nodes if _is_table(n)] + \
                [n for n in all_nodes if not _is_table(n)]

    has_tables = any(_is_table(n) for n in all_nodes)
    char_budget = _MULTI_DOC_CHAR_BUDGET_WITH_TABLES if has_tables else _MULTI_DOC_CHAR_BUDGET

    from agent.orchestrator import _record_context_nodes
    _record_context_nodes(all_nodes)

    context_str = _build_context_string(all_nodes, char_budget=char_budget)
    if context_str == "No relevant clauses retrieved.":
        raise MultiDocEscalate("No relevant context retrieved")

    context_str = _inject_state_schedule_context(
        query=query,
        main_body_nodes=all_nodes,
        main_context_str=context_str,
    )
    _decision_lookup_start_ms = _ts_ms()
    context_str, _decision_stage_outcome = _inject_decision_precedent_context(
        nodes=all_nodes,
        main_context_str=context_str,
    )
    if _decision_stage_outcome is not None:
        yield StageEvent("decision_lookup", "started", _decision_lookup_start_ms)
        yield StageEvent("decision_lookup", _decision_stage_outcome, _ts_ms())

    history = _clean_history(_trim_history(raw_history))

    client = _get_anthropic_client()
    messages = [
        *history,
        {
            "role": "user",
            "content": f"Clause excerpts (multiple documents):\n\n{context_str}\n\nQuestion: {query}",
        },
    ]

    yield StageEvent("synthesis", "started", _ts_ms())
    with client.messages.stream(
        model=model_id,
        max_tokens=cfg["max_tokens"],
        system=MULTI_DOC_FORMAT_PROMPT + "\n\n" + GROUNDING_INSTRUCTION,
        messages=messages,
    ) as stream:
        text_iter = iter(stream.text_stream)

        # Buffer enough of the response to recognise the INSUFFICIENT_CONTEXT
        # escape hatch before yielding anything to the caller.
        buffer = ""
        for chunk in text_iter:
            buffer += chunk
            if len(buffer) >= _MULTI_DOC_BUFFER_CHARS:
                break

        if buffer.strip().upper().startswith(_INSUFFICIENT_MARKER):
            for _ in text_iter:
                pass  # drain so the stream context manager closes cleanly
            # No "synthesis completed" -- interrupted, not finished. See
            # answer_fast_path()'s identical escape-hatch handling.
            raise MultiDocEscalate("Synthesis reported INSUFFICIENT_CONTEXT")

        yield buffer
        for chunk in text_iter:
            yield chunk
        yield StageEvent("synthesis", "completed", _ts_ms())

        try:
            usage = stream.get_final_message().usage
            inst = get_query_instrumentation()
            if inst is not None and usage is not None:
                tc = inst["token_counts"]
                tc["input"] = (tc.get("input") or 0) + (usage.input_tokens or 0)
                tc["output"] = (tc.get("output") or 0) + (usage.output_tokens or 0)
                tc["cache_read"] = (tc.get("cache_read") or 0) + (usage.cache_read_input_tokens or 0)
                tc["cache_write"] = (tc.get("cache_write") or 0) + (usage.cache_creation_input_tokens or 0)
        except Exception:
            pass
