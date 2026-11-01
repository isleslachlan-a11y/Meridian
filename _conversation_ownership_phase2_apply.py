"""Conversation ownership and visibility, Phase 2 -- apply
supabase/migrations/0017_conversations_visibility.sql, verify the schema
(including that all 56 pre-existing rows backfilled to 'tenant', not
'private'), and prove RLS under a REAL authenticated session -- never just
pg_policies presence, per the Firm Trust Tier incident this whole
live-session-check convention exists because of.

Disposable harness -- same convention as every other *_phaseN_apply.py this
session (db.get_connection() for schema/backfill checks; a real supabase-py
sign-in for the RLS half).

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _conversation_ownership_phase2_apply.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = Path("supabase/migrations/0017_conversations_visibility.sql")
TESTER_EMAIL = "pw-verify@meridian.test"
TESTER_PASSWORD = "PwVerify-Test-2026!"


def apply_migration(conn) -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    print(f"  Applied: {MIGRATION_PATH}")


def verify_schema(conn) -> list[str]:
    failures: list[str] = []
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT column_name, is_nullable, column_default FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'conversations' AND column_name = 'visibility'
            """
        )
        row = cur.fetchone()
        if row is None:
            failures.append("conversations.visibility column missing")
        else:
            if row["is_nullable"] != "NO":
                failures.append("conversations.visibility: expected NOT NULL")
            if row["column_default"] is not None:
                failures.append(
                    f"conversations.visibility: expected NO db-level DEFAULT, found "
                    f"{row['column_default']!r} -- every insert must supply it explicitly."
                )

        cur.execute("""
            SELECT pg_get_constraintdef(c.oid) AS def FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'conversations' AND c.contype = 'c' AND conname = 'conversations_visibility_check'
        """)
        check = cur.fetchone()
        if check is None:
            failures.append("CHECK constraint missing: conversations_visibility_check")

        # The load-bearing backfill assertion: ALL pre-existing (created_by
        # IS NULL) rows must be 'tenant', never 'private'.
        cur.execute(
            "SELECT count(*) AS n FROM public.conversations WHERE created_by IS NULL AND visibility <> 'tenant'"
        )
        bad = cur.fetchone()["n"]
        if bad != 0:
            failures.append(
                f"{bad} grandfathered (created_by IS NULL) row(s) are NOT visibility='tenant' -- "
                f"this would be a retroactive restriction on live behaviour."
            )
        cur.execute("SELECT count(*) AS n FROM public.conversations WHERE created_by IS NULL")
        total_grandfathered = cur.fetchone()["n"]
        print(f"  Confirmed: all {total_grandfathered} grandfathered row(s) are visibility='tenant'.")

        for policy_table, expected in [
            ("conversations", {"conversations_visibility_select", "conversations_owner_insert", "conversations_owner_update"}),
            ("messages", {"messages_visibility_select", "messages_owner_insert"}),
        ]:
            cur.execute(
                "SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename=%s",
                (policy_table,),
            )
            found = {r["policyname"] for r in cur.fetchall()}
            missing = expected - found
            if missing:
                failures.append(f"{policy_table}: missing RLS policies {missing}")

        # The "grandfathered (null created_by) row is readable/writable by
        # any tenant member" rule cannot be live-probed under a DIFFERENT
        # tenant's session (see rls_live_check()'s own note): Phase 1's own
        # trigger makes it structurally impossible to INSERT a new
        # null-created_by row at all, even via this script's service-role
        # connection, and mutating one of the 56 REAL legacy rows into a
        # test tenant is not something a verification script should do to
        # real historical data. Verify the policy TEXT instead -- a direct,
        # honest check of what's actually deployed, for the one case that
        # can't be exercised as a live black-box probe without either
        # weakening a real constraint or touching real data.
        cur.execute(
            "SELECT policyname, qual, with_check FROM pg_policies "
            "WHERE schemaname='public' AND tablename='conversations' "
            "AND policyname IN ('conversations_visibility_select', 'conversations_owner_update')"
        )
        for r in cur.fetchall():
            combined = f"{r['qual'] or ''} {r['with_check'] or ''}"
            if "created_by IS NULL" not in combined:
                failures.append(
                    f"policy {r['policyname']!r} does not reference 'created_by IS NULL' -- "
                    f"the grandfathered-row rule may be missing from this policy."
                )
        print("  Confirmed (by policy definition, not a live probe -- see rls_live_check()'s own "
              "note for why): conversations_visibility_select/conversations_owner_update both "
              "reference created_by IS NULL.")

    return failures


