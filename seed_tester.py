#!/usr/bin/env python3
"""
seed_tester.py -- Provision invite-only tester account(s) in Supabase.

Run from meridian/ with the virtualenv active.

Usage:
    python seed_tester.py --email alice@example.com --corpora bse
    python seed_tester.py --email alice@example.com --corpora bse,structural
    python seed_tester.py --email alice@example.com,bob@example.com --corpora bse

--email accepts one or more comma-separated addresses (same convention as
--corpora) for bulk provisioning in a single run -- each gets its own
tenant and its own invite email, but shares the --corpora list given.

What it does, per email:
  1. Validates corpus_ids against the live CORPUS_REGISTRY (corpus.py) --
     any unknown id exits before touching Supabase (checked once, up front,
     for the whole batch).
  2. Invites the user via supabase.auth.admin.invite_user_by_email() (sends
     the invite email, no password set by admin or shared out of band).
     If the user already exists, the invite is skipped.
  3. Creates a solo tenant for the user if one doesn't exist yet.
  4. Sets the tenant's corpus entitlements to exactly --corpora (replace-all
     on re-run, so the CLI is always the source of truth).
  5. Prints the resulting rows from tenants / app_users / tenant_corpora.

A failure partway through the batch (e.g. Supabase invite fails for the
3rd of 5 emails) stops the run there -- already-provisioned emails before
it are left in place (each one's tenant/corpora writes already committed
individually), not rolled back. Re-running the same command is safe: the
"already exists" checks make every step idempotent per email.

Granting a draft corpus is intentionally allowed here -- servability is
decided downstream by corpus_gate (the corpus status gate), never by this
script. An entitled tenant reaching a draft corpus will be served in
VALIDATION binding mode (watermarked, logged unverified) automatically.

Required env vars (loaded from .env via python-dotenv):
    NEXT_PUBLIC_SUPABASE_URL
    SUPABASE_SECRET_KEY
"""
from __future__ import annotations

import argparse
import os
import sys
import uuid as _uuid

from dotenv import load_dotenv

load_dotenv()

from corpus import CORPUS_REGISTRY  # noqa: E402  (run from meridian/ root)
from supabase import Client, create_client  # noqa: E402


# ── Supabase client ───────────────────────────────────────────────────────────

def _client() -> Client:
    url = os.environ.get("NEXT_PUBLIC_SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_SECRET_KEY", "")
    if not url or not key:
        sys.exit(
            "Missing env var(s): NEXT_PUBLIC_SUPABASE_URL and/or SUPABASE_SECRET_KEY.\n"
            "Check your .env file."
        )
    return create_client(url, key)


# ── Validation ────────────────────────────────────────────────────────────────

def _validate_corpora(corpus_ids: list[str]) -> None:
    unknown = [cid for cid in corpus_ids if cid not in CORPUS_REGISTRY]
    if unknown:
        sys.exit(
            f"Unknown corpus_id(s): {unknown!r}\n"
            f"Registered ids in CORPUS_REGISTRY: {sorted(CORPUS_REGISTRY)}"
        )


# ── Auth: get or invite user ──────────────────────────────────────────────────

def _get_or_invite(sb: Client, email: str) -> str:
    """Return the user's UUID string, sending an invite only if needed."""
    # list_users() returns all auth users. Acceptable for a small tester pool;
    # add pagination (page=n, per_page=1000) here if the pool grows large.
    users = sb.auth.admin.list_users()
    for u in users:
        if u.email and u.email.lower() == email.lower():
            print(f"  user     {u.id}  (already exists — invite skipped)")
            return str(u.id)

    resp = sb.auth.admin.invite_user_by_email(email)
    if not resp or not resp.user:
        sys.exit(f"Supabase invite failed for {email!r} — check service key and URL")
    print(f"  user     {resp.user.id}  (invited, email sent)")
    return str(resp.user.id)


# ── Tenant: get or create ─────────────────────────────────────────────────────

