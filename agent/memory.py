"""
Meridian — Rolling session memory summarisation.
Keeps recent exchanges verbatim and collapses older ones into a summary
block so long conversations do not overflow the agent context window.
"""

from __future__ import annotations

import re

MEMORY_WINDOW = 4       # verbatim exchanges to keep at the tail
SUMMARY_THRESHOLD = 6   # total exchanges before summarisation starts

_CITATION_RE = re.compile(r'\[([^\]]+)\]')


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_exchanges(messages: list) -> list[tuple[dict, dict | None]]:
    """Return (user_msg, asst_msg | None) pairs from a message list."""
    exchanges: list[tuple[dict, dict | None]] = []
    i = 0
    while i < len(messages):
        if messages[i]["role"] == "user":
            user_msg = messages[i]
            if i + 1 < len(messages) and messages[i + 1]["role"] == "assistant":
                exchanges.append((user_msg, messages[i + 1]))
                i += 2
            else:
                exchanges.append((user_msg, None))
                i += 1
        else:
            i += 1
    return exchanges


# ── Public API ────────────────────────────────────────────────────────────────

def count_exchanges(messages: list) -> int:
    """Return the number of complete user + assistant exchange pairs."""
    count = 0
    for i in range(len(messages) - 1):
        if messages[i]["role"] == "user" and messages[i + 1]["role"] == "assistant":
            count += 1
    return count


def should_summarise(messages: list) -> bool:
    """Return True when the conversation is long enough to warrant summarisation."""
    return count_exchanges(messages) > SUMMARY_THRESHOLD


def extract_topics(messages: list) -> list[str]:
    """Return the first 60 chars of each user message as a topic list."""
    topics: list[str] = []
    for m in messages:
        if m["role"] == "user":
            text = m["content"].strip()
            topics.append(text[:60] + ("…" if len(text) > 60 else ""))
    return topics


def extract_all_citations(messages: list) -> list[str]:
    """Return deduplicated citation strings from all assistant messages.

    Matches anything in square brackets, e.g. ``[AS 1668.2 Cl. 4.3.2]``.
    """
    seen: set[str] = set()
    result: list[str] = []
    for m in messages:
        if m["role"] == "assistant":
            for match in _CITATION_RE.finditer(m["content"]):
                citation = f"[{match.group(1)}]"
                if citation not in seen:
                    seen.add(citation)
                    result.append(citation)
    return result


def build_context_window(messages: list, llm=None) -> list:
    """Return a trimmed message list safe to pass as agent chat history.

    If the total number of exchanges is within ``MEMORY_WINDOW``, returns
    ``messages`` unchanged.

    Otherwise collapses older exchanges into a single summary ``"user"``
    message and returns that prepended to the tail ``MEMORY_WINDOW`` exchanges.
    ``llm`` is accepted for API compatibility but not used — the summary is
    built statically from topics and citations.

    Args:
        messages: Full ``st.session_state.messages`` list.
        llm: Optional LLM instance (unused — reserved for future LLM summaries).

    Returns:
        A new list safe to include in a query context.
    """
    exchanges = _get_exchanges(messages)
    n = len(exchanges)

    if n <= MEMORY_WINDOW:
        return messages

    older_exchanges = exchanges[:-MEMORY_WINDOW]
    recent_exchanges = exchanges[-MEMORY_WINDOW:]

    # Flatten older exchanges into a message list for extraction
    older_messages: list[dict] = []
    for user_msg, asst_msg in older_exchanges:
        older_messages.append(user_msg)
        if asst_msg is not None:
            older_messages.append(asst_msg)

    topics = extract_topics(older_messages)
    citations = extract_all_citations(older_messages)

    topics_str = "; ".join(topics) if topics else "various engineering queries"
    citations_str = ", ".join(citations) if citations else "none cited yet"
    summary_text = f"Topics covered: {topics_str}. Citations used: {citations_str}."

    summary_message: dict = {
        "role": "user",
        "content": (
            f"Previous conversation summary: {summary_text} "
            f"The engineer has been asking about: {topics_str}. "
            f"Key references cited so far: {citations_str}. "
            "Continue from here with the following exchange:"
        ),
    }

    # Flatten recent exchanges
    recent_messages: list[dict] = []
    for user_msg, asst_msg in recent_exchanges:
        recent_messages.append(user_msg)
        if asst_msg is not None:
            recent_messages.append(asst_msg)

    return [summary_message] + recent_messages
