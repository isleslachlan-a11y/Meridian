"""Drawing Library Phase C -- create a temporary Supabase auth user attached
to the seeded tenant, for browser-driven visual verification. Prints the
credentials for the Playwright driver script to consume, then waits for a
DELETE marker file before cleaning up (so the browser session has time to
actually use the account).

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _drawings_phaseC_visual_check.py create
    ...(drive the browser)...
    ./venv/Scripts/python.exe _drawings_phaseC_visual_check.py cleanup <user_id>
"""
from __future__ import annotations

import sys
import uuid

import psycopg2
from dotenv import load_dotenv
import os

load_dotenv()

SUPABASE_URL = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
SUPABASE_SECRET_KEY = os.environ["SUPABASE_SECRET_KEY"]
DB_PASSWORD = os.environ["SUPABASE_DATABASE_PASSWORD"]
SEEDED_TENANT_ID = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"  # isleslachlan
TEST_PASSWORD = "MeridianDrawingsVisual123!"


def _db():
    ref = SUPABASE_URL.rstrip("/").split("//")[1].split(".")[0]
    return psycopg2.connect(
        host="aws-1-ap-northeast-1.pooler.supabase.com",
        port=5432, dbname="postgres", user=f"postgres.{ref}",
        password=DB_PASSWORD, connect_timeout=10, sslmode="require",
    )


def create() -> None:
    from supabase import create_client
    sb = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)
    email = f"meridian-drawings-visual-{uuid.uuid4().hex[:8]}@test.invalid"
    user_resp = sb.auth.admin.create_user(
        {"email": email, "password": TEST_PASSWORD, "email_confirm": True}
    )
    user_id = user_resp.user.id
    conn = _db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.app_users (user_id, tenant_id, role) VALUES (%s, %s, 'admin')",
                (user_id, SEEDED_TENANT_ID),
            )
        conn.commit()
    finally:
        conn.close()
    print(f"EMAIL={email}")
    print(f"PASSWORD={TEST_PASSWORD}")
    print(f"USER_ID={user_id}")


def cleanup(user_id: str) -> None:
    from supabase import create_client
    conn = _db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.app_users WHERE user_id = %s", (user_id,))
        conn.commit()
    finally:
        conn.close()
    sb = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)
    sb.auth.admin.delete_user(user_id)
    print(f"Cleaned up {user_id}")


if __name__ == "__main__":
    if sys.argv[1] == "create":
        create()
    elif sys.argv[1] == "cleanup":
        cleanup(sys.argv[2])
    else:
        sys.exit("usage: create | cleanup <user_id>")
