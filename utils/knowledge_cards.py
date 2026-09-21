"""
Meridian — Knowledge card data model and storage.

Repointed from the flat knowledge_cards.json file to tenant-scoped Postgres
(Knowledge Hub migration, Phase 2). knowledge_cards.json is retained on disk
as a backup only -- it is never read or written by this module anymore, and
must not be reintroduced as a write target.

Every function's PUBLIC CONTRACT (signature, defaults, return shape) is
preserved exactly as it was for the JSON-backed version, so
streamlit_app/pages/03_Knowledge_Hub.py and utils/seed_cards.py keep working
completely unchanged -- both call these functions with zero tenant_id
arguments today, and continue to. Each function gained one new trailing
optional keyword, `tenant_id: str | None = None`; when omitted, it resolves
to MERIDIAN_DEFAULT_TENANT_ID (required env var -- fails loud, never
guesses "the sole tenant", since more than one tenant already exists in this
project). A future caller with real tenant context (e.g. a FastAPI route)
can pass tenant_id explicitly.

One pre-existing quirk, preserved deliberately rather than "fixed": the
former load_cards() docstring said "pinned first, then updated_at
descending", but the actual sort was ascending overall on
(not pinned, updated_at) -- i.e. oldest-updated-first within each pin tier,
not newest-first. That is the real, observable behaviour Streamlit has
always shown, so this version reproduces it exactly (see load_cards()).

get_all_topics/get_all_tags/get_all_disciplines are pure functions over an
already-fetched card list and are completely unchanged -- they never talk to
storage.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Optional

import psycopg2.extras
from dotenv import load_dotenv

from db import announce_mode, check_connection, get_connection

# Neither streamlit_app/app.py nor streamlit_app/pages/03_Knowledge_Hub.py
# import config.py (the module that normally calls load_dotenv() for the
# rest of the app) -- the JSON-backed version of this module never needed
# any env var, so that gap was invisible. Now that this module talks to
# Postgres directly, it must not depend on some OTHER page having been
# visited first in the same Streamlit session to populate os.environ.
# Confirmed live: navigating straight to /Knowledge_Hub as the first page in
# a fresh session raised "MERIDIAN_DEFAULT_TENANT_ID is not set" even with a
# correct .env, purely because load_dotenv() had never run yet. Calling it
# here, at import time, is idempotent and safe regardless of what else has
# or hasn't already loaded it.
load_dotenv()

# Single connection factory, Phase 2: Streamlit has no equivalent of
# FastAPI's lifespan startup hook, so this module's own first import is the
# closest thing this entry point has to "process startup" -- resolve +
# validate + log the active Postgres connection mode here, same as
# backend/app/main.py's lifespan() does for the FastAPI process. Raises
# uncaught on purpose: a misconfigured mode should stop this page from
# loading at all, not fail confusingly on the first card fetch.
announce_mode()

# Single connection factory, Phase 4: same reasoning as
# backend/app/main.py's lifespan() -- announce_mode() only validates
# configuration, it never actually reaches Postgres. One real connection +
# trivial query here, at import time, means a genuinely unreachable
# database is caught the moment this page loads, not on the first card
# fetch a user happens to trigger.
check_connection()

CARDS_FILE = "knowledge_cards.json"  # retained on disk as a backup only -- not read/written here

DISCIPLINE_COLOURS: dict[str, str] = {
    "mechanical":  "#00B4A0",   # Teal — Meridian brand
    "hydraulic":   "#2E86AB",   # Blue
    "fire":        "#E84855",   # Red
    "electrical":  "#F5A623",   # Amber — Meridian brand
    "general":     "#6B7280",   # Grey
}

TOPIC_ICONS: dict[str, str] = {
    "duct":          "💨",
    "pipe":          "🔧",
    "heat":          "🌡️",
    "load":          "📊",
    "ventilation":   "🌀",
    "pressure":      "⚡",
    "water":         "💧",
    "drainage":      "🚿",
    "fire":          "🔥",
    "refrigerant":   "❄️",
    "psychrometric": "📈",
    "compliance":    "✅",
    "commissioning": "🔩",
    "energy":        "⚡",
    "cooling":       "❄️",
    "heating":       "🌡️",
    "pump":          "⚙️",
    "fan":           "💨",
    "backflow":      "🛡️",
    "legionella":    "🦠",
    "stormwater":    "🌧️",
    "default":       "📋",
}

_SELECT_COLUMNS = """
    id::text, title, topic, discipline, tags, summary, content, source,
    source_page, pinned, ai_generated, colour, icon,
    created_at::text, updated_at::text
