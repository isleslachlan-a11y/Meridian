"""
Audit Meridian index format and file sizes.

Run before rebuild_indexes.py to understand the current state:
    python scripts/inspect_index.py

Reports per index:
  - Format: SimpleVectorStore JSON or FAISS binary
  - Vector count and embedding dimension
  - File sizes
  - Whether FAISS rebuild is recommended
"""

import json
import os
import sys

INDEX_ROOT = "index_storage"

CATEGORIES = {
    "standards":     os.path.join(INDEX_ROOT, "standards"),
    "design_guides": os.path.join(INDEX_ROOT, "design_guides"),
    "firm_knowledge": os.path.join(INDEX_ROOT, "firm_knowledge"),
}

# ── File names ──────────────────────────────────────────────────────────────────
VS_JSON_FILE   = "default__vector_store.json"
DOCSTORE_FILE  = "docstore.json"
IDXSTORE_FILE  = "index_store.json"
FAISS_BIN_FILE = "faiss.index"
FAISS_MAP_FILE = "faiss_id_map.json"


def _fmt_size(path: str) -> str:
    try:
        sz = os.path.getsize(path)
        for unit in ("B", "KB", "MB", "GB"):
            if sz < 1024:
                return f"{sz:.1f} {unit}"
            sz /= 1024
        return f"{sz:.1f} GB"
    except OSError:
        return "N/A"


def inspect_one(name: str, index_dir: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {name.upper()}")
    print(f"  Path: {index_dir}")
    print(f"{'='*60}")

    if not os.path.isdir(index_dir):
        print("  STATUS: NOT FOUND (no documents indexed yet)")
        return

    files = os.listdir(index_dir)
    print(f"  Files:")
    for fname in sorted(files):
        fpath = os.path.join(index_dir, fname)
        print(f"    {fname:<40} {_fmt_size(fpath)}")

    # ── Detect format ─────────────────────────────────────────────────────────
    has_faiss = os.path.exists(os.path.join(index_dir, FAISS_BIN_FILE))
    has_vs_json = os.path.exists(os.path.join(index_dir, VS_JSON_FILE))

    print()
    if has_faiss:
        print("  FORMAT: FAISS binary (fast mmap load available)")
        try:
            import faiss
            idx = faiss.read_index(os.path.join(index_dir, FAISS_BIN_FILE))
            print(f"  FAISS type:  {type(idx).__name__}")
            print(f"  ntotal:      {idx.ntotal:,}")
            print(f"  d (dim):     {idx.d}")
        except ImportError:
            print("  (faiss-cpu not installed — run: pip install faiss-cpu)")
        except Exception as e:
            print(f"  (FAISS read error: {e})")
    elif has_vs_json:
        print("  FORMAT: SimpleVectorStore JSON (slow load — rebuild recommended)")
        try:
            vs_path = os.path.join(index_dir, VS_JSON_FILE)
            with open(vs_path, encoding="utf-8") as f:
                data = json.load(f)
            edict = data.get("embedding_dict", {})
            ntotal = len(edict)
            d = len(next(iter(edict.values()))) if edict else 0
            print(f"  ntotal:      {ntotal:,}")
            print(f"  d (dim):     {d}")
            json_mb = os.path.getsize(vs_path) / 1024 / 1024
            est_faiss_mb = ntotal * d * 4 / 1024 / 1024
            print(f"  JSON size:   {json_mb:.1f} MB")
            print(f"  Est. flat FAISS binary: {est_faiss_mb:.1f} MB")
            print(f"  Est. IVF-PQ FAISS binary: ~{est_faiss_mb * 0.1:.1f} MB (10× compression)")
            if ntotal > 0:
                import math
                nlist = min(128, max(64, int(math.sqrt(ntotal))))
                m = (d // 8) if (d % 8 == 0) else _find_valid_m(d)
                print(f"  Recommended IVF-PQ params: nlist={nlist}, m={m}, nbits=8")
        except Exception as e:
            print(f"  (Could not read vector store JSON: {e})")
    else:
        print("  FORMAT: EMPTY or UNKNOWN")

    # ── Docstore ──────────────────────────────────────────────────────────────
    docstore_path = os.path.join(index_dir, DOCSTORE_FILE)
    if os.path.exists(docstore_path):
        ds_mb = os.path.getsize(docstore_path) / 1024 / 1024
        print(f"  Docstore:    {ds_mb:.1f} MB")

    # ── Recommendation ────────────────────────────────────────────────────────
    print()
    if has_faiss:
        print("  ✓ FAISS index present. Run rebuild_indexes.py to regenerate if stale.")
    elif has_vs_json:
        print("  → RUN: python scripts/rebuild_indexes.py")
        print("    Expected speedup: 10-30× faster cold start")


def _find_valid_m(d: int) -> int:
    for m in range(d // 8, 0, -1):
        if d % m == 0:
            return m
    return 1


def main() -> None:
    # Run from the meridian/ directory
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    print("Meridian — Index Format Audit")
    for name, path in CATEGORIES.items():
        inspect_one(name, path)
    print("\n" + "="*60)
    print("Done. Run scripts/rebuild_indexes.py to convert to IVF-PQ FAISS.")


if __name__ == "__main__":
    main()
