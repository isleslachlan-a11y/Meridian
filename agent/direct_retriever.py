"""
Meridian — Fast path for router-classified "fast_path" queries.

Single retrieval round + one streamed Sonnet synthesis call. No ReAct loop.
Targets ~8-15s vs ~30-120s for the full ReActAgent path (see rag/router.py
for the routing decision and agent/orchestrator.py run_query() for the
ReActAgent path this falls back to).

Retrieval is two concurrent sub-paths, both run on every call:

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
or no relevant context is retrieved at all, FastPathEscalate is raised so the
caller can transparently fall back to run_query() with the full ReActAgent.
"""

from __future__ import annotations

import concurrent.futures
import re
import time
from typing import Generator

from agent.prompts import GROUNDING_INSTRUCTION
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

    Yields:
        Streaming response tokens from Sonnet.

    Raises:
        FastPathEscalate: No indexes loaded, no relevant context retrieved,
                           or the synthesis call reported INSUFFICIENT_CONTEXT.
                           In every case nothing has been yielded yet — the
                           caller can fall back to run_query() transparently.
    """
    from agent.orchestrator import (
        STANDARD_CONFIG,
        _build_context_string,
        _cached_load_indexes,
        _clean_history,
        _get_anthropic_client,
        _inject_state_schedule_context,
        _rerank,
        _trim_history,
        get_query_instrumentation,
        reset_query_instrumentation,
    )

    cfg = STANDARD_CONFIG
    reset_query_instrumentation(cfg["model"])

    indexes = _cached_load_indexes()
    if not any(v is not None for v in indexes.values()):
        raise FastPathEscalate("No indexes loaded — cannot perform fast-path retrieval")

    # Expand for retrieval only — original query is kept for the LLM message
    expanded_query = _expand_query(query)

    document_id = route_decision.target_documents[0] if route_decision.target_documents else None
    if document_id is None:
        document_id = _detect_document_id(query)
    print(f"[fast_path] document_id: {document_id}")

    all_nodes = _retrieve_fast_path_parallel(expanded_query, indexes, document_id)

    # Rerank candidates with cross-encoder. Table injection happens AFTER this —
    # the cross-encoder has a 512-token window (~2,000 chars) so large table
    # chunks score on their header only and get dropped. Injected tables bypass
    # the cross-encoder entirely.
    all_nodes = _rerank(query, all_nodes, keep_top_n=12)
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

    context_str = _build_context_string(all_nodes, char_budget=char_budget)
    if context_str == "No relevant clauses retrieved.":
        raise FastPathEscalate("No relevant context retrieved")

    context_str = _inject_state_schedule_context(
        query=query,
        main_body_nodes=all_nodes,
        main_context_str=context_str,
    )

    history = _clean_history(_trim_history(raw_history))

    client = _get_anthropic_client()
    messages = [
        *history,
        {
            "role": "user",
            "content": f"Clause excerpts:\n\n{context_str}\n\nQuestion: {query}",
        },
    ]

    with client.messages.stream(
        model=cfg["model"],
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
            raise FastPathEscalate("Synthesis reported INSUFFICIENT_CONTEXT")

        yield buffer
        for chunk in text_iter:
            yield chunk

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
