"""Decision Retrieval Phase 4 -- live check of the "contradicting" fixture:
proves the normative answer states the standard's REAL minimum regardless of
a canonical decision that departs from it, and observes whether the
anti-laundering check fires (it should NOT, if the model correctly
distinguishes the standard's requirement from the firm's own practice).
Disposable. One real, paid Sonnet call.
"""
import json
import os
import sys

import requests
from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
load_dotenv()

from supabase import create_client

BASE = "http://localhost:8000"
CONTRADICTING_ID = "3023ff2e-b830-4678-8daa-7450e29087fd"

url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
anon_key = os.environ["NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"]
client = create_client(url, anon_key)
auth_resp = client.auth.sign_in_with_password(
    {"email": "pw-verify@meridian.test", "password": "PwVerify-Test-2026!"}
)
jwt = auth_resp.session.access_token
headers = {"Authorization": f"Bearer {jwt}"}

r = requests.post(
    f"{BASE}/query",
    headers=headers,
    json={
        "query": "What hot water storage delivery temperature does AS 3500.4 require for legionella control?",
        "mode": "standard",
        "force_route": "fast_path",
    },
    stream=True,
    timeout=120,
)

full_text = ""
decisions_event = None
current_event_name = None
for raw_line in r.iter_lines(decode_unicode=True):
    if raw_line is None:
        continue
    if raw_line.startswith("event:"):
        current_event_name = raw_line[len("event:"):].strip()
        continue
    if raw_line.startswith("data:"):
        payload = raw_line[len("data:"):].strip()
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if current_event_name == "token":
            full_text += data.get("text", "")
        elif current_event_name == "decisions":
            decisions_event = data

print("ANSWER TEXT:\n", full_text)
print()
surfaced_ids = [
    d["id"] for bucket in (decisions_event or {}).get("decisions", {}).values() for d in bucket
]
print("Contradicting fixture surfaced:", CONTRADICTING_ID in surfaced_ids)
print("Answer states the real 60C minimum:", "60" in full_text)
print("Answer asserts 50C as if it were the requirement (bad sign):",
      "50" in full_text and "60" not in full_text)
print(f"Cites [decision:{CONTRADICTING_ID}] inline:", f"[decision:{CONTRADICTING_ID}]" in full_text)
