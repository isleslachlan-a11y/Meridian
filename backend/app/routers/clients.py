"""GET/POST /clients, GET/PATCH /clients/{id} -- Workspace project
reconciliation Phase 4.

`projects_store.py` already transparently finds-or-creates a client from a
free-text `client` field on project create/update (Phase 3, via
`backend/app/client_store.py`'s cursor-based half); this router is the
direct client management surface Phase 4's "full CRUD for clients/projects"
asked for -- browsing/renaming a client independent of any one project.
Archive-not-delete does not apply here: `public.clients` has no `status`
column (a client isn't itself an engineering-project lifecycle entity), so
there is no delete/archive endpoint, only create/read/rename.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.client_store import create_client, get_client, list_clients, update_client
from backend.app.context import RequestContext, get_request_context

router = APIRouter(tags=["clients"])


class ClientCreate(BaseModel):
    name: str


class ClientUpdate(BaseModel):
    name: str


@router.get("/clients")
def list_clients_route(ctx: RequestContext = Depends(get_request_context)) -> list[dict]:
    return list_clients(ctx.tenant_id)


@router.post("/clients", status_code=201)
def create_client_route(req: ClientCreate, ctx: RequestContext = Depends(get_request_context)) -> dict:
    if not req.name.strip():
        raise HTTPException(status_code=422, detail="name is required")
    return create_client(ctx.tenant_id, req.name)


@router.get("/clients/{client_id}")
def get_client_route(client_id: str, ctx: RequestContext = Depends(get_request_context)) -> dict:
    client = get_client(client_id)
    if client is None or client.get("tenant_id") != ctx.tenant_id:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


@router.patch("/clients/{client_id}")
def update_client_route(
    client_id: str, req: ClientUpdate, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    existing = get_client(client_id)
    if existing is None or existing.get("tenant_id") != ctx.tenant_id:
        raise HTTPException(status_code=404, detail="Client not found")
    if not req.name.strip():
        raise HTTPException(status_code=422, detail="name is required")
    updated = update_client(client_id, req.name)
    if updated is None:
        raise HTTPException(status_code=404, detail="Client not found")
    return updated
