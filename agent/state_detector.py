"""
agent/state_detector.py

Query-level Australian state/territory detection for NCC compliance queries.

Detection is query-scoped — never persisted between queries. Each query
resolves its own jurisdiction independently so different project jurisdictions
can be asked in the same session without contamination.
"""

import re
from typing import Optional

# State detection patterns — ordered by specificity.
# Multi-word names checked before abbreviations to avoid "SA" matching "BASIX".
_STATE_PATTERNS: list[tuple[str, list[str]]] = [
    ("NSW", [
        r'\bNew\s+South\s+Wales\b',
        r'\bNSW\b',
        r'\bSydney\b', r'\bNewcastle\b', r'\bWollongong\b',
        r'\bCentral\s+Coast\b', r'\bParramatta\b', r'\bIllawarra\b',
    ]),
    ("VIC", [
        r'\bVictoria\b',
        r'\bVIC\b',
        r'\bMelbourne\b', r'\bGeelong\b', r'\bBallarat\b', r'\bBendigo\b',
    ]),
    ("QLD", [
        r'\bQueensland\b',
        r'\bQLD\b',
        r'\bBrisbane\b', r'\bGold\s+Coast\b', r'\bSunshine\s+Coast\b',
        r'\bCairns\b', r'\bTownsville\b', r'\bToowoomba\b',
    ]),
    ("SA", [
        r'\bSouth\s+Australia\b',
        r'\bSouth\s+Australian\b',
        r'\bAdelaide\b',
        # "\bSA\b" deliberately omitted — too many false positives (BASIX, HVAC acronyms)
    ]),
    ("WA", [
        r'\bWestern\s+Australia\b',
        r'\bWA\b',
        r'\bPerth\b', r'\bFremantle\b', r'\bBunbury\b',
    ]),
    ("TAS", [
        r'\bTasmania\b',
        r'\bTasmanian\b',
        r'\bTAS\b',
        r'\bHobart\b', r'\bLaunceston\b',
    ]),
    ("NT", [
        r'\bNorthern\s+Territory\b',
        r'\bNT\b',
        r'\bDarwin\b', r'\bAlice\s+Springs\b',
    ]),
    ("ACT", [
        r'\bAustralian\s+Capital\s+Territory\b',
        r'\bACT\b',
        r'\bCanberra\b',
    ]),
]

# Compiled pattern cache — built once on import
_COMPILED_PATTERNS: list[tuple[str, list[re.Pattern]]] = [
    (state, [re.compile(p, re.IGNORECASE) for p in patterns])
    for state, patterns in _STATE_PATTERNS
]

STATE_NAMES: dict[str, str] = {
    "NSW": "New South Wales",
    "VIC": "Victoria",
    "QLD": "Queensland",
    "SA":  "South Australia",
    "WA":  "Western Australia",
    "TAS": "Tasmania",
    "NT":  "Northern Territory",
    "ACT": "Australian Capital Territory",
}

# NCC main body clause pattern: single letter + digit(s) + type code + number
# e.g. "F6D3", "J6P1", "A2G2". State schedule clause IDs use "::" separator.
_NCC_CLAUSE_PATTERN = re.compile(r'^[A-Z]\d{1,2}[OFPVDG]\d{1,3}$')


def detect_state(query: str) -> Optional[str]:
    """Detect the Australian state or territory referenced in a query.

    Returns a two/three-letter state code (e.g. "NSW", "QLD"),
    or None when no state is detected or multiple conflicting states appear.

    Args:
        query: The raw user query string.
    """
    detected: list[str] = []
    for state_code, patterns in _COMPILED_PATTERNS:
        for pattern in patterns:
            if pattern.search(query):
                if state_code not in detected:
                    detected.append(state_code)
                break  # one match per state is sufficient

    if len(detected) == 1:
        return detected[0]
    return None  # no match or ambiguous (multiple states mentioned)


def is_ncc_query(retrieved_clause_ids: list[str]) -> bool:
    """Return True if any retrieved clause IDs are from the NCC main body.

    Used to determine whether state schedule injection is relevant. State
    schedule clause IDs (e.g. "NSW::F6D6") are explicitly excluded since
    they already carry state context.
    """
    return any(_NCC_CLAUSE_PATTERN.match(cid) for cid in retrieved_clause_ids)


if __name__ == "__main__":
    tests = [
        ("My Queensland project needs to comply with F6D6", "QLD"),
        ("NSW Class 5 building in Sydney", "NSW"),
        ("Is this required in Victoria?", "VIC"),
        ("What does J6D3 require?", None),
        ("NSW vs VIC requirements", None),
        ("Melbourne carpark ventilation", "VIC"),
        ("Adelaide office fitout in South Australia", "SA"),
        ("Darwin project — Northern Territory", "NT"),
        ("Perth commercial building WA", "WA"),
        ("Hobart TAS fire egress", "TAS"),
    ]
    print("=== State detector self-test ===")
    passed = 0
    for query, expected in tests:
        result = detect_state(query)
        status = "PASS" if result == expected else "FAIL"
        if status == "PASS":
            passed += 1
        print(f"  {status}: '{query[:55]}' -> {result} (expected {expected})")
    print(f"\n{passed}/{len(tests)} passed")
