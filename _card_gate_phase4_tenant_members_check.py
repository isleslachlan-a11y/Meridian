"""Promotion gate Phase 4 -- live HTTP check of /me/tenant-members.

pw-verify-test's account has role='tester' by default (see
_setup_pw_test_account.py), so this first proves the 403-for-non-admin path
for real, then temporarily grants role='admin' (a real, freely-reversible DB
column -- same testing posture already used for can_review/can_approve
throughout this feature) to prove the full admin-succeeds HTTP round trip,
then reverts it.
"""
import os
import requests
from dotenv import load_dotenv

load_dotenv()

from supabase import create_client
from db import get_connection

BASE = "http://localhost:8000"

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
    cur.execute("SELECT role FROM public.app_users WHERE user_id = %s", (user_id,))
    orig_role = cur.fetchone()[0]
conn.close()
print("original role:", orig_role)

try:
    # 1. Non-admin -> 403.
    r = requests.get(f"{BASE}/me/tenant-members", headers=headers)
    print("1. GET /me/tenant-members as", orig_role, "->", r.status_code, "(expect 403)")
    assert r.status_code == 403, r.text

    r = requests.patch(f"{BASE}/me/tenant-members/{user_id}", headers=headers, json={"can_review": True})
    print("2. PATCH as", orig_role, "->", r.status_code, "(expect 403)")
    assert r.status_code == 403, r.text

    # 3. Grant admin, real HTTP round trip.
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("UPDATE public.app_users SET role = 'admin' WHERE user_id = %s", (user_id,))
    conn.commit()
    conn.close()

    r = requests.get(f"{BASE}/me/tenant-members", headers=headers)
    print("3. GET /me/tenant-members as admin ->", r.status_code)
    assert r.status_code == 200, r.text
    members = r.json()
    print("   members:", members)
    assert len(members) >= 1
    me = next(m for m in members if m["user_id"] == user_id)
    assert "display_name" in me and "initials" in me

    orig_can_review = me["can_review"]
    r = requests.patch(
        f"{BASE}/me/tenant-members/{user_id}", headers=headers,
        json={"can_review": not orig_can_review},
    )
    print("4. PATCH can_review ->", r.status_code, r.json())
    assert r.status_code == 200, r.text
    assert r.json()["can_review"] == (not orig_can_review)

    # Partial update -- can_approve untouched by a can_review-only PATCH.
    r2 = requests.get(f"{BASE}/me/tenant-members", headers=headers)
    me2 = next(m for m in r2.json() if m["user_id"] == user_id)
    print("5. can_approve unchanged by can_review-only PATCH:", me2["can_approve"] == me["can_approve"])
    assert me2["can_approve"] == me["can_approve"]

    # Restore can_review.
    requests.patch(f"{BASE}/me/tenant-members/{user_id}", headers=headers, json={"can_review": orig_can_review})

    # 6. Unknown user_id -> 404.
    r = requests.patch(
        f"{BASE}/me/tenant-members/00000000-0000-0000-0000-000000000000",
        headers=headers, json={"can_review": True},
    )
    print("6. PATCH unknown user_id ->", r.status_code, "(expect 404)")
    assert r.status_code == 404, r.text

    # 7. extra field forbidden.
    r = requests.patch(f"{BASE}/me/tenant-members/{user_id}", headers=headers, json={"bogus": True})
    print("7. PATCH extra field ->", r.status_code, "(expect 422)")
    assert r.status_code == 422, r.text

    print("\nALL PHASE 4 TENANT-MEMBERS LIVE HTTP CHECKS PASSED")
finally:
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("UPDATE public.app_users SET role = %s WHERE user_id = %s", (orig_role, user_id))
    conn.commit()
    conn.close()
    print("[cleanup] role restored to", orig_role)
