from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    from agent.orchestrator import _cached_agents

    return {
        "status": "ok",
        "agents_warm": sorted(_cached_agents.keys()),
    }
