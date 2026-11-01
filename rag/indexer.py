"""
Meridian — Vector index builder and loader.

Uses a tiered PDF extraction pipeline (rag/pdf_utils.py) and a
HierarchicalNodeParser to build clause-aware indexes from engineering
standards PDFs.

Architecture:
  - HierarchicalNodeParser produces nodes at three sizes [1024, 384, 128].
  - Only leaf nodes (128-token) are embedded in the VectorStoreIndex.
  - All nodes (leaf + parent) are stored in the docstore so
    AutoMergingRetriever can promote matched leaf nodes to their full
    clause context at query time.
  - BM25Retriever runs against leaf nodes and is fused with the vector
    retriever via QueryFusionRetriever (reciprocal_rerank).

BM25 / node cache:
  _node_cache is populated on both fresh builds AND disk loads so BM25
  is always available without requiring a rebuild.

PDF extraction:
  extract_pdf() in rag/pdf_utils.py classifies each PDF (digital /
  scanned_ocr / unreadable) and applies the best extractor. The primary
  document type for AS/NZS standards is scanned_ocr → pymupdf.
"""

from __future__ import annotations

import glob
import logging
import os
import shutil
import warnings
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from llama_index.core import (
    Settings,
    StorageContext,
    VectorStoreIndex,
    load_index_from_storage,
)
from llama_index.core.node_parser import (
    HierarchicalNodeParser,
    get_leaf_nodes,
)
from llama_index.core.schema import TextNode
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.llms.anthropic import Anthropic

from config import (
    get_config,
    RETRIEVAL_PROFILES,
    SIMILARITY_CUTOFF_CONCISE,
    SIMILARITY_CUTOFF_STANDARD,
    SIMILARITY_CUTOFF_DETAILED,
)
from models import ModelRole, resolve_model
from rag.metadata_map import get_metadata_for_file
from rag.parsers import get_parser_for_document
from rag.pdf_utils import extract_pdf, pages_to_documents

load_dotenv()

_LOG = logging.getLogger(__name__)

cfg = get_config()

# ── Module-level LlamaIndex settings ──────────────────────────────────────────
# Configured once on import — LlamaIndex reads Settings at parse time.

Settings.llm = Anthropic(
    # ModelRole.HYDE -- resolved from the registry at IMPORT TIME, fixed for
    # this process's lifetime. LlamaIndex reads Settings.llm as a global at
    # module load, before any request/mode context exists, so this is
    # structurally unlike every other resolve_model() call site in this
    # codebase, which resolves fresh per request. "standard" is passed only
    # because resolve_model() requires a valid mode string even for a FIXED
    # (mode-invariant) role -- it plays no part in which model this
    # resolves to. See models.py's own docstring for the full reasoning.
    model=resolve_model(ModelRole.HYDE, "standard"),
    max_tokens=4096,
    api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
)

Settings.embed_model = HuggingFaceEmbedding(
    model_name="BAAI/bge-small-en-v1.5",
)

# chunk_size on Settings is not used by HierarchicalNodeParser (it uses its
# own chunk_sizes list), but keep it aligned with the smallest level for any
# legacy code that reads it.
Settings.chunk_size = cfg.CHUNK_SIZE
Settings.chunk_overlap = cfg.CHUNK_OVERLAP


# ── Index paths ────────────────────────────────────────────────────────────────

_DOCS_ROOT = "documents"
_INDEX_ROOT = "index_storage"

CATEGORIES: dict[str, tuple[str, str]] = {
    "standards": (
        os.path.join(_DOCS_ROOT, "standards"),
        os.path.join(_INDEX_ROOT, "standards"),
    ),
    "design_guides": (
        os.path.join(_DOCS_ROOT, "design_guides"),
        os.path.join(_INDEX_ROOT, "design_guides"),
    ),
    "firm_knowledge": (
        os.path.join(_DOCS_ROOT, "firm_knowledge"),
        os.path.join(_INDEX_ROOT, "firm_knowledge"),
    ),
}

