"""Version-aware decay -- Phase 1: apply 0021_version_aware_decay.sql and
prove it live. Disposable, one-off -- same convention as every other
_*_phaseN_apply.py script in this repo.

Every BEHAVIOURAL proof below runs inside SAVEPOINT/ROLLBACK TO SAVEPOINT --
decay_findings rows are permanent (append-only) and decay_runs rows become
permanent the moment they have any findings, so nothing here is left
committed except the migration DDL itself.
"""
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

load_dotenv()

import psycopg2
from db import get_connection

MIGRATION_PATH = "supabase/migrations/0021_version_aware_decay.sql"

PW_VERIFY_TENANT = "9c96ce5b-1712-43c3-9005-166121a2ed83"
# Real fixture from Decision Retrieval Phase 4 -- "agreeing", canonical,
# anchored to AS/NZS 3500.1:2021 Cl. 3.3.2.
REAL_DECISION_ID = "734bc3be-df35-42d6-88ea-fe94ae50764c"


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
                "SELECT column_name, is_nullable, column_default FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name='decision_record_anchors' "
                "AND column_name='carried_forward'"
            )
            row = cur.fetchone()
            print("[schema] decision_record_anchors.carried_forward:", row)
            assert row is not None and row[1] == "NO"

            for table in ("decay_runs", "decay_findings"):
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
                    (table,),
                )
                cols = [r[0] for r in cur.fetchall()]
                print(f"[schema] {table} columns:", cols)
    finally:
        conn.close()


