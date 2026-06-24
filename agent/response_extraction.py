"""Shared ReAct response-extraction logic.

Moved out of streamlit_app/pages/01_Standards_Specialist.py (Prompt 27,
FastAPI migration) so the FastAPI backend can apply the exact same
``Answer:``-block extraction the Streamlit page used to do locally, without
either re-implementing it (drift risk between two copies of the hedge-
detection logic) or importing a Streamlit page module (which would execute
``st.set_page_config()`` and other UI side effects on import). Pure move --
no behaviour change.
"""

from __future__ import annotations

HEDGE_SIGNALS = [
    "not confirmed in retrieved context",
    "not from indexed documents",
    "general engineering knowledge",
    "general knowledge",
    "not found in the indexed",
    "could not be retrieved",
    "verify in current edition",
    "ref — verify",
    "[ref —",
]


def extract_final_answer(raw_response: str) -> str:
    """
    Extract the best Answer: block from a ReAct agent response.

    Uses rfind (last occurrence) by default, matching the common pattern
    where the agent self-corrects to a better answer.

    Exception: if the last Answer: block is explicitly hedged (contains
    signals indicating the content is not from retrieved documents), and
    an earlier Answer: block exists, return the earlier one instead.

    Hedging signals are phrases the agent uses when falling back to
    general knowledge rather than retrieved content.
    """
    marker = "Answer:"

    # Find all Answer: block positions
    positions = []
    start = 0
    while True:
        idx = raw_response.find(marker, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + len(marker)

    if not positions:
        return raw_response.strip()

    if len(positions) == 1:
        # Only one block — return it regardless
        idx = positions[0]
        return raw_response[idx + len(marker):].strip()

    # Multiple blocks — check if the last one is hedged
    last_idx = positions[-1]
    last_block = raw_response[last_idx + len(marker):].strip()

    last_block_lower = last_block.lower()
    last_is_hedged = any(signal.lower() in last_block_lower
                         for signal in HEDGE_SIGNALS)

    if last_is_hedged:
        # Prefer the second-to-last Answer: block
        # (most recent non-hedged answer — typically the cited one)
        prev_idx = positions[-2]
        prev_block = raw_response[prev_idx + len(marker):last_idx].strip()
        # Strip trailing Thought: content if the prev block runs into
        # the next reasoning step
        thought_idx = prev_block.find("\nThought:")
        if thought_idx != -1:
            prev_block = prev_block[:thought_idx].strip()
        return prev_block

    # Last block is not hedged — use it (original rfind behaviour)
    return last_block