"""

# Columns update_card() is allowed to write -- whitelisted against the exact
# fields streamlit_app/pages/03_Knowledge_Hub.py's edit form and pin-toggle
# actually send, so an arbitrary key in `updates` can never reach raw SQL.
_UPDATABLE_COLUMNS = {
    "title", "topic", "discipline", "tags", "summary", "content", "source",
    "source_page", "pinned", "ai_generated", "colour", "icon",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _assign_icon(title: str) -> str:
    title_lower = title.lower()
    for keyword, icon in TOPIC_ICONS.items():
        if keyword == "default":
            continue
        if keyword in title_lower:
            return icon
    return TOPIC_ICONS["default"]


def _resolve_tenant(tenant_id: str | None) -> str:
    if tenant_id:
        return tenant_id
    default = os.environ.get("MERIDIAN_DEFAULT_TENANT_ID")
    if not default:
        raise RuntimeError(
            "MERIDIAN_DEFAULT_TENANT_ID is not set and no tenant_id was passed. "
            "Set it in .env to the tenant Streamlit's Knowledge Hub should use "
            "-- there is more than one tenant in this project, so this can no "
            "longer be guessed as 'the sole tenant'."
        )
    return default


def load_cards(tenant_id: str | None = None) -> list[dict]:
    """Load all cards for a tenant.

    Sort order: pinned first, then by updated_at -- reproducing the exact
    (not-quite-as-documented) sort the JSON-backed version always actually
    performed: ascending overall on (not pinned, updated_at), i.e.
    oldest-updated-first within each pin tier. See module docstring.
    """
    tid = _resolve_tenant(tenant_id)
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_SELECT_COLUMNS} FROM public.knowledge_cards WHERE tenant_id = %s",
                (tid,),
            )
            cards = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    return sorted(
        cards,
        key=lambda c: (not c.get("pinned", False), c.get("updated_at", "")),
        reverse=False,
    )


def save_cards(cards: list[dict], tenant_id: str | None = None) -> None:
    """Bulk-upsert cards for a tenant. No external caller uses this today
    (only add_card/update_card/delete_card called it internally in the
    JSON-backed version, to persist the full rewritten list) -- kept as a
    reasonable bulk-upsert analog rather than removed outright, in case
    something external relies on the public name.
    """
    tid = _resolve_tenant(tenant_id)
    if not cards:
        return
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            for card in cards:
                _upsert_one(cur, card, tid)
        conn.commit()
    finally:
        conn.close()


def _upsert_one(cur, card: dict, tenant_id: str) -> None:
    """INSERT ... ON CONFLICT (id) DO UPDATE -- used by save_cards() and the
    Phase 2 data migration script. card['id'] must already be a valid UUID
    string (add_card() always assigns one before this is reached).
    """
    cur.execute(
        """
        INSERT INTO public.knowledge_cards
            (id, tenant_id, title, topic, discipline, tags, summary, content,
             source, source_page, pinned, ai_generated, colour, icon,
             created_at, updated_at)
        VALUES (%(id)s, %(tenant_id)s, %(title)s, %(topic)s, %(discipline)s,
                %(tags)s, %(summary)s, %(content)s, %(source)s,
                %(source_page)s, %(pinned)s, %(ai_generated)s, %(colour)s,
                %(icon)s, %(created_at)s, %(updated_at)s)
        ON CONFLICT (id) DO UPDATE SET
            title = EXCLUDED.title, topic = EXCLUDED.topic,
            discipline = EXCLUDED.discipline, tags = EXCLUDED.tags,
            summary = EXCLUDED.summary, content = EXCLUDED.content,
            source = EXCLUDED.source, source_page = EXCLUDED.source_page,
            pinned = EXCLUDED.pinned, ai_generated = EXCLUDED.ai_generated,
            colour = EXCLUDED.colour, icon = EXCLUDED.icon,
            updated_at = EXCLUDED.updated_at
        """,
        {
            "id": card["id"],
            "tenant_id": tenant_id,
            "title": card.get("title", ""),
            "topic": card.get("topic", ""),
            "discipline": card.get("discipline", "general"),
            "tags": card.get("tags") or [],
            "summary": card.get("summary", ""),
            "content": card.get("content", ""),
            "source": card.get("source", ""),
            "source_page": card.get("source_page", ""),
            "pinned": card.get("pinned", False),
            "ai_generated": card.get("ai_generated", False),
            "colour": card.get("colour"),
            "icon": card.get("icon"),
            "created_at": card.get("created_at") or _now_iso(),
            "updated_at": card.get("updated_at") or _now_iso(),
        },
    )


def get_card(card_id: str, tenant_id: str | None = None) -> Optional[dict]:
    """Return the card with matching id (scoped to tenant), or None."""
    tid = _resolve_tenant(tenant_id)
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_SELECT_COLUMNS} FROM public.knowledge_cards WHERE id = %s AND tenant_id = %s",
                (card_id, tid),
            )
            row = cur.fetchone()
            return dict(row) if row else None
    finally:
        conn.close()


def add_card(card: dict, tenant_id: str | None = None) -> dict:
    """Add a new card. Generates id, timestamps, colour, and icon if missing
    -- identical default-filling logic to the JSON-backed version."""
    import uuid as _uuid

    tid = _resolve_tenant(tenant_id)
    now = _now_iso()
    card = dict(card)
    card.setdefault("id", str(_uuid.uuid4()))
    card.setdefault("created_at", now)
    card.setdefault("updated_at", now)
    card.setdefault("pinned", False)
    card.setdefault("ai_generated", False)
    card.setdefault("source_page", "")

    discipline = card.get("discipline", "general")
    card.setdefault("colour", DISCIPLINE_COLOURS.get(discipline, DISCIPLINE_COLOURS["general"]))
    card.setdefault("icon", _assign_icon(card.get("title", "")))

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                INSERT INTO public.knowledge_cards
                    (id, tenant_id, title, topic, discipline, tags, summary,
                     content, source, source_page, pinned, ai_generated,
                     colour, icon, created_at, updated_at)
                VALUES (%(id)s, %(tenant_id)s, %(title)s, %(topic)s,
                        %(discipline)s, %(tags)s, %(summary)s, %(content)s,
                        %(source)s, %(source_page)s, %(pinned)s,
                        %(ai_generated)s, %(colour)s, %(icon)s,
                        %(created_at)s, %(updated_at)s)
                RETURNING {_SELECT_COLUMNS}
                """,
                {
                    "id": card["id"],
                    "tenant_id": tid,
                    "title": card.get("title", ""),
                    "topic": card.get("topic", ""),
                    "discipline": discipline,
                    "tags": card.get("tags") or [],
                    "summary": card.get("summary", ""),
                    "content": card.get("content", ""),
                    "source": card.get("source", ""),
                    "source_page": card.get("source_page", ""),
                    "pinned": card["pinned"],
                    "ai_generated": card["ai_generated"],
                    "colour": card["colour"],
                    "icon": card["icon"],
                    "created_at": card["created_at"],
                    "updated_at": card["updated_at"],
                },
            )
            row = dict(cur.fetchone())
        conn.commit()
        return row
    finally:
        conn.close()


