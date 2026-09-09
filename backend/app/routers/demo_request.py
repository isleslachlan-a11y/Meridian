"""POST /demo-request -- the public marketing page's demo-request form
(Prompt 28 D3, extended by the demo-request-email prompt). Fully additive:
new router, new Pydantic model, new append-mode log file. Does not touch
query/feedback/calculator logic.

Store-first, email-second (hard constraint from the demo-request-email
prompt): log_demo_request() -- the source of truth, unchanged from Prompt
28 -- always runs first and its outcome is what determines the HTTP
response. send_notification_email() runs after, wrapped so its failure
(missing Resend config, network error, non-2xx) can never turn a
successfully-stored lead into an error response to the client, and can
never lose the stored lead either way.

Abuse protection, both new here:
  - Honeypot: `website` field. Real users never see or fill it (hidden,
    aria-hidden, tabIndex=-1 in DemoRequestForm.tsx); a filled value means a
    bot filled every visible field. Silently returns the same {"status":
    "ok"} a real submission gets -- never stores, never emails, never tips
    the caller off that it was caught (which could just make a bot adapt).
  - Rate limit: 5 requests / hour / client IP (backend/app/rate_limit.py,
    in-memory -- see that module's own limitations note). Returns 429 with
    a clean error body the frontend's existing errorMessage state renders.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr, field_validator

from backend.app.demo_request_logging import log_demo_request
from backend.app.email_sender import send_notification_email
from backend.app.rate_limit import check_rate_limit

router = APIRouter(tags=["demo-request"])

_RATE_LIMIT_MAX_REQUESTS = 5
_RATE_LIMIT_WINDOW_S = 3600  # 1 hour


class DemoRequestBody(BaseModel):
    name: str
    email: EmailStr
    firm: str
    discipline: str
    # Honeypot -- deliberately NOT part of DemoRequestForm.tsx's visible,
    # content-driven `fields` list (content/demo-page.ts). A real browser
    # user never populates this; only a bot filling every input on the page
    # would. Optional/defaulted so this model change can't break anything
    # that doesn't send it.
    website: str = ""

    @field_validator("name", "firm", "discipline")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


def _client_ip(request: Request) -> str:
    # Prefer X-Forwarded-For (first hop) when behind a proxy/load balancer;
    # fall back to the direct connecting client. Best-effort identifier for
    # a low-stakes rate limit, not an auth/security-critical trust decision.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.post("/demo-request")
def demo_request(req: DemoRequestBody, request: Request) -> dict:
    if req.website.strip():
        # Honeypot tripped -- silently no-op. Same response shape as a
        # genuine success so an automated caller gets no signal it was caught.
        return {"status": "ok"}

    if not check_rate_limit(_client_ip(request), _RATE_LIMIT_MAX_REQUESTS, _RATE_LIMIT_WINDOW_S):
        raise HTTPException(status_code=429, detail="Too many requests. Please try again later.")

    # Source of truth. Always runs, and its outcome (not the email below)
    # is what determines the response -- an exception here legitimately
    # should surface as a 500, since the lead was NOT captured.
    log_demo_request(name=req.name, email=req.email, firm=req.firm, discipline=req.discipline)

    # Best-effort notification. send_notification_email() never raises --
    # see its own docstring -- but this is wrapped anyway as defense in
    # depth: a bug in that module must never turn an already-stored lead
    # into an error response.
    try:
        send_notification_email(
            subject=f"New demo request — {req.firm} ({req.discipline})",
            text_body=(
                f"Name: {req.name}\n"
                f"Email: {req.email}\n"
                f"Firm: {req.firm}\n"
                f"Discipline: {req.discipline}\n"
            ),
            html_body=(
                f"<p><strong>Name:</strong> {req.name}</p>"
                f"<p><strong>Email:</strong> {req.email}</p>"
                f"<p><strong>Firm:</strong> {req.firm}</p>"
                f"<p><strong>Discipline:</strong> {req.discipline}</p>"
            ),
        )
    except Exception:  # noqa: BLE001 -- see module docstring: must never affect the response
        pass

    return {"status": "ok"}
