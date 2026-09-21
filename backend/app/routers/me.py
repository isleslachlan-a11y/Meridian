"""GET /me/corpora — returns all corpora the authenticated user's tenant is
entitled to access, with each corpus's current status and watermark flag
(Prompt 32 Phase 4).

GET /me — returns display-only identity/tenant context for the side-rail
context bar (Prompt 32 Phase 1 nav rebuild). Added alongside /me/corpora,
not merged into it: /me/corpora's response is a bare list[CorpusInfo] with
an existing frontend consumer (settings/page.tsx); changing its shape to
carry a tenant name would be a breaking change for no reason when a second,
narrow endpoint is just as cheap.

Auth: same JWT Bearer scheme as all other protected endpoints. /me/corpora
uses verify_jwt() directly rather than the full get_request_context()
Depends — it lists ALL authorized corpora for the user rather than binding
to a single corpus_id, so going through the one-corpus resolution path
would be both redundant and wasteful (a second DB call on top of the
full-list call this handler already makes). /me, by contrast, WANTS the
one-corpus resolution (tenant + binding_mode for the default corpus), so it
depends on get_request_context() directly — this reuses the existing
entitlement/binding gates verbatim rather than re-implementing any part of
that decision here.

GET /me/profile — read-only profile data for the account popover (Account &
Settings Chrome Rework, Phase 1). Same verify_jwt()-direct pattern as
/me/corpora, for the same reason: a profile read needs no corpus_id
resolution or corpus_gate.bind_corpus() involvement. See its own docstring
for the "role" and "discipline" interpretive notes flagged in the Phase 1
report.

GET /me/profile/options + PUT /me/profile/discipline — Phase 2. The options
endpoint is the canonical discipline registry (backend/app/profile_store.py's
DISCIPLINE_OPTIONS) exposed for the frontend to read rather than hardcode,
matching the pattern GET /calculators/meta already uses for calculator
schemas. The write endpoint sets/clears the caller's OWN discipline only --
user_id always comes from the verified JWT's `sub` claim, never from
request input, so there is no cross-user write surface to guard.

HARD INVARIANT, restated from this feature's own prompt: the discipline
value must never be read by retrieval, prompting, the router, or
corpus_gate -- profile display and (later) UI defaulting ONLY. See
profile_store.py's own docstring for the same note at the storage layer.

Auth and entitlement failures propagate to the global exception handlers in
main.py (AuthenticationError → 401, UnknownTenantError → 403). An
unrecognised discipline value on the write endpoint is a 422 (raised
locally as HTTPException, not a new global exception type -- this is a
single-endpoint input-validation case, not an auth/entitlement boundary).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from backend.app.context import RequestContext, get_request_context
from backend.app.entitlements import get_tenant_name, list_authorized_corpora
from backend.app.jwt_verify import AuthenticationError, verify_jwt
from backend.app.profile_store import (
    DISCIPLINE_OPTIONS,
    TERMS_VERSION,
    get_terms_acceptance,
    get_user_discipline,
    record_terms_acceptance,
    set_user_discipline,
)
from corpus import CORPUS_REGISTRY, CorpusStatus

router = APIRouter(tags=["me"])


class MeInfo(BaseModel):
    tenant_id: str
    tenant_name: str
    corpus_id: str
    binding_mode: str  # "production" | "validation"


@router.get("/me", response_model=MeInfo)
def get_me(ctx: RequestContext = Depends(get_request_context)) -> MeInfo:
    """Display-only identity/tenant context for the side-rail context bar.

    Reuses the already-resolved RequestContext (default corpus "bse" unless
    X-Meridian-Corpus-Id is sent) rather than re-deriving binding_mode --
    corpus_gate.bind_corpus() remains the sole place that's computed.
    """
    tenant_name = get_tenant_name(ctx.tenant_id) or ctx.tenant_id
    return MeInfo(
        tenant_id=ctx.tenant_id,
        tenant_name=tenant_name,
        corpus_id=ctx.corpus_id,
        binding_mode=ctx.binding_mode.value,
    )


class CorpusInfo(BaseModel):
    corpus_id: str
    status: str   # "draft" | "validated" | "production" | "unknown"
    watermark: bool  # True when responses via this corpus must be marked unverified


@router.get("/me/corpora", response_model=list[CorpusInfo])
def get_my_corpora(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> list[CorpusInfo]:
    """Return all corpora this user's tenant is authorized to access."""
    payload = verify_jwt(authorization)
    user_id: str = payload["sub"]
    _, role, _is_platform_staff, authorized = list_authorized_corpora(user_id)

    result: list[CorpusInfo] = []
    for corpus_id in sorted(authorized):
        manifest = CORPUS_REGISTRY.get(corpus_id)
        if manifest is None:
            result.append(CorpusInfo(corpus_id=corpus_id, status="unknown", watermark=True))
        else:
            # Mirrors backend/app/context.py + corpus_gate.bind_corpus(): a
            # tester account always sees watermark=True here too, even for
            # an already-production corpus -- this listing must agree with
            # what a real /query call against the same corpus_id would
            # actually do, not show a status-only flag that would read as
            # "trustworthy" while the bound request itself gets watermarked.
            watermark = True if role == "tester" else manifest.status != CorpusStatus.PRODUCTION
            result.append(
                CorpusInfo(
                    corpus_id=corpus_id,
                    status=manifest.status.value,
                    watermark=watermark,
                )
            )
    return result