# Keyed by os.path.normpath(index_dir). Populated on both build and disk-load.
_node_cache: dict[str, list] = {}

# Keyed by (os.path.normpath(index_dir), mode). One engine per mode per index.
_query_engine_cache: dict[tuple, object] = {}

# Keyed by document_id (e.g. "AS 1668.2-2012").
# Populated during index build/load from nodes that have a "document_id"
# metadata field — these are nodes produced by specific parsers.
_custom_node_cache: dict[str, list] = {}


def _populate_custom_node_cache(nodes: list) -> None:
    """Separate custom-parsed nodes into _custom_node_cache by document_id.

    Custom-parsed nodes are identified by having a non-empty "document_id"
    metadata field (set by ParsedChunk.to_metadata()). Generic nodes have no
    "document_id" field or an empty one.
    """
    for node in nodes:
        doc_id = ""
        if hasattr(node, "metadata"):
            doc_id = node.metadata.get("document_id", "")
        elif hasattr(node, "node") and hasattr(node.node, "metadata"):
            doc_id = node.node.metadata.get("document_id", "")
        if doc_id:
            if doc_id not in _custom_node_cache:
                _custom_node_cache[doc_id] = []
            _custom_node_cache[doc_id].append(node)


# ── Node parser ────────────────────────────────────────────────────────────────

def get_hierarchical_parser() -> HierarchicalNodeParser:
    """Return a HierarchicalNodeParser with three chunk levels.

    Level 1 (1024 tokens): section — captures a full numbered section.
    Level 2 (384 tokens):  clause — one numbered clause + body text.
    Level 3 (128 tokens):  sentence — individual sentences for retrieval.

    The vector store indexes only level-3 leaf nodes. AutoMergingRetriever
    promotes matched leaf nodes to their parent context automatically, so
    the LLM always sees the full clause even when only a sentence matched.
    """
    return HierarchicalNodeParser.from_defaults(
        chunk_sizes=cfg.HIERARCHICAL_CHUNK_SIZES,
    )


# ── Per-file node builders ─────────────────────────────────────────────────────

def _build_nodes_generic(filepath: Path) -> list:
    """Extract and parse one PDF through the generic tiered pipeline.

    Runs extract_pdf → pages_to_documents → HierarchicalNodeParser and returns
    all resulting nodes (leaf + parent).  Identical behaviour to the old
    all-at-once loop, just scoped to a single file so the specific-parser
    router can call it as a fallback.
    """
    file_meta = get_metadata_for_file(str(filepath))
    pages, report = extract_pdf(str(filepath))
    file_meta["pdf_tier"] = report["tier"]
    file_meta["extractor_used"] = report["extractor_used"]

    print(
        f"    Tier: {report['tier']} | "
        f"Extractor: {report['extractor_used']} | "
        f"Pages: {report['total_pages']} | "
        f"Chars: {report['total_chars_extracted']:,}"
    )
    for w in report.get("extraction_warnings", []):
        print(f"    Warning: {w}")

    docs = pages_to_documents(pages, str(filepath), file_meta)
    if not docs:
        return []

    parser = get_hierarchical_parser()
    return parser.get_nodes_from_documents(docs)


