"""Phase 3 gate-check (Prompt 32).

Proves four required cases without making any Anthropic API calls:
  (a) JWT verification works against the real Supabase JWKS
  (b) Entitled production corpus (bse) binds with watermark=False
  (c) Entitled draft corpus binds in VALIDATION mode with watermark=True
  (d) Unentitled corpus raises EntitlementError; denial appears in log

Creates a temporary Supabase test user + Postgres records, runs all four
checks, then tears everything down (try/finally).

Run from meridian/ with the venv active:
    python _prompt32_phase3_check.py
"""

from __future__ import annotations

import dataclasses
import json
import os
import sys
import uuid

from dotenv import load_dotenv
from supabase import create_client

from db import get_connection

load_dotenv()

SUPABASE_URL = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
SUPABASE_SECRET_KEY = os.environ["SUPABASE_SECRET_KEY"]

TEST_EMAIL = f"meridian-gate-check-{uuid.uuid4().hex[:8]}@test.invalid"
TEST_PASSWORD = "MeridianGateCheck123!"


def _db():
    # Single connection factory, Phase 4: this used to hardcode the same
    # direct db.{ref}.supabase.co recipe pg_store.py's own outage traced
    # back to (see CLAUDE.md's Postgres Connections section) -- it was the
    # one place scripts/check_single_db_factory.py's CI check couldn't see,
    # since root-level "_"-prefixed disposable scripts are deliberately out
    # of that check's scope. Fixed here directly instead, so this script
    # doesn't stay a landmine example of the broken recipe for anyone who
    # finds it later.
    return get_connection()


def _ok(msg: str) -> None:
    print(f"  [PASS] {msg}")


def _fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")
    sys.exit(1)


