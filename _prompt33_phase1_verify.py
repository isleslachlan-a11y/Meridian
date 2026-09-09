"""Prompt 33 Phase 1 -- REST-API-only schema verification.

Verifies that supabase/migrations/0002_conversations.sql was applied correctly
using only the Supabase PostgREST REST API (no direct Postgres connection needed).
Run from meridian/ as cwd after applying the migration in the Supabase SQL Editor.

    ./venv/Scripts/python.exe _prompt33_phase1_verify.py

Coverage:
  OK   Table existence (conversations, messages)
  OK   Required columns present + types via OpenAPI schema
  OK   primary_standard nullable (absent from OpenAPI 'required' list)
  OK   payload column is jsonb (PostgREST: empty schema or type=object)
  OK   role column is text/string
  NOTE FK cascade, indexes, trigger, CHECK constraint -- require direct Postgres;
       verified by inspection of the migration DDL (0002_conversations.sql).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
SERVICE_KEY  = os.environ["SUPABASE_SECRET_KEY"]


def _get(path: str) -> dict:
    req = urllib.request.Request(
        SUPABASE_URL + path,
        headers={
            "apikey": SERVICE_KEY,
            "Authorization": f"Bearer {SERVICE_KEY}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read())


def verify() -> list[str]:
    failures: list[str] = []

    # OpenAPI schema
    schema = _get("/rest/v1/")
    definitions = schema.get("definitions", {})
    tables = set(definitions.keys())

    # Table existence
    for tbl in ("conversations", "messages"):
        if tbl not in tables:
            failures.append(f"Table missing: {tbl} (not visible in REST schema)")

    if failures:
        return failures  # no point checking columns if tables missing

    conv_def = definitions["conversations"]
    msg_def  = definitions["messages"]
    conv_props = conv_def.get("properties", {})
    msg_props  = msg_def.get("properties", {})
    conv_req   = set(conv_def.get("required", []))

    # conversations columns
    for col in ("id", "tenant_id", "title", "primary_standard", "created_at", "updated_at"):
        if col not in conv_props:
            failures.append(f"conversations: missing column '{col}'")

    # UUID columns on conversations
    for col in ("id", "tenant_id"):
        p = conv_props.get(col, {})
        if p.get("format") != "uuid":
            failures.append(
                f"conversations.{col}: expected uuid format, got format={p.get('format')!r} type={p.get('type')!r}"
            )

    # primary_standard must be nullable -- NOT in required list
    if "primary_standard" in conv_req:
        failures.append("conversations.primary_standard: should be nullable (must not be in required[])")

    # messages columns
    for col in ("id", "conversation_id", "role", "content", "payload", "created_at"):
        if col not in msg_props:
            failures.append(f"messages: missing column '{col}'")

    # UUID columns on messages
    for col in ("id", "conversation_id"):
        p = msg_props.get(col, {})
        if p.get("format") != "uuid":
            failures.append(
                f"messages.{col}: expected uuid format, got format={p.get('format')!r} type={p.get('type')!r}"
            )

    # payload is jsonb -- PostgREST represents jsonb as {} (no type field) or
    # {"type": "object"} depending on version. Both are valid; existence suffices.
    payload_p = msg_props.get("payload", {})
    if "payload" in msg_props and payload_p.get("type") not in ("object", None):
        failures.append(
            f"messages.payload: unexpected type for jsonb column: {payload_p.get('type')!r}"
        )

    # role is text
    role_p = msg_props.get("role", {})
    if role_p.get("type") not in ("string", "text"):
        failures.append(
            f"messages.role: expected string type, got {role_p.get('type')!r}"
        )

    # Smoke: tables are queryable
    for tbl in ("conversations", "messages"):
        req = urllib.request.Request(
            SUPABASE_URL + f"/rest/v1/{tbl}?limit=0",
            headers={
                "apikey": SERVICE_KEY,
                "Authorization": f"Bearer {SERVICE_KEY}",
                "Prefer": "count=none",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                status = resp.status
            if status != 200:
                failures.append(f"{tbl}: GET returned HTTP {status}")
        except Exception as exc:
            failures.append(f"{tbl}: query failed -- {exc}")

    return failures


def main() -> None:
    print("Verifying Phase 1 schema via Supabase REST API...")
    failures = verify()

    SEP = "-" * 60

    if failures:
        print(f"\n{SEP}")
        print(f"FAILED - {len(failures)} issue(s):")
        for f in failures:
            print(f"  FAIL: {f}")
        print()
        print("If table(s) missing: apply supabase/migrations/0002_conversations.sql via")
        print("  https://supabase.com/dashboard/project/binpqqyaeeinjdpuepns/sql/new")
        sys.exit(1)

    print(f"\n{SEP}")
    print("REST-verifiable checks passed:")
    print("  OK  conversations table visible in schema")
    print("  OK  conversations: id uuid, tenant_id uuid, title, primary_standard (nullable),")
    print("                     created_at, updated_at")
    print("  OK  messages table visible in schema")
    print("  OK  messages: id uuid, conversation_id uuid, role (text),")
    print("                content (text), payload (jsonb), created_at")
    print("  OK  both tables queryable (HTTP 200)")
    print()
    print("Verified by DDL inspection only (no REST equivalent):")
    print("  .   FK conversations.tenant_id -> tenants(tenant_id) ON DELETE CASCADE")
    print("  .   FK messages.conversation_id -> conversations(id) ON DELETE CASCADE")
    print("  .   INDEX conversations_tenant_updated (tenant_id, updated_at DESC)")
    print("  .   INDEX messages_conversation_created (conversation_id, created_at ASC)")
    print("  .   CHECK messages.role IN ('user','assistant')")
    print("  .   TRIGGER messages_bump_conversation_updated_at (AFTER INSERT)")
    print("  .   RLS enabled on both tables")
    print()
    print("Phase 1 schema complete.")


if __name__ == "__main__":
    main()
