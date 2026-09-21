"""
Meridian — Session-scoped LRU response cache.

Complements the process-scoped SHA-256 cache in orchestrator.py by providing
within-session deduplication with user-controlled clearing and LRU eviction.

Key: MD5 of normalised (lowercase, collapsed whitespace) query + mode +
model_id. model_id is caller-supplied (see models.py's resolve_model()) so
that a cached response is never served under a different model's identity
than the one that actually produced it -- required once models.py's Phase 5
env-override mechanism can change which model a role resolves to between
requests, same reasoning as orchestrator.py's own _cache_key() fix.
Eviction: Least-recently-used at max_size=100 entries.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from dataclasses import dataclass


@dataclass
class CachedResponse:
    response: str
    hit_count: int = 0


class ResponseCache:
    """Session-scoped LRU response cache.

    Designed for single-threaded Streamlit sessions. Not thread-safe.
    """

    def __init__(self, max_size: int = 100) -> None:
        self._cache: OrderedDict[str, CachedResponse] = OrderedDict()
        self._max_size = max_size

    def _normalise(self, query: str, mode: str, model_id: str) -> str:
        """Normalise query + mode + model_id to a consistent cache key.

        Lowercases and collapses internal whitespace so minor formatting
        differences do not cause cache misses.
        """
        norm = " ".join(query.lower().split())
        return hashlib.md5(f"{mode}:{model_id}:{norm}".encode()).hexdigest()

    def get(self, query: str, mode: str, model_id: str) -> str | None:
        """Return cached response or None. Promotes hit entry to MRU position."""
        key = self._normalise(query, mode, model_id)
        if key in self._cache:
            self._cache.move_to_end(key)
            entry = self._cache[key]
            entry.hit_count += 1
            return entry.response
        return None

    def set(self, query: str, mode: str, model_id: str, response: str) -> None:
        """Store a response. Evicts the least-recently-used entry when at capacity."""
        key = self._normalise(query, mode, model_id)
        if key in self._cache:
            self._cache.move_to_end(key)
            self._cache[key] = CachedResponse(response=response)
        else:
            if len(self._cache) >= self._max_size:
                self._cache.popitem(last=False)
            self._cache[key] = CachedResponse(response=response)

    def clear(self) -> None:
        """Remove all cached entries."""
        self._cache.clear()

    def __len__(self) -> int:
        return len(self._cache)
