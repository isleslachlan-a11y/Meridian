"""Summarise logs/query_log.jsonl -- query router decisions and fast-path /
multi-doc effectiveness.

Reports route distribution, router confidence, fast-path escalation rate,
multi-doc escalation rate, and per-route output-token / latency comparisons
(concise / fast_path / fast_path_escalated / multi_doc / multi_doc_escalated /
agent / cached).

Run: python scripts/routing_report.py
"""

import json
import os
import sys
from collections import Counter, defaultdict

LOG_PATH = os.path.join("logs", "query_log.jsonl")

ROUTE_ORDER = [
    "concise", "fast_path", "fast_path_escalated",
    "multi_doc", "multi_doc_escalated", "agent", "cached",
]

# A multi_doc escalation rate above this means the classifier is sending
# sequential queries into the single-shot multi_doc tier too often -- tighten
# the router's multi_doc criteria or raise ROUTER_MULTI_DOC_THRESHOLD.
MULTI_DOC_ESCALATION_WARN_THRESHOLD = 0.20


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
    print("Meridian -- Query Routing Report")
    print("=" * 33)
    print(f"Source: {LOG_PATH}")
    print(f"Total queries: {n}")

    if n == 0:
        return

    # Records logged before the router existed have no "route" key — the
    # QueryRecord dataclass default ("agent") describes their actual behaviour.
    routes = [r.get("route", "agent") for r in records]
    route_counts = Counter(routes)

    print()
    print("Route distribution")
    for route in ROUTE_ORDER:
        count = route_counts.get(route, 0)
        if count:
            print(f"  {route:<22} {count:>3}  ({100 * count / n:.1f}%)")
    other = sum(c for r, c in route_counts.items() if r not in ROUTE_ORDER)
    if other:
        print(f"  {'(other)':<22} {other:>3}  ({100 * other / n:.1f}%)")

    fast_path = route_counts.get("fast_path", 0)
    escalated = route_counts.get("fast_path_escalated", 0)
    fast_path_attempts = fast_path + escalated
    print()
    print("Fast-path escalation")
    if fast_path_attempts:
        print(f"  Attempts: {fast_path_attempts}  Escalated: {escalated}  "
              f"({100 * escalated / fast_path_attempts:.1f}%)")
    else:
        print("  No fast_path attempts recorded")

    multi_doc = route_counts.get("multi_doc", 0)
    multi_doc_escalated = route_counts.get("multi_doc_escalated", 0)
    multi_doc_attempts = multi_doc + multi_doc_escalated
    print()
    print("Multi-doc escalation")
    if multi_doc_attempts:
        multi_doc_rate = multi_doc_escalated / multi_doc_attempts
        print(f"  Attempts: {multi_doc_attempts}  Escalated: {multi_doc_escalated}  "
              f"({100 * multi_doc_rate:.1f}%)")
        if multi_doc_rate > MULTI_DOC_ESCALATION_WARN_THRESHOLD:
            print(
                f"  WARNING: escalation rate exceeds "
                f"{100 * MULTI_DOC_ESCALATION_WARN_THRESHOLD:.0f}% -- the "
                "classifier may be sending sequential queries into the "
                "single-shot multi_doc tier. Tighten multi_doc criteria or "
                "raise ROUTER_MULTI_DOC_THRESHOLD in rag/router.py."
            )
    else:
        print("  No multi_doc attempts recorded")

    confidences = [r["route_confidence"] for r in records
                    if r.get("route_confidence") is not None]
    print()
    print("Router confidence (standard/detailed routing decisions)")
    if confidences:
        print(f"  n={len(confidences)}  mean={_mean(confidences):.2f}  "
              f"p50={_percentile(confidences, 50):.2f}  "
              f"p10={_percentile(confidences, 10):.2f}")
    else:
        print("  n/a (no router decisions recorded)")

    print()
    print("Per-route output tokens / latency (median)")
    print(f"  {'route':<22} {'n':>3}  {'out_tok':>9}  {'total_ms':>10}  {'first_tok_ms':>13}")
    by_route: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_route[r.get("route", "agent")].append(r)
    for route in ROUTE_ORDER:
        recs = by_route.get(route, [])
        if not recs:
            continue
        out_tok = [r["token_counts"]["output"] for r in recs
                   if r.get("token_counts", {}).get("output") is not None]
        total_ms = [r["timings_ms"]["total"] for r in recs
                    if r.get("timings_ms", {}).get("total") is not None]
        first_tok_ms = [r["timings_ms"]["first_token"] for r in recs
                        if r.get("timings_ms", {}).get("first_token") is not None]
        out_str = f"{_percentile(out_tok, 50):.0f}" if out_tok else "n/a"
        total_str = f"{_percentile(total_ms, 50):.0f}" if total_ms else "n/a"
        first_str = f"{_percentile(first_tok_ms, 50):.0f}" if first_tok_ms else "n/a"
        print(f"  {route:<22} {len(recs):>3}  {out_str:>9}  {total_str:>10}  {first_str:>13}")

    print()
    print("Most recent routing decisions (up to 10)")
    for r in records[-10:]:
        route = r.get("route", "agent")
        reason = r.get("route_reason") or ""
        conf = r.get("route_confidence")
        conf_str = f"{conf:.2f}" if conf is not None else "-"
        query = r.get("query", "")[:60]
        print(f"  [{route:<20} conf={conf_str}] {query!r}")
        if reason:
            print(f"      reason: {reason}")

    print()
    errors = [r for r in records if r.get("error")]
    print(f"Errors: {len(errors)} / {n}")


if __name__ == "__main__":
    main()
