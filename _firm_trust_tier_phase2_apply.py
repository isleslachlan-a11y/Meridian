"""Firm trust tier Phase 2 -- enforcement tests. Every DB-level case below
must FAIL at the database, proven live, not asserted by reading the schema.

Combines two kinds of proof, matching this feature's own Phase 0/1 split:
  1. Rollback-only SAVEPOINT proofs via the service-role connection
     (db.get_connection()) -- CHECK constraints and the immutability
     trigger, which don't depend on auth.uid()/RLS at all.
  2. A REAL authenticated-session proof (supabase-py, anon key, the
     pw-verify@meridian.test / pw-verify-test tester account) for the
     cross-tenant RLS case -- the service-role connection bypasses RLS
     entirely and cannot evaluate auth.uid(), so that case is structurally
     impossible to prove without a real session (see
     _firm_trust_tier_rls_live_check.py, which this script's RLS section
     is a formalised, firm_precedent-explicit version of).

corpus_gate: NOT tested here. Phase 0 found corpus_gate.py has no row-level
rejection mechanism at all (whole-corpus API only) -- per this prompt's own
explicit instruction, no parallel check was added anywhere, including here.
The structural property that firm content never binds normatively (absence
from the retrieval pipeline / corpus_gate's binding concern entirely) is
proven instead by tests/test_firm_trust_tier_corpus_gate.py -- a pure,
dependency-free unittest module (no DB connection), run via
`python -m unittest discover -s tests`, not this script.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _firm_trust_tier_phase2_apply.py
"""
from __future__ import annotations

import os
import sys

import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

TESTER_EMAIL = "pw-verify@meridian.test"
TESTER_PASSWORD = "PwVerify-Test-2026!"


def db_level_proofs(conn) -> list[str]:
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__firm_trust_tier_phase2_check__",),
            )
            tenant_id = cur.fetchone()[0]

            def _try(sp: str, sql: str, params: tuple, expect_error) -> None:
                cur.execute(f"SAVEPOINT {sp}")
                try:
                    cur.execute(sql, params)
                except Exception as exc:  # noqa: BLE001
                    cur.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                    if expect_error is not None and isinstance(exc, expect_error):
                        print(f"  {sp}: correctly rejected ({type(exc).__name__})")
                    else:
                        failures.append(f"{sp}: unexpected error {type(exc).__name__}: {exc}")
                    return
                cur.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                if expect_error is not None:
                    failures.append(f"{sp}: expected {expect_error.__name__}, statement succeeded")
                else:
                    print(f"  {sp}: succeeded as expected")

            base_cols = "(tenant_id, title, topic, discipline, tags, summary, content, source, source_page{extra})"
            base_vals = "(%s, 'P2 test card', 'P2 topic', 'mechanical', '{{}}', 's', 'c', 'src', ''{extra_vals})"

            # 1. Insert firm_precedent without tenant_id -- must fail (NOT NULL).
            print("1. Insert firm_precedent without tenant_id:")
            cur.execute("SAVEPOINT sp1")
            try:
                cur.execute(
                    "INSERT INTO public.knowledge_cards "
                    "(title, topic, discipline, tags, summary, content, source, source_page, trust_tier, source_origin) "
                    "VALUES ('x','x','mechanical','{}','s','c','src','','firm_precedent','tenant_authored')"
                )
                failures.append("sp1: expected NotNullViolation, insert succeeded")
                cur.execute("ROLLBACK TO SAVEPOINT sp1")
            except psycopg2.errors.NotNullViolation:
                print("  sp1: correctly rejected (NotNullViolation)")
                cur.execute("ROLLBACK TO SAVEPOINT sp1")

            # 2. Insert with an implied-normative origin pairing -- must fail (CHECK).
            #    'normative' is not a legal trust_tier value on this table at all
            #    (structurally excluded, see 0011's own header comment) -- both
            #    the literal attempt and the firm_precedent+licensed_corpus
            #    mirror case are proven.
            print("2. Insert normative-implying rows:")
            _try(
                "sp2a_literal_normative",
                f"INSERT INTO public.knowledge_cards {base_cols.format(extra=', trust_tier, source_origin')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')}",
                (tenant_id, "normative", "licensed_corpus"),
                psycopg2.errors.CheckViolation,
            )
            _try(
                "sp2b_firm_precedent_licensed_corpus",
                f"INSERT INTO public.knowledge_cards {base_cols.format(extra=', trust_tier, source_origin')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')}",
                (tenant_id, "firm_precedent", "licensed_corpus"),
                psycopg2.errors.CheckViolation,
            )

            # 3. Update trust tier on an existing row -- BOTH directions.
            print("3. Update trust tier, both directions:")
            cur.execute("SAVEPOINT sp3setup")
            cur.execute(
                f"INSERT INTO public.knowledge_cards {base_cols.format(extra=', trust_tier, source_origin')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')} RETURNING id",
                (tenant_id, "firm_precedent", "tenant_authored"),
            )
            card_a = cur.fetchone()[0]
            cur.execute(
                f"INSERT INTO public.knowledge_cards {base_cols.format(extra=', trust_tier, source_origin')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')} RETURNING id",
                (tenant_id, "precedent", "tenant_authored"),
            )
            card_b = cur.fetchone()[0]

            _try(
                "sp3a_firm_precedent_to_precedent",
                "UPDATE public.knowledge_cards SET trust_tier = 'precedent' WHERE id = %s",
                (card_a,),
                psycopg2.errors.RaiseException,
            )
            _try(
                "sp3b_precedent_to_firm_precedent",
                "UPDATE public.knowledge_cards SET trust_tier = 'firm_precedent' WHERE id = %s",
                (card_b,),
                psycopg2.errors.RaiseException,
            )
    finally:
        conn.rollback()

    return failures


