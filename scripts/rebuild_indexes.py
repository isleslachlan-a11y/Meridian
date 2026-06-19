"""
Meridian — Index Rebuild Script (Prompt 15 revision)
=====================================================
Rebuilds all FAISS indexes as IndexIVFPQ with:
  - Dynamic nlist scaling (no clustering warnings)
  - Windows-safe file replacement (directory-level move + copy, not os.replace)
  - Verified write before any destructive operation
  - Per-index nprobe scaled proportionally to nlist

Run after any change to the document corpus:
    python scripts/rebuild_indexes.py

Safe to re-run. Preserves the original index in {index_dir}_flat_backup before replacing.
Requires: faiss-cpu, llama-index-vector-stores-faiss

Index format: reads embeddings from LlamaIndex SimpleVectorStore JSON
  (default__vector_store.json) — the format used by the current ingestion pipeline.
  The faiss.index binary and faiss_id_map.json produced here are consumed by
  agent/orchestrator.py _load_index_faiss_mmap() for near-instant cold start.
"""

import json
import os
import shutil
import time

import faiss
import numpy as np

# ── Configuration ────────────────────────────────────────────────────────────────

INDEX_ROOT = "index_storage"

INDEX_PATHS: dict[str, str] = {
    "standards":      os.path.join(INDEX_ROOT, "standards"),
    "design_guides":  os.path.join(INDEX_ROOT, "design_guides"),
    "firm_knowledge": os.path.join(INDEX_ROOT, "firm_knowledge"),
}

# IVF-PQ parameters
# m: number of PQ sub-quantisers. Must divide embedding dim d evenly.
#    bge-small-en-v1.5 → d=384 → 384/48=8 ✓  Update if embedding model changes.
M_PQ  = 48
NBITS = 8   # bits per sub-quantiser — 8 is standard

# Minimum training points per centroid (FAISS requirement — violation causes warnings)
MIN_POINTS_PER_CENTROID = 39

# nprobe as a fraction of nlist — higher = better recall, slower query
NPROBE_FRACTION = 0.12   # 12% of nlist, minimum 4

# File names
VS_JSON_FILE   = "default__vector_store.json"
FAISS_BIN_FILE = "faiss.index"
FAISS_MAP_FILE = "faiss_id_map.json"


# ── Parameter helpers ─────────────────────────────────────────────────────────────

def _compute_nlist(ntotal: int) -> int:
    """Compute nlist satisfying FAISS's MIN_POINTS_PER_CENTROID constraint.

    Rules:
      - max_nlist = ntotal // MIN_POINTS_PER_CENTROID (FAISS hard requirement)
      - ideal     = sqrt(ntotal) (good IVF partitioning rule of thumb)
      - nlist     = min(ideal, max_nlist) — never triggers clustering warning
      - minimum of 4 for degenerate tiny corpora
    """
    max_nlist = ntotal // MIN_POINTS_PER_CENTROID
    ideal     = int(ntotal ** 0.5)
    nlist     = min(ideal, max_nlist)
    return max(4, nlist)


def _compute_nprobe(nlist: int) -> int:
    """nprobe proportional to nlist — scales with index size."""
    return max(4, int(nlist * NPROBE_FRACTION))


