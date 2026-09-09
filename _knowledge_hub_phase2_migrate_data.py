"""Knowledge Hub Phase 2 -- migrate knowledge_cards.json rows into Postgres
public.knowledge_cards, assigned to one tenant.

Disposable harness -- same convention as _precedent_register_phase1_seed.py.
Idempotent: upserts on id (ON CONFLICT DO UPDATE via
utils.knowledge_cards._upsert_one), so a re-run is safe and never
duplicates. knowledge_cards.json itself is never modified or deleted by
this script -- it stays in place as a backup, per the prompt's explicit
instruction.

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _knowledge_hub_phase2_migrate_data.py --tenant-id UUID

--tenant-id is required (not defaulted/guessed) since this script performs a
real, deliberate data assignment decision that must never be silently
inferred.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from utils.knowledge_cards import CARDS_FILE, _connect, _upsert_one  # noqa: E402


def _load_json_cards() -> list[dict]:
    path = Path(CARDS_FILE)
    if not path.exists():
        sys.exit(f"ERROR: {CARDS_FILE} not found -- nothing to migrate.")
    with path.open(encoding="utf-8") as f:
        cards = json.load(f)
    if not isinstance(cards, list):
        sys.exit(f"ERROR: {CARDS_FILE} does not contain a JSON array.")
    return cards


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", required=True, help="Tenant UUID to assign every migrated card to")
    args = parser.parse_args()

    cards = _load_json_cards()
    print(f"Loaded {len(cards)} card(s) from {CARDS_FILE}.")

    conn = _connect()
    try:
        with conn.cursor() as cur:
            for card in cards:
                if "id" not in card:
                    sys.exit(f"ERROR: card missing 'id', refusing to guess one: {card.get('title')!r}")
                _upsert_one(cur, card, args.tenant_id)
        conn.commit()
    finally:
        conn.close()

    print(f"Migrated {len(cards)} card(s) to tenant {args.tenant_id}.")
    print(f"{CARDS_FILE} left in place, untouched, as a backup.")


if __name__ == "__main__":
    main()
