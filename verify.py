"""
Meridian — Index verification script.
Run after any index rebuild to confirm test queries return substantive responses.

Usage:
    python verify.py

Requires a built index at index_storage/standards/.
"""

from __future__ import annotations

_TEST_QUERIES = [
    "What does clause 3.10.1 say about discharge location?",
    "What ventilation rate is required for an office per AS 1668.2?",
    "What are the requirements for carpark ventilation?",
    "What is the minimum outside air requirement?",
    "What does Table 3.3 contain?",
]

_DIVIDER = "-" * 70


def main() -> None:
    print("Meridian — Index Verification")
    print("=" * 70)
    print("Loading standards index (load path only, no rebuild)...\n")

    try:
        from rag.indexer import CATEGORIES, build_or_load_index, get_query_engine
    except Exception as exc:
        print(f"ERROR: Could not import indexer: {exc}")
        return

    docs_dir, index_dir = CATEGORIES["standards"]
    index = build_or_load_index(docs_dir, index_dir)

    if index is None:
        print(
            "ERROR: Standards index not found or empty.\n"
            "Run rebuild before verifying:\n"
            "  python -c \"from rag.indexer import rebuild_index; "
            "rebuild_index('documents/standards', 'index_storage/standards')\""
        )
        return

    query_engine = get_query_engine(index=index, index_dir=index_dir)

    print(f"\nRunning {len(_TEST_QUERIES)} test queries...\n")
    passed = 0

    for i, q in enumerate(_TEST_QUERIES, 1):
        print(f"Query {i}: {q}")
        try:
            response = query_engine.query(q)
            text = str(response).strip()
        except Exception as exc:
            text = f"ERROR: {exc}"

        if len(text) > 100:
            print("RETRIEVED: YES")
            passed += 1
        else:
            print("RETRIEVED: NO (possible extraction failure)")

        print(text[:300])
        print(_DIVIDER)

    print(f"\n{passed}/{len(_TEST_QUERIES)} queries returned substantive responses")

    if passed == len(_TEST_QUERIES):
        print("All passed — index is healthy. Start the Streamlit app:")
        print("  streamlit run app.py")
    else:
        print(
            "Some queries failed. Check diagnose.py output and confirm "
            "PDFMinerReader extracted text correctly:\n"
            "  python diagnose.py"
        )


if __name__ == "__main__":
    main()
