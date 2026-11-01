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

import psycopg2.extras

from db import get_connection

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

# Answer surface chrome, Phase 2 -- the current terms version. The ONLY
# source of truth for what "current" means; bump this string (and only this
# string) to re-prompt every user regardless of what they previously
# accepted. GET /me/profile compares a user's stored terms_accepted_version
# against this value; the frontend never hardcodes it, it reads
# ProfileInfo.terms_current_version.
TERMS_VERSION = "2026-09-08"


def get_user_discipline(user_id: str) -> str | None:
    """Return the user's stored discipline, or None if they have no
    public.user_profiles row yet (expected for every user until a write
    endpoint exists) or the row exists but discipline was never set.

    Does not raise on a missing row -- see module docstring for why that is
    correct here and where the real fail-loud guarantee for an
    unprovisioned user actually lives.
    """
    conn = get_connection()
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

    conn = get_connection()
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


def get_terms_acceptance(user_id: str) -> str | None:
    """Return the terms version this user has accepted, or None if they
    have no public.user_profiles row yet or have never accepted any
    version -- both normal, expected states (every user before this
    feature shipped), not errors. Compare the return value against
    TERMS_VERSION at the call site to decide whether re-acceptance is due;
    this function does not make that decision itself.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT terms_accepted_version FROM public.user_profiles WHERE user_id = %s",
                (user_id,),
            )
            row = cur.fetchone()
            return str(row["terms_accepted_version"]) if row and row["terms_accepted_version"] else None
    finally:
        conn.close()


def record_terms_acceptance(user_id: str) -> None:
    """Record that the caller has just accepted TERMS_VERSION, now, at the
    current timestamp. Always records the CURRENT version -- there is no
    parameter to accept an older or arbitrary version, since acceptance is
    only ever meaningful against whatever text the user was actually shown.

    Upserts, same as set_user_discipline() -- a user's first acceptance is
    exactly the moment public.user_profiles gets a row for them, same as
    their first discipline write.
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.user_profiles (user_id, terms_accepted_version, terms_accepted_at, updated_at)
                VALUES (%s, %s, now(), now())
                ON CONFLICT (user_id) DO UPDATE
                    SET terms_accepted_version = EXCLUDED.terms_accepted_version,
                        terms_accepted_at = EXCLUDED.terms_accepted_at,
                        updated_at = now()
                """,
                (user_id, TERMS_VERSION),
            )
        conn.commit()
    finally:
        conn.close()


def compute_initials(display_name: str | None) -> str | None:
    """Server-side initials derivation -- moved here from
    backend/app/routers/me.py (Account & Settings Chrome Rework, where it
    was originally added for the caller's own avatar) so it can be shared
    with Conversation ownership and visibility's author-attribution
    display, which needs to derive initials for OTHER users, not just the
    request's own caller. Single source of truth for both call sites now.

    Two characters maximum. None if there is no display name to derive
    from -- never a fabricated fallback (e.g. derived from email or
    organisation name instead).

    First letter of the first word + first letter of the last word when
    there's more than one word; the first (up to) two letters of the word
    itself when there's exactly one. Always uppercased.
    """
    if not display_name:
        return None
    words = display_name.split()
    if not words:
        return None
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[-1][0]).upper()


def get_display_names(user_ids: list[str]) -> dict[str, str | None]:
    """Best-effort display name for each of the given user ids, read from
    auth.users.raw_user_meta_data -- the same underlying column a JWT's
    user_metadata claim is generated from (see
    routers/me.py's _extract_display_name(), which reads it from the
    CALLER's own JWT; this function reads it directly from Postgres for
    ARBITRARY other users, since there is no JWT for anyone but the current
    caller to decode).

    Checks both "full_name" and "name", same as _extract_display_name() --
    neither Supabase nor this project's invite process enforces a single
    convention. Returns None (never a fabricated fallback) for a user_id
    with no matching key, no auth.users row at all, or an empty list of
    user_ids. Conversation ownership and visibility's own "threads with no
    recorded author display as unattributed rather than inventing one" rule
    depends on this never guessing.
    """
    if not user_ids:
        return {}
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT id::text, raw_user_meta_data FROM auth.users WHERE id = ANY(%s::uuid[])",
                (user_ids,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    result: dict[str, str | None] = {uid: None for uid in user_ids}
    for row in rows:
        meta = row["raw_user_meta_data"] or {}
        for key in ("full_name", "name"):
            value = meta.get(key)
            if isinstance(value, str) and value.strip():
                result[row["id"]] = value.strip()
                break
    return result
