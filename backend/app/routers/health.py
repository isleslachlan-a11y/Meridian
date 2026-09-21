from __future__ import annotations

from fastapi import APIRouter

from persistence_failures import get_persistence_failure_counts

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    from agent.orchestrator import _cached_agents

    return {
        "status": "ok",
        "agents_warm": sorted(_cached_agents.keys()),
        # Per-operation counts since process startup -- see
        # persistence_failures.py. A single nonzero count is a blip; a count
        # that keeps climbing across polls is a sustained outage on that
        # write-path operation. Absent key = that operation has never failed.
        "persistence_failures": get_persistence_failure_counts(),
    }
