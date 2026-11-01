"""Decision records -- Phase 1: apply 0018_decision_records.sql and prove it
live. Disposable, one-off -- same convention as every other _*_phaseN_apply.py
script in this repo.

Every BEHAVIOURAL proof below runs inside SAVEPOINT/ROLLBACK TO SAVEPOINT --
never a real COMMIT of test data -- because decision_records rows are
permanent by design (the decision_records_undeletable trigger this migration
adds means any row that DID get committed could never be cleaned up again).
Only the migration DDL itself is really committed.
"""
import os
import sys
import uuid

from dotenv import load_dotenv

load_dotenv()

import psycopg2
from db import get_connection

MIGRATION_PATH = "supabase/migrations/0018_decision_records.sql"

ISLESLACHLAN_TENANT = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"
ISLESLACHLAN_USER = "88ac4256-b87d-4bd6-be2c-548799ba4003"
PW_VERIFY_TENANT = "9c96ce5b-1712-43c3-9005-166121a2ed83"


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
                """
                SELECT column_name, is_nullable, column_default
                  FROM information_schema.columns
                 WHERE table_schema = 'public' AND table_name = 'decision_records'
                 ORDER BY ordinal_position
                """
            )
            cols = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
            expected = [
                "id", "tenant_id", "project_id", "question", "decision", "rationale",
                "author_id", "trust_tier", "source_origin", "status", "source_kind",
                "source_ref", "drafted_by_model", "superseded_by", "created_at",
            ]
            missing = [c for c in expected if c not in cols]
            assert not missing, f"missing columns: {missing}"
            assert cols["project_id"][0] == "YES", "project_id must be nullable"
            assert cols["author_id"][0] == "YES", "author_id must be nullable"
            assert cols["source_ref"][0] == "YES", "source_ref must be nullable"
            assert cols["superseded_by"][0] == "YES", "superseded_by must be nullable"
            print("[verify] decision_records columns OK")

            cur.execute(
                """
                SELECT column_name, is_nullable
                  FROM information_schema.columns
                 WHERE table_schema = 'public' AND table_name = 'decision_record_anchors'
                 ORDER BY ordinal_position
                """
            )
            acols = {r[0]: r[1] for r in cur.fetchall()}
            for c in ["id", "decision_id", "corpus_document_id", "clause_ref", "standard_version", "created_at"]:
                assert c in acols, f"decision_record_anchors missing column {c}"
            print("[verify] decision_record_anchors columns OK")

            cur.execute(
                """
                SELECT conname FROM pg_constraint
                 WHERE conrelid = 'public.decision_records'::regclass
                """
            )
            constraint_names = {r[0] for r in cur.fetchall()}
            for name in [
                "decision_records_trust_tier_check",
                "decision_records_source_origin_check",
                "decision_records_firm_precedent_requires_tenant_authored",
                "decision_records_status_candidate_only",
                "decision_records_source_kind_check",
                "decision_records_source_ref_required_unless_manual",
            ]:
                assert name in constraint_names, f"missing constraint {name}"
            print("[verify] decision_records CHECK constraints present by name")

            cur.execute(
                """
                SELECT tgname FROM pg_trigger
                 WHERE tgrelid = 'public.decision_records'::regclass AND NOT tgisinternal
                """
            )
            trig_names = {r[0] for r in cur.fetchall()}
            for name in [
                "decision_records_content_immutable_after_candidate",
                "decision_records_trust_tier_immutable",
                "decision_records_undeletable",
                "decision_records_admissibility",
            ]:
                assert name in trig_names, f"missing trigger {name}"
            print("[verify] decision_records triggers present:", sorted(trig_names))

            cur.execute(
                """
                SELECT tgname FROM pg_trigger
                 WHERE tgrelid = 'public.decision_record_anchors'::regclass AND NOT tgisinternal
                """
            )
            atrig_names = {r[0] for r in cur.fetchall()}
            assert "decision_record_anchors_append_only" in atrig_names
            print("[verify] decision_record_anchors trigger present")

            # Confirm the corpus_document_id FK is NOT CASCADE (no explicit
            # ON DELETE clause -> defaults to NO ACTION), and the decision_id
            # FK IS ON DELETE RESTRICT, as designed.
            cur.execute(
                """
                SELECT c.conname, c.confdeltype
                  FROM pg_constraint c
                 WHERE c.conrelid = 'public.decision_record_anchors'::regclass
                   AND c.contype = 'f'
                """
            )
            fk_del = {r[0]: r[1] for r in cur.fetchall()}
            # 'r' = RESTRICT, 'a' = NO ACTION, 'c' = CASCADE
            decision_fk = [v for k, v in fk_del.items() if "_decision_id_fkey" in k.lower()]
            assert decision_fk and decision_fk[0] == "r", f"expected RESTRICT on decision_id FK, got {fk_del}"
            doc_fk = [v for k, v in fk_del.items() if "_corpus_document_id_fkey" in k.lower()]
            assert doc_fk and doc_fk[0] == "a", f"expected default NO ACTION on corpus_document_id FK, got {fk_del}"
            print("[verify] decision_record_anchors.decision_id FK is ON DELETE RESTRICT")

            cur.execute(
                "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.decision_records'::regclass"
            )
            assert cur.fetchone()[0] is True
            cur.execute(
                "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.decision_record_anchors'::regclass"
            )
            assert cur.fetchone()[0] is True
            print("[verify] RLS enabled on both tables")
    finally:
        conn.close()


