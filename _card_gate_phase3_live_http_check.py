"""card_gate Phase 3 -- live HTTP verification of the cards router.

Note: the exhaustive status-machine/capability/same-card-separation matrix
was already proven live against the real card_gate.transition() function in
Phase 2 (_card_gate_phase2_live_check.py, using the _conn seam, zero
permanent data). This script proves the THINNER, HTTP-specific layer that
_conn couldn't reach: real auth-context threading (ctx.tenant_id/ctx.user_id
into card_gate.transition()), that actor_kind can never be client-supplied
(hardcoded server-side), the exception-to-HTTP-status mapping, and that both
new GET endpoints work end-to-end. Not the full matrix again.

Creates a small number of real, permanent decision_records/card_transitions
rows in pw-verify-test -- consistent with the accepted-cost precedent
already established for that tenant's own decision_records Phase 2 HTTP
check.
"""
import os
import requests
from dotenv import load_dotenv

load_dotenv()

from supabase import create_client
from db import get_connection

BASE = "http://localhost:8000"
PW_VERIFY_TENANT = "9c96ce5b-1712-43c3-9005-166121a2ed83"

url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]
client = create_client(url, anon_key)
auth_resp = client.auth.sign_in_with_password(
    {"email": "pw-verify@meridian.test", "password": "PwVerify-Test-2026!"}
)
user_id = auth_resp.user.id
jwt = auth_resp.session.access_token
headers = {"Authorization": f"Bearer {jwt}"}

# Ensure the pw-verify-test user starts with NEITHER capability, restore after.
conn = get_connection()
with conn.cursor() as cur:
    cur.execute("SELECT can_review, can_approve FROM public.app_users WHERE user_id=%s", (user_id,))
    orig_review, orig_approve = cur.fetchone()
    cur.execute(
        "UPDATE public.app_users SET can_review=false, can_approve=false WHERE user_id=%s", (user_id,)
    )
    cur.execute("SELECT id FROM public.projects WHERE tenant_id=%s LIMIT 1", (PW_VERIFY_TENANT,))
    project_id = str(cur.fetchone()[0])
conn.commit()
conn.close()

try:
    # 1. Create a real decision via the existing endpoint.
    r = requests.post(
        f"{BASE}/decision-records", headers=headers,
        json={"project_id": project_id, "question": "cards-phase3-check", "decision": "d", "rationale": "r"},
    )
    assert r.status_code == 201, r.text
    decision_id = r.json()["id"]
    print("1. created decision:", decision_id)

    # 2. Attempt transition without can_review -> 403.
    r = requests.post(
        f"{BASE}/cards/decision/{decision_id}/transition", headers=headers,
        json={"to_status": "reviewed"},
    )
    print("2. transition without can_review ->", r.status_code, "(expect 403)")
    assert r.status_code == 403, r.text

    # 3. Attempt to smuggle actor_kind='system' in the body -> rejected by
    #    Pydantic's extra="forbid" (422), proving it can never reach card_gate.
    r = requests.post(
        f"{BASE}/cards/decision/{decision_id}/transition", headers=headers,
        json={"to_status": "needs_review", "actor_kind": "system"},
    )
    print("3. client-supplied actor_kind ->", r.status_code, "(expect 422, extra field forbidden)")
    assert r.status_code == 422, r.text

    # 4. Unknown card_kind -> 422 (UnknownCardKindError).
    r = requests.post(
        f"{BASE}/cards/bogus_kind/{decision_id}/transition", headers=headers,
        json={"to_status": "reviewed"},
    )
    print("4. unknown card_kind ->", r.status_code, "(expect 422)")
    assert r.status_code == 422, r.text

    # 5. Unknown card_id -> 404 (CardNotFoundError), once capability is real.
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("UPDATE public.app_users SET can_review=true WHERE user_id=%s", (user_id,))
    conn.commit()
    conn.close()

    r = requests.post(
        f"{BASE}/cards/decision/00000000-0000-0000-0000-000000000000/transition", headers=headers,
        json={"to_status": "reviewed"},
    )
    print("5. unknown card_id (with real capability) ->", r.status_code, "(expect 404)")
    assert r.status_code == 404, r.text

    # 6. Real transition with real capability -> 200.
    r = requests.post(
        f"{BASE}/cards/decision/{decision_id}/transition", headers=headers,
        json={"to_status": "reviewed"},
    )
    print("6. real transition with can_review ->", r.status_code)
    assert r.status_code == 200, r.text
    assert r.json()["card"]["status"] == "reviewed"

    # 7. GET transition history.
    r = requests.get(f"{BASE}/cards/decision/{decision_id}/transitions", headers=headers)
    print("7. GET transition history ->", r.status_code, r.json())
    assert r.status_code == 200
    hist = r.json()
    assert len(hist) == 1
    assert hist[0]["from_status"] == "candidate" and hist[0]["to_status"] == "reviewed"

    # 8. GET /review-queue: caller has can_review only, no can_approve.
    #    The decision is now 'reviewed', so it should NOT appear (can_review
    #    only surfaces 'candidate').
    r = requests.get(f"{BASE}/review-queue", headers=headers)
    print("8. GET /review-queue (can_review only) ->", r.status_code, f"{len(r.json())} items")
    assert r.status_code == 200
    assert decision_id not in [d["id"] for d in r.json()]

    # 9. Grant can_approve too, confirm it now appears (with anchors/author fields present).
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("UPDATE public.app_users SET can_approve=true WHERE user_id=%s", (user_id,))
    conn.commit()
    conn.close()

    r = requests.get(f"{BASE}/review-queue", headers=headers)
    items = r.json()
    match = next((d for d in items if d["id"] == decision_id), None)
    print("9. GET /review-queue (can_approve too) -> found:", match is not None)
    assert match is not None
    assert "anchors" in match and "author_display_name" in match and "author_initials" in match

    print("\nALL PHASE 3 LIVE HTTP CHECKS PASSED")
    print("Created (permanent):", decision_id)
finally:
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE public.app_users SET can_review=%s, can_approve=%s WHERE user_id=%s",
            (orig_review, orig_approve, user_id),
        )
    conn.commit()
    conn.close()
    print("[cleanup] pw-verify-test capabilities restored to original values")
