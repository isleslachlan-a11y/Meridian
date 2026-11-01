"""Decision Retrieval -- the anti-laundering structural check (Phase 2).

check_decision_only_normative_claims(answer_text) -> list[FlaggedSentence]

A sentence is flagged when it (a) cites at least one decision
([decision:<id>]) and zero clause/table citations, AND (b) asserts a
normative requirement (contains "must"/"shall"/"is required"/"are
required"/"required to"/"mandatory", case-insensitive, word-boundary
matched). This is the structural proof that firm precedent INFORMS but
never BINDS on its own -- a normative claim must always be traceable to a
normative clause citation, never a decision citation alone.

Deliberately a HEURISTIC, not a parser: sentence boundaries are detected by
a plain punctuation-based split, not real NLP. This is why the originating
prompt's own Phase 4 requires reporting this check's false-positive rate on
the golden set rather than treating it as ground truth -- flagging is a
signal for human/eval review, never an automatic rewrite. Called from
backend/app/query_logic.py, once, after the full answer text is known (same
timing as build_sources_payload()) -- this module does no I/O, no DB, no
LLM call of its own, and never modifies the answer it inspects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Matches a decision citation specifically -- same shape as frontend/lib/
# citations.ts's DECISION_CITATION_RE, kept in sync by convention (two
# independent, focused checks in two languages, same duality pattern this
# codebase already uses elsewhere, e.g. document_intake_store.py's
# SOURCE_TYPE_TIER_MAP vs. its own DB CHECKs).
_DECISION_CITATION_RE = re.compile(r"\[decision:[A-Za-z0-9-]+\]")

# Any bracketed span containing at least one digit -- same "generic
# citation span" shape frontend/lib/citations.ts's CITATION_SPAN_RE and
# MessageContent.tsx's INLINE_RE already use. A clause/table citation is
# "a span this matches that _DECISION_CITATION_RE does not."
_ANY_CITATION_SPAN_RE = re.compile(r"\[[^\]]*\d[^\]]*\]")

# Word-boundary, case-insensitive. "is/are required" and "required to" are
# separate phrases from bare "required" deliberately -- "required" alone is
# too broad (e.g. "the required airflow rate", a noun phrase, not a
# normative assertion) to use as a trigger on its own.
_NORMATIVE_TRIGGER_RE = re.compile(
    r"\b(must|shall|is required|are required|required to|mandatory)\b",
    re.IGNORECASE,
)

# Heuristic sentence splitter -- punctuation followed by whitespace. Not a
# real sentence boundary detector (doesn't handle abbreviations like "cl."
# or decimal clause numbers like "4.3.2" perfectly), which is exactly why
# this whole check reports a false-positive rate rather than being treated
# as authoritative -- see this module's own docstring.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass
class FlaggedSentence:
    sentence: str
    decision_ids: list[str]


def _split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]


def check_decision_only_normative_claims(answer_text: str) -> list[FlaggedSentence]:
    """Returns every sentence in `answer_text` whose only citation support is
    one or more decision citations while asserting a normative requirement.
    Never raises on malformed/empty input (returns []); never modifies
    `answer_text`."""
    if not answer_text:
        return []

    flagged: list[FlaggedSentence] = []
    for sentence in _split_sentences(answer_text):
        decision_matches = _DECISION_CITATION_RE.findall(sentence)
        if not decision_matches:
            continue

        all_citation_spans = _ANY_CITATION_SPAN_RE.findall(sentence)
        non_decision_citations = [
            span for span in all_citation_spans if not _DECISION_CITATION_RE.fullmatch(span)
        ]
        if non_decision_citations:
            # A real clause/table citation is also present -- the normative
            # claim (if any) has normative support, not decision-only.
            continue

        if not _NORMATIVE_TRIGGER_RE.search(sentence):
            continue

        decision_ids = [
            m[len("[decision:"):-1] for m in decision_matches
        ]
        flagged.append(FlaggedSentence(sentence=sentence, decision_ids=decision_ids))

    return flagged
