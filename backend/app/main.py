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

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agent.orchestrator import warm_up
from backend.app.routers import calculators, feedback, health, query

# Local Next.js dev server only. Production is single-origin (Next.js +
# FastAPI behind one reverse proxy), so no cross-origin CORS is needed there.
_DEV_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    warm_up()  # loads indexes (FAISS if present) + builds the standard agent
    yield


app = FastAPI(title="Meridian API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_DEV_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(query.router)
app.include_router(feedback.router)
app.include_router(calculators.router)
