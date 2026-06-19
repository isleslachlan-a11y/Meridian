"""
Meridian -- Central configuration.
All settings are loaded from environment variables via python-dotenv.
Import `get_config()` to access the singleton Config instance.

If ANTHROPIC_API_KEY is not set, `get_config()` returns a Config with an empty
key and prints a warning -- it does NOT raise an exception at import time.
The missing key is detected and reported at agent-build time instead, so the
Streamlit UI can start and display a helpful error rather than crashing on load.
"""

from __future__ import annotations

import os
import warnings
from dataclasses import dataclass, field
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    # ── LLM ──────────────────────────────────────────────────────────────────
    ANTHROPIC_API_KEY: str = field(
        default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", "")
    )
    MODEL_NAME: str = "claude-sonnet-4-6"
    MAX_TOKENS: int = 4096

    # ── RAG ──────────────────────────────────────────────────────────────────
    # CHUNK_SIZE aligns with the smallest HierarchicalNodeParser level (leaf)
    CHUNK_SIZE: int = 384
    CHUNK_OVERLAP: int = 64
    SIMILARITY_TOP_K: int = 8
    # SIMILARITY_CUTOFF lowered to 0.15 — 0.3 over-filtered technical vocabulary
    SIMILARITY_CUTOFF: float = 0.15
    BM25_TOP_K: int = 8
    # HierarchicalNodeParser chunk sizes: [section, clause, sentence]
    HIERARCHICAL_CHUNK_SIZES: tuple = (1024, 384, 128)

    # ── Paths ─────────────────────────────────────────────────────────────────
    DOCS_DIR: str = "documents"
    INDEX_DIR: str = "index_storage"

    # ── Derived paths (read-only convenience) ────────────────────────────────
    @property
    def standards_docs(self) -> str:
        return os.path.join(self.DOCS_DIR, "standards")

    @property
    def design_guides_docs(self) -> str:
        return os.path.join(self.DOCS_DIR, "design_guides")

    @property
    def firm_knowledge_docs(self) -> str:
        return os.path.join(self.DOCS_DIR, "firm_knowledge")

    @property
    def standards_index(self) -> str:
        return os.path.join(self.INDEX_DIR, "standards")

    @property
    def design_guides_index(self) -> str:
        return os.path.join(self.INDEX_DIR, "design_guides")

    @property
    def firm_knowledge_index(self) -> str:
        return os.path.join(self.INDEX_DIR, "firm_knowledge")

    def validate(self) -> None:
        """Raise EnvironmentError if required settings are missing."""
        if not self.ANTHROPIC_API_KEY:
            raise EnvironmentError(
                "ANTHROPIC_API_KEY is not set. "
                "Copy .env.example to .env and add your key, then restart."
            )


@lru_cache(maxsize=1)
def get_config() -> Config:
    """Return the singleton Config instance.

    Does not raise on a missing API key -- call ``cfg.validate()`` explicitly
    when the key is actually needed (i.e. in ``agent.orchestrator.build_agent``).
    """
    cfg = Config()
    if not cfg.ANTHROPIC_API_KEY:
        warnings.warn(
            "ANTHROPIC_API_KEY is not set. "
            "The Standards Specialist agent will not start until this is configured. "
            "See .env.example for setup instructions.",
            stacklevel=2,
        )
    return cfg


# ── Retrieval profiles ──────────────────────────────────────────────────────────
# Pipeline parameters per response mode. Consumed by rag/indexer.py
# get_query_engine() and get_or_build_query_engine().

RETRIEVAL_PROFILES: dict = {
    "concise": {
        "similarity_top_k": 3,
        "bm25_top_k": 0,
        "fetch_multiplier": 1,       # no oversampling — no reranker
        "use_reranker": False,
        "use_auto_merging": False,
        "use_bm25": False,
        "max_tokens": 150,
        "description": (
            "Fast retrieval — top vector match only. "
            "Best for simple factual queries."
        ),
    },
    "standard": {
        "similarity_top_k": 6,
        "bm25_top_k": 6,
        "fetch_multiplier": 2,
        "use_reranker": True,
        "use_auto_merging": True,
        "use_bm25": True,
        "max_tokens": 600,
        "description": (
            "Hybrid retrieval with reranking. "
            "Best for compliance queries."
        ),
    },
    "detailed": {
        "similarity_top_k": 8,
        "bm25_top_k": 8,
        "fetch_multiplier": 2,
        "use_reranker": True,
        "use_auto_merging": True,
        "use_bm25": True,
        "max_tokens": 1500,
        "description": (
            "Full retrieval pipeline. "
            "Best for complex multi-clause questions."
        ),
    },
}

# Per-mode similarity cutoffs — only applied in vector-only (non-hybrid) mode.
# Reciprocal_rerank scores (~0.017) are always below these thresholds, so the
# postprocessor is skipped entirely when BM25 fusion is active.
SIMILARITY_CUTOFF_CONCISE: float = 0.2    # higher = more selective on fast path
SIMILARITY_CUTOFF_STANDARD: float = 0.15  # existing value
SIMILARITY_CUTOFF_DETAILED: float = 0.12  # slightly more permissive for broad queries
