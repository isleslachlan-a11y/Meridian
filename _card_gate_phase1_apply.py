"""Promotion gate (card_gate) -- Phase 1: apply 0019_card_gate.sql and prove
it live. Disposable, one-off -- same convention as every other
_*_phaseN_apply.py script in this repo.

Every behavioural proof runs inside SAVEPOINT/ROLLBACK TO SAVEPOINT -- never
a real COMMIT -- since a decision_records row committed here would be
permanent (decision_records_undeletable). Only the migration DDL itself is
really committed.
"""
import os
import uuid

from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = "supabase/migrations/0019_card_gate.sql"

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
                "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'public.decision_records'::regclass AND conname LIKE '%%status%%'"
            )
            rows = dict(cur.fetchall())
            assert "decision_records_status_check" in rows, rows
            assert "decision_records_status_candidate_only" not in rows, rows
            assert "candidate" in rows["decision_records_status_check"]
            assert "canonical" in rows["decision_records_status_check"]
            print("[verify] decision_records.status widened correctly:", rows["decision_records_status_check"])

            cur.execute(
                "SELECT column_name, data_type, is_nullable, column_default "
                "FROM information_schema.columns WHERE table_schema='public' AND table_name='card_transitions' "
                "ORDER BY ordinal_position"
            )
            cols = {r[0]: r for r in cur.fetchall()}
            for c in ["id", "tenant_id", "card_kind", "card_id", "from_status", "to_status",
                      "actor_kind", "actor_id", "note", "created_at"]:
                assert c in cols, f"card_transitions missing column {c}"
            assert cols["actor_id"][2] == "YES", "actor_id must be nullable"
            assert cols["note"][2] == "YES", "note must be nullable"
            print("[verify] card_transitions columns OK")

            cur.execute(
                "SELECT column_name, column_default FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name='app_users' AND column_name IN ('can_review','can_approve')"
            )
            cap_cols = dict(cur.fetchall())
            assert cap_cols.get("can_review") == "false"
            assert cap_cols.get("can_approve") == "false"
            print("[verify] app_users.can_review/can_approve present, default false")

            cur.execute(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = 'public.card_transitions'::regclass AND NOT tgisinternal"
            )
            trig_names = {r[0] for r in cur.fetchall()}
            assert "card_transitions_append_only" in trig_names
            print("[verify] card_transitions_append_only trigger present")

            cur.execute(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = 'public.decision_records'::regclass AND NOT tgisinternal"
            )
            trig_names = {r[0] for r in cur.fetchall()}
            assert "decision_records_status_transition_guard" in trig_names
            print("[verify] decision_records_status_transition_guard trigger present")

            cur.execute(
                "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.card_transitions'::regclass"
            )
            assert cur.fetchone()[0] is True
            print("[verify] RLS enabled on card_transitions")
    finally:
        conn.close()