def _assert_document_registered(document_id: str) -> None:
    """Corpus document registry (Phase 2) -- raises if `document_id` has
    never been reconciled into public.corpus_documents for ANY tenant. "No
    silent creation of untracked documents" (this prompt's own Phase 2
    requirement), enforced at the one point a specific parser's document_id
    becomes known during indexing.

    Deliberately an ANY-tenant check, not per-tenant: indexing is tenant-
    agnostic (one shared documents/ + index_storage/, one process-global
    _custom_node_cache -- corpus.py's own "not true per-tenant
    materialization yet" note) -- there is no tenant context available at
    build time to check against. This still catches the real failure mode
    ("a genuinely new document appeared in the index that nobody ever
    reconciled, for any tenant") without pretending to a per-tenant
    guarantee this codepath cannot make today. If/when true per-tenant
    materialization is built, this is one of the places that will need
    revisiting (same caveat resolve_clause() already carries for the same
    underlying reason).

    A local, lazy import of db.get_connection() -- rag/indexer.py has never
    had a Postgres dependency before this, and every other caller (a bare
    rebuild, diagnose.py, verify.py, the eval harness) must keep working
    with zero DB requirement UNLESS they index a document a specific parser
    recognises, in which case proving registry completeness is exactly the
    point. If Postgres itself is unreachable, that failure surfaces here
    too -- correct, not a bug: an indexing run that can't prove registry
    completeness must not proceed silently either.
    """
    from db import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT EXISTS(SELECT 1 FROM public.corpus_documents WHERE document_key = %s)",
                (document_id,),
            )
            exists = cur.fetchone()[0]
    finally:
        conn.close()

    if not exists:
        raise ValueError(
            f"Indexing halted: document_id {document_id!r} has no public.corpus_documents "
            f"row for any tenant. Add an explicit standard_id/edition/title/parser entry to "
            f"_corpus_document_registry_phase2_reconcile.py's RECONCILIATION_DATA and run it "
            f"before indexing this document -- no document may be silently indexed without "
            f"an explicit registry entry."
        )


def _build_nodes_for_file(filepath: Path) -> list:
    """Return LlamaIndex nodes for a single PDF.

    Uses a document-specific parser if one is registered for this file
    (bypassing pdf_utils and HierarchicalNodeParser entirely). Falls back
    to the generic tiered pipeline when no specific parser is registered.

    Specific-parser TextNodes have no CHILD relationship, so get_leaf_nodes()
    correctly treats them all as leaf nodes ready for vector indexing.
    """
    specific_parser = get_parser_for_document(filepath)

    if specific_parser is not None:
        print(f"    [specific] {type(specific_parser).__name__} -> {filepath.name}")
        _assert_document_registered(specific_parser.document_id)
        chunks = specific_parser.parse(filepath)

        nodes = []
        for chunk in chunks:
            metadata = chunk.to_metadata()
            # Sanitise cross_refs: must be a list of plain strings for JSON serialisation
            if not isinstance(metadata.get("cross_refs"), list):
                metadata["cross_refs"] = []
            metadata["cross_refs"] = [str(r) for r in metadata["cross_refs"]]
            # Sanitise bool fields so they survive JSON round-trip
            for bool_field in ("is_normative", "is_commentary", "is_table", "is_appendix"):
                metadata[bool_field] = bool(metadata.get(bool_field, False))
            try:
                node = TextNode(
                    text=chunk.text,
                    metadata=metadata,
                    id_=f"{chunk.document_id}::{chunk.clause_id}::{chunk.page_number}",
                )
                nodes.append(node)
            except Exception as exc:
                print(f"    WARNING: skipped chunk {chunk.clause_id!r}: {exc}")

        # Deduplicate by node ID — duplicate IDs cause silent drops in the docstore
        seen_ids: set = set()
        deduped: list = []
        for node in nodes:
            if node.node_id in seen_ids:
                new_id = f"{node.node_id}::dup{len(deduped)}"
                print(f"    WARNING: duplicate node ID reassigned: {node.node_id} -> {new_id}")
                node.id_ = new_id
            seen_ids.add(node.node_id)
            deduped.append(node)
        nodes = deduped

        print(f"    Specific parser produced {len(nodes)} nodes")
        return nodes

    print(f"    [generic] {filepath.name}")
    return _build_nodes_generic(filepath)


# ── Build / load ───────────────────────────────────────────────────────────────

