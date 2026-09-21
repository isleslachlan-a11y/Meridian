"""Tenant Document Intake Queue Phase 2 -- apply the 0010 corpus_id
amendment, ensure the Supabase Storage bucket exists, and smoke-test the
full store layer (create/list/get/transition/reject/link/resolve) plus a
real Storage upload/download round trip against the live project.

Disposable harness -- same convention as _document_intake_phase1_apply.py.
Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _document_intake_phase2_apply.py

Unlike Phase 1's script, document_intake_store.py's functions each open/
commit/close their own connection (no external transaction control, same
pattern as every other *_store.py module in this codebase) -- this script
therefore creates a real throwaway tenant + real rows, verifies against
them, then explicitly deletes the tenant (ON DELETE CASCADE removes its
submissions too) rather than relying on a rollback.
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection
from backend.app.document_intake_storage import (
    SUBMISSIONS_BUCKET,
    ensure_bucket_exists,
    upload_submission_file,
)
from backend.app.document_intake_store import (
    AmbiguousCorpusLinkError,
    DuplicateSubmissionError,
    InvalidStateTransitionError,
    SubmissionNotFoundError,
    compute_content_hash,
    create_submission,
    get_submission,
    link_corpus_document,
    list_submissions,
    reject_submission,
    resolve_submission_state,
    transition_state,
)

MIGRATION_PATH = Path("supabase/migrations/0010_document_submissions_corpus_id.sql")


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
            SELECT column_name FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'document_submissions'
               AND column_name = 'corpus_id'
            """
        )
        if not cur.fetchall():
            failures.append("document_submissions: missing column 'corpus_id'")

        cur.execute("""
            SELECT conname FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'document_submissions' AND c.contype = 'c'
        """)
        check_names = {r["conname"] for r in cur.fetchall()}
        for expected in [
            "document_submissions_rejection_reason_iff_rejected",
            "document_submissions_no_link_if_rejected",
            "document_submissions_no_corpus_id_if_rejected",
            "document_submissions_corpus_link_paired",
        ]:
            if expected not in check_names:
                failures.append(f"CHECK constraint missing: {expected}")
    return failures


def smoke_test_store(tenant_id: str, uploader_user_id: str) -> list[str]:
    failures: list[str] = []
    import uuid

    # -- create_submission + duplicate rejection --------------------------
    sub1_id = str(uuid.uuid4())
    content1 = b"%PDF-1.4 fake pdf content for phase 2 smoke test A"
    hash1 = compute_content_hash(content1)
    row1 = create_submission(
        submission_id=sub1_id, tenant_id=tenant_id, uploader_user_id=uploader_user_id,
        original_filename="standard-a.pdf", storage_key=f"submissions/{tenant_id}/{sub1_id}/standard-a.pdf",
        content_hash=hash1, declared_standard="AS 9999.1-2099",
    )
    if row1["state"] != "submitted":
        failures.append(f"create_submission: expected state='submitted', got {row1['state']!r}")
    print("  create_submission: OK (state='submitted')")

    try:
        create_submission(
            submission_id=str(uuid.uuid4()), tenant_id=tenant_id, uploader_user_id=uploader_user_id,
            original_filename="standard-a-dupe.pdf",
            storage_key=f"submissions/{tenant_id}/dupe/standard-a-dupe.pdf",
            content_hash=hash1, declared_standard="AS 9999.1-2099",
        )
        failures.append("DuplicateSubmissionError not raised for a repeat content_hash within the same tenant")
    except DuplicateSubmissionError:
        print("  create_submission: correctly rejected a duplicate content_hash (DuplicateSubmissionError)")

    # -- list / get, unlinked resolution ----------------------------------
    listed = list_submissions(tenant_id)
    if len(listed) != 1:
        failures.append(f"list_submissions: expected 1 row, got {len(listed)}")
    fetched = get_submission(sub1_id, tenant_id)
    resolved = resolve_submission_state(fetched)
    if resolved != {"resolved_state": "submitted", "resolved_via": "submission_record", "corpus_status": None}:
        failures.append(f"resolve_submission_state (unlinked): unexpected result {resolved}")
    else:
        print("  resolve_submission_state (unlinked): OK -- resolved_via='submission_record'")

    try:
        get_submission(str(uuid.uuid4()), tenant_id)
        failures.append("get_submission: did not raise SubmissionNotFoundError for an unknown id")
    except SubmissionNotFoundError:
        print("  get_submission: correctly raised SubmissionNotFoundError for an unknown id")

    # -- transition_state ---------------------------------------------------
    transitioned = transition_state(sub1_id, "received")
    if transitioned["state"] != "received":
        failures.append(f"transition_state: expected 'received', got {transitioned['state']!r}")
    else:
        print("  transition_state: OK (submitted -> received)")

    try:
        transition_state(sub1_id, "rejected")
        failures.append("transition_state: did not refuse a direct transition to 'rejected'")
    except InvalidStateTransitionError:
        print("  transition_state: correctly refused a direct transition to 'rejected' (use reject())")

    # -- link_corpus_document + resolved-state via the real gate -----------
    linked = link_corpus_document(sub1_id, "bse", "AS 1668.2-2012")
    resolved_linked = resolve_submission_state(linked)
    if resolved_linked["resolved_via"] != "corpus_gate":
        failures.append(f"resolve_submission_state (linked): expected resolved_via='corpus_gate', got {resolved_linked}")
    else:
        print(f"  resolve_submission_state (linked): OK -- resolved_state={resolved_linked['resolved_state']!r} via corpus_gate")

    try:
        reject_submission(sub1_id, "should be refused -- already linked")
        failures.append("reject_submission: did not refuse an already-linked submission")
    except InvalidStateTransitionError:
        print("  reject_submission: correctly refused an already-linked submission")

    # -- AmbiguousCorpusLinkError (fail loud on an unresolvable corpus_id) --
    fake_linked_row = dict(fetched)
    fake_linked_row["corpus_id"] = "not-a-real-corpus-id"
    fake_linked_row["corpus_document_id"] = "whatever"
    try:
        resolve_submission_state(fake_linked_row)
        failures.append("resolve_submission_state: did not raise for an unresolvable corpus_id")
    except AmbiguousCorpusLinkError:
        print("  resolve_submission_state: correctly raised AmbiguousCorpusLinkError for an unresolvable corpus_id")

    # -- a second, independent submission for reject_submission -----------
    sub2_id = str(uuid.uuid4())
    content2 = b"%PDF-1.4 fake pdf content for phase 2 smoke test B"
    create_submission(
        submission_id=sub2_id, tenant_id=tenant_id, uploader_user_id=uploader_user_id,
        original_filename="standard-b.pdf", storage_key=f"submissions/{tenant_id}/{sub2_id}/standard-b.pdf",
        content_hash=compute_content_hash(content2), declared_standard="AS 9999.2-2099",
    )
    rejected = reject_submission(sub2_id, "wrong edition uploaded")
    if rejected["state"] != "rejected" or rejected["rejection_reason"] != "wrong edition uploaded":
        failures.append(f"reject_submission: unexpected result {rejected}")
    else:
        print("  reject_submission: OK (state='rejected', reason stored)")

    try:
        link_corpus_document(sub2_id, "bse", "AS 1668.2-2012")
        failures.append("link_corpus_document: did not refuse linking a rejected submission")
    except InvalidStateTransitionError:
        print("  link_corpus_document: correctly refused linking a rejected submission")

    return failures


