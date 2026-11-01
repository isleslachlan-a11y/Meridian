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

Document intake source-type tagging (0014_document_submissions_source_type.sql)
adds a second, independent derived-value rule of the same shape: a
submission's trust tier is ALWAYS computed live from source_type via
SOURCE_TYPE_TIER_MAP/resolve_tier() below -- there is no stored trust_tier/
origin_marker column on this table, by design (see that migration's own
header for why a stored copy would be a pure drift risk with no benefit).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import psycopg2.errors
import psycopg2.extras

from corpus import get_corpus
from db import get_connection

_PRE_CORPUS_STATES = ("submitted", "received", "rejected")

_SELECT_COLUMNS = """
    id::text, tenant_id::text, uploader_user_id::text, original_filename,
    storage_key, content_hash, declared_standard, source_type, project_id::text,
    submitted_at::text, state, corpus_id, corpus_document_id, rejection_reason
"""

# ── Source type -> tier mapping (Document intake source-type tagging) ─────
#
# THE single source of truth for every derived value a source_type implies.
# origin_marker reuses knowledge_cards.source_origin's exact vocabulary
# ('licensed_corpus' / 'tenant_authored') deliberately, not a parallel one --
# per this prompt's own "derived at intake, stored at promotion" rule, this
# is the value that becomes knowledge_cards.source_origin verbatim if/when a
# tenant-axis submission is later promoted into a card. There is NO stored
# trust_tier/origin_marker column on document_submissions -- resolve_tier()
# below is the only place either value is ever computed, always live from
# source_type, never cached or persisted on the row (see
# 0014_document_submissions_source_type.sql's own header for why).
@dataclass(frozen=True)
class SourceTypeSpec:
    trust_tier: str
    origin_marker: str
    axis: str  # "corpus" | "tenant"
    requires_project: bool
    requires_declared_standard: bool
    supported: bool = True


SOURCE_TYPE_TIER_MAP: dict[str, SourceTypeSpec] = {
    "licensed_standard": SourceTypeSpec(
        trust_tier="normative", origin_marker="licensed_corpus", axis="corpus",
        requires_project=False, requires_declared_standard=True,
    ),
    # client_requirement is a genuinely new tier -- not yet a legal value
    # anywhere else in this codebase (no table's CHECK constraint mentions
    # it), since nothing can be stored under it until
    # prompt-client-requirement-tier.md lands. supported=False is what
    # actually blocks it at the API (Phase 2) -- this entry exists so the
    # domain is fully documented in one place, not so it can be used today.
    "client_guideline": SourceTypeSpec(
        trust_tier="client_requirement", origin_marker="licensed_corpus", axis="corpus",
        requires_project=False, requires_declared_standard=False, supported=False,
    ),
    "design_guide": SourceTypeSpec(
        trust_tier="firm_precedent", origin_marker="tenant_authored", axis="tenant",
        requires_project=False, requires_declared_standard=False,
    ),
    "standard_detail": SourceTypeSpec(
        trust_tier="firm_precedent", origin_marker="tenant_authored", axis="tenant",
        requires_project=False, requires_declared_standard=False,
    ),
    "project_report": SourceTypeSpec(
        trust_tier="firm_precedent", origin_marker="tenant_authored", axis="tenant",
        requires_project=True, requires_declared_standard=False,
    ),
    "rfi_response": SourceTypeSpec(
        trust_tier="firm_precedent", origin_marker="tenant_authored", axis="tenant",
        requires_project=True, requires_declared_standard=False,
    ),
    "correspondence": SourceTypeSpec(
        trust_tier="firm_precedent", origin_marker="tenant_authored", axis="tenant",
        requires_project=True, requires_declared_standard=False,
    ),
}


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


class UnrecognisedSourceTypeError(Exception):
    """source_type is not one of SOURCE_TYPE_TIER_MAP's keys -- distinct
    from SourceTypeNotYetSupportedError below: this is "not a real value,"
    that one is "a real value we can't serve yet." """


class SourceTypeNotYetSupportedError(Exception):
    """source_type is a recognised, legal value, but its handling path has
    not landed yet (client_guideline, pending prompt-client-requirement-
    tier.md). Carries source_type so the router can build the named
    source_type_not_yet_supported error without re-deriving it."""

    def __init__(self, source_type: str):
        self.source_type = source_type
        super().__init__(f"source_type {source_type!r} is not yet supported.")


