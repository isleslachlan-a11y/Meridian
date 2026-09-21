"""Tenant Document Intake Queue -- data model and storage for
public.document_submissions (0009_document_submissions.sql,
0010_document_submissions_corpus_id.sql).

Connection construction lives in db.py (the single Postgres connection
factory), same as every other Postgres-backed store.

No-parallel-status-authority invariant (this feature's own core rule,
restated here because every read path in this module must honour it):
`state` on the row is the pre-corpus record only (submitted/received/
rejected) -- once corpus_id/corpus_document_id are set, the CALLER-FACING
state must be resolved live through corpus.get_corpus(), never read from
the `state` column. resolve_submission_state() below is the ONE place that
resolution happens; nothing else in this module or its router may
short-circuit it by reading `state` directly once a link exists.
"""

from __future__ import annotations

import hashlib

import psycopg2.errors
import psycopg2.extras

from corpus import get_corpus
from db import get_connection

_PRE_CORPUS_STATES = ("submitted", "received", "rejected")

_SELECT_COLUMNS = """
    id::text, tenant_id::text, uploader_user_id::text, original_filename,
    storage_key, content_hash, declared_standard, submitted_at::text,
    state, corpus_id, corpus_document_id, rejection_reason
"""


class DuplicateSubmissionError(Exception):
    """A submission with this content_hash already exists for this tenant."""


class SubmissionNotFoundError(Exception):
    """No submission row matches the given id (and tenant scope, if applied)."""


class InvalidStateTransitionError(Exception):
    """The requested state change is not a valid pre-corpus transition."""


class AmbiguousCorpusLinkError(Exception):
    """A submission is linked to a corpus_id with no resolvable manifest --
    the "fail loud, never fall back to a locally stored status string" case
    from this feature's own invariant."""


def compute_content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def create_submission(
    submission_id: str,
    tenant_id: str,
    uploader_user_id: str,
    original_filename: str,
    storage_key: str,
    content_hash: str,
    declared_standard: str,
) -> dict:
    """INSERT a new submission, state='submitted' (the column default).

    submission_id is caller-generated (uuid4, not the column's own
    gen_random_uuid() default) -- the router needs the id BEFORE this call,
    to build storage_key (the file is uploaded to Storage first, and its
    path embeds the submission id, so the two must share one id rather than
    the DB minting its own after the fact).

    Raises DuplicateSubmissionError on a repeat content_hash within the same
    tenant -- this is document_submissions_tenant_hash_unique (0009) doing
    the actual, race-safe rejection; this function only translates the
    resulting UniqueViolation into a typed exception the router can turn
    into a clear 409, it does not pre-check for the duplicate itself.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            try:
                cur.execute(
                    f"""
                    INSERT INTO public.document_submissions
                        (id, tenant_id, uploader_user_id, original_filename,
                         storage_key, content_hash, declared_standard)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING {_SELECT_COLUMNS}
                    """,
                    (submission_id, tenant_id, uploader_user_id, original_filename,
                     storage_key, content_hash, declared_standard),
                )
            except psycopg2.errors.UniqueViolation:
                conn.rollback()
                raise DuplicateSubmissionError(
                    f"A submission with this file's content already exists for this tenant "
                    f"(content_hash={content_hash!r})."
                ) from None
            row = dict(cur.fetchone())
        conn.commit()
        return row
    finally:
        conn.close()


def list_submissions(tenant_id: str) -> list[dict]:
    """Tenant-scoped list, newest first -- matches
    document_submissions_tenant_submitted_idx."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                  FROM public.document_submissions
                 WHERE tenant_id = %s
                 ORDER BY submitted_at DESC
                """,
                (tenant_id,),
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_submission(submission_id: str, tenant_id: str) -> dict:
    """Tenant-scoped single fetch -- for the regular tenant-facing GET one.
    Raises SubmissionNotFoundError both when the id doesn't exist at all AND
    when it exists but belongs to a different tenant -- a caller must never
    be able to distinguish "not found" from "not yours" via this error."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_SELECT_COLUMNS} FROM public.document_submissions WHERE id = %s AND tenant_id = %s",
                (submission_id, tenant_id),
            )
            row = cur.fetchone()
            if row is None:
                raise SubmissionNotFoundError(submission_id)
            return dict(row)
    finally:
        conn.close()