def update_card(card_id: str, updates: dict, tenant_id: str | None = None) -> Optional[dict]:
    """Apply updates to a card by id (scoped to tenant). Returns the updated
    card, or None if not found. Unknown keys in `updates` are silently
    ignored (whitelisted against _UPDATABLE_COLUMNS) rather than raising --
    matches the JSON-backed version's behaviour of accepting any dict via
    plain `**updates` merge, just now safe against arbitrary SQL columns.
    """
    tid = _resolve_tenant(tenant_id)
    set_cols = [k for k in updates if k in _UPDATABLE_COLUMNS]
    if not set_cols:
        return get_card(card_id, tenant_id=tid)

    set_clause = ", ".join(f"{col} = %({col})s" for col in set_cols)
    params = {col: updates[col] for col in set_cols}
    params["updated_at"] = _now_iso()
    params["card_id"] = card_id
    params["tenant_id"] = tid

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                UPDATE public.knowledge_cards
                   SET {set_clause}, updated_at = %(updated_at)s
                 WHERE id = %(card_id)s AND tenant_id = %(tenant_id)s
                 RETURNING {_SELECT_COLUMNS}
                """,
                params,
            )
            row = cur.fetchone()
            if row is None:
                conn.rollback()
                return None
            conn.commit()
            return dict(row)
    finally:
        conn.close()


def delete_card(card_id: str, tenant_id: str | None = None) -> bool:
    """Delete a card by id (scoped to tenant). Returns True if found and removed."""
    tid = _resolve_tenant(tenant_id)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM public.knowledge_cards WHERE id = %s AND tenant_id = %s",
                (card_id, tid),
            )
            deleted = cur.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


def search_cards(
    query: str,
    discipline: Optional[str] = None,
    tags: Optional[list[str]] = None,
    tenant_id: str | None = None,
) -> list[dict]:
    """Search cards with relevance scoring.

    tenant_id and the discipline/tags exact-match filters are pushed to SQL
    (cheap, exact predicates). The free-text `query` scoring is done
    IN-PROCESS, over the already tenant+filter-scoped result set, reusing
    the exact same scoring weights as the JSON-backed version (title=3,
    tag=2 each, summary=1, content=1) -- reproducing this in raw SQL risked
    subtle behavioural drift from what Streamlit has always shown, and the
    known data volume here is small (<500 cards per tenant), so in-process
    scoring costs nothing measurable while guaranteeing identical results.

    Scores:
      - Title match:   3 points
      - Tag match:     2 points each
      - Summary match: 1 point
      - Content match: 1 point

    Results sorted by score descending, pinned first within each score tier.
    """
    tid = _resolve_tenant(tenant_id)
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            clauses = ["tenant_id = %s"]
            params: list = [tid]
            if discipline and discipline != "All":
                clauses.append("discipline = %s")
                params.append(discipline)
            if tags:
                clauses.append("tags @> %s")
                params.append(list(tags))
            where = " AND ".join(clauses)
            cur.execute(
                f"SELECT {_SELECT_COLUMNS} FROM public.knowledge_cards WHERE {where}",
                params,
            )
            cards = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    q = query.lower().strip() if query else ""
    if not q:
        return cards

    scored: list[tuple[int, dict]] = []
    for card in cards:
        score = 0
        if q in card.get("title", "").lower():
            score += 3
        for tag in card.get("tags", []):
            if q in tag.lower():
                score += 2
        if q in card.get("summary", "").lower():
            score += 1
        if q in card.get("content", "").lower():
            score += 1
        if score > 0:
            scored.append((score, card))

    scored.sort(key=lambda x: (-x[0], not x[1].get("pinned", False)))
    return [card for _, card in scored]


def get_all_topics(cards: list[dict]) -> list[str]:
    """Return sorted deduplicated list of all topic values."""
    return sorted({c.get("topic", "") for c in cards if c.get("topic")})


def get_all_tags(cards: list[dict]) -> list[str]:
    """Return sorted deduplicated list of all tags across all cards."""
    tags: set[str] = set()
    for card in cards:
        tags.update(card.get("tags", []))
    return sorted(tags)


def get_all_disciplines(cards: list[dict]) -> list[str]:
    """Return sorted list of disciplines that have at least one card."""
    return sorted({c.get("discipline", "general") for c in cards})