class SubmissionValidationError(Exception):
    """A submission's fields fail the source_type-driven validation rules
    (declared_standard/project_id conditionality, client-supplied tier
    fields) -- distinct from UnrecognisedSourceTypeError/
    SourceTypeNotYetSupportedError, which cover source_type itself."""


def validate_submission_fields(
    source_type: str,
    declared_standard: str | None,
    project_id: str | None,
    trust_tier: str | None,
    origin_marker: str | None,
) -> SourceTypeSpec:
    """Pure validation -- no I/O, no DB connection, no project-ownership
    check (that needs a real tenant lookup and stays in the router). Pulled
    out of routers/document_intake.py's create_submission_route() into a
    plain function specifically so every rule here is unit-testable without
    an HTTP request or a live Postgres connection -- see
    tests/test_document_intake_source_type.py.

    Returns the resolved SourceTypeSpec on success. Raises
    UnrecognisedSourceTypeError / SourceTypeNotYetSupportedError (both via
    resolve_tier()) or SubmissionValidationError otherwise -- never returns
    a spec alongside a validation failure.
    """
    if trust_tier is not None or origin_marker is not None:
        raise SubmissionValidationError(
            "trust_tier/origin_marker cannot be supplied by the client -- the tier is "
            "always derived from source_type. Omit these fields entirely."
        )

    spec = resolve_tier(source_type)

    if spec.requires_declared_standard:
        if not declared_standard or not declared_standard.strip():
            raise SubmissionValidationError(
                f"declared_standard is required for source_type {source_type!r}."
            )
    elif declared_standard is not None and declared_standard.strip():
        raise SubmissionValidationError(
            f"declared_standard must not be supplied for source_type {source_type!r}."
        )

    if spec.requires_project:
        if not project_id or not project_id.strip():
            raise SubmissionValidationError(
                f"project_id is required for source_type {source_type!r}."
            )
    elif project_id is not None and project_id.strip():
        raise SubmissionValidationError(
            f"project_id must not be supplied for source_type {source_type!r}."
        )

    return spec


def resolve_tier(source_type: str) -> SourceTypeSpec:
    """THE single place a submission's trust tier is ever computed -- always
    derived live from source_type via SOURCE_TYPE_TIER_MAP, never read from
    a stored column (there is none). This is also the single gate for BOTH
    failure modes a source_type can hit: an unrecognised value (not in the
    closed set at all) and a recognised-but-not-yet-supported one
    (client_guideline). Routing both through this one function, rather than
    letting the router re-derive either check separately, is what makes
    "the mapping is the only way a tier is ever assigned" literally true --
    no second copy of either rule exists anywhere.

    Raises UnrecognisedSourceTypeError or SourceTypeNotYetSupportedError;
    never returns a spec for either failure case."""
    spec = SOURCE_TYPE_TIER_MAP.get(source_type)
    if spec is None:
        raise UnrecognisedSourceTypeError(
            f"source_type {source_type!r} is not recognised. Valid: {sorted(SOURCE_TYPE_TIER_MAP)}."
        )
    if not spec.supported:
        raise SourceTypeNotYetSupportedError(source_type)
    return spec


def compute_content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def create_submission(
    submission_id: str,
    tenant_id: str,
    uploader_user_id: str,
    original_filename: str,
    storage_key: str,
    content_hash: str,
    source_type: str,
    declared_standard: str | None = None,
    project_id: str | None = None,
) -> dict:
    """INSERT a new submission, state='submitted' (the column default).

    submission_id is caller-generated (uuid4, not the column's own
    gen_random_uuid() default) -- the router needs the id BEFORE this call,
    to build storage_key (the file is uploaded to Storage first, and its
    path embeds the submission id, so the two must share one id rather than
    the DB minting its own after the fact).

    source_type/declared_standard/project_id are NOT validated here -- the
    router validates them (for a clear 422 message) before ever calling
    this function; 0014's own CHECK constraints are the actual authority
    either way, same "app validation is a courtesy" convention as
    projects_store.py. This function is a thin INSERT, nothing more.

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
                         storage_key, content_hash, declared_standard, source_type, project_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING {_SELECT_COLUMNS}
                    """,
                    (submission_id, tenant_id, uploader_user_id, original_filename,
                     storage_key, content_hash, declared_standard, source_type, project_id),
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
