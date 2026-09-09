"""Transactional email via Resend's HTTP API (demo-request notifications).

Plain httpx POST against Resend's REST API rather than the `resend` SDK --
one endpoint, no need for a new dependency (httpx is already transitively
available via the `anthropic` SDK; listed explicitly in requirements.txt by
this module's addition so that stays true on purpose, not by accident).

Hard constraint from the demo-request-email prompt: email is a best-effort
NOTIFICATION, never the record. send_notification_email() never raises --
any failure (missing API key, network error, non-2xx from Resend) is caught,
logged to stderr, and reported back as a bool so the caller can log it, but
the caller must NOT let an email failure affect whether the lead was
considered successfully submitted. The lead record (logs/demo_requests.jsonl,
written by demo_request_logging.py) is the source of truth and is always
written first, independent of this module's outcome.
"""

from __future__ import annotations

import os
import sys

import httpx

RESEND_API_URL = "https://api.resend.com/emails"
_TIMEOUT_S = 10.0


def send_notification_email(subject: str, text_body: str, html_body: str) -> bool:
    """Best-effort send. Returns True on a confirmed 2xx from Resend, False
    on any failure (including missing config) -- never raises.

    Reads config from env on every call rather than at import time, so a
    missing/placeholder RESEND_API_KEY during initial wiring doesn't crash
    module import -- it just makes every send attempt a logged no-op until
    the real key is added.
    """
    api_key = os.environ.get("RESEND_API_KEY", "")
    from_addr = os.environ.get("DEMO_REQUEST_FROM_EMAIL", "")
    to_addrs = [
        addr.strip()
        for addr in os.environ.get("DEMO_REQUEST_NOTIFY_TO", "").split(",")
        if addr.strip()
    ]

    if not api_key or not from_addr or not to_addrs:
        print(
            "[email_sender] Skipped send -- RESEND_API_KEY/DEMO_REQUEST_FROM_EMAIL/"
            "DEMO_REQUEST_NOTIFY_TO not fully configured. Lead was still stored "
            "(source of truth); this is only the notification email.",
            file=sys.stderr,
        )
        return False

    try:
        response = httpx.post(
            RESEND_API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "from": from_addr,
                "to": to_addrs,
                "subject": subject,
                "text": text_body,
                "html": html_body,
            },
            timeout=_TIMEOUT_S,
        )
        if response.status_code // 100 != 2:
            print(
                f"[email_sender] Resend returned {response.status_code}: "
                f"{response.text[:500]}",
                file=sys.stderr,
            )
            return False
        return True
    except httpx.HTTPError as exc:
        print(f"[email_sender] Send failed (network/HTTP error): {exc}", file=sys.stderr)
        return False