def build_or_load_index(
    docs_dir: str,
    index_dir: str,
) -> Optional[VectorStoreIndex]:
    """Load an existing index from disk or build a fresh one from PDFs.

    Load path: reads persisted index and repopulates _node_cache from the
    stored docstore so BM25 is available without a rebuild.

    Build path: classifies and extracts every PDF via the tiered pipeline,
    builds a hierarchical index, stores all nodes in docstore, persists to disk.

    Args:
        docs_dir: Folder containing source PDF files.
        index_dir: Folder where the persisted index is stored / will be written.

    Returns:
        A VectorStoreIndex, or None if no PDFs are present.
    """
    cache_key = os.path.normpath(index_dir)

    # ── Fast path: load persisted index ──────────────────────────────────────
    if os.path.isdir(index_dir) and any(
        f for f in os.listdir(index_dir) if not f.startswith(".")
    ):
        print(f"  Loading existing index from '{index_dir}' ...")
        storage_context = StorageContext.from_defaults(persist_dir=index_dir)
        index = load_index_from_storage(storage_context)
        print(f"  Index loaded from '{index_dir}'.")

        # Repopulate node cache from stored docstore so BM25 is available
        if cache_key not in _node_cache:
            try:
                stored_nodes = list(storage_context.docstore.docs.values())
                if stored_nodes:
                    _node_cache[cache_key] = stored_nodes
                    print(f"  Repopulated node cache: {len(stored_nodes)} nodes")
                    _populate_custom_node_cache(stored_nodes)
                    for doc_id, doc_nodes in _custom_node_cache.items():
                        print(f"  Custom node cache: {len(doc_nodes)} nodes for '{doc_id}'")
            except Exception as exc:
                print(f"  Could not repopulate node cache: {exc}")

        return index

    # ── Slow path: build from PDFs ────────────────────────────────────────────
    if not os.path.isdir(docs_dir):
        warnings.warn(
            f"Documents directory '{docs_dir}' does not exist. "
            "Create it and add PDF files before building an index.",
            stacklevel=2,
        )
        return None

    pdf_files = glob.glob(os.path.join(docs_dir, "**", "*.pdf"), recursive=True)

    if not pdf_files:
        warnings.warn(
            f"No PDF files found in '{docs_dir}'. "
            "Add licensed PDFs to this folder then run rebuild_index().",
            stacklevel=2,
        )
        return None

    nodes: list = []

    for pdf_path in pdf_files:
        print(f"  Processing: {os.path.basename(pdf_path)}")
        try:
            file_nodes = _build_nodes_for_file(Path(pdf_path))
            nodes.extend(file_nodes)
        except Exception as exc:
            print(f"  ERROR processing {pdf_path}: {exc}")
            continue

    if not nodes:
        print(f"  No nodes produced from any PDF in '{docs_dir}'.")
        return None

    leaf_nodes = get_leaf_nodes(nodes)
    print(f"\n  Total nodes: {len(nodes)} | Leaf nodes: {len(leaf_nodes)}")

    # Cache all nodes for BM25 (runs against leaf nodes in get_query_engine)
    _node_cache[cache_key] = nodes
    _populate_custom_node_cache(nodes)
    for doc_id, doc_nodes in _custom_node_cache.items():
        print(f"  Custom node cache: {len(doc_nodes)} nodes for '{doc_id}'")

    # Index only leaf nodes in the vector store
    index = VectorStoreIndex(leaf_nodes, show_progress=True)

    # Store all nodes in docstore so AutoMergingRetriever can access parents
    index.storage_context.docstore.add_documents(nodes)

    os.makedirs(index_dir, exist_ok=True)
    index.storage_context.persist(persist_dir=index_dir)
    print(f"  Index built and persisted to '{index_dir}'.")

    return index


# ── Query engine ───────────────────────────────────────────────────────────────

def get_cached_reranker(top_n: int = 5):
    """Return a SentenceTransformerRerank instance, or None if unavailable.

    The MiniLM cross-encoder is downloaded once by the HuggingFace cache;
    subsequent loads are fast. Returns None gracefully when the optional
    llama-index-postprocessor-sbert-rerank package is not installed — but
    logs a WARNING naming the missing component, since a silently-disabled
    reranker should never go unnoticed.
    """
    try:
        from llama_index.postprocessor.sbert_rerank import SentenceTransformerRerank
        return SentenceTransformerRerank(
            model="cross-encoder/ms-marco-MiniLM-L-6-v2",
            top_n=top_n,
        )
    except (ImportError, Exception) as exc:
        _LOG.warning(
            "Cross-encoder reranker unavailable — "
            "llama-index-postprocessor-sbert-rerank not importable "
            "(%s: %s). Query engine will run without node-postprocessor "
            "reranking.",
            type(exc).__name__, exc,
        )
        return None


