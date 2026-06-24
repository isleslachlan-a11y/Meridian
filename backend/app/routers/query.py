"""POST /query -- SSE streaming endpoint (D3). Routing, the three-marker
buffering/escalation, and per-query instrumentation all live in
backend/app/query_logic.py; this module is just the SSE transport and the
post-stream dual-logging write (constraint #3).
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from backend.app.dual_logging import log_completed_query
from backend.app.query_logic import QueryOutcome, SSEEvent, process_query
from backend.app.sse import SSE_HEADERS, format_sse
from utils.query_logger import new_query_id

router = APIRouter(tags=["query"])


class QueryRequest(BaseModel):
    query: str
    mode: Literal["concise", "standard", "detailed"] = "standard"
    history: list[dict] = []
    force_route: Literal["auto", "agent", "fast_path", "multi_doc"] = "auto"
    project_info: dict | None = None
    session_id: str | None = None


@router.post("/query")
def query(req: QueryRequest, ctx: RequestContext = Depends(get_request_context)) -> StreamingResponse:
    query_id = new_query_id()
    session_id = req.session_id or str(uuid.uuid4())
    outcome = QueryOutcome(query_id=query_id)

    def event_stream():
        # First event, before any retrieval/LLM work starts, so the client
        # can correlate this stream with later /feedback calls immediately.
        yield format_sse(SSEEvent("query_id", {"query_id": query_id}))

        try:
            for event in process_query(
                outcome=outcome,
                clean_query=req.query,
                mode=req.mode,
                history=req.history,
                force_route=req.force_route,
                project_info=req.project_info,
            ):
                if event.event == "done":
                    # Dual-logging write happens here, synchronously, so
                    # log_id can ride along in the same "done" event --
                    # the client needs both IDs for /feedback.
                    log_id = log_completed_query(
                        outcome=outcome,
                        clean_query=req.query,
                        mode=req.mode,
                        user_id=ctx.user_id,
                        session_id=session_id,
                        project_info=req.project_info,
                    )
                    event.data["log_id"] = log_id
                yield format_sse(event)
        except Exception as exc:  # last-resort guard -- never let the SSE
            # stream die without telling the client something went wrong.
            yield format_sse(SSEEvent("error", {"message": str(exc)}))

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=SSE_HEADERS)
