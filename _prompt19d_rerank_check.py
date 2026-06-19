"""Prompt 19d Step 3.1: re-measure S1/S3/S4/S5 + Part2-grade with the
cross-encoder rerank pass (agent.orchestrator._rerank) applied, mirroring
the exact retrieval pipeline used by answer_fast_path():

  _retrieve_fast_path_parallel(expanded_query, indexes, document_id)
      -> _rerank(query, all_nodes, keep_top_n=12)

Prints the post-rerank top-5 (clause_id, title, source_doc, score) for each
query so the new ranking can be compared against the Prompt 19c findings.
"""

from __future__ import annotations

import sys

sys.stdout.reconfigure(encoding="utf-8")

from agent.direct_retriever import _detect_document_id, _expand_query, _retrieve_fast_path_parallel
from agent.orchestrator import _cached_load_indexes, _rerank, reset_query_instrumentation, STANDARD_CONFIG
from rag.router import classify_query

QUERIES = [
    ("S1", "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?"),
    ("S3", "What does AS/NZS 3500.4 require for hot water storage temperature?"),
    ("S4", "What is the minimum air change rate required for a carpark under AS 1668.2?"),
    ("S5", "What is the maximum outlet temperature for a thermostatic mixing valve under AS 3500.4?"),
    ("Part2-grade", "What is the minimum grade required for sanitary drainage pipes under AS/NZS 3500.2?"),
]


def main() -> None:
    indexes = _cached_load_indexes()

    for label, query in QUERIES:
        print(f"\n{'=' * 70}\n{label}\n{query}\n{'=' * 70}")

        route_decision = classify_query(query, "")
        print(f"route={route_decision.route} confidence={route_decision.confidence:.2f} "
              f"target_documents={route_decision.target_documents}")

        reset_query_instrumentation(STANDARD_CONFIG["model"])

        expanded_query = _expand_query(query)
        document_id = route_decision.target_documents[0] if route_decision.target_documents else None
        if document_id is None:
            document_id = _detect_document_id(query)
        print(f"document_id: {document_id}")

        all_nodes = _retrieve_fast_path_parallel(expanded_query, indexes, document_id)
        print(f"pre-rerank candidate count: {len(all_nodes)}")

        reranked = _rerank(query, all_nodes, keep_top_n=12)

        print("post-rerank top-5:")
        for n in reranked[:5]:
            meta = n.node.metadata
            clause_id = meta.get("clause_id")
            title = meta.get("clause_title") or meta.get("section_title")
            source = meta.get("standard") or meta.get("source_file")
            print(f"  score={n.score:.4f}  clause_id={clause_id!r}  title={title!r}  source={source!r}")


if __name__ == "__main__":
    main()