def get_query_engine(
    index: VectorStoreIndex,
    index_dir: str,
    top_k: Optional[int] = None,
    mode: str = "standard",
):
    """Build a mode-aware query engine.

    Concise mode uses fast vector-only retrieval (no BM25, no AutoMerging,
    no reranker).  Standard and Detailed modes use the full hybrid pipeline:
    AutoMergingRetriever + BM25 fusion via reciprocal_rerank, with an optional
    MiniLM cross-encoder reranker.

    SimilarityPostprocessor is applied ONLY in vector-only mode — reciprocal_rerank
    scores top out at ~0.017 (= 1/60), always below any cosine similarity cutoff,
    so the postprocessor must be skipped when BM25 fusion is active.

    Args:
        index:     A built VectorStoreIndex (leaf nodes only).
        index_dir: Path used when building the index — looks up _node_cache.
        top_k:     Override retrieval candidate count (uses profile default if None).
        mode:      One of "concise", "standard", "detailed".
    """
    from llama_index.core.postprocessor import SimilarityPostprocessor
    from llama_index.core.query_engine import RetrieverQueryEngine

    profile = RETRIEVAL_PROFILES.get(mode, RETRIEVAL_PROFILES["standard"])

    effective_top_k = top_k or profile["similarity_top_k"]
    fetch_k = (
        effective_top_k * profile["fetch_multiplier"]
        if profile["use_reranker"]
        else effective_top_k
    )

    node_cache_key = os.path.normpath(index_dir)
    storage_context = index.storage_context

    # ── Base vector retriever ─────────────────────────────────────────────────
    base_retriever = index.as_retriever(similarity_top_k=fetch_k)

    # ── AutoMerging layer ─────────────────────────────────────────────────────
    if profile["use_auto_merging"]:
        try:
            from llama_index.core.retrievers import AutoMergingRetriever
            retriever = AutoMergingRetriever(
                base_retriever, storage_context, verbose=False
            )
        except Exception:
            retriever = base_retriever
    else:
        retriever = base_retriever

    # ── BM25 hybrid layer ─────────────────────────────────────────────────────
    # Reciprocal_rerank scores (~0.017) are always below any cosine similarity
    # cutoff, so SimilarityPostprocessor must be skipped when BM25 is active.
    bm25_active = False
    if profile["use_bm25"]:
        nodes = _node_cache.get(node_cache_key)
        if nodes:
            try:
                from llama_index.core.retrievers import QueryFusionRetriever
                from llama_index.retrievers.bm25 import BM25Retriever

                leaf_nodes = get_leaf_nodes(nodes)
                bm25_retriever = BM25Retriever.from_defaults(
                    nodes=leaf_nodes,
                    similarity_top_k=profile["bm25_top_k"],
                )
                retriever = QueryFusionRetriever(
                    retrievers=[retriever, bm25_retriever],
                    similarity_top_k=effective_top_k,
                    num_queries=1,
                    mode="reciprocal_rerank",
                    verbose=False,
                )
                bm25_active = True
            except ImportError:
                pass
        else:
            print(f"  [{mode}] BM25 skipped — no cached nodes for {index_dir}")

    # ── Postprocessors ────────────────────────────────────────────────────────
    cutoff_map = {
        "concise": SIMILARITY_CUTOFF_CONCISE,
        "standard": SIMILARITY_CUTOFF_STANDARD,
        "detailed": SIMILARITY_CUTOFF_DETAILED,
    }
    cutoff = cutoff_map.get(mode, SIMILARITY_CUTOFF_STANDARD)

    postprocessors = []
    if not bm25_active:
        # Only apply similarity cutoff on vector-only paths where scores are
        # real cosine similarities in [0, 1].
        postprocessors.append(SimilarityPostprocessor(similarity_cutoff=cutoff))

    reranker_active = False
    if profile["use_reranker"]:
        reranker = get_cached_reranker(top_n=effective_top_k)
        if reranker is not None:
            postprocessors.append(reranker)
            reranker_active = True

    # ── Assemble engine ───────────────────────────────────────────────────────
    query_engine = RetrieverQueryEngine.from_args(
        retriever=retriever,
        node_postprocessors=postprocessors,
        response_mode="compact",
    )

    print(
        f"Query engine [{mode}]: "
        f"top_k={effective_top_k} | "
        f"bm25={'on' if bm25_active else 'off'} | "
        f"automerge={'on' if profile['use_auto_merging'] else 'off'} | "
        f"reranker={'on' if reranker_active else 'off'} | "
        f"cutoff={cutoff}"
    )

    return query_engine