def _find_valid_m(d: int) -> int:
    """Find largest m ≤ d//8 that divides d evenly (fallback for unusual dims)."""
    for m in range(d // 8, 0, -1):
        if d % m == 0:
            return m
    return 1


# ── Windows-safe directory replacement ───────────────────────────────────────────

def _windows_safe_replace(src_dir: str, dst_dir: str, backup_dir: str) -> None:
    """Replace dst_dir with src_dir, keeping a backup.

    Windows cannot rename a directory if any handle inside it is open, and
    os.replace() fails if the destination already exists as a directory.
    Strategy:
      1. Verify the rebuilt FAISS index is readable before touching the original.
      2. Move original → backup (delete old backup first if present).
      3. Copy src → dst (copy, not rename — avoids cross-volume / lock issues).
      4. Delete the temporary src dir.

    Not atomic, but each step is verified so partial failures are detectable
    and the original is always preserved in backup_dir.
    """
    # Step 1 — verify before touching original
    new_faiss_path = os.path.join(src_dir, FAISS_BIN_FILE)
    if not os.path.exists(new_faiss_path):
        raise FileNotFoundError(
            f"Rebuilt FAISS binary not found at {new_faiss_path} — aborting"
        )

    test_idx = faiss.read_index(new_faiss_path)
    if test_idx.ntotal == 0:
        raise ValueError("Rebuilt index has 0 vectors — aborting")
    print(f"   ✓ Verified rebuilt index: {test_idx.ntotal:,} vectors")
    del test_idx

    # Step 2 — remove stale backup then move current → backup
    if os.path.exists(backup_dir):
        shutil.rmtree(backup_dir)
        print(f"   Removed old backup: {os.path.basename(backup_dir)}")

    if os.path.exists(dst_dir):
        time.sleep(0.2)   # brief pause to let Windows release any open handles
        shutil.move(dst_dir, backup_dir)
        print(f"   Moved original to backup: {os.path.basename(backup_dir)}")

    # Step 3 — copy rebuilt → destination
    shutil.copytree(src_dir, dst_dir)
    print(f"   Copied rebuilt index to: {dst_dir}")

    # Step 4 — delete temp
    shutil.rmtree(src_dir)
    print(f"   Removed temp dir: {os.path.basename(src_dir)}")


# ── Core rebuild ──────────────────────────────────────────────────────────────────

def rebuild_one(name: str, index_dir: str) -> str:
    """Rebuild one index as IVF-PQ FAISS. Returns a status string."""
    print(f"\n{'='*60}")
    print(f"  Rebuilding: {name}")
    print(f"{'='*60}")

    if not os.path.isdir(index_dir):
        print(f"  ⚠  Directory not found: {index_dir}")
        return "skipped — directory not found"

    vs_json_path = os.path.join(index_dir, VS_JSON_FILE)
    if not os.path.exists(vs_json_path):
        print(f"  ⚠  No {VS_JSON_FILE} found — index has not been built yet")
        return "skipped — no vector store JSON (run rebuild_all_indexes() first)"

    t0 = time.time()

    # ── Load embeddings from SimpleVectorStore JSON ───────────────────────────
    print("  Loading embeddings from JSON ...", end=" ", flush=True)
    with open(vs_json_path, encoding="utf-8") as f:
        vs_data = json.load(f)

    embedding_dict: dict = vs_data.get("embedding_dict", {})
    if not embedding_dict:
        print()
        return "skipped — embedding_dict is empty"

    node_ids = list(embedding_dict.keys())
    ntotal   = len(node_ids)
    vectors  = np.array([embedding_dict[nid] for nid in node_ids], dtype="float32")
    d        = vectors.shape[1]
    print(f"done  ({ntotal:,} vectors, dim={d}, {time.time()-t0:.1f}s)")

    # ── Compute IVF-PQ parameters ─────────────────────────────────────────────
    nlist  = _compute_nlist(ntotal)
    nprobe = _compute_nprobe(nlist)
    m      = M_PQ if d % M_PQ == 0 else _find_valid_m(d)

    max_safe_nlist = ntotal // MIN_POINTS_PER_CENTROID
    print(f"  IVF-PQ parameters:")
    print(f"    nlist  = {nlist}  (max safe = {max_safe_nlist} for {MIN_POINTS_PER_CENTROID} pts/centroid)")
    print(f"    nprobe = {nprobe}  ({NPROBE_FRACTION*100:.0f}% of nlist)")
    print(f"    m      = {m}  nbits = {NBITS}")

    # ── Train and build IVF-PQ index ──────────────────────────────────────────
    print("  Training ...", end=" ", flush=True)
    t1 = time.time()

    quantizer = faiss.IndexFlatL2(d)
    ivfpq     = faiss.IndexIVFPQ(quantizer, d, nlist, m, NBITS)
    ivfpq.train(vectors)
    ivfpq.add(vectors)
    ivfpq.nprobe = nprobe

    print(f"done  ({time.time()-t1:.1f}s, {ivfpq.ntotal:,} vectors indexed)")

    # ── Write to a temp directory ─────────────────────────────────────────────
    tmp_dir = index_dir + "_rebuild_tmp"
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir)
    os.makedirs(tmp_dir)

    # New FAISS binary
    faiss.write_index(ivfpq, os.path.join(tmp_dir, FAISS_BIN_FILE))

    # ID mapping: faiss sequential int ID → LlamaIndex node UUID string
    id_map = {str(i): nid for i, nid in enumerate(node_ids)}
    with open(os.path.join(tmp_dir, FAISS_MAP_FILE), "w", encoding="utf-8") as f:
        json.dump(id_map, f)

    # All other LlamaIndex metadata files (docstore.json, index_store.json, etc.)
    # Keep default__vector_store.json for fallback if FAISS load fails at runtime.
    for fname in os.listdir(index_dir):
        if fname not in (FAISS_BIN_FILE, FAISS_MAP_FILE):
            shutil.copy2(
                os.path.join(index_dir, fname),
                os.path.join(tmp_dir, fname),
            )

    print(f"  Written to temp dir. Applying Windows-safe replacement ...")

    # ── Directory-level replacement (Windows-safe) ─────────────────────────────
    backup_dir = index_dir + "_flat_backup"
    _windows_safe_replace(
        src_dir    = tmp_dir,
        dst_dir    = index_dir,
        backup_dir = backup_dir,
    )

    # ── Report ────────────────────────────────────────────────────────────────
    faiss_mb = os.path.getsize(os.path.join(index_dir, FAISS_BIN_FILE)) / 1024 / 1024
    json_mb  = os.path.getsize(os.path.join(index_dir, VS_JSON_FILE))   / 1024 / 1024
    elapsed  = time.time() - t0

    print(f"  ✓ {name}: FAISS binary = {faiss_mb:.1f} MB  "
          f"(JSON = {json_mb:.1f} MB preserved)  [{elapsed:.1f}s total]")
    print(f"    Flat backup: {os.path.basename(backup_dir)}")
    return "success"


