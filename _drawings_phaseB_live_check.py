"""Drawing Library Phase B -- live check against the real FastAPI app + real
Postgres drawings table, via FastAPI's TestClient with a dependency override
on get_request_context.

Why an override instead of a real JWT: backend/app/entitlements.py (the
EXISTING, shared auth dependency every protected route already uses) connects
to Postgres via the direct db.{ref}.supabase.co host, which is AAAA-only and
doesn't resolve in this sandbox (no working IPv6 stack -- same DNS failure
hit in Phase A, see _drawings_phaseA_apply.py). That's a pre-existing
environment limitation affecting every protected route's entitlement lookup,
not something this change introduced -- fixing entitlements.py's connection
method is out of scope for the Drawing Library work and touches a shared
auth module, so this script overrides get_request_context() (FastAPI's
standard testing seam) to supply a resolved RequestContext directly, and lets
every actual query hit the real drawings_store.py -> real Postgres table.

The one case that must NOT use the override -- "missing Authorization header
-> 401" -- exercises the real dependency chain up to jwt_verify.py, which
fails before any DB connection is attempted (see jwt_verify.py: a missing
header raises AuthenticationError immediately), so it doesn't hit the DNS
issue and is tested against the real, un-overridden app.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _drawings_phaseB_live_check.py
"""
from __future__ import annotations

import sys
import uuid

from dotenv import load_dotenv

load_dotenv()

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.context import RequestContext, get_request_context  # noqa: E402
from backend.app.main import app  # noqa: E402
from corpus_gate import BindingMode  # noqa: E402

SEEDED_TENANT_ID = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"  # isleslachlan, holds Phase A fixtures


def _ok(msg: str) -> None:
    print(f"  [PASS] {msg}")


def _fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")
    sys.exit(1)


def _fake_context() -> RequestContext:
    return RequestContext(
        tenant_id=SEEDED_TENANT_ID,
        user_id="phaseB-check",
        corpus_id="bse",
        binding_mode=BindingMode.PRODUCTION,
        corpus_watermark=False,
    )


def main() -> None:
    client = TestClient(app)

    # (7) Missing Authorization header -> 401, against the REAL (un-overridden)
    # dependency chain -- proves fail-loud auth still gates this router.
    print("(1) GET /api/drawings/search with no Authorization header (real auth chain)...")
    r = client.get("/api/drawings/search")
    if r.status_code != 401:
        _fail(f"expected 401, got {r.status_code}: {r.text}")
    _ok("missing auth correctly returns 401, not an empty list")

    # Everything below uses the override -- see module docstring for why.
    app.dependency_overrides[get_request_context] = _fake_context
    try:
        print("\n(2) GET /api/drawings/search (no filters)...")
        r = client.get("/api/drawings/search")
        if r.status_code != 200:
            _fail(f"expected 200, got {r.status_code}: {r.text}")
        rows = r.json()
        if len(rows) != 10:
            _fail(f"expected 10 seeded rows, got {len(rows)}")
        for row in rows:
            if "tier" not in row or "validation_status" not in row:
                _fail("response record missing tier/validation_status")
        _ok(f"{len(rows)} rows returned, each carries tier + validation_status")
        sample = rows[0]
        print("  Sample record:", {k: sample[k] for k in ("drawing_no", "title", "tier", "validation_status")})

        print("\n(3) GET /api/drawings/search?tier=project_precedent...")
        r = client.get("/api/drawings/search", params={"tier": "project_precedent"})
        rows = r.json()
        if r.status_code != 200 or len(rows) != 5 or any(row["tier"] != "project_precedent" for row in rows):
            _fail(f"expected 5 project_precedent rows, got {r.status_code}: {rows}")
        _ok(f"{len(rows)} project_precedent rows returned")

        print("\n(4) GET /api/drawings/search?tier=standard_detail&discipline=mechanical...")
        r = client.get("/api/drawings/search", params={"tier": "standard_detail", "discipline": "mechanical"})
        rows = r.json()
        if r.status_code != 200 or len(rows) != 2:
            _fail(f"expected 2 rows (standard_detail x mechanical), got {r.status_code}: {rows}")
        _ok(f"combined tier+discipline filter returned {len(rows)} rows")

        print("\n(5) GET /api/drawings/search?q=carpark jet fan...")
        r = client.get("/api/drawings/search", params={"q": "carpark jet fan"})
        rows = r.json()
        if r.status_code != 200 or len(rows) != 2:
            _fail(f"expected 2 matches, got {r.status_code}: {rows}")
        _ok(f"FTS query matched {len(rows)} rows: {[row['drawing_no'] for row in rows]}")

        print("\n(6) GET /api/drawings/{id}...")
        target_id = rows[0]["id"]
        r = client.get(f"/api/drawings/{target_id}")
        if r.status_code != 200 or r.json()["id"] != target_id:
            _fail(f"detail lookup failed: {r.status_code}: {r.text}")
        _ok(f"detail lookup returned {r.json()['drawing_no']}")

        print("\n(7) GET /api/drawings/{random-uuid} (should 404)...")
        r = client.get(f"/api/drawings/{uuid.uuid4()}")
        if r.status_code != 404:
            _fail(f"expected 404, got {r.status_code}")
        _ok("unknown id correctly returns 404")

        print("\n(8) GET /api/drawings/search?tier=not_a_real_tier (should 422)...")
        r = client.get("/api/drawings/search", params={"tier": "not_a_real_tier"})
        if r.status_code != 422:
            _fail(f"expected 422, got {r.status_code}: {r.text}")
        _ok("unknown tier value correctly returns 422 (Literal-typed query param)")

        print("\n(9) GET /api/drawings/search?discipline=plumbing (should 422)...")
        r = client.get("/api/drawings/search", params={"discipline": "plumbing"})
        if r.status_code != 422:
            _fail(f"expected 422, got {r.status_code}: {r.text}")
        _ok("unknown discipline value correctly returns 422")

        # Cross-tenant isolation: a drawing_id that exists but under a
        # DIFFERENT tenant_id must 404, not 403 (avoids leaking existence).
        print("\n(10) Cross-tenant isolation: real id under a fake different tenant_id...")
        app.dependency_overrides[get_request_context] = lambda: RequestContext(
            tenant_id=str(uuid.uuid4()), user_id="other-tenant-check",
            corpus_id="bse", binding_mode=BindingMode.PRODUCTION, corpus_watermark=False,
        )
        r = client.get(f"/api/drawings/{target_id}")
        if r.status_code != 404:
            _fail(f"expected 404 for cross-tenant lookup, got {r.status_code}: {r.text}")
        _ok("drawing belonging to a different tenant correctly 404s, not 403 (no existence leak)")

    finally:
        app.dependency_overrides.clear()

    print(f"\n{'-'*60}")
    print("All Phase B checks passed.")


if __name__ == "__main__":
    main()
