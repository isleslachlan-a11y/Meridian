"""RequestContext — JWT-verified, Supabase-backed resolution (Prompt 32 Phase 3).

Replaces the file-backed accounts.py layer (Prompt 31, now retired). The
binding principle from Prompt 30 is unchanged and load-bearing: this layer
decides WHICH corpus/mode a request is entitled to; corpus_gate.bind_corpus()
remains the sole authority on whether that's ALLOWED.

Two gates, both mandatory, kept explicitly distinct:
  - Entitlement gate (commercial): list_authorized_corpora() checks that this
    Supabase tenant has been granted access to the requested corpus_id. This is
    a commercial boundary — do not conflate it with the status/binding gate.
  - Status/binding gate (correctness): corpus_gate.bind_corpus() checks that
    the corpus has reached the status required for the requested binding mode.

Binding mode selection (added to, not replaced, for the tester-login
prompt): app_users.role == "tester" forces BindingMode.VALIDATION
unconditionally, regardless of the target corpus's own status — an
invite-only tester account must always see a watermarked/unverified
response, even against the fully-production bse corpus (this is what lets
you hand out tester logins without it reading as "this is the real,
fully-trusted product" before public launch). Non-tester ("admin") roles
keep the original status-driven selection: a production-status corpus
auto-selects PRODUCTION mode, anything below auto-selects VALIDATION
(watermarked, logged as unverified). Either way, corpus_gate.bind_corpus()
remains the sole place watermark is actually computed — see that
function's docstring for why `mode == VALIDATION` is what drives it now,
not corpus status directly.

Authorization header carries a Supabase-issued JWT (Bearer scheme). The corpus
is selected via X-Meridian-Corpus-Id (default "bse"). No fallback to any
file-backed default on any failure path — all failures are loud.

Every exception is caught, logged to logs/corpus_denials.jsonl via
denial_logging.log_denial(), then re-raised. The global exception handlers in
main.py map exception types to HTTP status codes; they do not log (logging
already happened here, where we have user_id/tenant_id context).
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header

from backend.app.denial_logging import log_denial
from backend.app.entitlements import EntitlementError, UnknownTenantError, list_authorized_corpora
from backend.app.jwt_verify import AuthenticationError, verify_jwt
from corpus import CorpusStatus, get_corpus
from corpus_gate import BindingMode, CorpusBindingError, bind_corpus


@dataclass(frozen=True)
class RequestContext:
    tenant_id: str
    user_id: str
    corpus_id: str
    binding_mode: BindingMode
    # True when the bound corpus has not yet reached status "production" —
    # this request's response must be watermarked and logged as unverified.
    corpus_watermark: bool
    # 'tester' | 'admin' (public.app_users.role) — added for the Tenant
    # Document Intake Queue's tenant-admin-only POST gate. Previously
    # resolved inside get_request_context() but never exposed on this
    # dataclass; every router needing it had to re-call
    # list_authorized_corpora() itself. Exposed here instead once a second
    # consumer needed it, not spread further as its own re-derivation.
    role: str
    # public.app_users.is_platform_staff — see that column's own migration
    # comment (0009_document_submissions.sql) for why this is a separate
    # boolean axis, not a third `role` value.
    is_platform_staff: bool


def get_request_context(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_meridian_corpus_id: str | None = Header(default=None, alias="X-Meridian-Corpus-Id"),
) -> RequestContext:
    """FastAPI dependency. JWT verify → entitlement check → corpus gate.

    Raises (all caught and mapped to HTTP codes by main.py handlers):
      AuthenticationError  → 401
      UnknownTenantError   → 403
      EntitlementError     → 403
      CorpusBindingError   → 403

    Every exception is also written to logs/corpus_denials.jsonl before
    re-raising, with the user_id/tenant_id context available at that point.
    No fallback to any default on any failure path.
    """
    user_id: str | None = None
    corpus_id: str = x_meridian_corpus_id or "bse"
    tenant_id: str | None = None

    try:
        payload = verify_jwt(authorization)
        user_id = payload["sub"]

        # Entitlement gate (commercial boundary)
        tenant_id, role, is_platform_staff, authorized = list_authorized_corpora(user_id)
        if corpus_id not in authorized:
            raise EntitlementError(
                f"Tenant '{tenant_id}' (user '{user_id}') is not entitled to "
                f"corpus '{corpus_id}'. Authorized: {sorted(authorized) or 'none'}."
            )

        # Status/binding gate (correctness boundary)
        try:
            manifest = get_corpus(corpus_id)
        except KeyError:
            raise CorpusBindingError(f"Unknown corpus_id: '{corpus_id}'")

        # Tester accounts always bind VALIDATION, regardless of corpus
        # maturity — see the module docstring above. Non-tester roles keep
        # the original status-driven selection.
        if role == "tester":
            mode = BindingMode.VALIDATION
        else:
            mode = (
                BindingMode.PRODUCTION
                if manifest.status == CorpusStatus.PRODUCTION
                else BindingMode.VALIDATION
            )
        binding = bind_corpus(corpus_id, mode)

        return RequestContext(
            tenant_id=tenant_id,
            user_id=user_id,
            corpus_id=binding.corpus_id,
            binding_mode=binding.mode,
            corpus_watermark=binding.watermark,
            role=role,
            is_platform_staff=is_platform_staff,
        )

    except AuthenticationError as exc:
        log_denial(
            reason="authentication_failed",
            error_message=str(exc),
            user_id=user_id,
            corpus_id=corpus_id,
        )
        raise
    except UnknownTenantError as exc:
        log_denial(
            reason="unknown_tenant",
            error_message=str(exc),
            user_id=user_id,
            corpus_id=corpus_id,
        )
        raise
    except EntitlementError as exc:
        log_denial(
            reason="entitlement_denied",
            error_message=str(exc),
            user_id=user_id,
            tenant_id=tenant_id,
            corpus_id=corpus_id,
        )
        raise
    except CorpusBindingError as exc:
        log_denial(
            reason="corpus_binding_denied",
            error_message=str(exc),
            user_id=user_id,
            tenant_id=tenant_id,
            corpus_id=corpus_id,
        )
        raise
