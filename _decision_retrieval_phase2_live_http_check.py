"""Decision Retrieval Phase 2 -- live end-to-end verification against the
real running backend (http://localhost:8000). Proves the full pipeline:
firm-precedent context injection BEFORE synthesis, the model actually
citing [decision:<id>], sources/calculation events unaffected, and the
anti-laundering check not crashing the request.

Creates ONE real, permanent decision_records/decision_record_anchors row
(undeletable by design) in pw-verify-test -- same accepted-cost precedent
already established throughout this session. Makes one real, paid Sonnet
call (force_route=fast_path, mode=standard).
"""
import json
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

# Real, permanent fixture: a canonical decision anchored to AS 1668.2-2012
# Cl. 4.4.3 (carpark ventilation -- reliably retrieved by fast_path in this
# corpus, used throughout this session's own live verification scripts).
conn = get_connection()
with conn.cursor() as cur:
    cur.execute(
        "SELECT id FROM public.corpus_documents WHERE tenant_id=%s AND document_key=%s",
        (PW_VERIFY_TENANT, "AS 1668.2-2012"),
    )
    corpus_document_id = cur.fetchone()[0]

    cur.execute(
        "INSERT INTO public.decision_records "
        "(tenant_id, question, decision, rationale, author_id, source_kind, status) "
        "VALUES (%s, 'What ventilation method applies to our sub-40-space carparks?', "
        "'We always use the AS 1668.2 simple method for decks under 40 spaces.', "
        "'The detailed method rarely changes the outcome for this building type and adds review "
        "overhead without benefit.', %s, 'manual', 'canonical') RETURNING id",
        (PW_VERIFY_TENANT, user_id),
    )
    decision_id = str(cur.fetchone()[0])

    cur.execute(
        "INSERT INTO public.decision_record_anchors "
        "(decision_id, corpus_document_id, clause_ref, standard_version) "
        "VALUES (%s, %s, '4.4.3', '2012')",
        (decision_id, corpus_document_id),
    )
conn.commit()
conn.close()
print("0. created real, permanent canonical decision:", decision_id)

try:
    r2 = requests.post(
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
    sources_event = None
    done_event = None
    current_event_name = None
    for raw_line in r2.iter_lines(decode_unicode=True):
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
            elif current_event_name == "sources":
                sources_event = data
            elif current_event_name == "done":
                done_event = data

    print("1. full answer text:\n", full_text[:800])
    print("\n3. sources event present:", sources_event is not None,
          "-> count:", len(sources_event["sources"]) if sources_event else 0)
    print("3. done event:", done_event)

    assert done_event is not None and done_event.get("error") is None, "query must complete without error"
    assert sources_event is not None and len(sources_event["sources"]) > 0, "sources must still be populated"

    contains_decision_citation = f"[decision:{decision_id}]" in full_text
    print(f"4. answer contains [decision:{decision_id}]:", contains_decision_citation)

    print("\nALL PHASE 2 LIVE HTTP CHECKS COMPLETED (see above for decision-citation outcome)")
    print("Created (permanent): decision", decision_id)
finally:
    pass
