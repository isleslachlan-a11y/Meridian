"""Review Capture Phase 2 -- live HTTP verification of the calc_reviews
router (create/list reviews, draft-decision, promote), against the real
running backend (http://localhost:8000).

Creates real, permanent calc_chains/calc_steps/calc_reviews/decision_records
rows in pw-verify-test -- same accepted-cost precedent already established
for this tenant across every prior *_phaseN_live_http_check.py script this
session. Makes two real, small, paid Anthropic API calls (one Haiku
draft-decision call). Restores pw-verify-test's can_review/can_approve to
their original values in a finally block.
"""
import os

import requests
from dotenv import load_dotenv

load_dotenv()

from db import get_connection
from supabase import create_client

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

conn = get_connection()
with conn.cursor() as cur:
    cur.execute("SELECT can_review, can_approve FROM public.app_users WHERE user_id=%s", (user_id,))
    orig_review, orig_approve = cur.fetchone()
    cur.execute("UPDATE public.app_users SET can_review=false, can_approve=false WHERE user_id=%s", (user_id,))
conn.commit()
conn.close()

try:
    # 0. Build a real finalized chain with one resolved input step.
    r = requests.post(f"{BASE}/chains", headers=headers, json={"title": "review-capture-phase2-check A"})
    assert r.status_code == 201, r.text
    chain_a = r.json()["id"]
    print("0a. created chain A:", chain_a)

    r = requests.post(
        f"{BASE}/chains/{chain_a}/steps", headers=headers,
        json={
            "ordinal": 1, "step_type": "input", "value": "40", "unit": "spaces",
            "document_id": "AS 1668.2-2012", "clause_id": "4.4.3",
        },
    )
    assert r.status_code == 201, r.text
    input_step = r.json()
    print("0b. added resolved input step, trust_tier =", input_step["trust_tier"])
    assert input_step["trust_tier"] == "normative", input_step

    r = requests.post(f"{BASE}/chains/{chain_a}/finalize", headers=headers)
    assert r.status_code == 200, r.text
    print("0c. finalized chain A")

    # A second, UNFINALIZED (draft) chain, for the not-finalized test below.
    r = requests.post(f"{BASE}/chains", headers=headers, json={"title": "review-capture-phase2-check B (draft)"})
    assert r.status_code == 201, r.text
    chain_b_draft = r.json()["id"]
    print("0d. created chain B (left as draft):", chain_b_draft)

    # 1. Create a review WITHOUT can_review -> 403.
    r = requests.post(
        f"{BASE}/calc-snapshots/{chain_a}/reviews", headers=headers,
        json={"verdict": "comment", "comment": "should be rejected, no capability"},
    )
    print("1. create review without can_review ->", r.status_code, "(expect 403)")
    assert r.status_code == 403, r.text

    # Grant can_review for the rest of the checks.
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("UPDATE public.app_users SET can_review=true WHERE user_id=%s", (user_id,))
    conn.commit()
    conn.close()

    # 2. Create a review against the DRAFT chain -> 422 (not finalized).
    r = requests.post(
        f"{BASE}/calc-snapshots/{chain_b_draft}/reviews", headers=headers,
        json={"verdict": "comment", "comment": "should be rejected, chain not finalized"},
    )
    print("2. create review against draft chain ->", r.status_code, "(expect 422)")
    assert r.status_code == 422, r.text

    # 3. Real review, verdict='comment', on the finalized chain -> 201.
    r = requests.post(
        f"{BASE}/calc-snapshots/{chain_a}/reviews", headers=headers,
        json={
            "verdict": "comment",
            "comment": "We always use the simple carpark method here for sub-40-space decks "
                       "because the detailed method rarely changes the answer for this building type.",
        },
    )
    assert r.status_code == 201, r.text
    review_1 = r.json()
    print("3. created review (verdict=comment):", review_1["id"])

    # 4. GET review history for chain A -> contains review_1.
    r = requests.get(f"{BASE}/calc-snapshots/{chain_a}/reviews", headers=headers)
    assert r.status_code == 200, r.text
    ids = [x["id"] for x in r.json()]
    print("4. GET reviews ->", r.status_code, f"{len(ids)} review(s)")
    assert review_1["id"] in ids

    # 5. Draft a decision from review_1 -- real Haiku call.
    r = requests.post(f"{BASE}/calc-reviews/{review_1['id']}/draft-decision", headers=headers)
    assert r.status_code == 200, r.text
    draft = r.json()
    print("5. draft-decision ->", r.status_code, {k: v[:60] for k, v in draft.items()})
    assert draft["question"] and draft["decision"] and draft["rationale"]

    # 6. Promote with an INVALID anchor (not one of chain A's own resolved
    #    citations) -> 422, and review_1 must still be unpromoted afterward.
    r = requests.post(
        f"{BASE}/calc-reviews/{review_1['id']}/promote", headers=headers,
        json={
            "question": draft["question"], "decision": draft["decision"], "rationale": draft["rationale"],
            "anchors": [{"document_id": "AS 1668.2-2012", "clause_id": "99.99.99-not-a-real-clause"}],
            "drafted_by_model": True,
        },
    )
    print("6. promote with invalid anchor ->", r.status_code, "(expect 422)")
    assert r.status_code == 422, r.text

    # 7. Promote for real, with the chain's own resolved anchor -> 201.
    r = requests.post(
        f"{BASE}/calc-reviews/{review_1['id']}/promote", headers=headers,
        json={
            "question": draft["question"], "decision": draft["decision"], "rationale": draft["rationale"],
            "anchors": [{"document_id": "AS 1668.2-2012", "clause_id": "4.4.3"}],
            "drafted_by_model": True,
        },
    )
    assert r.status_code == 201, r.text
    promoted = r.json()
    print("7. promote (real) ->", r.status_code, "decision id:", promoted["decision"]["id"])
    assert promoted["promoted_decision_id"] == promoted["decision"]["id"]
    assert promoted["decision"]["source_kind"] == "review_comment"
    assert promoted["decision"]["source_ref"] == review_1["id"]
    assert promoted["decision"]["drafted_by_model"] is True

    # 8. Promote AGAIN -> 409 (not idempotent).
    r = requests.post(
        f"{BASE}/calc-reviews/{review_1['id']}/promote", headers=headers,
        json={"question": "x", "decision": "y", "rationale": "z", "anchors": []},
    )
    print("8. promote again ->", r.status_code, "(expect 409)")
    assert r.status_code == 409, r.text

    # 9. verdict='accept' review (no comment) -> created fine.
    r = requests.post(
        f"{BASE}/calc-snapshots/{chain_a}/reviews", headers=headers,
        json={"verdict": "accept"},
    )
    assert r.status_code == 201, r.text
    review_2 = r.json()
    print("9. created review (verdict=accept, no comment):", review_2["id"])

    # 10. draft-decision from a comment-less review -> 422.
    r = requests.post(f"{BASE}/calc-reviews/{review_2['id']}/draft-decision", headers=headers)
    print("10. draft-decision from accept-with-no-comment ->", r.status_code, "(expect 422)")
    assert r.status_code == 422, r.text

    # 11. promote a comment-less review -> 422.
    r = requests.post(
        f"{BASE}/calc-reviews/{review_2['id']}/promote", headers=headers,
        json={"question": "x", "decision": "y", "rationale": "z", "anchors": []},
    )
    print("11. promote accept-with-no-comment ->", r.status_code, "(expect 422)")
    assert r.status_code == 422, r.text

    print("\nALL PHASE 2 LIVE HTTP CHECKS PASSED")
    print("Created (permanent): chain", chain_a, "/ draft chain", chain_b_draft,
          "/ reviews", review_1["id"], review_2["id"], "/ decision", promoted["decision"]["id"])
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