def transition_state(submission_id: str, new_state: str) -> dict:
    """Platform-staff pre-corpus state transition. 'rejected' is refused
    here -- reject_submission() is the only path to that state, since it
    inherently requires a reason (document_submissions_rejection_reason_iff_rejected)
    and combining both concerns into one generic endpoint would mean this
    function's caller has to remember to also supply a reason only for that
    one target value. Keeping them as two distinct actions (matching this
    feature's own spec: "transition a pre-corpus state" vs. "set a rejection
    reason" are listed separately) makes the reason requirement impossible
    to forget rather than conditionally required.
    """
    if new_state not in _PRE_CORPUS_STATES:
        raise InvalidStateTransitionError(
            f"{new_state!r} is not a valid state. Valid: {_PRE_CORPUS_STATES}."
        )
    if new_state == "rejected":
        raise InvalidStateTransitionError(
            "Use the reject endpoint (which requires a rejection_reason) to set state='rejected'."
        )

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                UPDATE public.document_submissions
                   SET state = %s
                 WHERE id = %s
                RETURNING {_SELECT_COLUMNS}
                """,
                (new_state, submission_id),
            )
            row = cur.fetchone()
            if row is None:
                raise SubmissionNotFoundError(submission_id)
        conn.commit()
        return dict(row)
    finally:
        conn.close()


def reject_submission(submission_id: str, rejection_reason: str) -> dict:
    """Sets state='rejected' + rejection_reason together, atomically -- the
    only path to the rejected state. Refuses (app-layer, with a clear
    message) a submission that is already linked to a corpus document --
    the DB CHECK (document_submissions_no_link_if_rejected /
    document_submissions_no_corpus_id_if_rejected) would reject the UPDATE
    either way, but a plain application error here is a better message than
    a raw CheckViolation reaching the client.
    """
    reason = rejection_reason.strip()
    if not reason:
        raise InvalidStateTransitionError("rejection_reason must be non-empty.")

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT corpus_document_id FROM public.document_submissions WHERE id = %s",
                (submission_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise SubmissionNotFoundError(submission_id)
            if existing["corpus_document_id"] is not None:
                raise InvalidStateTransitionError(
                    "This submission is already linked to a corpus document and cannot be rejected."
                )

            cur.execute(
                f"""
                UPDATE public.document_submissions
                   SET state = 'rejected', rejection_reason = %s
                 WHERE id = %s
                RETURNING {_SELECT_COLUMNS}
                """,
                (reason, submission_id),
            )
            row = cur.fetchone()
        conn.commit()
        return dict(row)
    finally:
        conn.close()


def link_corpus_document(submission_id: str, corpus_id: str, corpus_document_id: str) -> dict:
    """Attach a corpus document reference. Refuses (app-layer) a rejected
    submission -- mirrors reject_submission()'s own refusal in the other
    direction; the DB CHECK is the backstop either way, never the only
    guard. Does NOT validate corpus_document_id against the corpus itself
    (no complete document registry exists to validate against -- see the
    Phase 0 report); does NOT change `state` -- linkage is represented by
    corpus_id/corpus_document_id being non-null, not by a state value (see
    this module's own docstring).
    """
    cid = corpus_id.strip()
    doc_id = corpus_document_id.strip()
    if not cid or not doc_id:
        raise InvalidStateTransitionError("corpus_id and corpus_document_id must both be non-empty.")

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT state FROM public.document_submissions WHERE id = %s",
                (submission_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise SubmissionNotFoundError(submission_id)
            if existing["state"] == "rejected":
                raise InvalidStateTransitionError("A rejected submission cannot be linked to a corpus document.")

            cur.execute(
                f"""
                UPDATE public.document_submissions
                   SET corpus_id = %s, corpus_document_id = %s
                 WHERE id = %s
                RETURNING {_SELECT_COLUMNS}
                """,
                (cid, doc_id, submission_id),
            )
            row = cur.fetchone()
        conn.commit()
        return dict(row)
    finally:
        conn.close()


def resolve_submission_state(row: dict) -> dict:
    """The ONE place a submission's caller-facing state is computed --
    every read path (list/get, both tenant-scoped and platform-staff) must
    call this rather than reading row['state'] directly.

    No linkage (corpus_id/corpus_document_id both NULL): resolved_state is
    the stored pre-corpus `state` value, resolved_via='submission_record'.

    Linked: resolved_state is read LIVE from corpus.get_corpus(corpus_id)
    every call -- never cached, never copied onto the row. If corpus_id
    does not resolve to a real manifest (AmbiguousCorpusLinkError), this
    raises rather than falling back to the stored `state` column -- the
    explicit "fail loud, do not fall back to a locally stored status
    string" invariant.

    Known, accepted limitation (see the Phase 0/1 reports): corpus_gate has
    no per-document status -- only per-corpus. resolved_state for a linked
    submission therefore reports the status of the WHOLE corpus
    (corpus_id), not something specific to corpus_document_id.
    """
    if row["corpus_id"] is None and row["corpus_document_id"] is None:
        return {
            "resolved_state": row["state"],
            "resolved_via": "submission_record",
            "corpus_status": None,
        }

    try:
        manifest = get_corpus(row["corpus_id"])
    except KeyError as exc:
        raise AmbiguousCorpusLinkError(
            f"Submission {row['id']} is linked to corpus_id={row['corpus_id']!r} "
            f"(corpus_document_id={row['corpus_document_id']!r}), but no corpus manifest "
            f"exists for that corpus_id. Cannot resolve status."
        ) from exc

    return {
        "resolved_state": manifest.status.value,
        "resolved_via": "corpus_gate",
        "corpus_status": manifest.status.value,
    }
