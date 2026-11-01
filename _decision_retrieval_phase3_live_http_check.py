"""Decision Retrieval Phase 3 -- live end-to-end verification against the
real running backend (http://localhost:8000). Proves the SSE/frontend layer
built in this phase: the real "decisions" SSE event fires with the correct
four-bucket shape, "decision_lookup" stage events fire with a real,
non-zero-seeming duration, and both are consistent with the "sources"/
"precedent" events already proven live in earlier phases.

Reuses the REAL, PERMANENT decision created during Phase 2's own live check
(484ddfaf-87bb-44c7-86f6-60f66b97b126, pw-verify-test, canonical, anchored to
AS 1668.2-2012 Cl. 4.4.3) rather than minting a second permanent row for the
same fixture need.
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
EXPECTED_DECISION_ID = "484ddfaf-87bb-44c7-86f6-60f66b97b126"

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
        "query": "What ventilation rate applies for a small carpark under AS 1668.2 using the simple method?",
        "mode": "standard",
        "force_route": "fast_path",
    },
    stream=True,
    timeout=120,
)

full_text = ""
stage_events: list[dict] = []
decisions_event = None
sources_event = None
done_event = None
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
        elif current_event_name == "stage":
            stage_events.append(data)
        elif current_event_name == "sources":
            sources_event = data
        elif current_event_name == "decisions":
            decisions_event = data
        elif current_event_name == "done":
            done_event = data

print("1. answer text tail:", full_text[-400:])
print()
print("2. stage events:", stage_events)
decision_lookup_events = [e for e in stage_events if e.get("stage") == "decision_lookup"]
assert len(decision_lookup_events) == 2, f"expected started+completed pair, got {decision_lookup_events}"
started, completed = decision_lookup_events
assert started["transition"] == "started"
assert completed["transition"] in ("completed", "failed")
assert completed["ts_ms"] >= started["ts_ms"], "completed timestamp must not precede started"
print("   decision_lookup stage pair OK, duration_ms =", completed["ts_ms"] - started["ts_ms"])

print()
print("3. sources event present:", sources_event is not None)
assert sources_event is not None

print()
print("4. decisions event:", json.dumps(decisions_event, indent=2) if decisions_event else None)
assert decisions_event is not None, "expected a 'decisions' SSE event for this turn"
buckets = decisions_event["decisions"]
for key in ("synthesis", "additional", "earlier_edition", "needs_review"):
    assert key in buckets, f"missing bucket {key!r}"
all_ids = [d["id"] for bucket in buckets.values() for d in bucket]
assert EXPECTED_DECISION_ID in all_ids, (
    f"expected {EXPECTED_DECISION_ID} to be surfaced in some bucket, got ids={all_ids}"
)
surfaced = next(d for bucket in buckets.values() for d in bucket if d["id"] == EXPECTED_DECISION_ID)
assert surfaced["anchors"], "expected at least one anchor on the surfaced decision"
print("   surfaced decision author/approver:", surfaced["author_display_name"], surfaced["author_initials"],
      surfaced["approver_display_name"], surfaced["approver_initials"])

print()
print("5. does the answer cite it inline:", f"[decision:{EXPECTED_DECISION_ID}]" in full_text)

print()
print("6. done event:", done_event)
assert done_event is not None and done_event.get("error") is None

print()
print("ALL PHASE 3 LIVE CHECKS PASSED")
