"""Summarise logs/query_log.jsonl — latency percentiles, stage timings, cache hit rate.

Run: python scripts/timing_report.py
"""

import json
import os
import sys

LOG_PATH = os.path.join("logs", "query_log.jsonl")


def _percentile(values: list[float], pct: float) -> float:
    values = sorted(values)
    if not values:
        return float("nan")
    idx = int(round((pct / 100) * (len(values) - 1)))
    return values[idx]


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def _load_records(path: str) -> list[dict]:
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def main() -> None:
    if not os.path.exists(LOG_PATH):
        print(f"No query log found at {LOG_PATH}")
        sys.exit(1)

    records = _load_records(LOG_PATH)
    n = len(records)
    print("Meridian -- Query Timing Report")
    print("=" * 32)
    print(f"Source: {LOG_PATH}")
    print(f"Total queries: {n}")

    if n == 0:
        return

    total_ms = [r["timings_ms"]["total"] for r in records
                if r.get("timings_ms", {}).get("total") is not None]
    first_token_ms = [r["timings_ms"]["first_token"] for r in records
                       if r.get("timings_ms", {}).get("first_token") is not None]
    retrieval_ms = [r["timings_ms"]["retrieval"] for r in records
                     if r.get("timings_ms", {}).get("retrieval") is not None]
    agent_loop_ms = [r["timings_ms"]["agent_loop"] for r in records
                      if r.get("timings_ms", {}).get("agent_loop") is not None]
    synthesis_ms = [r["timings_ms"]["synthesis"] for r in records
                     if r.get("timings_ms", {}).get("synthesis") is not None]
    iterations = [r.get("agent_iterations", 0) for r in records]

    print()
    print("Latency (ms)")
    if total_ms:
        print(f"  Total       p50={_percentile(total_ms, 50):.1f}  "
              f"p90={_percentile(total_ms, 90):.1f}  (n={len(total_ms)})")
    else:
        print("  Total       n/a")
    if first_token_ms:
        print(f"  First token p50={_percentile(first_token_ms, 50):.1f}  "
              f"p90={_percentile(first_token_ms, 90):.1f}  (n={len(first_token_ms)})")
    else:
        print("  First token n/a")

    print()
    print("Agent")
    print(f"  Mean iterations: {_mean(iterations):.2f}")
    if retrieval_ms:
        print(f"  Mean retrieval time (ms):  {_mean(retrieval_ms):.1f}  (n={len(retrieval_ms)})")
    else:
        print("  Mean retrieval time (ms):  n/a")
    if agent_loop_ms:
        print(f"  Mean agent_loop time (ms): {_mean(agent_loop_ms):.1f}  (n={len(agent_loop_ms)})")
    else:
        print("  Mean agent_loop time (ms): n/a")
    if synthesis_ms:
        print(f"  Mean synthesis time (ms):  {_mean(synthesis_ms):.1f}  (n={len(synthesis_ms)})")
    else:
        print("  Mean synthesis time (ms):  n/a")

    print()
    print("Prompt cache")
    cache_read = [r["token_counts"]["cache_read"] for r in records
                   if r.get("token_counts", {}).get("cache_read") is not None]
    if cache_read:
        hits = sum(1 for v in cache_read if v > 0)
        print(f"  Cache hit rate: {100 * hits / len(cache_read):.1f}% "
              f"({hits}/{len(cache_read)} with cache data)")
    else:
        print("  Cache hit rate: n/a (no cache token data recorded)")

    print()
    errors = [r for r in records if r.get("error")]
    print(f"Errors: {len(errors)} / {n}")


if __name__ == "__main__":
    main()