def _extract_display_name(payload: dict) -> str | None:
    """Best-effort display name from the Supabase JWT's user_metadata claim.

    There is no dedicated display-name column anywhere in this schema (see
    Phase 0 recon) -- this is the only source that exists today, and
    whether it's populated depends entirely on how each user was invited/
    provisioned in the Supabase dashboard, outside this codebase's control.
    Checks both "full_name" and "name" -- neither Supabase nor this
    project's invite process enforces a single convention -- first
    non-empty match wins. Returns None, never a fabricated fallback (e.g.
    an email-derived name), if neither key is present or both are empty.
    """
    user_metadata = payload.get("user_metadata")
    if not isinstance(user_metadata, dict):
        return None
    for key in ("full_name", "name"):
        value = user_metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _compute_initials(display_name: str | None) -> str | None:
    """Server-side initials derivation -- single source of truth for the
    avatar, per this phase's explicit requirement. Two characters maximum.
    None if there is no display name to derive from -- never a fabricated
    fallback (e.g. derived from email or organisation name instead).

    First letter of the first word + first letter of the last word when
    there's more than one word; the first (up to) two letters of the word
    itself when there's exactly one. Always uppercased.
    """
    if not display_name:
        return None
    words = display_name.split()
    if not words:
        return None
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()


class ProfileInfo(BaseModel):
    email: str
    display_name: str | None
    organisation_name: str
    initials: str | None
    discipline: str | None
    # Included because Phase 0 found a real role concept
    # (public.app_users.role, 'tester' | 'admin'). Flagged explicitly: this
    # is a DB column resolved via list_authorized_corpora(), not a literal
    # claim inside the JWT payload itself -- Supabase's own `role` JWT claim
    # is always the generic string "authenticated" for any logged-in user
    # and carries no app-specific permission information. Reporting the
    # DB-resident value here as the meaningful reading of "role claim" --
    # see this endpoint's docstring and the Phase 1 report.
    role: str
    # Answer surface chrome, Phase 2 -- terms acceptance. None means the
    # user has never accepted any version (normal for every user before
    # this feature shipped). The frontend compares this against
    # terms_current_version itself rather than the backend deciding
    # "needs acceptance" as a bool -- so a future terms bump is visible
    # here without a second round-trip once the client already has both
    # values.
    terms_accepted_version: str | None
    terms_current_version: str