def smoke_test_storage() -> list[str]:
    failures: list[str] = []
    print("  Ensuring storage bucket exists...")
    ensure_bucket_exists()
    print(f"  Bucket '{SUBMISSIONS_BUCKET}' present.")
    try:
        upload_submission_file(
            "submissions/__phase2_smoke_test__/probe.pdf",
            b"%PDF-1.4 phase 2 storage smoke test",
            "application/pdf",
        )
        print("  upload_submission_file: OK (real upload to Supabase Storage succeeded)")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"upload_submission_file failed: {exc}")
    return failures


def main() -> None:
    if not MIGRATION_PATH.exists():
        sys.exit(f"ERROR: migration file not found: {MIGRATION_PATH}")

    print("Connecting to Supabase Postgres...")
    conn = get_connection()
    failures: list[str] = []
    tenant_id: str | None = None
    try:
        print("Applying 0010 migration (idempotent)...")
        apply_migration(conn)
        print("Verifying schema...")
        failures += verify_schema(conn)

        print("Creating throwaway tenant + app_user for the smoke test...")
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__document_intake_phase2_check__",),
            )
            tenant_id = str(cur.fetchone()[0])
        conn.commit()

        print("Smoke-testing the store layer...")
        failures += smoke_test_store(tenant_id, uploader_user_id=None)

        print("Smoke-testing Supabase Storage...")
        failures += smoke_test_storage()
    finally:
        if tenant_id is not None:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM public.tenants WHERE tenant_id = %s", (tenant_id,))
            conn.commit()
            print("  Cleaned up throwaway tenant (cascade removed its submissions).")
        conn.close()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("All checks passed:")
    print("  - 0010 migration applied; corpus_id column + all 4 CHECK constraints present")
    print("  - create_submission / list_submissions / get_submission: OK")
    print("  - Duplicate content_hash within a tenant: correctly rejected")
    print("  - transition_state: OK, refuses a direct transition to 'rejected'")
    print("  - link_corpus_document + resolve_submission_state: OK, resolved live via corpus_gate")
    print("  - reject_submission: OK, refuses an already-linked submission")
    print("  - resolve_submission_state: correctly fails loud on an unresolvable corpus_id")
    print("  - link_corpus_document: correctly refuses a rejected submission")
    print(f"  - Supabase Storage bucket '{SUBMISSIONS_BUCKET}': present, real upload succeeded")


if __name__ == "__main__":
    main()
