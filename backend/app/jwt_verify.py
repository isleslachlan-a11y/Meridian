"""JWT verification for Meridian (Prompt 32 Phase 3).

Verifies Supabase-issued JWTs locally via JWKS — no per-request round-trip
to Supabase. The PyJWKClient caches the key set for 10 minutes (lifespan=600),
so the JWKS endpoint is called at most once every 10 minutes under normal load.

The signing algorithm is auto-detected from the key type declared in the JWK
(algorithm_name), so this module works whether the Supabase project uses ES256
(asymmetric, recommended) or the legacy HS256 (symmetric) configuration.

Raises AuthenticationError — mapped to 401 in main.py — on any of:
  - missing or malformed Authorization header
  - invalid/forged signature
  - expired token
  - wrong issuer (not this Supabase project)
  - wrong audience (not "authenticated")
"""

from __future__ import annotations

import os
from typing import Any

import jwt
from jwt import PyJWKClient

_SUPABASE_URL = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
_ISSUER = f"{_SUPABASE_URL}/auth/v1"
_JWKS_URL = f"{_ISSUER}/.well-known/jwks.json"
_AUDIENCE = "authenticated"

# PyJWKClient handles JWKS caching internally; lifespan=600 → 10-minute TTL.
_jwks_client = PyJWKClient(_JWKS_URL, cache_jwk_set=True, lifespan=600)


class AuthenticationError(Exception):
    """Raised when a JWT is missing, malformed, expired, or fails verification.
    Never caught and silently downgraded — callers must handle it or let it
    propagate to the 401 handler in main.py.
    """


def verify_jwt(authorization: str | None) -> dict[str, Any]:
    """Verify a Bearer JWT from the Authorization header.

    Returns the decoded payload dict (sub, email, role, exp, iat, etc.).
    Raises AuthenticationError on any problem — never returns a partial or
    unverified payload.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise AuthenticationError(
            "Missing or malformed Authorization header (expected: Bearer <token>)"
        )

    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise AuthenticationError("Empty token in Authorization header")

    try:
        signing_key = _jwks_client.get_signing_key_from_jwt(token)
        payload: dict[str, Any] = jwt.decode(
            token,
            signing_key.key,
            algorithms=[signing_key.algorithm_name],
            audience=_AUDIENCE,
            issuer=_ISSUER,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired") from exc
    except jwt.InvalidAudienceError as exc:
        raise AuthenticationError(
            f"Invalid token audience (expected '{_AUDIENCE}')"
        ) from exc
    except jwt.InvalidIssuerError as exc:
        raise AuthenticationError(
            f"Invalid token issuer (expected '{_ISSUER}')"
        ) from exc
    except (jwt.PyJWTError, Exception) as exc:
        raise AuthenticationError(f"Token verification failed: {exc}") from exc

    return payload
