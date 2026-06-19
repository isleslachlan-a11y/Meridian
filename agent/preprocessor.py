"""
Meridian — Query preprocessor.
Detects standards references and calculation intent in a user query, then
injects a routing hint so the ReActAgent picks the correct tool on the first
attempt rather than cycling through all tools unnecessarily.
"""

from __future__ import annotations

import re

# ── Pattern registry ──────────────────────────────────────────────────────────
# Each entry: (compiled regex, tool_name, label | None)
# label=None entries match generic compliance vocabulary — they contribute to
# primary_tool selection but add nothing to detected_standards labels.

STANDARD_PATTERNS: list[tuple[re.Pattern, str, str | None]] = [
    (re.compile(r'AS\s?/?1668\.?[124]', re.IGNORECASE),   'standards_knowledge_base',       'AS 1668'),
    (re.compile(r'AS\s?/?3500\.?[1234]', re.IGNORECASE),  'standards_knowledge_base',       'AS 3500'),
    (re.compile(r'AS\s?/?NZS\s?/?3666', re.IGNORECASE),   'standards_knowledge_base',       'AS/NZS 3666'),
    (re.compile(r'AS\s?/?3000', re.IGNORECASE),            'standards_knowledge_base',       'AS 3000'),
    (re.compile(r'\bNCC\b|\bBCA\b', re.IGNORECASE),        'standards_knowledge_base',       'NCC'),
    (re.compile(r'\bCIBSE\b', re.IGNORECASE),              'design_guides_knowledge_base',   'CIBSE'),
    (re.compile(r'\bBSRIA\b', re.IGNORECASE),              'design_guides_knowledge_base',   'BSRIA'),
    (re.compile(r'\bAIRAH\b|\bDA0[0-9]', re.IGNORECASE),  'design_guides_knowledge_base',   'AIRAH'),
    (re.compile(r'clause|section|table', re.IGNORECASE),   'standards_knowledge_base',       None),
    (re.compile(
        r'comply|compliance|DTS|deemed.to.satisfy|performance solution',
        re.IGNORECASE,
    ),                                                      'standards_knowledge_base',       None),
]

_CALC_PATTERN = re.compile(
    r'\b(size|sizing|calculate|calculation|flow\s+rate|pipe|ventilation\s+rate|load|capacity)\b',
    re.IGNORECASE,
)


def detect_query_context(query: str) -> dict:
    """Analyse a user query for standards references and calculation intent.

    Args:
        query: Raw user question text.

    Returns:
        A dict with keys:
        - ``detected_standards``: deduplicated list of label strings found
          (e.g. ``["AS 1668", "NCC"]``). Labels from None-label patterns are
          excluded.
        - ``primary_tool``: tool name of the first matching pattern, or ``None``.
        - ``routing_hint``: instruction string to inject into the query, or ``""``
          if no patterns matched.
        - ``is_calculation_request``: ``True`` if the query contains calculation
          vocabulary (size, calculate, flow rate, pipe, etc.).
    """
    detected_labels: list[str] = []
    primary_tool: str | None = None

    for pattern, tool_name, label in STANDARD_PATTERNS:
        if pattern.search(query):
            if primary_tool is None:
                primary_tool = tool_name
            if label is not None and label not in detected_labels:
                detected_labels.append(label)

    is_calculation_request = bool(_CALC_PATTERN.search(query))

    # Build routing hint
    hint_parts: list[str] = []
    if primary_tool == "standards_knowledge_base":
        hint_parts.append("Search the standards_knowledge_base tool first for this query.")
    elif primary_tool == "design_guides_knowledge_base":
        hint_parts.append("Search the design_guides_knowledge_base tool first for this query.")

    if is_calculation_request:
        hint_parts.append(
            "After retrieving the relevant clause or method, use the appropriate calculation tool."
        )

    routing_hint = " ".join(hint_parts)

    return {
        "detected_standards": detected_labels,
        "primary_tool": primary_tool,
        "routing_hint": routing_hint,
        "is_calculation_request": is_calculation_request,
    }


def preprocess_query(query: str, context_prefix: str = "") -> str:
    """Build a preprocessed query string with optional routing hint prepended.

    Calls :func:`detect_query_context` and prepends the routing hint (when
    non-empty) and the context prefix. Mode and grounding instructions are
    added separately in the Streamlit page — do not include them here.

    Args:
        query: The user's raw question.
        context_prefix: Project-context string (project name, building class,
            discipline, location) already formatted for injection. May be ``""``.

    Returns:
        A single string of the form::

            {context_prefix}{routing_hint}\\n{query}

        The routing hint line is omitted entirely when no patterns match.
    """
    ctx = detect_query_context(query)
    routing_hint = ctx["routing_hint"]

    if routing_hint:
        return f"{context_prefix}{routing_hint}\n{query}"
    return f"{context_prefix}{query}"


# ── CLI smoke test ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    _TEST_QUERIES = [
        "What does AS 1668.2 require for office ventilation?",
        "Size a copper pipe for 15 WCs",
        "What is the recommended chilled water delta-T per CIBSE?",
        "Is a TMV required on all hot water outlets?",
        "What time is it?",
    ]

    print("Meridian — query preprocessor smoke test")
    print("=" * 60)
    for q in _TEST_QUERIES:
        ctx = detect_query_context(q)
        print(f"\nQuery : {q}")
        print(f"  standards  : {ctx['detected_standards'] or '(none)'}")
        print(f"  primary    : {ctx['primary_tool'] or '(none)'}")
        print(f"  calc req   : {ctx['is_calculation_request']}")
        print(f"  hint       : {ctx['routing_hint'] or '(none)'}")
        print(f"  full query : {preprocess_query(q)!r}")
