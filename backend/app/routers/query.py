"""POST /query -- SSE streaming endpoint (D3). Routing, the three-marker
buffering/escalation, and per-query instrumentation all live in
backend/app/query_logic.py; this module is just the SSE transport and the
post-stream dual-logging write (constraint #3).

Prompt 33 Phase 2: QueryRequest gains an optional conversation_id field.
If supplied, ownership is verified (loud HTTP 403/404) BEFORE streaming
starts so a cross-tenant conversation_id fails while the response is still
uncommitted.  The resolved conversation_id (new or existing) is returned in
the "done" SSE event alongside log_id.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from corpus_gate import bind_corpus
from backend.app import pg_store
from backend.app.context import RequestContext, get_request_context
from backend.app.dual_logging import log_completed_query
from backend.app.projects_store import get_project
from backend.app.query_logic import QueryOutcome, SSEEvent, process_query
from backend.app.sse import SSE_HEADERS, format_sse
from utils.query_logger import new_query_id

router = APIRouter(tags=["query"])

# Mode contract (Composer redesign + per-conversation mode selection):
# exactly three permitted values, enforced by Pydantic's Literal type --
# any other value fails the request with an automatic 422 before this
# handler ever runs (fail-loud-on-unknown is structural, not something this
# router implements itself). DEFAULT_MODE is applied by Pydantic whenever a
# request omits `mode` entirely -- named explicitly here (Phase 0's own
# gate: "do not leave the default implicit in a function signature") rather
# than an inline literal, so the one place this decision is made is
# unambiguous. "standard" was already the existing default; this phase
# names it, it does not change it.
ResponseMode = Literal["concise", "standard", "detailed"]
DEFAULT_MODE: ResponseMode = "standard"


class QueryRequest(BaseModel):
    query: str
    mode: ResponseMode = DEFAULT_MODE
    history: list[dict] = []
    force_route: Literal["auto", "agent", "fast_path", "multi_doc"] = "auto"
    project_info: dict | None = None
    session_id: str | None = None
    conversation_id: str | None = None
    # Workspace project reconciliation Phase 4 -- NOT the same thing as
    # project_info above. project_info is free-text context (name/number/
    # class/disciplines/location/jurisdiction) injected into full_query for
    # the LLM to read (see query_logic._build_context_prefix()); project_id
    # is the real public.projects FK, used to attach the resulting
    # conversation to a project on creation (pg_store.persist_query()'s
    # CREATE path) -- the literal project_id value itself is never passed to
    # process_query() and never reaches retrieval/routing. As of Decision
    # Retrieval, project-DERIVED attributes (not project_id itself -- see
    # decision_ranking_context, built from this field just below in the
    # route handler) DO reach the LLM's own prompt, but only inside a
    # separately-labelled firm-precedent block, never altering retrieval,
    # reranking, or routing. See tests/test_project_id_inertness.py and
    # CLAUDE.md's "Decision Retrieval" section for the exact, narrowed
    # boundary this maintains.
    project_id: str | None = None


@router.post("/query")
def query(req: QueryRequest, ctx: RequestContext = Depends(get_request_context)) -> StreamingResponse:
    # Ownership check happens here -- before streaming -- so we can return
    # HTTP 4xx while the response is still uncommitted.  Only runs when a
    # specific conversation_id is supplied; new conversations need no check.
    if req.conversation_id is not None:
        try:
            pg_store.assert_conversation_owner(req.conversation_id, ctx.tenant_id, ctx.user_id)
        except pg_store.ConversationNotFoundError:
            raise HTTPException(status_code=404, detail="conversation not found")
        except pg_store.ConversationAccessError:
            raise HTTPException(status_code=403, detail="conversation belongs to a different tenant")
        # Postgres connectivity errors propagate as HTTP 500 (same as entitlements.py)

    # Same "check before streaming starts" reasoning as conversation_id
    # above -- a cross-tenant project_id fails loud (404) before any tokens
    # are sent, rather than silently attaching to nothing later.
    #
    # Decision Retrieval: this is also the ONE place decision_ranking_context
    # is ever resolved -- a closed bundle of the current project's own
    # ranking attributes, derived from the SAME get_project() call that
    # already validates ownership here, never a second query. Passed into
    # process_query() below; see that function's own docstring and
    # CLAUDE.md's "Decision Retrieval" section for the full boundary this
    # maintains (project_id itself is never threaded any further).
    decision_ranking_context: dict | None = None
    if req.project_id is not None:
        project = get_project(req.project_id)
        if project is None or project.get("tenant_id") != ctx.tenant_id:
            raise HTTPException(status_code=404, detail="project not found")
        decision_ranking_context = {
            "client_id": project.get("client_id"),
            "ncc_building_classes": project.get("ncc_building_classes") or [],
            "climate_zone": project.get("climate_zone"),
            "jurisdiction": project.get("jurisdiction"),
        }

    query_id = new_query_id()
    session_id = req.session_id or str(uuid.uuid4())
    outcome = QueryOutcome(query_id=query_id)

    def event_stream():
        # First event, before any retrieval/LLM work starts, so the client
        # can correlate this stream with later /feedback calls immediately.
        yield format_sse(SSEEvent("query_id", {"query_id": query_id}))

        # Construct the binding once per request and pass it down so the
        # calc_imperative branch can call services.calc_extraction.extract()
        # without re-deriving corpus/mode from scratch.  bind_corpus() is a
        # cheap in-process call (dict lookup + status check, no I/O).
        _binding = bind_corpus(ctx.corpus_id, ctx.binding_mode)
        try:
            for event in process_query(
                outcome=outcome,
                clean_query=req.query,
                mode=req.mode,
                history=req.history,
                force_route=req.force_route,
                project_info=req.project_info,
                binding=_binding,
                tenant_id=ctx.tenant_id,
                corpus_watermark=ctx.corpus_watermark,
                decision_ranking_context=decision_ranking_context,
            ):
                if event.event == "done":
                    # Dual-logging write happens here, synchronously, so
                    # log_id and conversation_id can ride along in the same
                    # "done" event -- the client needs log_id for /feedback.
                    log_id, conv_id = log_completed_query(
                        outcome=outcome,
                        clean_query=req.query,
                        mode=req.mode,
                        user_id=ctx.user_id,
                        session_id=session_id,
                        project_info=req.project_info,
                        tenant_id=ctx.tenant_id,
                        corpus_id=ctx.corpus_id,
                        binding_mode=ctx.binding_mode.value,
                        corpus_watermark=ctx.corpus_watermark,
                        conversation_id=req.conversation_id,
                        project_id=req.project_id,
                    )
                    event.data["log_id"] = log_id
                    event.data["conversation_id"] = conv_id
                yield format_sse(event)
        except Exception as exc:  # last-resort guard -- never let the SSE
            # stream die without telling the client something went wrong.
            yield format_sse(SSEEvent("error", {"message": str(exc)}))

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=SSE_HEADERS)
