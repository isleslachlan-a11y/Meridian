"""
Meridian — In-memory query response cache.

Caches agent responses per (query, mode) pair to avoid repeated API calls
for identical questions within the same session.  The cache is intentionally
session-scoped (module-level dict, not persisted) so stale responses from a
previous session never surface.
"""

from __future__ import annotations

import hashlib
from typing import Optional

_cache: dict[str, str] = {}


def _cache_key(query: str, mode: str = "standard") -> str:
    combined = f"{mode}:{query.lower().strip()}"
    return hashlib.md5(combined.encode()).hexdigest()


def get_cached_response(query: str, mode: str = "standard") -> Optional[str]:
    """Return a cached response for this (query, mode) pair, or None."""
    return _cache.get(_cache_key(query, mode))


def cache_response(query: str, response: str, mode: str = "standard") -> None:
    """Store a response in the cache keyed by (query, mode)."""
    _cache[_cache_key(query, mode)] = response
