"""Decision records -- Phase 1: real authenticated-session RLS round-trip.

The previous check (_decision_records_phase1_apply.py's verify_rls_live())
proved "0 rows, no error" for the pw-verify-test session -- but that alone
can't distinguish "correctly tenant-scoped, genuinely zero rows" from "the
app_users subquery is silently empty again" (the exact app_users_self_select
incident CLAUDE.md documents), since either produces zero rows with no error.
This proves the real thing: pw-verify-test's own authenticated session
INSERTs a real decision_record for itself, then reads it back under the same
session. If the tenant-scoping subquery were broken, either the INSERT's
WITH CHECK or the SELECT's USING would fail to find/allow this row.

This commits ONE real, permanent row into the pw-verify-test tenant --
decision_records has no delete path by design (decision_records_undeletable
trigger), and pw-verify-test is this codebase's own established verification
tenant (already carries seeded demo decisions/projects from prior sessions'
own verification work), so this is consistent with how that tenant has
always been used, not a new kind of pollution.
"""
import os

from dotenv import load_dotenv

load_dotenv()

from supabase import create_client
from db import get_connection

PW_VERIFY_TENANT = "9c96ce5b-1712-43c3-9005-166121a2ed83"


def main():
    # A real project row for pw-verify-test, used to satisfy admissibility
    # WITHIN the single decision_records INSERT statement itself.
    #
    # A real, previously-undiscovered finding from this script's first run:
    # each supabase-py .execute() call is its own implicit PostgREST
    # transaction -- a decision_records INSERT followed by a SEPARATE
    # decision_record_anchors INSERT does NOT share one transaction the way
    # two cur.execute() calls on one psycopg2 connection do (which is what
    # _decision_records_phase1_apply.py's service-role proof correctly used).
    # The deferred admissibility constraint trigger fires at the commit of
    # THAT single INSERT statement's own implicit transaction, and correctly
    # rejected a project_id-less, anchor-less decision_records row before any
    # anchor could ever be attached via a second REST call. This is exactly
    # correct behaviour, not a bug -- it's the real backend endpoint's job
    # (Phase 2, one psycopg2 transaction covering both inserts) to satisfy
    # admissibility atomically; a two-separate-REST-calls client can only do
    # it by using project_id, which is what this script does instead now.
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM public.projects WHERE tenant_id = %s LIMIT 1",
                (PW_VERIFY_TENANT,),
            )
            row = cur.fetchone()
            assert row is not None, "expected a real project for pw-verify-test"
            project_id = str(row[0])
    finally:
        conn.close()

    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]
    client = create_client(url, anon_key)
    auth_resp = client.auth.sign_in_with_password(
        {"email": "pw-verify@meridian.test", "password": "PwVerify-Test-2026!"}
    )
    user_id = auth_resp.user.id
    print(f"[auth] signed in as {user_id}")

    # INSERT via the real session -- exercises decision_records_author_insert
    # (tenant + author_id = auth.uid()).
    insert_resp = (
        client.table("decision_records")
        .insert(
            {
                "tenant_id": PW_VERIFY_TENANT,
                "project_id": project_id,
                "question": "RLS live-verification round-trip (Phase 1) -- safe to ignore.",
                "decision": "n/a -- schema verification artifact",
                "rationale": "Created by _decision_records_phase1_rls_roundtrip.py to prove "
                "the tenant-scoping RLS subquery resolves for a real authenticated session, "
                "not just service-role. decision_records has no delete path by design.",
                "author_id": user_id,
                "source_kind": "manual",
            }
        )
        .execute()
    )
    decision_id = insert_resp.data[0]["id"]
    print(f"[insert] created decision_records.id={decision_id} via real session (project_id-admissible)")

    # Read it back under the SAME real session.
    read_back = (
        client.table("decision_records").select("id,question").eq("id", decision_id).execute()
    )
    assert len(read_back.data) == 1, f"expected the inserted row to read back, got {read_back.data}"
    print(f"[select] read back own row under real session: {read_back.data[0]}")

    # Now separately prove the anchors table's own RLS INSERT/SELECT
    # (decision_record_anchors_author_insert / _tenant_select) work for a
    # real session too, against the now-committed, admissible decision row.
    corpus_doc_id = None
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM public.corpus_documents WHERE tenant_id = %s LIMIT 1",
                (PW_VERIFY_TENANT,),
            )
            row = cur.fetchone()
            corpus_doc_id = str(row[0]) if row else None
    finally:
        conn.close()

    if corpus_doc_id:
        client.table("decision_record_anchors").insert(
            {
                "decision_id": decision_id,
                "corpus_document_id": corpus_doc_id,
                "clause_ref": "verification-only",
                "standard_version": "n/a",
            }
        ).execute()
        anchors_back = (
            client.table("decision_record_anchors")
            .select("id,clause_ref")
            .eq("decision_id", decision_id)
            .execute()
        )
        assert len(anchors_back.data) == 1
        print(f"[select] anchor insert+read-back under real session: {anchors_back.data[0]}")

    print("\nRLS ROUND-TRIP PASSED -- tenant-scoping subquery genuinely resolves for a real session")


if __name__ == "__main__":
    main()
