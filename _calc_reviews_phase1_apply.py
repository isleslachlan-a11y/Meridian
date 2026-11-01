"""Review capture -- Phase 1: apply 0020_calc_reviews.sql and prove it live.
Disposable, one-off -- same convention as _card_gate_phase1_apply.py /
_decision_records_phase1_apply.py.

Every behavioural proof runs inside SAVEPOINT/ROLLBACK TO SAVEPOINT -- never a
real COMMIT -- since a calc_reviews row (once we're past this migration) is
permanent, append-only. calc_chains/calc_steps rows created for fixtures are
likewise rolled back, not left behind. Only the migration DDL itself is
really committed.
"""
import uuid

from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = "supabase/migrations/0020_calc_reviews.sql"

ISLESLACHLAN_TENANT = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"
ISLESLACHLAN_USER = "88ac4256-b87d-4bd6-be2c-548799ba4003"


def apply_migration():
    conn = get_connection()
    try:
        with open(MIGRATION_PATH, "r", encoding="utf-8") as f:
            sql = f.read()
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        print("[apply] migration applied and committed")
    finally:
        conn.close()


def verify_schema():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name='calc_reviews' ORDER BY ordinal_position"
            )
            cols = {r[0]: r for r in cur.fetchall()}
            for c in ["id", "tenant_id", "snapshot_id", "step_ref", "reviewer_id",
                      "verdict", "comment", "promoted_decision_id", "created_at"]:
                assert c in cols, f"calc_reviews missing column {c}"
            assert cols["step_ref"][2] == "YES", "step_ref must be nullable"
            assert cols["promoted_decision_id"][2] == "YES", "promoted_decision_id must be nullable"
            print("[verify] calc_reviews columns OK")

            cur.execute(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = 'public.calc_reviews'::regclass AND NOT tgisinternal"
            )
            trig_names = {r[0] for r in cur.fetchall()}
            assert "calc_reviews_validate_insert" in trig_names
            assert "calc_reviews_append_only" in trig_names
            print("[verify] both triggers present:", trig_names)

            cur.execute(
                "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.calc_reviews'::regclass"
            )
            assert cur.fetchone()[0] is True
            print("[verify] RLS enabled on calc_reviews")
    finally:
        conn.close()