def rls_live_check() -> list[str]:
    """Real authenticated session, two real tenants, proving the live-
    probable cases. The "grandfathered (null created_by) row" case is
    deliberately NOT probed here as a fresh live row: Phase 1's own trigger
    makes constructing a NEW null-created_by row structurally impossible,
    even from this script's own service-role connection -- confirmed live
    while writing this script (the first attempt tried exactly that and was
    correctly rejected). The only real null-created_by rows are the 56
    pre-existing legacy conversations, all under the isleslachlan tenant,
    not the pw-verify-test tester account this script signs in as --
    mutating one of those 56 real rows into a different tenant for a test
    is not something a verification script should do to real historical
    data. verify_schema() instead confirms the relevant policies'
    definitions literally include the `created_by IS NULL` clause -- an
    honest, direct check of what's deployed, for the one case that can't be
    black-box-probed without either weakening a real constraint or
    touching real data. The remaining cases below are all live-probed under
    a real authenticated session, not just checked for policy presence."""
    failures: list[str] = []
    import os
    import uuid

    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]
    secret_key = os.environ["SUPABASE_SECRET_KEY"]

    admin_client = create_client(url, secret_key)
    admin_conn = get_connection()
    created_ids: list[str] = []
    throwaway_user_id: str | None = None
    try:
        with admin_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT au.tenant_id::text, u.id::text AS user_id FROM public.app_users au "
                "JOIN auth.users u ON u.id = au.user_id WHERE u.email = %s",
                (TESTER_EMAIL,),
            )
            row = cur.fetchone()
            if row is None:
                return [f"{TESTER_EMAIL} has no app_users row -- run _setup_pw_test_account.py first."]
            tester_tenant_id, tester_user_id = row["tenant_id"], row["user_id"]

            cur.execute(
                "SELECT tenant_id::text FROM public.tenants WHERE tenant_id <> %s LIMIT 1",
                (tester_tenant_id,),
            )
            other_tenant_id = cur.fetchone()["tenant_id"]

            # The pw-verify-test tenant has exactly one member (the tester
            # itself, confirmed live) -- there is no real second member to
            # use as "a same-tenant conversation owned by someone else".
            # Rather than skip that case, create a genuine, throwaway second
            # member via Supabase's own admin API (the same mechanism
            # _setup_pw_test_account.py already uses for the tester account
            # itself) -- a real auth.users row, not a hand-rolled INSERT
            # that might not match Supabase's own required schema. Deleted
            # via the same admin API in the finally block below.
            throwaway_email = f"pw-verify-other-{uuid.uuid4().hex[:8]}@meridian.test"
            created_user = admin_client.auth.admin.create_user({
                "email": throwaway_email, "password": uuid.uuid4().hex, "email_confirm": True,
            })
            throwaway_user_id = str(created_user.user.id)
            cur.execute(
                "INSERT INTO public.app_users (user_id, tenant_id, role) VALUES (%s, %s, 'tester')",
                (throwaway_user_id, tester_tenant_id),
            )
            other_owner_id = throwaway_user_id
            print(f"  Created throwaway second tenant member for this proof: {throwaway_email}")

            def _insert(tenant_id, created_by, visibility, title):
                cur.execute(
                    """
                    INSERT INTO public.conversations (tenant_id, title, created_by, visibility)
                    VALUES (%s, %s, %s, %s) RETURNING id::text
                    """,
                    (tenant_id, title, created_by, visibility),
                )
                cid = cur.fetchone()["id"]
                created_ids.append(cid)
                return cid

            # Same-tenant, owned by the tester, private -- readable by tester only.
            own_private_id = _insert(tester_tenant_id, tester_user_id, "private", "RLS own private")
            # Same-tenant, owned by the throwaway member, private -- must be denied to tester.
            same_tenant_private_id = _insert(tester_tenant_id, other_owner_id, "private", "RLS same-tenant private (not tester's)")
            # Same-tenant, owned by the throwaway member, tenant-visible -- must be readable.
            same_tenant_tenant_id_row = _insert(tester_tenant_id, other_owner_id, "tenant", "RLS same-tenant tenant-visible")
            # Cross-tenant -- must never be readable regardless of visibility.
            # created_by must be a real user id (the trigger rejects NULL on
            # INSERT unconditionally) -- reusing tester_user_id here is fine,
            # this probe is deleted immediately after and the actual thing
            # under test is tenant membership, not owner identity.
            cross_tenant_id = _insert(other_tenant_id, tester_user_id, "tenant", "RLS cross-tenant probe")

            admin_conn.commit()

        client = create_client(url, anon_key)
        client.auth.sign_in_with_password({"email": TESTER_EMAIL, "password": TESTER_PASSWORD})

        def _can_read(conv_id: str) -> bool:
            res = client.table("conversations").select("id").eq("id", conv_id).execute()
            return len(res.data) == 1

        checks = [
            ("own private (owner) read", own_private_id, True),
            ("cross-tenant read", cross_tenant_id, False),
            ("same-tenant private, not owner, read", same_tenant_private_id, False),
            ("same-tenant tenant-visible, not owner, read", same_tenant_tenant_id_row, True),
        ]

        for label, conv_id, expected in checks:
            actual = _can_read(conv_id)
            if actual == expected:
                print(f"  {label}: OK ({'readable' if actual else 'denied'}, as expected)")
            else:
                failures.append(f"{label}: expected {'readable' if expected else 'denied'}, got "
                                 f"{'readable' if actual else 'denied'}")

        # Write check: tester cannot update the same-tenant private row they don't own.
        # (The "grandfathered row is readable/writable by any tenant member"
        # case is NOT live-probed here -- see this function's own docstring
        # for why a new null-created_by row cannot even be constructed for
        # this test; verify_schema()'s policy-text check covers it instead.)
        upd2 = client.table("conversations").update({"title": "should not apply"}).eq("id", same_tenant_private_id).execute()
        if len(upd2.data) == 0:
            print("  same-tenant private (not owner) write: OK (denied, as expected)")
        else:
            failures.append(f"same-tenant non-owner write: expected 0 rows updated, got {upd2.data}")
    finally:
        # If an earlier statement raised mid-transaction, the connection is
        # left in an aborted state -- rollback first so cleanup can run at
        # all (anything inserted in that same aborted transaction was never
        # committed anyway, so there is nothing real to clean up for those
        # ids; this is just making the cleanup step itself resilient).
        admin_conn.rollback()
        with admin_conn.cursor() as cur:
            for cid in created_ids:
                cur.execute("DELETE FROM public.conversations WHERE id = %s", (cid,))
            if throwaway_user_id:
                cur.execute("DELETE FROM public.app_users WHERE user_id = %s", (throwaway_user_id,))
        admin_conn.commit()
        admin_conn.close()
        if throwaway_user_id:
            admin_client.auth.admin.delete_user(throwaway_user_id)
            print(f"  Cleaned up throwaway tenant member ({throwaway_user_id}).")

    return failures


def main() -> None:
    if not MIGRATION_PATH.exists():
        sys.exit(f"ERROR: migration file not found: {MIGRATION_PATH}")

    print("Connecting to Supabase Postgres...")
    conn = get_connection()
    try:
        print("Applying migration (idempotent)...")
        apply_migration(conn)
        print("Verifying schema + backfill...")
        failures = verify_schema(conn)
    finally:
        conn.close()

    print("\nRLS live check (real authenticated session)...")
    failures += rls_live_check()

    print(f"\n{'-'*60}")
    if failures:
        print(f"FAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)
    print("All Phase 2 checks passed.")


if __name__ == "__main__":
    main()
