"""Prompt 20 Step 3: mine negative feedback for systemic retrieval/routing issues.

Joins feedback.jsonl ("negative" entries, new schema with query_id) to
logs/query_log.jsonl on query_id, then reports:

  1. Non-ML diagnostics (always run): negative-rating rate grouped by
     route, response_mode, and retrieved source_doc.
  2. Query clustering (only run when there are enough negative ratings to
     be meaningful -- see MIN_NEGATIVE_FOR_CLUSTERING below): embeds each
     negative query with the app's embedding model (BAAI/bge-small-en-v1.5)
     and clusters with sklearn AgglomerativeClustering, printing per-cluster
     member queries, dominant source_doc/route, and mean retrieval score.

CAVEAT: clustering is only meaningful with roughly 30-50+ negative ratings.
Below that, clusters are mostly noise -- this script prints the non-ML
diagnostics only and skips clustering, with a note explaining why.

Usage:
    ./venv/Scripts/python.exe scripts/error_analysis.py
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FEEDBACK_LOG = "feedback.jsonl"
QUERY_LOG = os.path.join("logs", "query_log.jsonl")

# Below this many negative ratings, AgglomerativeClustering output is mostly
# noise -- too few points for distance_threshold to separate meaningful
# groups from one-off outliers.
MIN_NEGATIVE_FOR_CLUSTERING = 30

# Cosine-distance threshold for AgglomerativeClustering (average linkage).
CLUSTER_DISTANCE_THRESHOLD = 0.35


def _load_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def _print_rate_table(title: str, negatives: Counter, totals: Counter) -> None:
    print(f"\n{title}")
    if not totals:
        print("  (no data)")
        return
    for key in sorted(totals, key=totals.__getitem__, reverse=True):
        n = negatives.get(key, 0)
        t = totals[key]
        rate = (n / t * 100) if t else 0.0
        print(f"  {key}: {n}/{t} negative ({rate:.1f}%)")


def main() -> None:
    feedback_entries = _load_jsonl(FEEDBACK_LOG)
    query_log_entries = _load_jsonl(QUERY_LOG)
    query_log_by_id = {e["query_id"]: e for e in query_log_entries if "query_id" in e}

    legacy_skipped = 0
    negatives: list[dict] = []  # joined (feedback_entry, query_log_record) pairs
    unmatched = 0

    for entry in feedback_entries:
        query_id = entry.get("query_id")
        if not query_id:
            legacy_skipped += 1
            continue
        if entry.get("rating") != "negative":
            continue
        record = query_log_by_id.get(query_id)
        if record is None:
            unmatched += 1
            continue
        negatives.append({"feedback": entry, "record": record})

    print(f"{'=' * 70}")
    print("Meridian error analysis")
    print(f"{'=' * 70}")
    print(f"query_log.jsonl records: {len(query_log_entries)}")
    print(f"feedback.jsonl entries: {len(feedback_entries)} "
          f"(legacy/no-query_id skipped: {legacy_skipped})")
    print(f"negative ratings joined to query_log: {len(negatives)} "
          f"(unmatched query_id: {unmatched})")

    # ── Non-ML diagnostics ──────────────────────────────────────────────
    totals_by_route = Counter(e.get("route", "unknown") for e in query_log_entries)
    totals_by_mode = Counter(e.get("response_mode", "unknown") for e in query_log_entries)
    totals_by_doc = Counter()
    for e in query_log_entries:
        for chunk in e.get("retrieved_chunks", []):
            doc = chunk.get("source_doc")
            if doc:
                totals_by_doc[doc] += 1

    neg_by_route = Counter(n["record"].get("route", "unknown") for n in negatives)
    neg_by_mode = Counter(n["record"].get("response_mode", "unknown") for n in negatives)
    neg_by_doc = Counter()
    for n in negatives:
        for chunk in n["record"].get("retrieved_chunks", []):
            doc = chunk.get("source_doc")
            if doc:
                neg_by_doc[doc] += 1

    _print_rate_table("Negative-rating rate by route:", neg_by_route, totals_by_route)
    _print_rate_table("Negative-rating rate by response_mode:", neg_by_mode, totals_by_mode)
    _print_rate_table("Negative-rating rate by retrieved source_doc:", neg_by_doc, totals_by_doc)

    # ── Clustering ────────────────────────────────────────────────────────
    print(f"\n{'=' * 70}")
    print("Query clustering")
    print(f"{'=' * 70}")

    if len(negatives) < MIN_NEGATIVE_FOR_CLUSTERING:
        print(
            f"Only {len(negatives)} negative rating(s) joined -- need at least "
            f"{MIN_NEGATIVE_FOR_CLUSTERING} for clustering to be meaningful. "
            "Skipping clustering; rely on the rate tables above and individual "
            "case review (scripts/feedback_to_eval.py) until more feedback "
            "accumulates."
        )
        return

    from sklearn.cluster import AgglomerativeClustering

    # Triggers Settings.embed_model = HuggingFaceEmbedding(BAAI/bge-small-en-v1.5)
    # via rag.indexer's module-level Settings configuration.
    import rag.indexer  # noqa: F401
    from llama_index.core import Settings

    queries = [n["record"].get("query", "") for n in negatives]
    embeddings = [Settings.embed_model.get_text_embedding(q) for q in queries]

    clustering = AgglomerativeClustering(
        n_clusters=None,
        distance_threshold=CLUSTER_DISTANCE_THRESHOLD,
        metric="cosine",
        linkage="average",
    )
    labels = clustering.fit_predict(embeddings)

    clusters: dict[int, list[int]] = defaultdict(list)
    for idx, label in enumerate(labels):
        clusters[label].append(idx)

    print(f"{len(negatives)} negative queries -> {len(clusters)} clusters "
          f"(distance_threshold={CLUSTER_DISTANCE_THRESHOLD})")

    for label, indices in sorted(clusters.items(), key=lambda kv: -len(kv[1])):
        members = [negatives[i] for i in indices]
        docs = Counter()
        routes = Counter()
        scores = []
        for m in members:
            for chunk in m["record"].get("retrieved_chunks", []):
                if chunk.get("source_doc"):
                    docs[chunk["source_doc"]] += 1
                if chunk.get("score") is not None:
                    scores.append(chunk["score"])
            routes[m["record"].get("route", "unknown")] += 1

        mean_score = sum(scores) / len(scores) if scores else None
        print(f"\nCluster {label} ({len(members)} queries):")
        for m in members:
            print(f"  - {m['record'].get('query', '')!r}")
        print(f"  dominant source_doc: {docs.most_common(3)}")
        print(f"  dominant route: {routes.most_common(2)}")
        print(f"  mean retrieval score: {mean_score}")


if __name__ == "__main__":
    main()
