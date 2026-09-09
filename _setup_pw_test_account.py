"""One-off: create a password-based test account for local Playwright verification.
Not an admin-flow account (no invite email) -- directly creates the auth user with
email_confirm=True and a known password, then provisions tenant/corpora the same
way seed_tester.py does. Safe to re-run (idempotent on the auth user; tenant/corpora
replaced).
"""
import os, sys, uuid as _uuid
from dotenv import load_dotenv
load_dotenv()
from supabase import create_client

EMAIL = "pw-verify@meridian.test"
PASSWORD = "PwVerify-Test-2026!"

def client():
    url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
    key = os.environ["SUPABASE_SECRET_KEY"]
    return create_client(url, key)

sb = client()

users = sb.auth.admin.list_users()
existing = next((u for u in users if u.email and u.email.lower() == EMAIL.lower()), None)
if existing:
    user_id = str(existing.id)
    sb.auth.admin.update_user_by_id(user_id, {"password": PASSWORD})
    print(f"user existing, password reset: {user_id}")
else:
    resp = sb.auth.admin.create_user({
        "email": EMAIL,
        "password": PASSWORD,
        "email_confirm": True,
    })
    user_id = str(resp.user.id)
    print(f"user created: {user_id}")

rows = sb.table("app_users").select("tenant_id").eq("user_id", user_id).execute()
if rows.data:
    tenant_id = rows.data[0]["tenant_id"]
    print(f"tenant existing: {tenant_id}")
else:
    tenant_id = str(_uuid.uuid4())
    sb.table("tenants").insert({"tenant_id": tenant_id, "name": "pw-verify-test"}).execute()
    sb.table("app_users").insert({"user_id": user_id, "tenant_id": tenant_id, "role": "tester"}).execute()
    print(f"tenant created: {tenant_id}")

sb.table("tenant_corpora").delete().eq("tenant_id", tenant_id).execute()
sb.table("tenant_corpora").insert({"tenant_id": tenant_id, "corpus_id": "bse"}).execute()
print("corpora set: bse")
print(f"\nEMAIL={EMAIL}\nPASSWORD={PASSWORD}")
