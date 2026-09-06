"""Read/write access to public.user_profiles (Account & Settings Chrome
Rework -- Phase 1 read, Phase 2 adds discipline write + the canonical
options registry).

Deliberately a SEPARATE module from entitlements.py -- the same split
precedent_store.py already has from decisions_store.py, and
knowledge_hub_store.py from utils/knowledge_cards.py. public.user_profiles
has nothing to do with entitlement/binding resolution (public.app_users /
public.tenant_corpora); keeping the connection code and query here means a
profile-chrome change can never accidentally grow entitlements.py into
something corpus_gate-adjacent code touches.

get_user_discipline() treats a missing row as discipline=None, a normal and
expected state, NOT a missing-profile-record error -- the fail-loud
"missing profile record" guarantee for this feature is already provided
upstream, for free, by list_authorized_corpora() raising UnknownTenantError
against public.app_users (the entitlement record every real authenticated
user must already have) before this module is ever reached in the request
lifecycle. A genuine infrastructure failure (e.g. this table not existing
because the migration hasn't been applied yet) is a different psycopg2
error entirely and is deliberately NOT caught here -- it must propagate
loudly, never be folded into "discipline=None".

HARD INVARIANT, restated from this feature's own prompt: DISCIPLINE_OPTIONS
and the value stored/returned by this module must never be read by
retrieval, prompting, the router, or corpus_gate -- profile display and
(later) UI defaulting ONLY. If a future change makes any of those paths
import from this module, that is a defect, not a feature.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

import psycopg2
import psycopg2.extras

# Canonical discipline registry (Phase 2). THE single source of truth for
# valid discipline values -- backend/app/routers/me.py's write endpoint
# validates against this, and the frontend reads it (never hardcodes it)
# via GET /me/profile/options.
#
# Phase 0's reconnaissance found no existing canonical registry to reuse --
# three separate, mutually-inconsistent "discipline" concepts already exist
# in this codebase (rag/metadata_map.py's per-document set, corpus.py's
# per-corpus single value, and the Workspace project discipline set) and
# none is fit for "the person's own line of work" as this field is scoped.
# Per direct instruction, this registry's VALUES are drawn from the
# Workspace project discipline set (frontend/lib/types.ts's
# ProjectRecord.discipline, "hydraulic" | "mechanical" | "both") as the
# closest existing precedent already framed in plain "line of work" terms
# -- but this is a NEW, independent registry, not a reuse of that type or
# of ProjectContextForm.tsx/ProjectCreateForm.tsx's own hardcoded arrays.
# Those two files are UNCHANGED by this phase and still define their own
# local list -- a Workspace project's discipline and a person's own
# discipline are different concepts that happen to share a vocabulary
# today (see Phase 0's explicit warning not to conflate them); unifying
# their storage is a separate, deliberate decision this phase does not make
# unprompted.
UNDISCLOSED_DISCIPLINE = "undisclosed"

DISCIPLINE_OPTIONS: dict[str, str] = {
    "hydraulic": "Hydraulic",
    "mechanical": "Mechanical",
    "both": "Both",
    UNDISCLOSED_DISCIPLINE: "Prefer not to say",
}


def _connect():
    """Same connection recipe as entitlements.py's/precedent_store.py's own
    _connect() -- Supavisor session-mode pooler, IPv4, tenant-qualified
    user. Duplicated rather than imported: see this module's own docstring
    on why user_profiles is kept structurally separate.
    """
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    ref = urlparse(supabase_url).hostname.split(".")[0]
    host = os.environ.get("SUPABASE_POOLER_HOST", "aws-1-ap-northeast-1.pooler.supabase.com")
    return psycopg2.connect(
        host=host,
        port=5432,
        dbname="postgres",
        user=f"postgres.{ref}",
        password=os.environ["SUPABASE_DATABASE_PASSWORD"],
        connect_timeout=5,
        sslmode="require",
    )


def get_user_discipline(user_id: str) -> str | None:
    """Return the user's stored discipline, or None if they have no
    public.user_profiles row yet (expected for every user until a write
    endpoint exists) or the row exists but discipline was never set.

    Does not raise on a missing row -- see module docstring for why that is
    correct here and where the real fail-loud guarantee for an
    unprovisioned user actually lives.
    """
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT discipline FROM public.user_profiles WHERE user_id = %s",
                (user_id,),
            )
            row = cur.fetchone()
            return str(row["discipline"]) if row and row["discipline"] is not None else None
    finally:
        conn.close()


def set_user_discipline(user_id: str, discipline: str | None) -> None:
    """Set (or clear) the user's stored discipline.

    discipline=None means "unset" (a genuinely blank field, e.g. a value
    the user is clearing) and is distinct from UNDISCLOSED_DISCIPLINE (a
    real, explicit "I was asked and chose not to say" value) -- both are
    accepted here without complaint, since the field is optional and
    neither is an error state.

    Any other value not present in DISCIPLINE_OPTIONS raises ValueError --
    no coercion, no silent fallback to a default. The caller (the FastAPI
    route) is responsible for turning this into the appropriate HTTP error;
    this function only enforces the invariant.

    Upserts rather than requiring a pre-existing row -- a user's first
    write is exactly the moment public.user_profiles gets a row for them.
    """
    if discipline is not None and discipline not in DISCIPLINE_OPTIONS:
        raise ValueError(
            f"Unrecognised discipline {discipline!r}. Valid values: "
            f"{sorted(DISCIPLINE_OPTIONS)} or null to unset."
        )

    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.user_profiles (user_id, discipline, updated_at)
                VALUES (%s, %s, now())
                ON CONFLICT (user_id) DO UPDATE
                    SET discipline = EXCLUDED.discipline, updated_at = now()
                """,
                (user_id, discipline),
            )
        conn.commit()
    finally:
        conn.close()