def build_hyde_query_engine(base_query_engine, mode: str = "standard"):
    """Wrap a query engine with HyDE (Hypothetical Document Embeddings).

    HyDE generates a short hypothetical answer passage and searches for real
    chunks similar to that passage rather than the raw query. This improves
    retrieval accuracy for conversational phrasing of technical questions.

    Only applied for standard and detailed modes — concise mode favours
    speed and the latency overhead (~1-2s extra LLM call) is not justified
    for short factual lookups.

    include_original=True means both the original query AND the hypothetical
    passage are used for retrieval, giving best of both approaches.
    """
    if mode not in ("standard", "detailed"):
        return base_query_engine

    try:
        from llama_index.core.indices.query.query_transform.base import HyDEQueryTransform
        from llama_index.core.query_engine import TransformQueryEngine

        hyde = HyDEQueryTransform(include_original=True)
        return TransformQueryEngine(base_query_engine, hyde)
    except ImportError:
        print("HyDE not available (llama-index-core < 0.10.28?) — using base engine")
        return base_query_engine
    except Exception as exc:
        print(f"HyDE setup failed ({exc}) — using base engine")
        return base_query_engine


def get_or_build_query_engine(
    index: VectorStoreIndex,
    index_dir: str,
    mode: str = "standard",
    use_hyde: bool = True,
    top_k_override: Optional[int] = None,
):
    """Return a cached query engine for (index_dir, mode, use_hyde, top_k_override).

    Pass use_hyde=False for the direct retrieval path to prevent HyDE from adding
    an extra LLM call on that path when HyDE is re-enabled. Has no effect while
    HyDE is temporarily disabled.

    Pass top_k_override to retrieve more candidates before reranking. The direct
    retrieval path uses top_k_override=12 to give the cross-encoder a wider
    candidate pool.

    Engines are cached per (index_dir, mode, use_hyde, top_k_override) tuple.
    """
    cache_key = (os.path.normpath(index_dir), mode, use_hyde, top_k_override)
    if cache_key in _query_engine_cache:
        return _query_engine_cache[cache_key]

    base_engine = get_query_engine(index, index_dir, mode=mode, top_k=top_k_override)

    # TEMPORARILY DISABLED — re-enable after hang is confirmed fixed
    # When re-enabling, apply HyDE only when use_hyde=True:
    # if use_hyde and mode in ("standard", "detailed"):
    #     engine = build_hyde_query_engine(base_engine, mode)
    #     if engine is not base_engine:
    #         print(f"HyDE active for {index_dir} [{mode}]")
    # else:
    #     engine = base_engine
    if use_hyde:
        print(f"HyDE disabled for {index_dir} [{mode}] — using base engine")
    engine = base_engine

    _query_engine_cache[cache_key] = engine
    return engine