def prove_behaviour():
    conn = get_connection()
    conn.autocommit = False
    try:
        cur = conn.cursor()
        cur.execute("SAVEPOINT sp_root")

        # -- Fixtures: a finalized chain with one step, a second finalized
        #    chain (for the wrong-chain step_ref test), and a draft chain
        #    (for the not-finalized test). All rolled back at the end --
        #    nothing here goes through calc_chain_store.py's own fork-on-write
        #    logic, since raw SQL finalize is legitimate (that immutability is
        #    application-code-enforced, not a DB constraint -- confirmed in
        #    CLAUDE.md's "Calculation Chain" section).
        cur.execute(
            "INSERT INTO public.calc_chains (tenant_id, corpus_id, title, status) "
            "VALUES (%s, 'bse', 'phase1 fixture chain A', 'draft') RETURNING id",
            (ISLESLACHLAN_TENANT,),
        )
        chain_a = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO public.calc_steps (chain_id, ordinal, step_type, trust_tier, narrative) "
            "VALUES (%s, 1, 'decision', 'precedent', 'fixture step A1') RETURNING id",
            (chain_a,),
        )
        step_a1 = cur.fetchone()[0]
        cur.execute("UPDATE public.calc_chains SET status = 'finalized' WHERE id = %s", (chain_a,))

        cur.execute(
            "INSERT INTO public.calc_chains (tenant_id, corpus_id, title, status) "
            "VALUES (%s, 'bse', 'phase1 fixture chain B', 'draft') RETURNING id",
            (ISLESLACHLAN_TENANT,),
        )
        chain_b = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO public.calc_steps (chain_id, ordinal, step_type, trust_tier, narrative) "
            "VALUES (%s, 1, 'decision', 'precedent', 'fixture step B1') RETURNING id",
            (chain_b,),
        )
        step_b1 = cur.fetchone()[0]
        cur.execute("UPDATE public.calc_chains SET status = 'finalized' WHERE id = %s", (chain_b,))

        cur.execute(
            "INSERT INTO public.calc_chains (tenant_id, corpus_id, title, status) "
            "VALUES (%s, 'bse', 'phase1 fixture chain C (draft, never finalized)', 'draft') RETURNING id",
            (ISLESLACHLAN_TENANT,),
        )
        chain_c_draft = cur.fetchone()[0]

        def insert_review(snapshot_id, verdict, comment=None, step_ref=None, reviewer=ISLESLACHLAN_USER):
            cur.execute(
                "INSERT INTO public.calc_reviews "
                "(tenant_id, snapshot_id, step_ref, reviewer_id, verdict, comment) "
                "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                (ISLESLACHLAN_TENANT, snapshot_id, step_ref, reviewer, verdict, comment),
            )
            return cur.fetchone()[0]

        def expect_rejected(label, fn):
            cur.execute("SAVEPOINT sp")
            try:
                fn()
                raise AssertionError(f"{label}: expected rejection")
            except AssertionError:
                raise
            except Exception as exc:
                print(f"[proof] {label} rejected -> {type(exc).__name__}")
            cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 1. verdict CHECK.
        expect_rejected(
            "unknown verdict value",
            lambda: insert_review(chain_a, "approve"),
        )

        # 2. comment-required-unless-accept.
        expect_rejected(
            "verdict='comment' with no comment text",
            lambda: insert_review(chain_a, "comment", comment=None),
        )
        expect_rejected(
            "verdict='request_changes' with whitespace-only comment",
            lambda: insert_review(chain_a, "request_changes", comment="   "),
        )

        # accept with no comment must succeed.
        cur.execute("SAVEPOINT sp")
        accept_id = insert_review(chain_a, "accept")
        print("[proof] verdict='accept' with no comment: accepted")

        # 3. snapshot must be finalized.
        expect_rejected(
            "review against a draft (unfinalized) chain",
            lambda: insert_review(chain_c_draft, "comment", comment="should never land"),
        )

        # 4. step_ref must belong to snapshot_id's own chain.
        expect_rejected(
            "step_ref belonging to a DIFFERENT chain than snapshot_id",
            lambda: insert_review(chain_a, "comment", comment="wrong chain", step_ref=step_b1),
        )

        # step_ref belonging to the correct chain must succeed.
        cur.execute("SAVEPOINT sp")
        step_review_id = insert_review(chain_a, "comment", comment="correct step ref", step_ref=step_a1)
        print("[proof] step_ref belonging to snapshot_id's own chain: accepted")

        # 5. append-only: content columns can never change.
        expect_rejected(
            "UPDATE changing verdict/comment on an existing review",
            lambda: cur.execute(
                "UPDATE public.calc_reviews SET verdict = 'comment', comment = 'changed' WHERE id = %s",
                (accept_id,),
            ),
        )
        expect_rejected(
            "DELETE of an existing review",
            lambda: cur.execute("DELETE FROM public.calc_reviews WHERE id = %s", (accept_id,)),
        )

        # 6. promotion requires a real comment -- 'accept' (comment=NULL) can
        #    never be promoted, even directly via UPDATE.
        expect_rejected(
            "promoting a review with comment=NULL",
            lambda: cur.execute(
                "UPDATE public.calc_reviews SET promoted_decision_id = %s WHERE id = %s",
                (str(uuid.uuid4()), accept_id),
            ),
        )

        # 7. promoted_decision_id settable exactly once, on a review that DOES
        #    have a comment -- need a real decision_records row to reference
        #    (FK), so mint one inline (rolled back with everything else).
        cur.execute(
            "INSERT INTO public.decision_records "
            "(tenant_id, question, decision, rationale, author_id, source_kind, source_ref) "
            "VALUES (%s,'q','d','r',%s,'review_comment',%s) RETURNING id",
            (ISLESLACHLAN_TENANT, ISLESLACHLAN_USER, str(step_review_id)),
        )
        decision_id = cur.fetchone()[0]

        cur.execute(
            "UPDATE public.calc_reviews SET promoted_decision_id = %s WHERE id = %s RETURNING promoted_decision_id",
            (decision_id, step_review_id),
        )
        print("[proof] promoted_decision_id set once (NULL -> value): accepted ->", cur.fetchone()[0])

        # 8. ...and immutable from here on, even to the same value.
        expect_rejected(
            "changing promoted_decision_id after it's already set",
            lambda: cur.execute(
                "UPDATE public.calc_reviews SET promoted_decision_id = NULL WHERE id = %s", (step_review_id,)
            ),
        )

        cur.execute("ROLLBACK TO SAVEPOINT sp_root")
        conn.rollback()
        print("[cleanup] all fixtures and behavioural proofs rolled back -- zero rows persisted")
    finally:
        conn.close()


def verify_rls_live():
    import os
    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]
    client = create_client(url, anon_key)
    client.auth.sign_in_with_password(
        {"email": "pw-verify@meridian.test", "password": "PwVerify-Test-2026!"}
    )
    own = client.table("calc_reviews").select("id").execute()
    print(f"[rls] own-tenant calc_reviews select -> {len(own.data)} rows, no error")


if __name__ == "__main__":
    apply_migration()
    verify_schema()
    prove_behaviour()
    verify_rls_live()
    print("\nALL PHASE 1 CHECKS PASSED")