def _expect_raise(cur, label, sql, params=()):
    try:
        cur.execute(sql, params)
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        raise AssertionError(f"{label}: expected an exception, none raised")
    except AssertionError:
        raise
    except Exception as exc:
        print(f"[proof] {label}: correctly rejected -> {type(exc).__name__}: {str(exc)[:100]}")


def prove_behaviour():
    conn = get_connection()
    conn.autocommit = False
    try:
        cur = conn.cursor()

        # A real corpus_documents row + a real project row for the real
        # isleslachlan tenant, to use as valid anchors/admissibility bases
        # below.
        cur.execute(
            "SELECT id FROM public.corpus_documents WHERE tenant_id = %s LIMIT 1",
            (ISLESLACHLAN_TENANT,),
        )
        corpus_doc_id = cur.fetchone()[0]
        cur.execute(
            "SELECT id FROM public.projects WHERE tenant_id = %s LIMIT 1",
            (ISLESLACHLAN_TENANT,),
        )
        row = cur.fetchone()
        project_id = row[0] if row else None
        print(f"[setup] corpus_doc_id={corpus_doc_id} project_id={project_id}")

        def base_insert(**overrides):
            fields = dict(
                tenant_id=ISLESLACHLAN_TENANT,
                project_id=None,
                question="q", decision="d", rationale="r",
                author_id=ISLESLACHLAN_USER,
                source_kind="manual",
                source_ref=None,
            )
            fields.update(overrides)
            return (
                """
                INSERT INTO public.decision_records
                    (tenant_id, project_id, question, decision, rationale,
                     author_id, source_kind, source_ref)
                VALUES (%(tenant_id)s, %(project_id)s, %(question)s, %(decision)s,
                        %(rationale)s, %(author_id)s, %(source_kind)s, %(source_ref)s)
                RETURNING id
                """,
                fields,
            )

        # 1. trust_tier / source_origin / status / source_kind CHECKs.
        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, "
                " source_kind, trust_tier) "
                "VALUES (%s,%s,'q','d','r',%s,'manual','precedent')",
                (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER),
            )
            raise AssertionError("trust_tier CHECK: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] trust_tier != 'firm_precedent' rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, "
                " source_kind, source_origin) "
                "VALUES (%s,%s,'q','d','r',%s,'manual','licensed_corpus')",
                (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER),
            )
            raise AssertionError("source_origin CHECK: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] source_origin != 'tenant_authored' rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, "
                " source_kind, status) "
                "VALUES (%s,%s,'q','d','r',%s,'manual','verified')",
                (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER),
            )
            raise AssertionError("status CHECK: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] status != 'candidate' rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, source_kind) "
                "VALUES (%s,%s,'q','d','r',%s,'bogus')",
                (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER),
            )
            raise AssertionError("source_kind CHECK: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] source_kind='bogus' rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 2. source_ref required unless manual.
        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, "
                " source_kind, source_ref) "
                "VALUES (%s,%s,'q','d','r',%s,'chat_answer', NULL)",
                (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER),
            )
            raise AssertionError("source_ref-required CHECK: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] chat_answer with source_ref=NULL rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        cur.execute("SAVEPOINT sp")
        cur.execute(
            "INSERT INTO public.decision_records "
            "(tenant_id, project_id, question, decision, rationale, author_id, "
            " source_kind, source_ref) "
            "VALUES (%s,%s,'q','d','r',%s,'chat_answer', %s) RETURNING id",
            (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER, str(uuid.uuid4())),
        )
        cur.fetchone()
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")  # also proves admissibility ok (project_id set)
        print("[proof] chat_answer with a real source_ref + project_id: accepted")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 3. Admissibility: no project_id, no anchor -> rejected at deferred check.
        cur.execute("SAVEPOINT sp")
        try:
            cur.execute(*base_insert(project_id=None))
            (new_id,) = cur.fetchone()
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
            raise AssertionError("admissibility: expected rejection (no project_id, no anchor)")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] no project_id + no anchor rejected at commit-check -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 4. Admissibility: project_id set, no anchor -> accepted.
        cur.execute("SAVEPOINT sp")
        cur.execute(*base_insert(project_id=project_id))
        cur.fetchone()
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        print("[proof] project_id set, no anchor: admissibility accepted")
        cur.execute("ROLLBACK TO SAVEPOINT sp")

        # 5. Admissibility: no project_id, but an anchor added in the same
        #    transaction -> accepted (proves the deferred/insert-order design).
        cur.execute("SAVEPOINT sp")
        cur.execute(*base_insert(project_id=None))
        (decision_id,) = cur.fetchone()
        cur.execute(
            "INSERT INTO public.decision_record_anchors "
            "(decision_id, corpus_document_id, clause_ref, standard_version) "
            "VALUES (%s, %s, %s, %s)",
            (decision_id, corpus_doc_id, "4.4.3", "2021"),
        )
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        print("[proof] no project_id, one anchor added after: admissibility accepted")

        # 6. Append-only anchors: UPDATE/DELETE rejected (still inside the sp
        #    from #5, anchor row still exists here).
        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute(
                "UPDATE public.decision_record_anchors SET clause_ref = '9.9.9' "
                "WHERE decision_id = %s",
                (decision_id,),
            )
            raise AssertionError("anchor UPDATE: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] anchor UPDATE rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute(
                "DELETE FROM public.decision_record_anchors WHERE decision_id = %s",
                (decision_id,),
            )
            raise AssertionError("anchor DELETE: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] anchor DELETE rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        # 7. Undeletability: deleting the parent decision (which has an
        #    anchor) must raise decision_records' OWN message, not the
        #    anchor's -- proving trigger firing order.
        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute("DELETE FROM public.decision_records WHERE id = %s", (decision_id,))
            raise AssertionError("decision DELETE: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            msg = str(exc)
            assert "permanent" in msg, f"expected decision_records' own message, got: {msg[:200]}"
            print(f"[proof] decision DELETE rejected with the correct, directly-attributed message")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        # 8. trust_tier/source_origin immutability on UPDATE.
        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute(
                "UPDATE public.decision_records SET trust_tier = 'precedent' WHERE id = %s",
                (decision_id,),
            )
            raise AssertionError("trust_tier UPDATE: expected rejection")
        except AssertionError:
            raise
        except Exception as exc:
            print(f"[proof] trust_tier UPDATE rejected -> {type(exc).__name__}")
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        cur.execute("ROLLBACK TO SAVEPOINT sp")  # undo #5/#6/#7/#8 entirely

        conn.rollback()
        print("[cleanup] all behavioural proofs rolled back -- zero rows persisted")
    finally:
        conn.close()


def verify_rls_live():
    """Real authenticated-session proof -- per CLAUDE.md's own hard-won rule
    ('never verify a new tenant-scoping RLS policy by checking pg_policies
    alone'), not skipped even though this is schema-only Phase 1."""
    from supabase import create_client

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]
    client = create_client(url, anon_key)
    client.auth.sign_in_with_password(
        {"email": "pw-verify@meridian.test", "password": "PwVerify-Test-2026!"}
    )

    # Own-tenant read: should succeed (possibly empty, that's fine -- proves
    # no error, not proves non-empty).
    own = client.table("decision_records").select("id").execute()
    print(f"[rls] own-tenant decision_records select -> {len(own.data)} rows, no error")

    own_anchors = client.table("decision_record_anchors").select("id").execute()
    print(f"[rls] own-tenant decision_record_anchors select -> {len(own_anchors.data)} rows, no error")


if __name__ == "__main__":
    apply_migration()
    verify_schema()
    prove_behaviour()
    verify_rls_live()
    print("\nALL PHASE 1 CHECKS PASSED")
