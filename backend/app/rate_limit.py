"""Minimal in-memory rate limiter (demo-request abuse protection).

A module-level dict, not Redis/a shared store -- deliberately simple for a
single low-traffic public endpoint. Known limitation, accepted rather than
hidden: state is per-process, so it resets on restart and does not
coordinate across multiple uvicorn workers/replicas. If this endpoint ever
needs to survive a multi-worker deployment, replace this with a shared
store (Redis, or a Postgres table) -- do not silently keep relying on this
module past that point, since it would then under-count and admit more
requests than the configured limit.
"""

from __future__ import annotations

import time

_hits: dict[str, list[float]] = {}


def check_rate_limit(key: str, max_requests: int, window_s: float) -> bool:
    """Returns True if `key` is still under its limit (and records this
    call as a hit), False if it has already hit max_requests within the
    last window_s seconds (does NOT record a hit for a rejected call, so a
    client that keeps retrying while blocked doesn't further extend its
    own block).
    """
    now = time.time()
    hits = _hits.setdefault(key, [])
    hits[:] = [t for t in hits if now - t < window_s]
    if len(hits) >= max_requests:
        return False
    hits.append(now)
    return True
