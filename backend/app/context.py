"""RequestContext stub -- D1 (single-tenant, confirmed in Phase 0).

Every request handler threads a RequestContext through so that auth and
multi-tenancy (next checklist items, explicitly out of scope here) have a
seam to slot into later without another routing/streaming rewrite. Today
it always resolves to the same default tenant/user; nothing partitions on
it yet (no per-tenant FAISS, no per-tenant log files).
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_TENANT_ID = "default"
DEFAULT_USER_ID = "lachlan"


@dataclass(frozen=True)
class RequestContext:
    tenant_id: str = DEFAULT_TENANT_ID
    user_id: str = DEFAULT_USER_ID


def get_request_context() -> RequestContext:
    """FastAPI dependency. Single-tenant stub -- always the same context."""
    return RequestContext()
