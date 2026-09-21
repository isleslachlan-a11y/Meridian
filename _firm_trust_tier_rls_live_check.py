"""Firm trust tier -- real authenticated-session RLS proof.

Closes the one flagged gap from Phase 1's report: every prior apply script
in this codebase (including _firm_trust_tier_phase1_apply.py) connects via
db.get_connection()'s service-role psycopg2 connection, which bypasses RLS
entirely and cannot evaluate auth.uid() (no JWT claim GUC is ever set on
that connection). This script instead signs in as a REAL user via
supabase-py's auth client (anon/publishable key, exactly how a browser
client authenticates) and issues PostgREST queries through the resulting
session -- these DO go through the `authenticated` Postgres role and DO
enforce knowledge_cards_tenant_select (0011_knowledge_cards_trust_tier.sql).

Uses the existing pw-verify@meridian.test / pw-verify-test tenant
(_setup_pw_test_account.py) -- already provisioned, real auth user, real
distinct tenant from the main isleslachlan tenant whose 34 real cards this
script must NOT be able to read.

Disposable, read-mostly: inserts one throwaway card into pw-verify-test's
own tenant (needed to prove the POSITIVE case -- that RLS permits reading
your OWN tenant's rows, not just blocks everything), deletes it at the end
via the service-role connection (the authenticated session has no
INSERT/DELETE policy on this table, by design -- see 0011's own comment).

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _firm_trust_tier_rls_live_check.py
"""
from __future__ import annotations

import os
import sys

from dotenv import load_dotenv

load_dotenv()

from supabase import create_client

from db import get_connection

TESTER_EMAIL = "pw-verify@meridian.test"
TESTER_PASSWORD = "PwVerify-Test-2026!"


def main() -> None:
    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]

    failures: list[str] = []
    throwaway_card_id: str | None = None

    # ── Service-role connection: find the tester's own tenant_id, and a
    # real card belonging to a DIFFERENT tenant, and seed one throwaway
    # card into the tester's own tenant. ──────────────────────────────────
    print("Connecting via service-role (db.get_connection()) to set up fixtures...")
    admin_conn = get_connection()
    try:
        import psycopg2.extras

        with admin_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT au.user_id::text, au.tenant_id::text FROM public.app_users au "
                "JOIN auth.users u ON u.id = au.user_id WHERE u.email = %s",
                (TESTER_EMAIL,),
            )
            row = cur.fetchone()
            if row is None:
                sys.exit(
                    f"ERROR: {TESTER_EMAIL} has no app_users row. Run _setup_pw_test_account.py first."
                )
            tester_tenant_id = row["tenant_id"]
            print(f"  Tester tenant_id: {tester_tenant_id}")

            cur.execute(
                "SELECT id::text, tenant_id::text FROM public.knowledge_cards "
                "WHERE tenant_id <> %s LIMIT 1",
                (tester_tenant_id,),
            )
            other_row = cur.fetchone()
            if other_row is None:
                sys.exit("ERROR: no knowledge_cards row exists outside the tester's own tenant to test against.")
            other_card_id = other_row["id"]
            other_tenant_id = other_row["tenant_id"]
            print(f"  Real card belonging to a DIFFERENT tenant: id={other_card_id} tenant_id={other_tenant_id}")

            cur.execute(
                """
                INSERT INTO public.knowledge_cards
                    (tenant_id, title, topic, discipline, tags, summary, content, source, source_page)
                VALUES (%s, 'RLS live-check throwaway card', 'RLS test', 'mechanical', '{}', 's', 'c', 'src', '')
                RETURNING id::text
                """,
                (tester_tenant_id,),
            )
            throwaway_card_id = cur.fetchone()["id"]
            admin_conn.commit()
            print(f"  Seeded throwaway card in tester's own tenant: id={throwaway_card_id}")

        # ── Real authenticated session, via the anon key -- this is what
        # actually exercises RLS (the service-role connection above never
        # does). ──────────────────────────────────────────────────────────
        print(f"\nSigning in as {TESTER_EMAIL} via the anon/publishable key (real auth session)...")
        auth_client = create_client(url, anon_key)
        auth_client.auth.sign_in_with_password({"email": TESTER_EMAIL, "password": TESTER_PASSWORD})
        session = auth_client.auth.get_session()
        if session is None:
            sys.exit("ERROR: sign-in did not return a session.")
        print(f"  Signed in. Session user id: {session.user.id}")

        # Own-tenant read -- must succeed (positive case: RLS isn't just
        # blocking everything).
        own_resp = auth_client.table("knowledge_cards").select("id, tenant_id").eq("id", throwaway_card_id).execute()
        if len(own_resp.data) == 1:
            print("  Own-tenant read: OK -- authenticated session can read its own tenant's row")
        else:
            failures.append(
                f"Own-tenant read: expected 1 row for the throwaway card, got {len(own_resp.data)} -- "
                f"RLS policy may be mis-scoped or auth.uid() isn't resolving as expected"
            )

        # Cross-tenant read -- must return ZERO rows (this is the actual
        # thing that was unverified in Phase 1's report).
        cross_resp = auth_client.table("knowledge_cards").select("id, tenant_id").eq("id", other_card_id).execute()
        if len(cross_resp.data) == 0:
            print(
                f"  Cross-tenant read: OK -- authenticated session correctly got ZERO rows "
                f"for a real card belonging to a different tenant (id={other_card_id})"
            )
        else:
            failures.append(
                f"Cross-tenant read: expected 0 rows for card {other_card_id} (belongs to tenant "
                f"{other_tenant_id}, not the authenticated tester's tenant {tester_tenant_id}), "
                f"got {len(cross_resp.data)} -- knowledge_cards_tenant_select is NOT enforcing tenant isolation"
            )

        # Full-list read -- every row returned must belong to the tester's own tenant.
        list_resp = auth_client.table("knowledge_cards").select("id, tenant_id").execute()
        wrong_tenant_rows = [r for r in list_resp.data if r["tenant_id"] != tester_tenant_id]
        if not wrong_tenant_rows:
            print(f"  Full-list read: OK -- all {len(list_resp.data)} visible row(s) belong to the tester's own tenant")
        else:
            failures.append(f"Full-list read: {len(wrong_tenant_rows)} row(s) from a different tenant were visible")

    finally:
        if throwaway_card_id is not None:
            with admin_conn.cursor() as cur:
                cur.execute("DELETE FROM public.knowledge_cards WHERE id = %s", (throwaway_card_id,))
            admin_conn.commit()
            print(f"\nCleaned up throwaway card {throwaway_card_id}.")
        admin_conn.close()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("RLS proven under a REAL authenticated session (not just policy presence):")
    print("  - Own-tenant read: succeeds")
    print("  - Cross-tenant read of a real different-tenant row: zero rows")
    print("  - Full-list read: no cross-tenant leakage")


if __name__ == "__main__":
    main()