@router.get("/me/profile", response_model=ProfileInfo)
def get_my_profile(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> ProfileInfo:
    """Read-only profile data for the account popover.

    Auth: verify_jwt() directly, the exact same Bearer-JWT + local JWKS
    verification every other endpoint uses -- no second auth path.
    Deliberately does not depend on get_request_context(): a profile read
    has no need for corpus_id resolution or corpus_gate.bind_corpus(),
    mirroring /me/corpora's own reasoning for the same choice (see module
    docstring).

    Fail-loud notes:
      - A JWT missing the standard "email" claim raises AuthenticationError
        (401) -- reusing the existing auth exception type rather than
        inventing a new one, since this is still fundamentally an
        authentication-payload problem.
      - A user with no public.app_users row raises UnknownTenantError (403)
        from list_authorized_corpora(), unchanged -- this is the existing
        "missing profile record" guarantee, already enforced upstream of
        this endpoint doing anything profile-specific.
      - discipline=None and display_name=None/initials=None are normal,
        valid states (no value set / no metadata available yet) -- never
        raised on, never defaulted to a fabricated value.
    """
    payload = verify_jwt(authorization)
    user_id: str = payload["sub"]
    email: str | None = payload.get("email")
    if not email:
        raise AuthenticationError("JWT payload is missing the required 'email' claim")

    tenant_id, role, _is_platform_staff, _authorized = list_authorized_corpora(user_id)
    organisation_name = get_tenant_name(tenant_id) or tenant_id
    discipline = get_user_discipline(user_id)

    display_name = _extract_display_name(payload)
    initials = _compute_initials(display_name)
    terms_accepted_version = get_terms_acceptance(user_id)

    return ProfileInfo(
        email=email,
        display_name=display_name,
        organisation_name=organisation_name,
        initials=initials,
        discipline=discipline,
        role=role,
        terms_accepted_version=terms_accepted_version,
        terms_current_version=TERMS_VERSION,
    )


class DisciplineOption(BaseModel):
    value: str
    label: str


@router.get("/me/profile/options", response_model=list[DisciplineOption])
def get_profile_options(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> list[DisciplineOption]:
    """The canonical discipline registry, for the frontend to read rather
    than hardcode (see backend/app/profile_store.py's DISCIPLINE_OPTIONS,
    the single source of truth this list and the write endpoint's
    validation both come from).

    Requires the same Bearer JWT as every other /me/* endpoint -- the list
    itself isn't sensitive, but there is no unauthenticated route on this
    router today and no reason to introduce the first one for a small,
    static list.
    """
    verify_jwt(authorization)  # auth required; payload itself unused here
    return [DisciplineOption(value=v, label=label) for v, label in DISCIPLINE_OPTIONS.items()]


class DisciplineUpdate(BaseModel):
    # None explicitly means "unset" -- see set_user_discipline()'s own
    # docstring for why that's distinct from the real "undisclosed" value.
    discipline: str | None


@router.put("/me/profile/discipline", status_code=204)
def put_my_discipline(
    body: DisciplineUpdate,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> None:
    """Set or clear the authenticated caller's OWN discipline.

    user_id comes only from the verified JWT's `sub` claim, never from the
    request body -- there is no cross-user write surface to guard.

    list_authorized_corpora() is called for its existing UnknownTenantError
    guarantee (a real, provisioned user must have an app_users row) --
    tenant_id/role/authorized are otherwise unused here, mirroring the
    read endpoint's same reliance on that check rather than duplicating it.

    A value outside DISCIPLINE_OPTIONS raises ValueError in
    set_user_discipline() -- caught here and turned into a 422, since this
    is ordinary per-endpoint input validation, not a new auth/entitlement
    boundary warranting a globally-registered exception type.
    """
    payload = verify_jwt(authorization)
    user_id: str = payload["sub"]
    list_authorized_corpora(user_id)  # raises UnknownTenantError if unprovisioned

    try:
        set_user_discipline(user_id, body.discipline)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/me/profile/accept-terms", status_code=204)
def accept_terms(
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> None:
    """Record that the authenticated caller has accepted the CURRENT terms
    version (profile_store.TERMS_VERSION) at this moment. No body -- there
    is nothing to accept except "the terms as they exist right now", so
    there is no client-supplied version to trust or validate. Answer
    surface chrome, Phase 2.

    Same auth/entitlement posture as the discipline write endpoint: verify
    the JWT directly, then call list_authorized_corpora() purely for its
    existing UnknownTenantError guarantee (a real, provisioned user must
    already have an app_users row) before touching user_profiles.
    """
    payload = verify_jwt(authorization)
    user_id: str = payload["sub"]
    list_authorized_corpora(user_id)  # raises UnknownTenantError if unprovisioned

    record_terms_acceptance(user_id)
