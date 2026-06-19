"""Step 4.2: Rebuild index_storage/standards (AS1668.2, AS1668.4, NCC_vol1, AS3500 Parts 1-4)
and load index_storage/design_guides (AIRAH Handbook) to populate _custom_node_cache for
all 8 specific-parser documents. Print cache summary for regression check."""

from rag.indexer import rebuild_index, build_or_load_index, _custom_node_cache

print("=== Rebuilding documents/standards -> index_storage/standards ===")
rebuild_index("documents/standards", "index_storage/standards")

print("\n=== Loading documents/design_guides -> index_storage/design_guides ===")
build_or_load_index("documents/design_guides", "index_storage/design_guides")

print("\n=== _custom_node_cache summary ===")
for doc_id, nodes in _custom_node_cache.items():
    print(f"{doc_id!r}: {len(nodes)} chunks")
print(f"\nTotal documents in cache: {len(_custom_node_cache)}")
