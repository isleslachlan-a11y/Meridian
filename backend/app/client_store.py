"""Client (engineering firm's customer) CRUD -- Postgres-backed
(public.clients, supabase/migrations/0013_projects_clients.sql).

Split from projects_store.py's own client-resolution logic, following this
codebase's established store-split precedent (precedent_store.py vs
decisions_store.py; knowledge_hub_store.py vs utils/knowledge_cards.py):
projects_store.py needs a client lookup/insert *inside its own existing
project create/update transaction* (cursor-based, no new connection);
GET/POST/PATCH /clients (Workspace project reconciliation Phase 4) needs
standalone, connection-per-call CRUD. find_or_create_client_cur() is the
cursor-based half projects_store.py imports and calls inside its own
transaction -- the two never construct separate connections for the same
row.
"""

from __future__ import annotations

from typing import Optional

import psycopg2.extras

from db import get_connection


def find_or_create_client_cur(cur, tenant_id: str, name: str) -> Optional[str]:
    """Cursor-based -- runs inside a caller-owned transaction/connection
    (projects_store.py's create_project()/update_project()). Assumes a
    RealDictCursor, matching every call site."""
    name = name.strip()
    if not name:
        return None
    cur.execute(
        "SELECT id::text FROM public.clients WHERE tenant_id = %s AND name = %s",
        (tenant_id, name),
    )
    row = cur.fetchone()
    if row:
        return row["id"]
    cur.execute(
        "INSERT INTO public.clients (tenant_id, name) VALUES (%s, %s) RETURNING id::text",
        (tenant_id, name),
    )
    return cur.fetchone()["id"]


def list_clients(tenant_id: str) -> list[dict]:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, tenant_id::text, name, created_at::text
                  FROM public.clients
                 WHERE tenant_id = %s
                 ORDER BY name ASC
                """,
                (tenant_id,),
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_client(client_id: str) -> Optional[dict]:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT id::text, tenant_id::text, name, created_at::text FROM public.clients WHERE id = %s",
                (client_id,),
            )
            row = cur.fetchone()
            return dict(row) if row else None
    finally:
        conn.close()


def create_client(tenant_id: str, name: str) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("name is required")
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "INSERT INTO public.clients (tenant_id, name) VALUES (%s, %s) RETURNING id::text",
                (tenant_id, name),
            )
            new_id = cur.fetchone()["id"]
        conn.commit()
    finally:
        conn.close()
    return get_client(new_id)


def update_client(client_id: str, name: str) -> Optional[dict]:
    name = name.strip()
    if not name:
        raise ValueError("name cannot be blank")
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM public.clients WHERE id = %s", (client_id,))
            if cur.fetchone() is None:
                return None
            cur.execute("UPDATE public.clients SET name = %s WHERE id = %s", (name, client_id))
        conn.commit()
    finally:
        conn.close()
    return get_client(client_id)
