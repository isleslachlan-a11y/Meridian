"""FastAPI entry point. Run from the meridian/ repo root as cwd (same
requirement as the Streamlit app -- config.py / agent / rag / calculators all
resolve paths and do bare imports relative to cwd, not relative to this
file's location):

    uvicorn backend.app.main:app --reload --port 8000

Persistent, always-on process -- not serverless. FAISS lives in RAM and the
ReAct agent is long-running; both are loaded once at startup via the
lifespan handler below, exactly like Streamlit's warm_up().
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from agent.orchestrator import warm_up
from backend.app.context import get_request_context  # noqa: F401 — ensures handlers register
from db import announce_mode, check_connection
from backend.app.denial_logging import log_denial
from backend.app.entitlements import EntitlementError, UnknownTenantError
from backend.app.jwt_verify import AuthenticationError
from backend.app.pg_store import check_persistence_path
from backend.app.routers import (
    calc_chains,
    calc_extraction,
    calc_reviews,
    calculators,
    cards,
    citation_events,
    clients,
    conversations,
    conversations_pg,
    decision_records,
    decisions,
    demo_request,
    document_intake,
    documents,
    drawings,
    feedback,
    health,
    knowledge,
    me,
    precedents,
    projects,
    query,
    tenant_members,
)
from corpus_gate import CorpusBindingError

# Local Next.js dev server only. Production is single-origin (Next.js +
# FastAPI behind one reverse proxy), so no cross-origin CORS is needed there.
_DEV_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Single connection factory, Phase 2: resolve + validate + log the
    # active Postgres connection mode BEFORE anything else starts, so a
    # misconfigured/unrecognised MERIDIAN_PG_CONNECTION_MODE halts the app
    # at boot with a clear message -- never silently at whatever moment the
    # first request happens to trigger the first get_connection() call.
    # Raises uncaught on purpose: FastAPI/uvicorn failing to start is
    # exactly the "halt at startup" behaviour this is meant to produce.
    announce_mode()
    # Single connection factory, Phase 4: announce_mode() only validates and
    # logs the CONFIGURED mode -- it never actually reaches Postgres. This
    # does: one real connection, one trivial query, through the same
    # factory every request already goes through. A genuinely unreachable
    # database (bad password, blocked egress, a paused Supabase project) is
    # now caught here, at boot, instead of silently waiting for the first
    # real request to hit one of the eight Postgres-backed modules.
    check_connection()
    # Silent failure audit, Phase 3: check_connection() above proves
    # connectivity only (SELECT 1) -- it never touches the tables/trigger
    # persist_query() actually writes through. This proves the write path
    # itself is usable (table shapes, INSERT grants, the
    # messages_bump_conversation trigger) via a rollback-only transaction,
    # so a broken persistence path halts the app at boot instead of
    # failing silently on every completed query afterward. See
    # pg_store.check_persistence_path()'s own docstring.
    check_persistence_path()
    warm_up()  # loads indexes (FAISS if present) + builds the standard agent
    yield


app = FastAPI(title="Meridian API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_DEV_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Auth / entitlement exception handlers ─────────────────────────────────────
# Denial logging already happened in context.get_request_context() where
# user_id/tenant_id context is available. These handlers only map exception
# types to HTTP status codes and return safe, non-leaking response bodies.


@app.exception_handler(AuthenticationError)
async def _auth_error(request: Request, exc: AuthenticationError) -> JSONResponse:
    return JSONResponse(status_code=401, content={"detail": "Authentication required"})


@app.exception_handler(UnknownTenantError)
async def _unknown_tenant(request: Request, exc: UnknownTenantError) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": "Access denied"})


@app.exception_handler(EntitlementError)
async def _entitlement_error(request: Request, exc: EntitlementError) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": "Access denied"})


@app.exception_handler(CorpusBindingError)
async def _corpus_binding_error(request: Request, exc: CorpusBindingError) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": "Access denied"})


# ── Routers ───────────────────────────────────────────────────────────────────

app.include_router(health.router)
app.include_router(me.router)
app.include_router(query.router)
app.include_router(feedback.router)
app.include_router(citation_events.router)
app.include_router(calculators.router)
app.include_router(calc_extraction.router)
app.include_router(calc_chains.router)
app.include_router(calc_reviews.router)
app.include_router(demo_request.router)
app.include_router(projects.router)
app.include_router(clients.router)
app.include_router(decisions.router)
app.include_router(decision_records.router)
app.include_router(cards.router)
app.include_router(tenant_members.router)
# precedents.router registers bare GET/POST /decisions (Firm Precedent
# Register, demo-tier) -- distinct path shape from decisions.router's
# GET /decisions/{decision_id} above (an unrelated, pre-existing feature), so
# there is no routing collision regardless of include_router order. See
# backend/app/precedent_store.py's module docstring for the full naming note.
app.include_router(precedents.router)
app.include_router(knowledge.router)
app.include_router(conversations.router)
app.include_router(conversations_pg.router)
app.include_router(documents.router)
app.include_router(drawings.router)
app.include_router(document_intake.router)