def get_custom_retriever(document_id: str, top_k: int = 12):
    """Build a BM25Retriever over nodes for a specific custom-parsed document.

    This is the retrieval path for documents produced by specific parsers
    (e.g. AS 1668.2-2012). It bypasses AutoMerging, vector similarity, and
    QueryFusionRetriever entirely — the structured ParsedChunk metadata and
    flat node layout are incompatible with those components.

    Args:
        document_id: The document_id metadata value, e.g. "AS 1668.2-2012".
        top_k:       Number of nodes to return.

    Returns:
        A BM25Retriever instance, or None if no nodes are cached for this
        document_id or BM25 is unavailable.
    """
    nodes = _custom_node_cache.get(document_id)
    if not nodes:
        print(f"  [custom retriever] No cached nodes for '{document_id}'")
        return None

    try:
        from llama_index.retrievers.bm25 import BM25Retriever
        retriever = BM25Retriever.from_defaults(
            nodes=nodes,
            similarity_top_k=top_k,
        )
        print(f"  [custom retriever] BM25 over {len(nodes)} nodes "
              f"for '{document_id}' (top_k={top_k})")
        return retriever
    except ImportError:
        print("  [custom retriever] BM25Retriever not available")
        return None
    except Exception as exc:
        print(f"  [custom retriever] Failed to build BM25Retriever: {exc}")
        return None


def _find_clause_node(document_id: str, clause_id: str):
    """Shared scan behind resolve_clause()/resolve_clause_text() -- exact-
    match clause lookup, preferring a non-table node when a clause_id
    matches more than one (see resolve_clause()'s own docstring for the
    AS/NZS 3500.2:2021::6.6.1 example this exists for). Returns the matching
    llama-index node object itself (not a reshaped dict) or None -- extracted
    so the two public functions below return different shapes of the SAME
    match rather than duplicating this scan twice (version-aware decay, which
    needs clause TEXT rather than position, is what motivated this split --
    resolve_clause() itself is unchanged in signature/return shape)."""
    nodes = _custom_node_cache.get(document_id)
    if not nodes:
        return None

    fallback = None
    for node in nodes:
        metadata = getattr(node, "metadata", None)
        if metadata is None and hasattr(node, "node"):
            metadata = getattr(node.node, "metadata", None)
        if not metadata:
            continue
        if metadata.get("clause_id") != clause_id:
            continue
        if not metadata.get("is_table"):
            return node
        if fallback is None:
            fallback = node

    return fallback


def resolve_clause(document_id: str, clause_id: str) -> dict | None:
    """Exact-match clause resolution for calc-chain input steps (Calculation
    Chain Phase 2). NOT a search -- scans _custom_node_cache[document_id] for
    a node whose clause_id metadata matches exactly, and returns its
    positional provenance.

    This is the ONE place that does exact clause lookup in this codebase --
    no parallel resolver. corpus_gate.bind_corpus() is NOT called here; it
    answers a different question ("is this corpus servable to this
    tenant/mode at all") and callers (backend/app/routers/calc_chains.py)
    are expected to have already gated on it before calling this function.
    This function only answers "does this clause exist, and where".

    _custom_node_cache is a process-global cache keyed by document_id only
    (see its own module-level comment) -- there is currently exactly one
    corpus materialization (BSE) shared by every tenant, matching every
    other retrieval path that already reads from this same cache
    (get_custom_retriever(), used by answer_fast_path() for all tenants
    today). If/when true per-tenant index materialization is built (stated
    future intent in CLAUDE.md's "Multi-Tenancy & Corpus Architecture"
    section, not implemented), this function is one of the places that will
    need revisiting.

    Returns {"page": int, "bbox": [x0, top, x1, bottom] | None} on a match
    (bbox may legitimately be None -- see the Eval Bbox Coverage Guard's B8
    table-chunk case), or None if the document_id has no cached nodes or no
    node matches clause_id exactly.

    A clause_id can match MORE THAN ONE node -- confirmed live for
    AS/NZS 3500.2:2021::6.6.1, which has both its own text-anchor chunk
    (is_table=False, bbox present) and its associated Table 6.6.1 chunk
    (is_table=True, bbox=None). This function deliberately prefers the
    non-table match when both exist: a bare clause reference like
    "AS 3500.2 Cl. 6.6.1" most naturally names the clause's own text, not
    incidentally one of the tables it contains. Falls back to the first
    match (which may be a table) only if no non-table match exists for that
    clause_id.
    """
    node = _find_clause_node(document_id, clause_id)
    if node is None:
        return None
    metadata = getattr(node, "metadata", None)
    if metadata is None and hasattr(node, "node"):
        metadata = getattr(node.node, "metadata", None)
    return {"page": (metadata or {}).get("page_number"), "bbox": (metadata or {}).get("bbox")}