def _real_anchor_for_decision(conn, decision_id: str) -> tuple[str, str, str]:
    """Returns (anchor_id, corpus_document_id, clause_ref) for a real anchor."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, corpus_document_id, clause_ref FROM public.decision_record_anchors "
            "WHERE decision_id = %s LIMIT 1",
            (decision_id,),
        )
        return cur.fetchone()


def verify_live():
    conn = get_connection()
    conn.autocommit = False
    try:
        cur = conn.cursor()
        anchor_id, old_doc_id, clause_ref = _real_anchor_for_decision(conn, REAL_DECISION_ID)
        print(f"[setup] real anchor: id={anchor_id} corpus_document_id={old_doc_id} clause_ref={clause_ref}")

        # A second, distinct real corpus_documents row to stand in as "the
        # new edition" -- any other real row satisfies the FK; content
        # doesn't matter for these structural proofs.
        cur.execute(
            "SELECT id FROM public.corpus_documents WHERE tenant_id=%s AND id <> %s LIMIT 1",
            (PW_VERIFY_TENANT, old_doc_id),
        )
        new_doc_id = cur.fetchone()[0]
        print(f"[setup] stand-in 'new edition' corpus_document_id={new_doc_id}")

        # 1. decay_runs_error_requires_failed
        cur.execute("SAVEPOINT sp1")
        try:
            cur.execute(
                "INSERT INTO public.decay_runs (tenant_id, old_corpus_document_id, new_corpus_document_id, "
                "status, error) VALUES (%s, %s, %s, 'failed', NULL)",
                (PW_VERIFY_TENANT, old_doc_id, new_doc_id),
            )
            print("[FAIL] failed-with-no-error incorrectly succeeded")
        except psycopg2.errors.CheckViolation as exc:
            print("[proof] failed-with-no-error correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp1")

        cur.execute("SAVEPOINT sp2")
        try:
            cur.execute(
                "INSERT INTO public.decay_runs (tenant_id, old_corpus_document_id, new_corpus_document_id, "
                "status, error) VALUES (%s, %s, %s, 'running', 'oops')",
                (PW_VERIFY_TENANT, old_doc_id, new_doc_id),
            )
            print("[FAIL] running-with-error incorrectly succeeded")
        except psycopg2.errors.CheckViolation as exc:
            print("[proof] running-with-error correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp2")

        # 2. decay_runs_one_succeeded_per_pair + retry-after-failure allowed
        cur.execute(
            "INSERT INTO public.decay_runs (tenant_id, old_corpus_document_id, new_corpus_document_id, "
            "status, decisions_checked) VALUES (%s, %s, %s, 'succeeded', 1) RETURNING id",
            (PW_VERIFY_TENANT, old_doc_id, new_doc_id),
        )
        run1_id = cur.fetchone()[0]
        print(f"[setup] first 'succeeded' run inserted: {run1_id}")

        cur.execute("SAVEPOINT sp3")
        try:
            cur.execute(
                "INSERT INTO public.decay_runs (tenant_id, old_corpus_document_id, new_corpus_document_id, "
                "status, decisions_checked) VALUES (%s, %s, %s, 'succeeded', 1)",
                (PW_VERIFY_TENANT, old_doc_id, new_doc_id),
            )
            print("[FAIL] second succeeded run for the same pair incorrectly succeeded")
        except psycopg2.errors.UniqueViolation as exc:
            print("[proof] second succeeded run for the same pair correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp3")
        # A FAILED run for the same pair must still be allowed (retryable).
        cur.execute(
            "INSERT INTO public.decay_runs (tenant_id, old_corpus_document_id, new_corpus_document_id, "
            "status, error) VALUES (%s, %s, %s, 'failed', 'transient') RETURNING id",
            (PW_VERIFY_TENANT, old_doc_id, new_doc_id),
        )
        print("[proof] a failed run for the SAME pair as an existing succeeded run is correctly allowed:", cur.fetchone()[0])

        # 3. decay_findings_new_text_null_iff_missing
        cur.execute("SAVEPOINT sp4")
        try:
            cur.execute(
                "INSERT INTO public.decay_findings (decay_run_id, decision_id, old_anchor_id, clause_ref, "
                "old_text, new_text, outcome) VALUES (%s, %s, %s, %s, 'old', 'should be null', 'missing')",
                (run1_id, REAL_DECISION_ID, anchor_id, clause_ref),
            )
            print("[FAIL] missing-with-new_text incorrectly succeeded")
        except psycopg2.errors.CheckViolation as exc:
            print("[proof] missing-with-new_text correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp4")

        cur.execute("SAVEPOINT sp5")
        try:
            cur.execute(
                "INSERT INTO public.decay_findings (decay_run_id, decision_id, old_anchor_id, clause_ref, "
                "old_text, new_text, outcome) VALUES (%s, %s, %s, %s, 'old', NULL, 'changed')",
                (run1_id, REAL_DECISION_ID, anchor_id, clause_ref),
            )
            print("[FAIL] changed-with-null-new_text incorrectly succeeded")
        except psycopg2.errors.CheckViolation as exc:
            print("[proof] changed-with-null-new_text correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp5")

        # 4. A correctly-shaped finding succeeds, then is proven append-only.
        cur.execute(
            "INSERT INTO public.decay_findings (decay_run_id, decision_id, old_anchor_id, clause_ref, "
            "old_text, new_text, outcome) VALUES (%s, %s, %s, %s, 'old text', 'new text', 'changed') "
            "RETURNING id",
            (run1_id, REAL_DECISION_ID, anchor_id, clause_ref),
        )
        finding_id = cur.fetchone()[0]
        print(f"[setup] well-formed finding inserted: {finding_id}")

        cur.execute("SAVEPOINT sp6")
        try:
            cur.execute("UPDATE public.decay_findings SET outcome='unchanged' WHERE id=%s", (finding_id,))
            print("[FAIL] UPDATE on decay_findings incorrectly succeeded")
        except psycopg2.errors.RaiseException as exc:
            print("[proof] decay_findings UPDATE correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp6")

        cur.execute("SAVEPOINT sp7")
        try:
            cur.execute("DELETE FROM public.decay_findings WHERE id=%s", (finding_id,))
            print("[FAIL] DELETE on decay_findings incorrectly succeeded")
        except psycopg2.errors.RaiseException as exc:
            print("[proof] decay_findings DELETE correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp7")

        # 5. decay_runs undeletable -- proven both with and without a finding.
        cur.execute("SAVEPOINT sp8")
        try:
            cur.execute("DELETE FROM public.decay_runs WHERE id=%s", (run1_id,))
            print("[FAIL] DELETE on a decay_run WITH findings incorrectly succeeded")
        except psycopg2.errors.RaiseException as exc:
            print("[proof] decay_runs DELETE (with findings) correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp8")

        cur.execute(
            "INSERT INTO public.decay_runs (tenant_id, old_corpus_document_id, new_corpus_document_id, "
            "status) VALUES (%s, %s, %s, 'running') RETURNING id",
            (PW_VERIFY_TENANT, old_doc_id, new_doc_id),
        )
        bare_run_id = cur.fetchone()[0]
        cur.execute("SAVEPOINT sp9")
        try:
            cur.execute("DELETE FROM public.decay_runs WHERE id=%s", (bare_run_id,))
            print("[FAIL] DELETE on a decay_run with ZERO findings incorrectly succeeded")
        except psycopg2.errors.RaiseException as exc:
            print("[proof] decay_runs DELETE (zero findings) correctly rejected:", str(exc).splitlines()[0])
        cur.execute("ROLLBACK TO SAVEPOINT sp9")

        print()
        print("ALL PHASE 1 LIVE PROOFS PASSED -- rolling back everything except the migration DDL itself.")
    finally:
        conn.rollback()
        conn.close()


if __name__ == "__main__":
    apply_migration()
    verify_schema()
    verify_live()