def _get_tenant_id(sb: Client, user_id: str) -> str | None:
    rows = sb.table("app_users").select("tenant_id").eq("user_id", user_id).execute()
    return rows.data[0]["tenant_id"] if rows.data else None


def _create_tenant(sb: Client, email: str) -> str:
    tenant_id = str(_uuid.uuid4())
    name = email.split("@")[0]  # e.g. "alice" from "alice@example.com"
    sb.table("tenants").insert({"tenant_id": tenant_id, "name": name}).execute()
    return tenant_id


def _link_user_to_tenant(sb: Client, user_id: str, tenant_id: str) -> None:
    sb.table("app_users").insert(
        {"user_id": user_id, "tenant_id": tenant_id, "role": "tester"}
    ).execute()


# ── Corpora: replace-all ──────────────────────────────────────────────────────

def _set_corpora(sb: Client, tenant_id: str, corpus_ids: list[str]) -> None:
    """Replace the tenant's entire corpus set with corpus_ids (delete + re-insert)."""
    sb.table("tenant_corpora").delete().eq("tenant_id", tenant_id).execute()
    if corpus_ids:
        sb.table("tenant_corpora").insert(
            [{"tenant_id": tenant_id, "corpus_id": cid} for cid in corpus_ids]
        ).execute()


# ── Print resulting rows ──────────────────────────────────────────────────────

def _print_rows(sb: Client, user_id: str, tenant_id: str) -> None:
    tenant_row = sb.table("tenants").select("*").eq("tenant_id", tenant_id).execute().data
    user_row   = sb.table("app_users").select("*").eq("user_id", user_id).execute().data
    corpus_rows = sb.table("tenant_corpora").select("*").eq("tenant_id", tenant_id).execute().data

    sep = "-" * 68
    print(f"\n-- tenants {sep}")
    for r in tenant_row:
        print(f"  {r}")
    print(f"-- app_users {sep}")
    for r in user_row:
        print(f"  {r}")
    print(f"-- tenant_corpora {sep}")
    for r in corpus_rows:
        print(f"  {r}")
    print()


# ── Entry point ───────────────────────────────────────────────────────────────

def _provision_one(sb: Client, email: str, corpus_ids: list[str]) -> None:
    print(f"\nProvisioning tester: {email}")
    print(f"Corpora:             {corpus_ids}")

    user_id = _get_or_invite(sb, email)

    tenant_id = _get_tenant_id(sb, user_id)
    if tenant_id:
        print(f"  tenant   {tenant_id}  (existing)")
    else:
        tenant_id = _create_tenant(sb, email)
        _link_user_to_tenant(sb, user_id, tenant_id)
        print(f"  tenant   {tenant_id}  (created)")

    _set_corpora(sb, tenant_id, corpus_ids)
    print(f"  corpora  {corpus_ids}")

    _print_rows(sb, user_id, tenant_id)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Provision one or more invite-only testers in Supabase (idempotent)."
    )
    ap.add_argument("--email", required=True,
                    help="Tester email address, or comma-separated list for bulk provisioning")
    ap.add_argument("--corpora", required=True,
                    help="Comma-separated corpus_ids, e.g. bse  or  bse,structural — "
                         "applied to every email in this run")
    args = ap.parse_args()

    emails = [e.strip() for e in args.email.split(",") if e.strip()]
    if not emails:
        sys.exit("--email must be non-empty")

    corpus_ids = [c.strip() for c in args.corpora.split(",") if c.strip()]
    if not corpus_ids:
        sys.exit("--corpora must be non-empty")

    _validate_corpora(corpus_ids)  # exits immediately on unknown corpus_id, before touching Supabase

    sb = _client()

    for email in emails:
        _provision_one(sb, email, corpus_ids)

    if len(emails) > 1:
        print(f"\nProvisioned {len(emails)} testers.")


if __name__ == "__main__":
    main()