def prove_behaviour():
    conn = get_connection()
    conn.autocommit = False
    try:
        cur = conn.cursor()

        def insert_decision(project_id, status="candidate"):
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, source_kind, status) "
                "VALUES (%s,%s,'q','d','r',%s,'manual',%s) RETURNING id",
                (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER, status),
            )
            return cur.fetchone()[0]

        cur.execute("SELECT id FROM public.projects WHERE tenant_id = %s LIMIT 1", (ISLESLACHLAN_TENANT,))
        project_id = cur.fetchone()[0]

        # 1. card_transitions pair CHECK rejects an invalid pair.
        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.card_transitions "
                "(tenant_id, card_kind, card_id, from_status, to_status, actor_kind, actor_id) "
                "VALUES (%s,'decision',%s,'candidate','canonical','user',%s)",
                (ISLESLACHLAN_TENANT, str(uuid.uuid4()), ISLESLACHLAN_USER),
            )
            raise AssertionError("invalid pair: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] invalid (from,to) pair rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 2. actor_kind/actor_id mismatch CHECKs.
        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.card_transitions "
                "(tenant_id, card_kind, card_id, from_status, to_status, actor_kind, actor_id) "
                "VALUES (%s,'decision',%s,'candidate','reviewed','system',%s)",
                (ISLESLACHLAN_TENANT, str(uuid.uuid4()), ISLESLACHLAN_USER),
            )
            raise AssertionError("system actor with non-null actor_id: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] system actor with actor_id set rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.card_transitions "
                "(tenant_id, card_kind, card_id, from_status, to_status, actor_kind, actor_id) "
                "VALUES (%s,'decision',%s,'candidate','reviewed','user',NULL)",
                (ISLESLACHLAN_TENANT, str(uuid.uuid4())),
            )
            raise AssertionError("user actor with null actor_id: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] user actor with null actor_id rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 3. note-required CHECK.
        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.card_transitions "
                "(tenant_id, card_kind, card_id, from_status, to_status, actor_kind, actor_id, note) "
                "VALUES (%s,'decision',%s,'candidate','rejected','user',%s,NULL)",
                (ISLESLACHLAN_TENANT, str(uuid.uuid4()), ISLESLACHLAN_USER),
            )
            raise AssertionError("rejected with no note: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] ->rejected with no note rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.card_transitions "
                "(tenant_id, card_kind, card_id, from_status, to_status, actor_kind, actor_id, note) "
                "VALUES (%s,'decision',%s,'candidate','rejected','user',%s,'   ')",
                (ISLESLACHLAN_TENANT, str(uuid.uuid4()), ISLESLACHLAN_USER),
            )
            raise AssertionError("rejected with whitespace-only note: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] ->rejected with whitespace-only note rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # candidate->reviewed does NOT require a note -- must succeed with none.
        cur.execute("SAVEPOINT sp")
        decision_id = insert_decision(project_id)
        cur.execute(
            "INSERT INTO public.card_transitions "
            "(tenant_id, card_kind, card_id, from_status, to_status, actor_kind, actor_id) "
            "VALUES (%s,'decision',%s,'candidate','reviewed','user',%s) RETURNING id",
            (ISLESLACHLAN_TENANT, decision_id, ISLESLACHLAN_USER),
        )
        t1_id = cur.fetchone()[0]
        print("[proof] candidate->reviewed with no note: accepted (no note-required rule for this pair)")

        # 4. decision_records status update WITHOUT SET LOCAL -> rejected.
        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute(
                "UPDATE public.decision_records SET status = 'reviewed' WHERE id = %s", (decision_id,)
            )
            raise AssertionError("status update with no pending_transition_id: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] status UPDATE with no SET LOCAL rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        # 5. WITH the correct SET LOCAL pointing at t1 -> accepted.
        cur.execute("SAVEPOINT sp2")
        cur.execute("SET LOCAL app.pending_transition_id = %s", (str(t1_id),))
        cur.execute(
            "UPDATE public.decision_records SET status = 'reviewed' WHERE id = %s RETURNING status",
            (decision_id,),
        )
        print("[proof] status UPDATE with correct SET LOCAL accepted ->", cur.fetchone()[0])

        # 6. Reusing t1's id (candidate->reviewed) for a DIFFERENT pair
        #    (reviewed->canonical, no new transition row inserted) -> rejected,
        #    proving exact-row specificity, not just "any matching pair exists".
        cur.execute("SET LOCAL app.pending_transition_id = %s", (str(t1_id),))
        try:
            cur.execute(
                "UPDATE public.decision_records SET status = 'canonical' WHERE id = %s", (decision_id,)
            )
            raise AssertionError("reused stale transition id for a different pair: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] reused stale transition id (wrong pair) rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        # 7. Wrong/random pending_transition_id (no matching row at all) -> rejected.
        cur.execute("SAVEPOINT sp2")
        cur.execute("SET LOCAL app.pending_transition_id = %s", (str(uuid.uuid4()),))
        try:
            cur.execute(
                "UPDATE public.decision_records SET status = 'reviewed' WHERE id = %s", (decision_id,)
            )
            raise AssertionError("random pending_transition_id: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] random/unknown pending_transition_id rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        # 8. card_transitions append-only: UPDATE/DELETE rejected.
        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute("UPDATE public.card_transitions SET note = 'x' WHERE id = %s", (t1_id,))
            raise AssertionError("card_transitions UPDATE: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] card_transitions UPDATE rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute("DELETE FROM public.card_transitions WHERE id = %s", (t1_id,))
            raise AssertionError("card_transitions DELETE: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] card_transitions DELETE rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        cur.execute("ROLLBACK TO SAVEPOINT sp")  # undo everything from step "3b" onward

        conn.rollback()
        print("[cleanup] all behavioural proofs rolled back -- zero rows persisted")
    finally:
        conn.close()


def verify_rls_live():
    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]
    client = create_client(url, anon_key)
    client.auth.sign_in_with_password(
        {"email": "pw-verify@meridian.test", "password": "PwVerify-Test-2026!"}
    )
    own = client.table("card_transitions").select("id").execute()
    print(f"[rls] own-tenant card_transitions select -> {len(own.data)} rows, no error")


if __name__ == "__main__":
    apply_migration()
    verify_schema()
    prove_behaviour()
    verify_rls_live()
    print("\nALL PHASE 1 CHECKS PASSED")
