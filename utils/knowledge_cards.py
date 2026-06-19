"""
Meridian — Knowledge card data model and storage.

Cards are stored as a flat JSON array in knowledge_cards.json.
No database required — the file is loaded on every read and rewritten on every write.
Session-scale performance is fine for typical knowledge base sizes (<500 cards).
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

CARDS_FILE = "knowledge_cards.json"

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


def load_cards() -> list[dict]:
    """Load all cards from CARDS_FILE. Returns [] if file does not exist.

    Sort order: pinned first, then by updated_at descending.
    """
    if not os.path.isfile(CARDS_FILE):
        return []
    try:
        with open(CARDS_FILE, encoding="utf-8") as f:
            cards = json.load(f)
        if not isinstance(cards, list):
            return []
    except (json.JSONDecodeError, OSError):
        return []

    return sorted(
        cards,
        key=lambda c: (not c.get("pinned", False), c.get("updated_at", "")),
        reverse=False,
    )


def save_cards(cards: list[dict]) -> None:
    """Write the full cards list to CARDS_FILE."""
    with open(CARDS_FILE, "w", encoding="utf-8") as f:
        json.dump(cards, f, indent=2, ensure_ascii=False)


def get_card(card_id: str) -> Optional[dict]:
    """Return the card with matching id, or None."""
    for card in load_cards():
        if card.get("id") == card_id:
            return card
    return None


def add_card(card: dict) -> dict:
    """Add a new card. Generates id, timestamps, colour, and icon if missing."""
    cards = load_cards()

    now = _now_iso()
    card = dict(card)
    card.setdefault("id", str(uuid.uuid4()))
    card.setdefault("created_at", now)
    card.setdefault("updated_at", now)
    card.setdefault("pinned", False)
    card.setdefault("ai_generated", False)
    card.setdefault("source_page", "")

    discipline = card.get("discipline", "general")
    card.setdefault("colour", DISCIPLINE_COLOURS.get(discipline, DISCIPLINE_COLOURS["general"]))
    card.setdefault("icon", _assign_icon(card.get("title", "")))

    cards.append(card)
    save_cards(cards)
    return card


def update_card(card_id: str, updates: dict) -> Optional[dict]:
    """Apply updates to a card by id. Returns updated card or None if not found."""
    cards = load_cards()
    for i, card in enumerate(cards):
        if card.get("id") == card_id:
            cards[i] = {**card, **updates, "updated_at": _now_iso()}
            save_cards(cards)
            return cards[i]
    return None


def delete_card(card_id: str) -> bool:
    """Delete a card by id. Returns True if found and removed."""
    cards = load_cards()
    new_cards = [c for c in cards if c.get("id") != card_id]
    if len(new_cards) == len(cards):
        return False
    save_cards(new_cards)
    return True


def search_cards(
    query: str,
    discipline: Optional[str] = None,
    tags: Optional[list[str]] = None,
) -> list[dict]:
    """Search cards with relevance scoring.

    Scores:
      - Title match:   3 points
      - Tag match:     2 points each
      - Summary match: 1 point
      - Content match: 1 point

    Results sorted by score descending, pinned first within each score tier.
    """
    cards = load_cards()
    q = query.lower().strip() if query else ""

    if discipline and discipline != "All":
        cards = [c for c in cards if c.get("discipline") == discipline]

    if tags:
        cards = [
            c for c in cards
            if all(t in c.get("tags", []) for t in tags)
        ]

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
