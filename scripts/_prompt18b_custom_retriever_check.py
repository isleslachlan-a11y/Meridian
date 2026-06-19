"""Diagnostic for Prompt 18b Part 1.

Verifies:
  - _custom_node_cache (rag/indexer.py) is populated for custom-parsed
    documents after index load.
  - get_custom_retriever() ("metadata-aware BM25 over _custom_node_cache",
    aka the custom_bm25 path) returns sensible results for a query that
    targets a custom-parsed document (AS 1668.2).
  - What the ReActAgent's make_knowledge_tool() (automerge_fusion path)
    retrieves for the same query, via run_query(mode="standard"), and
    whether AS 1668.2 custom-parser-format chunk_ids appear there.

Run: PYTHONPATH=. venv/Scripts/python.exe scripts/_prompt18b_custom_retriever_check.py
"""

from __future__ import annotations

import time

from agent.orchestrator import _cached_load_indexes, get_query_instrumentation, run_query
from rag.indexer import _custom_node_cache, get_custom_retriever


def main() -> None:
    print("Loading indexes...")
    t0 = time.perf_counter()
    _cached_load_indexes()
    print(f"Indexes loaded in {time.perf_counter() - t0:.1f}s")

    print(f"\n_custom_node_cache keys: {list(_custom_node_cache.keys())}")
    for k, v in _custom_node_cache.items():
        print(f"  {k!r}: {len(v)} nodes")

    print("\n--- get_custom_retriever('AS 1668.2-2012', top_k=12) ---")
    retriever = get_custom_retriever("AS 1668.2-2012", top_k=12)
    print(f"retriever object: {retriever}")
    if retriever is not None:
        nodes = retriever.retrieve("kitchen exhaust hood face velocity")
        print(f"custom_bm25 returned {len(nodes)} nodes:")
        for n in nodes:
            cid = getattr(n.node, "node_id", None)
            print(f"  score={n.score:.4f}  id={cid}")

    print("\n--- run_query(mode='standard') via ReActAgent (automerge_fusion) ---")
    query = "What does AS 1668.2 require for kitchen exhaust hood face velocity?"
    t0 = time.perf_counter()
    full_response = ""
    for token in run_query(full_query=query, mode="standard", clean_query=query, history=[]):
        full_response += token
    elapsed = time.perf_counter() - t0

    inst = get_query_instrumentation() or {}
    print(f"elapsed={elapsed * 1000:.1f}ms")
    print(f"agent_iterations={inst.get('agent_iterations')}")
    chunks = inst.get("retrieved_chunks", [])
    print(f"retrieved_chunks: {len(chunks)}")
    for c in chunks:
        print(f"  {c}")
    print(f"\nresponse length: {len(full_response)} chars")
    print(f"response preview: {full_response[:600]!r}")


if __name__ == "__main__":
    main()
