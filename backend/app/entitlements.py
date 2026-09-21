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

Connection construction lives in backend/app/db.py (the single Postgres
connection factory) -- see that module's docstring for why.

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

import psycopg2.extras

from db import get_connection


class UnknownTenantError(Exception):
    """user_id has no row in public.app_users — user was never seeded."""


class EntitlementError(Exception):
    """Tenant is not entitled to the requested corpus_id."""


def list_authorized_corpora(user_id: str) -> tuple[str, str, bool, frozenset[str]]:
    """Return (tenant_id, role, is_platform_staff, frozenset[corpus_id]) for
    a verified user_id.

    is_platform_staff (Tenant Document Intake Queue, Phase 1) is a plain
    boolean column on app_users, orthogonal to `role` -- see
    0009_document_submissions.sql's own comment for why it is not a third
    `role` value. A platform-staff user still has exactly one tenant_id on
    their own app_users row (unchanged NOT NULL constraint); which tenant
    that is has no bearing on their cross-tenant access, which
    is_platform_staff alone gates.

    Raises UnknownTenantError if user_id has no app_users row.
    Returns an empty frozenset (not an error) if the tenant exists but
    has no corpus_corpora rows yet — callers handle the membership check.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT tenant_id, role, is_platform_staff FROM public.app_users WHERE user_id = %s",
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
            is_platform_staff: bool = bool(row["is_platform_staff"])

            cur.execute(
                "SELECT corpus_id FROM public.tenant_corpora WHERE tenant_id = %s",
                (tenant_id,),
            )
            corpus_ids = frozenset(str(r["corpus_id"]) for r in cur.fetchall())
    finally:
        conn.close()

    return tenant_id, role, is_platform_staff, corpus_ids


def get_tenant_name(tenant_id: str) -> str | None:
    """Return the tenant's display name, or None if the tenant_id doesn't
    exist. Read-only, for UI display only (the side-rail context bar's
    tenant chip, and the profile endpoint's organisation_name field) --
    never consulted for entitlement/binding decisions, which remain
    entirely on list_authorized_corpora()/corpus_gate.
    """
    conn = get_connection()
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