def rls_cross_tenant_proof() -> list[str]:
    """Real authenticated session, not the service-role connection -- the
    only way to actually exercise auth.uid()/RLS. Explicit about the tier:
    both the seeded own-tenant row and the different-tenant row it must NOT
    see are trust_tier='firm_precedent' (the column's own default)."""
    failures: list[str] = []
    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]

    admin_conn = get_connection()
    throwaway_id: str | None = None
    try:
        with admin_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT au.tenant_id::text FROM public.app_users au "
                "JOIN auth.users u ON u.id = au.user_id WHERE u.email = %s",
                (TESTER_EMAIL,),
            )
            row = cur.fetchone()
            if row is None:
                return [f"{TESTER_EMAIL} has no app_users row -- run _setup_pw_test_account.py first."]
            tester_tenant_id = row["tenant_id"]

            cur.execute(
                "SELECT id::text FROM public.knowledge_cards "
                "WHERE tenant_id <> %s AND trust_tier = 'firm_precedent' LIMIT 1",
                (tester_tenant_id,),
            )
            other_row = cur.fetchone()
            if other_row is None:
                return ["No firm_precedent knowledge_cards row exists outside the tester's own tenant to test against."]
            other_card_id = other_row["id"]

            cur.execute(
                "INSERT INTO public.knowledge_cards "
                "(tenant_id, title, topic, discipline, tags, summary, content, source, source_page) "
                "VALUES (%s, 'P2 RLS throwaway', 'RLS test', 'mechanical', '{}', 's', 'c', 'src', '') "
                "RETURNING id::text",
                (tester_tenant_id,),
            )
            throwaway_id = cur.fetchone()["id"]
            admin_conn.commit()

        client = create_client(url, anon_key)
        client.auth.sign_in_with_password({"email": TESTER_EMAIL, "password": TESTER_PASSWORD})

        own_resp = client.table("knowledge_cards").select("id, trust_tier").eq("id", throwaway_id).execute()
        if len(own_resp.data) == 1 and own_resp.data[0]["trust_tier"] == "firm_precedent":
            print("4. Own-tenant read of a firm_precedent row: OK -- 1 row returned")
        else:
            failures.append(f"Own-tenant firm_precedent read: expected 1 row, got {own_resp.data}")

        cross_resp = client.table("knowledge_cards").select("id").eq("id", other_card_id).execute()
        if len(cross_resp.data) == 0:
            print(f"5. Cross-tenant read of a firm_precedent row (id={other_card_id}): OK -- 0 rows returned")
        else:
            failures.append(f"Cross-tenant firm_precedent read: expected 0 rows, got {cross_resp.data}")
    finally:
        if throwaway_id is not None:
            with admin_conn.cursor() as cur:
                cur.execute("DELETE FROM public.knowledge_cards WHERE id = %s", (throwaway_id,))
            admin_conn.commit()
        admin_conn.close()

    return failures


def main() -> None:
    print("Connecting via service-role for DB-level CHECK/trigger proofs...")
    conn = get_connection()
    failures: list[str] = []
    try:
        failures += db_level_proofs(conn)
    finally:
        conn.close()

    print("\nProving cross-tenant RLS under a real authenticated session...")
    failures += rls_cross_tenant_proof()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("All Phase 2 DB-level enforcement cases proven:")
    print("  1. Insert firm_precedent without tenant_id: rejected (NOT NULL)")
    print("  2. Insert implying normative/tenant-authored conflict: rejected (CHECK), both forms")
    print("  3. Update trust tier, both directions: rejected (immutability trigger)")
    print("  4. Own-tenant read of a firm_precedent row: succeeds")
    print("  5. Cross-tenant read of a firm_precedent row: zero rows (RLS)")
    print("\ncorpus_gate: not tested here by design -- see tests/test_firm_trust_tier_corpus_gate.py")
    print("for the structural (no-row-level-mechanism, no-retrieval-path) proof instead.")


if __name__ == "__main__":
    main()
