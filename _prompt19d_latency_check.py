"""Prompt 19d Step 3.2: fresh fast_path latency sample with the fixed
rag.indexer.get_cached_reranker() import in place (post-Prompt-19d fix).

Re-runs S5 (the most latency-sensitive fast_path query, per Step 3.1) end to
end via the real answer_fast_path() pipeline (incl. Sonnet synthesis) and
logs the result to logs/query_log.jsonl via the same run_one() helper used
by Prompt 19c, so scripts/timing_report.py picks it up.
"""

from __future__ import annotations

import sys

sys.stdout.reconfigure(encoding="utf-8")

from scripts._prompt19_validation import run_one

if __name__ == "__main__":
    run_one("S5-19d", "What is the maximum outlet temperature for a thermostatic mixing valve under AS 3500.4?")
