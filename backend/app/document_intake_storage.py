"""Supabase Storage upload for tenant document submissions.

The first programmatic file-storage mechanism in this backend -- Phase 0's
reconnaissance found no upload endpoint, no Supabase Storage usage, and no
S3/blob SDK usage anywhere in application code; `documents/` (the licensed
corpus PDFs) is a manually-populated, gitignored local directory, unrelated
to this feature. Chosen over a local mounted volume because it reuses the
existing Supabase project (already backing Postgres/auth) with zero new
infrastructure, and behaves identically in local dev and the single-VPS
deploy.

Uses the `supabase` Python package (already a dependency, `supabase>=2.0.0`
in requirements.txt) via its Storage client -- previously only used in
disposable root-level `_*.py` scripts (seed_tester.py,
_drawings_phaseC_visual_check.py), never in application code. Connects with
SUPABASE_SECRET_KEY (service role), same posture as db.py's Postgres
connection -- backend-only, never exposed to the browser.

Object key convention: "submissions/{tenant_id}/{submission_id}/{filename}"
-- tenant_id as the leading path segment keeps every tenant's files under
their own prefix, useful if bucket-level policies are ever added later, even
though today's bucket is private and only this backend (service role) reads
or writes it.
"""

from __future__ import annotations

import os

from supabase import Client, create_client

SUBMISSIONS_BUCKET = "document-submissions"

_client: Client | None = None


def _get_client() -> Client:
    global _client
    if _client is None:
        url = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
        key = os.environ["SUPABASE_SECRET_KEY"]
        _client = create_client(url, key)
    return _client


def build_storage_key(tenant_id: str, submission_id: str, original_filename: str) -> str:
    return f"submissions/{tenant_id}/{submission_id}/{original_filename}"


def upload_submission_file(storage_key: str, content: bytes, content_type: str) -> None:
    """Upload file bytes to the submissions bucket at storage_key.

    Raises whatever the supabase-py client raises on failure (e.g. a
    storage.exceptions.StorageApiError) -- never caught here. The caller
    (the POST endpoint) has not yet written the database row at the point
    this is called, so a storage failure must abort the whole request
    rather than leave an orphaned DB row pointing at a file that was never
    actually written.
    """
    client = _get_client()
    client.storage.from_(SUBMISSIONS_BUCKET).upload(
        storage_key,
        content,
        {"content-type": content_type},
    )


def ensure_bucket_exists() -> None:
    """Idempotent bucket creation -- call once from a setup/verify script,
    never from a request path. Buckets are private by default (public=False)
    -- nothing about this feature needs a public URL; every read goes
    through this backend's own service-role client, same as every other
    Supabase-backed store in this codebase.
    """
    client = _get_client()
    existing = {b.name for b in client.storage.list_buckets()}
    if SUBMISSIONS_BUCKET not in existing:
        client.storage.create_bucket(SUBMISSIONS_BUCKET, options={"public": False})