def resolve_clause_text(document_id: str, clause_id: str) -> str | None:
    """Sibling of resolve_clause(), added for version-aware decay (Phase 2) --
    that feature compares a clause's own TEXT across two editions, which
    resolve_clause() has never returned (only page/bbox; confirmed by reading
    its implementation directly before assuming otherwise). Same exact-match
    scan via _find_clause_node(), same non-table-preferred resolution, so the
    page resolve_clause() would report and the text this function returns are
    always about the identical node. Returns the raw node text (no
    normalisation -- that is the caller's own, separately-testable concern,
    see backend/app/version_decay_store.py's _normalize_text()), or None on
    no match, same "None means unresolved" contract as resolve_clause()."""
    node = _find_clause_node(document_id, clause_id)
    if node is None:
        return None
    text = getattr(node, "text", None)
    if text is None and hasattr(node, "node"):
        text = getattr(node.node, "text", None)
    return text or ""


# ── Rebuild helpers ────────────────────────────────────────────────────────────

def rebuild_index(
    docs_dir: str,
    index_dir: str,
) -> Optional[VectorStoreIndex]:
    """Delete and rebuild the index for one category from source PDFs.

    Args:
        docs_dir: Path to the folder containing source PDF documents.
        index_dir: Path to the persisted index to delete and rebuild.

    Returns:
        A freshly built VectorStoreIndex, or None if no PDFs were found.
    """
    if os.path.isdir(index_dir):
        print(f"  Removing existing index at '{index_dir}' ...")
        shutil.rmtree(index_dir)

    print(f"  Building new index from '{docs_dir}' ...")
    index = build_or_load_index(docs_dir, index_dir)

    if index is not None:
        print(f"  Rebuild complete for '{index_dir}'.")
    else:
        print(f"  Rebuild skipped — no documents in '{docs_dir}'.")

    return index


def rebuild_all_indexes() -> dict[str, str]:
    """Rebuild all three knowledge-base indexes in sequence.

    Returns:
        Dict mapping each category name to "success", "no documents",
        or "error: <message>".
    """
    results: dict[str, str] = {}

    for category, (docs_dir, index_dir) in CATEGORIES.items():
        print(f"\nRebuilding '{category}' ...")
        try:
            index = rebuild_index(docs_dir, index_dir)
            results[category] = "success" if index is not None else "no documents"
        except Exception as exc:
            results[category] = f"error: {exc}"
            print(f"  ERROR rebuilding '{category}': {exc}")

    return results


def load_all_indexes() -> dict[str, Optional[VectorStoreIndex]]:
    """Load all three indexes (build from scratch if not yet persisted).

    Returns:
        Dict mapping each category name to a VectorStoreIndex or None.
    """
    result: dict[str, Optional[VectorStoreIndex]] = {}

    for category, (docs_dir, index_dir) in CATEGORIES.items():
        print(f"Loading '{category}' index ...")
        result[category] = build_or_load_index(docs_dir, index_dir)

    loaded = [k for k, v in result.items() if v is not None]
    empty = [k for k, v in result.items() if v is None]

    if loaded:
        print(f"Indexes ready: {', '.join(loaded)}")
    if empty:
        print(f"No documents yet for: {', '.join(empty)}")

    return result


# ── CLI entry point ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Meridian — rebuilding all document indexes")
    print("=" * 50)

    results = rebuild_all_indexes()

    print("\n" + "=" * 50)
    print("Results:")
    for category, status in results.items():
        print(f"  {category}: {status}")
    print("\nLaunch the app with: streamlit run app.py")
