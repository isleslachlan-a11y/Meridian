"""Minimal SSE formatting -- D3 (raw StreamingResponse, no sse-starlette
dependency needed since the existing engine functions are already plain
Generator[str, None, None] and there's no reconnect/replay requirement)."""

from __future__ import annotations

import json

from backend.app.query_logic import SSEEvent

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


def format_sse(event: SSEEvent) -> str:
    payload = json.dumps(event.data, ensure_ascii=False)
    return f"event: {event.event}\ndata: {payload}\n\n"
