"""Supabase-backed entitlement resolution (Prompt 32 Phase 3).

Replaces accounts.py (file-backed, now retired). Queries two tables in the
Supabase Postgres instance via a short-lived psycopg2 connection:
  - public.app_users: user_id -> (tenant_id, role)
  - public.tenant_corpora: tenant_id -> {corpus_id, ...}

`role` (added for the tester-login prompt) is `'tester' | 'admin'` --
enforced at the DB level by app_users' own CHECK constraint
(supabase/migrations/0001_entitlement_schema.sql). It exists so
backend/app/context.py can force VALIDATION binding (watermarked, logged
unverified) for tester accounts regardless of the target corpus's own
maturity status -- see corpus_gate.bind_corpus()'s docstring for why
`mode == VALIDATION` is what actually drives the watermark, not corpus
status directly.

Uses psycopg2 keyword args (host/port/dbname/user/password) to avoid URL-
encoding issues with the database password — the SUPABASE_DATABASE_PASSWORD env
var is passed directly. The DB host is derived from NEXT_PUBLIC_SUPABASE_URL.

Two failure modes, both loud, no BSE default fallback:
  - UnknownTenantError: user_id has no row in public.app_users (never seeded,
    or deleted). This is an identity gap, not an entitlement gap.
  - EntitlementError: user has a tenant, but that tenant is not authorized
    for the requested corpus_id. Commercial boundary.

A third failure mode — corpus_id has no manifest entry in CORPUS_REGISTRY —
surfaces as a plain KeyError from corpus.get_corpus() in context.py, reused
rather than duplicated (same pattern as accounts.py used for this case).
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras


class UnknownTenantError(Exception):
    """user_id has no row in public.app_users — user was never seeded."""


class EntitlementError(Exception):
    """Tenant is not entitled to the requested corpus_id."""


def _connect():
    """Open a short-lived Postgres connection to Supabase via the session-mode
    pooler (Supavisor). Uses keyword args so special characters in the
    password are never URL-encoded; sslmode=require enforces the Supabase SSL
    requirement.

    Was previously a direct db.{ref}.supabase.co connection (user="postgres"),
    but that host is AAAA-only (IPv6) on this project and doesn't resolve in
    every environment (confirmed while building the Drawing Library —
    "could not translate host name" on a machine with no working IPv6
    stack), which 500'd every authenticated request that reached this far.
    The pooler resolves over IPv4 and requires a tenant-qualified user
    ("postgres.{project-ref}"); region discovered by probing
    (aws-1-ap-northeast-1 hosts this project, not the aws-0-* default seen in
    other Supabase docs/examples). Override via SUPABASE_POOLER_HOST if this
    project ever moves regions.
    """
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    ref = urlparse(supabase_url).hostname.split(".")[0]
    host = os.environ.get("SUPABASE_POOLER_HOST", "aws-1-ap-northeast-1.pooler.supabase.com")
    return psycopg2.connect(
        host=host,
        port=5432,
        dbname="postgres",
        user=f"postgres.{ref}",
        password=os.environ["SUPABASE_DATABASE_PASSWORD"],
        connect_timeout=5,
        sslmode="require",
    )


def list_authorized_corpora(user_id: str) -> tuple[str, str, frozenset[str]]:
    """Return (tenant_id, role, frozenset[corpus_id]) for a verified user_id.

    Raises UnknownTenantError if user_id has no app_users row.
    Returns an empty frozenset (not an error) if the tenant exists but
    has no corpus_corpora rows yet — callers handle the membership check.
    """
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT tenant_id, role FROM public.app_users WHERE user_id = %s",
                (user_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise UnknownTenantError(
                    f"No tenant assignment found for user_id '{user_id}'. "
                    "User may not have been seeded. No default/BSE fallback is applied."
                )
            tenant_id: str = str(row["tenant_id"])
            role: str = str(row["role"])

            cur.execute(
                "SELECT corpus_id FROM public.tenant_corpora WHERE tenant_id = %s",
                (tenant_id,),
            )
            corpus_ids = frozenset(str(r["corpus_id"]) for r in cur.fetchall())
    finally:
        conn.close()

    return tenant_id, role, corpus_ids


def get_tenant_name(tenant_id: str) -> str | None:
    """Return the tenant's display name, or None if the tenant_id doesn't
    exist. Read-only, for UI display only (the side-rail context bar's
    tenant chip, and the profile endpoint's organisation_name field) --
    never consulted for entitlement/binding decisions, which remain
    entirely on list_authorized_corpora()/corpus_gate.
    """
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT name FROM public.tenants WHERE tenant_id = %s",
                (tenant_id,),
            )
            row = cur.fetchone()
            return str(row["name"]) if row else None
    finally:
        conn.close()