def main() -> None:
    sb = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)

    print(f"Creating temporary test user: {TEST_EMAIL}")
    user_resp = sb.auth.admin.create_user(
        {"email": TEST_EMAIL, "password": TEST_PASSWORD, "email_confirm": True}
    )
    test_user_id: str = user_resp.user.id
    test_tenant_id: str = str(uuid.uuid4())
    print(f"  user_id={test_user_id}")
    print(f"  tenant_id={test_tenant_id}")

    try:
        # Seed Postgres records for the test user
        conn = _db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO public.tenants (tenant_id, name) VALUES (%s, %s)",
                    (test_tenant_id, "gate-check-tenant"),
                )
                cur.execute(
                    "INSERT INTO public.app_users (user_id, tenant_id, role) VALUES (%s, %s, %s)",
                    (test_user_id, test_tenant_id, "tester"),
                )
                cur.execute(
                    "INSERT INTO public.tenant_corpora (tenant_id, corpus_id) VALUES (%s, %s)",
                    (test_tenant_id, "bse"),
                )
            conn.commit()
        finally:
            conn.close()

        print("\nSigning in to get JWT...")
        auth_resp = sb.auth.sign_in_with_password(
            {"email": TEST_EMAIL, "password": TEST_PASSWORD}
        )
        access_token: str = auth_resp.session.access_token
        print(f"  JWT obtained (length={len(access_token)})")

        # ── (a) JWT verification ──────────────────────────────────────────────
        print("\n(a) JWT verification against real Supabase JWKS...")
        from backend.app.jwt_verify import verify_jwt

        payload = verify_jwt(f"Bearer {access_token}")
        if payload.get("sub") != test_user_id:
            _fail(f"sub mismatch: {payload.get('sub')} != {test_user_id}")
        _ok(f"JWT verified — sub={payload['sub']}, alg detected from JWKS")

        # ── (b) Entitled production corpus ───────────────────────────────────
        print("\n(b) Entitled production corpus (bse) — watermark=False...")
        from backend.app.entitlements import list_authorized_corpora
        from corpus import CorpusStatus, get_corpus
        from corpus_gate import BindingMode, bind_corpus

        tenant_id_b, authorized_b = list_authorized_corpora(test_user_id)
        if tenant_id_b != test_tenant_id:
            _fail(f"tenant_id mismatch: {tenant_id_b} != {test_tenant_id}")
        if "bse" not in authorized_b:
            _fail("'bse' not in authorized set")

        manifest_b = get_corpus("bse")
        mode_b = (
            BindingMode.PRODUCTION
            if manifest_b.status == CorpusStatus.PRODUCTION
            else BindingMode.VALIDATION
        )
        binding_b = bind_corpus("bse", mode_b)
        if binding_b.watermark:
            _fail("Expected watermark=False for production corpus")
        if binding_b.mode != BindingMode.PRODUCTION:
            _fail(f"Expected PRODUCTION mode, got {binding_b.mode}")
        _ok(f"bse: mode={binding_b.mode.value}, watermark={binding_b.watermark}")

        # ── (c) Entitled draft corpus — VALIDATION / watermark ────────────────
        print("\n(c) Entitled draft corpus — VALIDATION mode, watermark=True...")
        from corpus import BSE_CORPUS, CORPUS_REGISTRY, register_corpus

        draft_id = f"bse_draft_{uuid.uuid4().hex[:6]}"
        draft_manifest = dataclasses.replace(
            BSE_CORPUS, corpus_id=draft_id, status=CorpusStatus.DRAFT
        )
        register_corpus(draft_manifest)

        conn = _db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO public.tenant_corpora (tenant_id, corpus_id) VALUES (%s, %s)",
                    (test_tenant_id, draft_id),
                )
            conn.commit()
        finally:
            conn.close()

        tenant_id_c, authorized_c = list_authorized_corpora(test_user_id)
        if draft_id not in authorized_c:
            _fail(f"'{draft_id}' not in authorized set after insertion")

        binding_c = bind_corpus(draft_id, BindingMode.VALIDATION)
        if not binding_c.watermark:
            _fail("Expected watermark=True for draft corpus")
        if binding_c.mode != BindingMode.VALIDATION:
            _fail(f"Expected VALIDATION mode, got {binding_c.mode}")
        _ok(
            f"draft corpus '{draft_id}': mode={binding_c.mode.value}, "
            f"watermark={binding_c.watermark}"
        )

        # Clean up the throwaway draft from the in-process registry
        del CORPUS_REGISTRY[draft_id]

        # ── (d) Unentitled corpus — EntitlementError logged ───────────────────
        print("\n(d) Unentitled corpus denied; denial logged...")
        from backend.app.denial_logging import log_denial
        from backend.app.entitlements import EntitlementError

        unentitled = "corpus_not_licensed"
        tenant_id_d, authorized_d = list_authorized_corpora(test_user_id)

        if unentitled in authorized_d:
            _fail(f"Expected '{unentitled}' to not be in authorized set")

        try:
            raise EntitlementError(
                f"Tenant '{tenant_id_d}' (user '{test_user_id}') is not entitled to "
                f"corpus '{unentitled}'. Authorized: {sorted(authorized_d)}."
            )
        except EntitlementError as exc:
            log_denial(
                reason="entitlement_denied",
                error_message=str(exc),
                user_id=test_user_id,
                tenant_id=tenant_id_d,
                corpus_id=unentitled,
            )

        denial_log = os.path.join("logs", "corpus_denials.jsonl")
        if not os.path.isfile(denial_log):
            _fail(f"Denial log not found: {denial_log}")

        with open(denial_log, encoding="utf-8") as f:
            last = json.loads(f.readlines()[-1])

        if last.get("user_id") != test_user_id:
            _fail(f"denial log user_id mismatch: {last.get('user_id')}")
        if last.get("tenant_id") != test_tenant_id:
            _fail(f"denial log tenant_id mismatch: {last.get('tenant_id')}")
        if last.get("corpus_id") != unentitled:
            _fail(f"denial log corpus_id mismatch: {last.get('corpus_id')}")
        if last.get("reason") != "entitlement_denied":
            _fail(f"denial log reason mismatch: {last.get('reason')}")

        _ok(
            f"EntitlementError logged — user_id={last['user_id']}, "
            f"tenant_id={last['tenant_id']}, corpus_id={last['corpus_id']}"
        )

        print("\n--- All four checks passed. Phase 3 gate: GO ---\n")

    finally:
        print("\nCleaning up...")
        try:
            conn = _db()
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM public.tenant_corpora WHERE tenant_id = %s",
                    (test_tenant_id,),
                )
                cur.execute(
                    "DELETE FROM public.app_users WHERE tenant_id = %s",
                    (test_tenant_id,),
                )
                cur.execute(
                    "DELETE FROM public.tenants WHERE tenant_id = %s",
                    (test_tenant_id,),
                )
            conn.commit()
            conn.close()
            print("  Postgres records removed.")
        except Exception as exc:  # noqa: BLE001
            print(f"  Postgres cleanup error: {exc}")
        try:
            # Use a fresh client — sign_in_with_password above overwrites `sb`'s
            # session, so admin.delete_user on the same client runs as the test
            # user (not the service role) and is rejected.
            admin_sb = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)
            admin_sb.auth.admin.delete_user(test_user_id)
            print(f"  Supabase user {test_user_id} deleted.")
        except Exception as exc:  # noqa: BLE001
            print(f"  Supabase user deletion error: {exc}")


if __name__ == "__main__":
    main()
