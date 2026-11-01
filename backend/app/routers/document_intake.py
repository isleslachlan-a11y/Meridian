"""Tenant Document Intake Queue -- POST/GET /document-submissions (tenant-
facing) and the platform-staff transition/link/reject endpoints.

Auth model, all via the existing get_request_context() dependency (no new
auth path):
  - GET (list, one): any authenticated member of the caller's own tenant.
    Matches document_submissions_tenant_select's own RLS policy scope --
    this endpoint enforces the identical rule at the application layer,
    which is the layer that actually gates today's requests (see
    0009_document_submissions.sql's RLS section for why the DB policies are
    currently defense-in-depth only, not load-bearing against this
    service-role connection).
  - POST (create): additionally requires ctx.role == "admin" -- 403
    otherwise. Mirrors document_submissions_tenant_admin_insert's RLS scope.
  - Platform-staff endpoints (transition/reject/link): require
    ctx.is_platform_staff -- 403 otherwise. Cross-tenant: these read/write
    via the store's plain-id UPDATE functions, never scoped to ctx.tenant_id,
    since a platform-staff caller is not acting as a member of any one
    tenant. No platform-staff LIST/GET endpoint exists here -- out of this
    prompt's explicit scope ("no platform-staff frontend; staff act through
    the API for now" implies acting on a known submission_id, not
    discovering one via this API). Staff need an external means (e.g. a
    direct DB query) to find which submission_id to act on today.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from backend.app.context import RequestContext, get_request_context
from backend.app.document_intake_storage import build_storage_key, upload_submission_file
from backend.app.document_intake_store import (
    AmbiguousCorpusLinkError,
    DuplicateSubmissionError,
    InvalidStateTransitionError,
    SourceTypeNotYetSupportedError,
    SubmissionNotFoundError,
    SubmissionValidationError,
    UnrecognisedSourceTypeError,
    compute_content_hash,
    create_submission,
    get_submission,
    link_corpus_document,
    list_submissions,
    reject_submission,
    resolve_submission_state,
    resolve_tier,
    transition_state,
    validate_submission_fields,
)
from backend.app.projects_store import get_project
from pydantic import BaseModel

router = APIRouter(tags=["document-intake"])

# PDF only -- the only format the rest of this codebase's pipeline
# (rag/pdf_utils.py, every document-specific parser) ever consumes. A
# non-PDF submission would be dead weight in the queue regardless of what
# platform staff eventually do with it.
_ALLOWED_CONTENT_TYPES = {"application/pdf"}
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB -- comfortable headroom for
# a large multi-part standard; adjust here if a real submission exceeds it.


def _require_tenant_admin(ctx: RequestContext) -> None:
    if ctx.role != "admin":
        raise HTTPException(status_code=403, detail="Tenant admin role required.")


def _require_platform_staff(ctx: RequestContext) -> None:
    if not ctx.is_platform_staff:
        raise HTTPException(status_code=403, detail="Platform staff access required.")


def _to_response(row: dict) -> dict:
    """Merge the stored row with its resolved, caller-facing state AND its
    resolved trust tier. The frontend must display resolved_state (not the
    raw `state` column) and resolved_trust_tier/resolved_origin_marker/
    resolved_axis (there is no stored tier column to display instead) --
    see resolve_submission_state()'s and resolve_tier()'s own docstrings
    for the two independent no-stored-derived-value invariants this
    implements.
    """
    try:
        resolved = resolve_submission_state(row)
    except AmbiguousCorpusLinkError as exc:
        # Fail loud, per this feature's own invariant -- never silently
        # degrade to the stored `state` column when the linkage target
        # can't be resolved.
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    # resolve_tier() raises UnrecognisedSourceTypeError/SourceTypeNotYetSupportedError
    # on a bad value, but source_type is NOT NULL + CHECK-constrained (0014)
    # and immutable after insert, and the API rejects client_guideline
    # before a row is ever created -- a row that made it into the table can
    # never carry a value either exception would fire for. No try/except
    # here for the same reason _to_response() doesn't guard against a row
    # with an impossible `state`.
    spec = resolve_tier(row["source_type"])
    tier = {
        "resolved_trust_tier": spec.trust_tier,
        "resolved_origin_marker": spec.origin_marker,
        "resolved_axis": spec.axis,
    }
    return {**row, **resolved, **tier}


class RejectRequest(BaseModel):
    rejection_reason: str


class TransitionRequest(BaseModel):
    state: str


class LinkRequest(BaseModel):
    corpus_id: str
    corpus_document_id: str


@router.post("/document-submissions", status_code=201)
async def create_submission_route(
    file: UploadFile = File(...),
    source_type: str = Form(...),
    declared_standard: str | None = Form(None),
    project_id: str | None = Form(None),
    # Accepted ONLY so their presence can be explicitly rejected below --
    # there is no trust_tier/origin_marker column, and a client-supplied
    # value must be a loud 422, never a silently-ignored extra form field
    # (which is what FastAPI would otherwise do with an undeclared field).
    trust_tier: str | None = Form(None),
    origin_marker: str | None = Form(None),
    ctx: RequestContext = Depends(get_request_context),
) -> dict:
    _require_tenant_admin(ctx)

    # All pure, I/O-free validation lives in validate_submission_fields()
    # (document_intake_store.py) -- unit-tested directly there, not
    # re-derived here. Same "fail loud before touching storage/DB" ordering
    # routers/query.py's project_id ownership check already established.
    try:
        spec = validate_submission_fields(
            source_type, declared_standard, project_id, trust_tier, origin_marker
        )
    except UnrecognisedSourceTypeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SourceTypeNotYetSupportedError as exc:
        raise HTTPException(
            status_code=422,
            detail={"error": "source_type_not_yet_supported", "message": str(exc)},
        ) from exc
    except SubmissionValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Normalisation + the one check validate_submission_fields() can't do
    # itself (a real tenant-ownership lookup needs a DB connection) stay
    # here, in the router.
    declared_standard = declared_standard.strip() if spec.requires_declared_standard else None
    if spec.requires_project:
        project_id = project_id.strip()  # type: ignore[union-attr]  -- non-None, enforced above
        project = get_project(project_id)
        if project is None or project.get("tenant_id") != ctx.tenant_id:
            raise HTTPException(status_code=404, detail="project not found")
    else:
        project_id = None

    if file.content_type not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported content type {file.content_type!r}. Allowed: {sorted(_ALLOWED_CONTENT_TYPES)}.",
        )

    content = await file.read()
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=422,
            detail=f"File exceeds the {_MAX_UPLOAD_BYTES // (1024 * 1024)}MB upload limit.",
        )
    if not content:
        raise HTTPException(status_code=422, detail="Uploaded file is empty.")

    content_hash = compute_content_hash(content)

    # Duplicate-hash rejection is the DB UNIQUE constraint's job (race-safe);
    # this function does not pre-check. Storage key is derived before the
    # DB insert since it needs a submission id -- generated client-side
    # (not the DB's gen_random_uuid()) so the same id is used for both the
    # storage path and the row, in one deterministic step, rather than a
    # two-phase "insert, then rename the object" sequence.
    submission_id = str(uuid.uuid4())
    storage_key = build_storage_key(ctx.tenant_id, submission_id, file.filename or "upload.pdf")

    try:
        upload_submission_file(storage_key, content, file.content_type)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"File storage upload failed: {exc}") from exc

    try:
        row = create_submission(
            submission_id=submission_id,
            tenant_id=ctx.tenant_id,
            uploader_user_id=ctx.user_id,
            original_filename=file.filename or "upload.pdf",
            storage_key=storage_key,
            content_hash=content_hash,
            source_type=source_type,
            declared_standard=declared_standard,
            project_id=project_id,
        )
    except DuplicateSubmissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return _to_response(row)


@router.get("/document-submissions")
def list_submissions_route(ctx: RequestContext = Depends(get_request_context)) -> list[dict]:
    return [_to_response(row) for row in list_submissions(ctx.tenant_id)]


@router.get("/document-submissions/{submission_id}")
def get_submission_route(
    submission_id: str, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    try:
        row = get_submission(submission_id, ctx.tenant_id)
    except SubmissionNotFoundError:
        raise HTTPException(status_code=404, detail="Submission not found.")
    return _to_response(row)


@router.post("/document-submissions/{submission_id}/transition")
def transition_submission_route(
    submission_id: str, req: TransitionRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    _require_platform_staff(ctx)
    try:
        row = transition_state(submission_id, req.state)
    except SubmissionNotFoundError:
        raise HTTPException(status_code=404, detail="Submission not found.")
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _to_response(row)


@router.post("/document-submissions/{submission_id}/reject")
def reject_submission_route(
    submission_id: str, req: RejectRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    _require_platform_staff(ctx)
    try:
        row = reject_submission(submission_id, req.rejection_reason)
    except SubmissionNotFoundError:
        raise HTTPException(status_code=404, detail="Submission not found.")
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _to_response(row)


@router.post("/document-submissions/{submission_id}/link")
def link_submission_route(
    submission_id: str, req: LinkRequest, ctx: RequestContext = Depends(get_request_context)
) -> dict:
    _require_platform_staff(ctx)
    try:
        row = link_corpus_document(submission_id, req.corpus_id, req.corpus_document_id)
    except SubmissionNotFoundError:
        raise HTTPException(status_code=404, detail="Submission not found.")
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _to_response(row)
