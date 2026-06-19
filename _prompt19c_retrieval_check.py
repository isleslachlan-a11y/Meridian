"""Step 4.3: Direct retrieval validation via get_custom_retriever() for AS3500 Parts 1-4,
using corrected 2021 clause targets confirmed by the parser this session."""

from rag.indexer import build_or_load_index, get_custom_retriever, _custom_node_cache

build_or_load_index("documents/standards", "index_storage/standards")
build_or_load_index("documents/design_guides", "index_storage/design_guides")

CHECKS = [
    ("AS/NZS 3500.1:2021", "minimum residual pressure required at outlets", "3.3.2"),
    ("AS/NZS 3500.2:2021", "minimum grade for sanitary drainage pipes", "3.4.1"),
    ("AS/NZS 3500.3:2021", "sizing of gutters and downpipes for roof drainage", None),
    ("AS/NZS 3500.4:2021", "maximum outlet temperature for a thermostatic mixing valve", "10.2"),
]

print("Documents in _custom_node_cache:")
for doc_id, nodes in _custom_node_cache.items():
    print(f"  {doc_id!r}: {len(nodes)} chunks")

for doc_id, query, expected in CHECKS:
    print(f"\n=== {doc_id} ===")
    print(f"query: {query!r}  expected_clause: {expected}")
    if doc_id not in _custom_node_cache:
        print("  NOT IN CACHE")
        continue
    retriever = get_custom_retriever(doc_id, top_k=12)
    results = retriever.retrieve(query)
    for r in results[:6]:
        meta = r.node.metadata
        print(f"  score={r.score:.4f} clause_id={meta.get('clause_id')!r} "
              f"title={(meta.get('clause_title') or meta.get('section_title'))!r} "
              f"is_table={meta.get('is_table')}")
