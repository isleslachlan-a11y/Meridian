"""Append-mode JSONL store for public demo-request form submissions
(Prompt 28 D3). Same convention as feedback.jsonl/logs/query_log.jsonl --
one JSON object per line, append-only, no external service.
"""

from __future__ import annotations

import datetime
import json
import os

DEMO_REQUESTS_LOG = os.path.join("logs", "demo_requests.jsonl")


def log_demo_request(name: str, email: str, firm: str, discipline: str) -> None:
    entry = {
        "timestamp": datetime.datetime.now().isoformat(),
        "name": name,
        "email": email,
        "firm": firm,
        "discipline": discipline,
    }
    os.makedirs(os.path.dirname(DEMO_REQUESTS_LOG), exist_ok=True)
    with open(DEMO_REQUESTS_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