# ── Entry point ───────────────────────────────────────────────────────────────────

def main() -> None:
    # Ensure we run from the meridian/ project root, not from scripts/
    script_dir   = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    os.chdir(project_root)

    print("\nMeridian — Index Rebuild (P15 revision)")
    print(f"FAISS {faiss.__version__}  "
          f"M_PQ={M_PQ}  NBITS={NBITS}  "
          f"MIN_PTS_PER_CENTROID={MIN_POINTS_PER_CENTROID}")
    print("=" * 60)

    results: dict[str, str] = {}
    for name, path in INDEX_PATHS.items():
        try:
            results[name] = rebuild_one(name, path)
        except Exception as exc:
            results[name] = f"FAILED: {exc}"
            print(f"\n  ✗ {name}: {exc}")

    print(f"\n{'='*60}")
    print("  Summary")
    print(f"{'='*60}")
    for name, status in results.items():
        icon = "✓" if status == "success" else ("·" if status.startswith("skipped") else "✗")
        print(f"  {icon} {name:<20} {status}")

    any_success = any(s == "success" for s in results.values())
    if any_success:
        print("\nRestart Streamlit to load the rebuilt indexes.")
        print("Cold start should now be <5s (was ~45s).")
        print("\nTo verify: python scripts/inspect_index.py")
        print("           All indexes should show IndexIVFPQ.")
    else:
        print("\nNo indexes rebuilt.")
        print("Run: python -c \"from rag.indexer import rebuild_all_indexes; rebuild_all_indexes()\"")
        print("     to build the LlamaIndex indexes first, then re-run this script.")

    print(f"\nTo restore any index from backup:")
    print(f"  # Windows (PowerShell):")
    print(f"  Remove-Item index_storage\\<name> -Recurse -Force")
    print(f"  Rename-Item index_storage\\<name>_flat_backup index_storage\\<name>")


if __name__ == "__main__":
    main()
