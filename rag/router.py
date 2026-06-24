"""
Meridian — Query router.

classify_query(query, history_summary) decides which of three routes a query
should take:

  - "fast_path"  — one retrieval round + one streamed synthesis call, single
                   document family (agent/direct_retriever.py answer_fast_path()).
  - "multi_doc"  — two or more documents are KNOWN UP FRONT from the query
                   alone and can be retrieved in PARALLEL, then synthesised
                   once (agent/direct_retriever.py answer_multi_doc()).
  - "agent"      — full ReActAgent: retrieval is SEQUENTIAL (the next thing
                   to fetch is discovered from a prior result), or the query
                   combines retrieval with a calculation, or scope is
                   ambiguous/open-ended/context-dependent.

Implemented as a single Haiku call that returns ONLY a JSON object. Any
parse or API failure falls back to route="agent" — the router is
conservative by design: an uncertain query should go to the most capable
route, never a shallower one. The same bias applies between tiers: uncertain
between multi_doc and agent -> agent; uncertain between fast_path and
multi_doc -> multi_doc only when 2+ documents are clearly required, else
fast_path.

This module intentionally contains the ONLY classify_query() in the
codebase — it replaces the regex-based QueryComplexity classifier
(formerly agent/query_classifier.py), which has been removed.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

ROUTER_MODEL = "claude-haiku-4-5-20251001"

# fast_path is only taken when the classifier's confidence is at or above
# this threshold. Anything below falls back to "agent" — conservative bias.
ROUTER_FAST_PATH_THRESHOLD = 0.8

# multi_doc is only taken when the classifier's confidence is at or above
# this threshold. Anything below falls back to "agent" (NOT "fast_path" —
# a low-confidence multi-document query is more safely handled by the full
# agent than by a single-shot pass that might only retrieve one document).
ROUTER_MULTI_DOC_THRESHOLD = 0.8

_VALID_ROUTES = ("fast_path", "multi_doc", "agent")

# document_id values that match keys in rag.indexer._custom_node_cache
# (custom-parsed documents — see agent/direct_retriever.py _DOCUMENT_PATTERNS).
# The router is told to use these exact strings in target_documents when the
# query clearly targets one or more of these documents, so answer_fast_path()
# / answer_multi_doc() can route straight to get_custom_retriever() for them.
_KNOWN_CUSTOM_DOCUMENTS: list[str] = [
    "AS 1668.2-2012",
    "AS 1668.4-2012",
    "NCC 2022 Volume One",
    "NCC 2022 Volume Two",
    "NCC 2022 Volume Three",
    "AIRAH Technical Handbook 4th Edition",
    "AS/NZS 3500.1:2021",
    "AS/NZS 3500.2:2021",
    "AS/NZS 3500.3:2021",
    "AS/NZS 3500.4:2021",
]


@dataclass
class RouteDecision:
    """Routing decision returned by classify_query()."""

    route: str = "agent"  # "fast_path" | "multi_doc" | "agent"
    confidence: float = 0.0
    reason: str = ""
    target_documents: list[str] = field(default_factory=list)


_SYSTEM_PROMPT = f"""You are the query router for Meridian, a building services \
engineering assistant for Australian standards compliance (NCC, AS/NZS \
standards, CIBSE, BSRIA, AIRAH).

Classify the user's query into exactly one of three routes. The decisive \
question for choosing between "multi_doc" and "agent" is whether retrieval \
is PARALLELISABLE or SEQUENTIAL — not how long or detailed the query reads.

"fast_path" — single retrieval round + one streamed synthesis call. \
Choose fast_path only when ALL of the following hold:
  - The query concerns a single concept within a single document family \
(one standard, or one NCC state-schedule lookup for one jurisdiction).
  - It is phrased as a direct lookup, definition, or single-value/clause \
request — REGARDLESS of how long or elaborately worded the question is. A \
verbose question that still resolves to one document and one concept is \
still fast_path.
  - It does NOT require comparison between standards, sequential \
("what does X point to, and what does THAT say") reasoning, or a \
calculation.

"multi_doc" — single retrieval round across MULTIPLE documents, run in \
parallel, then one streamed synthesis call. Choose multi_doc only when ALL \
of the following hold:
  - Two or more documents/standards are identifiable FROM THE QUERY ALONE \
— every document that needs to be retrieved is already named or obviously \
implied by the query text itself.
  - No retrieval depends on the result of another retrieval — each \
document's relevant content could be fetched independently and in any \
order, then compared or combined once.
  - The query is a straightforward comparison or "what does each say" \
request, not a question about which document takes precedence, how to \
reconcile a conflict, or a deferral/cross-reference chain.
  - When you choose multi_doc, target_documents MUST list EVERY required \
document — not just one of them.

"agent" — full multi-step ReAct agent. Choose agent when ANY of the \
following hold:
  - Retrieval is SEQUENTIAL: the next thing to fetch can only be \
discovered from a prior retrieval result and cannot be known up front. \
This includes deferral/cross-reference chains (e.g. "what does standard A \
defer to for X, and what does THAT say" — you must retrieve A's deferral \
clause first to learn what it points to, THEN retrieve the target).
  - The query combines a clause/value lookup with a calculation request \
(tool use).
  - Two or more documents are implicated but the question is about which \
one governs, how to reconcile a conflict between them, or otherwise \
requires reasoning ABOUT the relationship between them rather than just \
reporting each one's content independently.
  - The target document or scope is ambiguous, unclear, open-ended, or too \
broad for a single retrieval round (e.g. "walk me through all requirements \
... including exceptions").
  - The query is a follow-up question that depends on earlier conversation \
context to resolve its subject.

Conservative bias — this is a safety property, not a tie-breaker of last \
resort:
  - Uncertain between multi_doc and agent -> choose agent. A sequential \
query forced into the single-shot multi_doc tier produces a shallow, \
confidently-wrong answer, which is worse than a slow correct one.
  - Uncertain between fast_path and multi_doc -> choose multi_doc only if \
2+ documents are clearly required; otherwise fast_path.

Known document families — when the query clearly targets one or more of \
these, use the EXACT string(s) below in target_documents:
{chr(10).join(f"  - {d}" for d in _KNOWN_CUSTOM_DOCUMENTS)}
For design guides (CIBSE, BSRIA, AIRAH DA manuals) or any query that does \
not clearly match one of the documents above, leave target_documents empty \
(fast_path/agent) or omit that document (multi_doc).

NCC Volume One vs Volume Two vs Volume Three — the NCC is split by building \
class, not by topic, and the same topic (e.g. smoke alarms, fire \
separation) can have genuinely different, non-duplicate content in more \
than one volume:
  - "NCC 2022 Volume Two" governs Class 1 buildings (house, dwelling, \
townhouse), Class 10a structures (carport, shed, garage), Class 10b \
structures (freestanding walls, pools, fences — EXCEPT disability-access \
requirements, see carve-out below), and Class 10c private bushfire \
shelters.
  - "NCC 2022 Volume One" governs Class 2-9 buildings (apartment, office, \
retail, assembly, industrial, etc.) AND the following carve-out: \
disability-access requirements for Class 1b buildings, Class 10a \
structures, and Class 10b swimming pools are NOT in Volume Two even though \
those classes otherwise are — they stay in Volume One. If a query combines \
a Class 1b/10a/10b-pool signal with an access/disability topic, target \
Volume One, not Volume Two.
  - "NCC 2022 Volume Three" governs plumbing/drainage/water-heater/TMV/ \
sanitary topics specifically (Plumbing Code of Australia) regardless of \
building class.
  - If the query names a topic that exists in multiple volumes (e.g. bare \
"smoke alarm requirements" or "fire separation requirements") with NO class \
signal to disambiguate which volume, do NOT guess a single volume — leave \
target_documents empty so retrieval is not artificially confined to one \
volume's content.
  - If a query contains signals for TWO different volumes at once (e.g. \
"carport for my Class 2 apartment building" — Class 2 implies Volume One, \
"carport" implies Volume Two), prefer the explicit numeric class signal \
over the incidental structure noun, and say so explicitly in reason (do \
not silently resolve the conflict).

Respond with ONLY a JSON object — no markdown code fences, no preamble, no \
text outside the JSON. Format exactly:
{{"route": "fast_path" | "multi_doc" | "agent", "confidence": <0.0-1.0>, \
"reason": "<one sentence>", "target_documents": [<string>, ...]}}

--- Examples ---

Query: "What is the minimum residual pressure required at the furthest \
fixture under AS 3500.1?"
{{"route": "fast_path", "confidence": 0.95, "reason": "Single-value lookup \
within one standard.", "target_documents": ["AS/NZS 3500.1:2021"]}}

Query: "I'm doing a basement plant room fit-out and need to confirm — for \
AS 1668.2, what's the actual required outdoor air supply rate in L/s per \
person plus the per-square-metre component for an open plan office space, \
since I want to size the OA duct correctly?"
{{"route": "fast_path", "confidence": 0.9, "reason": "Verbose phrasing but \
still a single Table 2 value lookup within one standard — length alone \
does not make this multi-step.", "target_documents": ["AS 1668.2-2012"]}}

Query: "Does NSW require additional smoke alarm provisions under the NCC?"
{{"route": "fast_path", "confidence": 0.85, "reason": "Single-jurisdiction \
NCC state schedule lookup.", "target_documents": ["NCC 2022 Volume One"]}}

Query: "Compare the outdoor-air requirement in AS 1668.2 with the \
equivalent requirement in the NCC for the same space type."
{{"route": "multi_doc", "confidence": 0.9, "reason": "Two documents named \
up front; each requirement can be retrieved independently and compared \
once.", "target_documents": ["AS 1668.2-2012", "NCC 2022 Volume One"]}}

Query: "What does AS 1668.2, AS 3500.1, and the NCC each require regarding \
mechanical services penetrations through fire-rated construction?"
{{"route": "multi_doc", "confidence": 0.85, "reason": "Three documents \
named up front, each independently answerable -- no document's retrieval \
depends on another's result.", "target_documents": ["AS 1668.2-2012", \
"AS/NZS 3500.1:2021", "NCC 2022 Volume One"]}}

Query: "What does AS 3500.4 defer to for TMV outlet temperature, and what \
does that say?"
{{"route": "agent", "confidence": 0.9, "reason": "Sequential dependency -- \
must retrieve the AS 3500.4 deferral clause first to learn which document \
it points to, then retrieve that document. Cannot be parallelised.", \
"target_documents": []}}

Query: "Size a copper cold water pipe for 12 private WCs and 12 basins, \
then confirm the velocity complies with AS 3500.1."
{{"route": "agent", "confidence": 0.9, "reason": "Calculation combined with \
a compliance check.", "target_documents": []}}

Query: "AS 1668.2 and the NCC both deal with carpark ventilation -- which \
one actually governs, and how do I reconcile them if they conflict?"
{{"route": "agent", "confidence": 0.75, "reason": "Two documents are named, \
which looks multi_doc-shaped, but the question is about precedence and \
reconciling a possible conflict between them -- that requires reasoning \
about their relationship, not two independent lookups. Conservative bias: \
resolved to agent.", "target_documents": []}}

Query: "What is required?"
{{"route": "agent", "confidence": 0.9, "reason": "Ambiguous scope — no \
identifiable standard or topic.", "target_documents": []}}

Query: "Walk me through all AS 1668.4 requirements for natural ventilation \
arrangements in a Class 2 building, including exceptions."
{{"route": "agent", "confidence": 0.92, "reason": "Comprehensive multi-clause \
coverage request within one document -- open-ended enough that a single \
retrieval round is unlikely to surface every exception.", \
"target_documents": ["AS 1668.4-2012"]}}

Query: "What does the NCC require for smoke alarms in a Class 1 house?"
{{"route": "fast_path", "confidence": 0.9, "reason": "Class 1 is a Volume \
Two class signal -- single-value lookup within one volume.", \
"target_documents": ["NCC 2022 Volume Two"]}}

Query: "What does the NCC require for fire separation of a garage-top \
dwelling in a Class 1 building?"
{{"route": "fast_path", "confidence": 0.88, "reason": "Class 1 / garage-top \
dwelling is a Volume Two class signal -- single clause lookup.", \
"target_documents": ["NCC 2022 Volume Two"]}}

Query: "What does the NCC require for a private bushfire shelter?"
{{"route": "fast_path", "confidence": 0.9, "reason": "Private bushfire \
shelter is a Class 10c structure -- exclusively a Volume Two topic.", \
"target_documents": ["NCC 2022 Volume Two"]}}

Query: "What access requirements apply for people with a disability in a \
Class 1b building?"
{{"route": "fast_path", "confidence": 0.88, "reason": "Class 1b is normally \
Volume Two, but disability-access requirements for Class 1b are carved out \
to Volume One.", "target_documents": ["NCC 2022 Volume One"]}}

Query: "What does the NCC require for smoke alarms in a Class 2 apartment \
building?"
{{"route": "fast_path", "confidence": 0.9, "reason": "Class 2 is a Volume \
One class signal -- single-value lookup within one volume.", \
"target_documents": ["NCC 2022 Volume One"]}}

Query: "What does the NCC say about smoke alarm requirements?"
{{"route": "agent", "confidence": 0.7, "reason": "No class signal to choose \
between Volume One and Volume Two, and both volumes have genuinely \
different smoke-alarm content -- leaving target_documents empty avoids \
guessing a single volume.", "target_documents": []}}

Query: "What does the NCC require for a carport for my Class 2 apartment \
building?"
{{"route": "fast_path", "confidence": 0.8, "reason": "Conflicting signals -- \
'carport' suggests Volume Two but the explicit 'Class 2' is the stronger, \
more deliberate signal and takes precedence -- routed to Volume One.", \
"target_documents": ["NCC 2022 Volume One"]}}
"""

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _get_router_client():
    """Lightweight, uncached Anthropic client for the router classification call.

    Kept independent of agent.orchestrator's cached client so this module has
    no dependency on streamlit or the heavier orchestrator import chain.
    """
    import anthropic
    return anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))


def classify_query(query: str, history_summary: str = "") -> RouteDecision:
    """Classify a query as "fast_path", "multi_doc", or "agent" via a single Haiku call.

    Args:
        query:           The clean user question (no injected instructions).
        history_summary: Short plain-text summary of recent conversation
                          turns, or "" for a fresh conversation. Used so
                          follow-up questions that depend on prior context
                          are routed to the agent.

    Returns:
        A RouteDecision. On ANY parse or API failure, returns
        route="agent", confidence=0.0, reason="classifier failure fallback".
        Confidence below threshold downgrades as follows (conservative bias):
          - "fast_path" below ROUTER_FAST_PATH_THRESHOLD  -> "agent"
          - "multi_doc" below ROUTER_MULTI_DOC_THRESHOLD  -> "agent"
    """
    user_content = query
    if history_summary.strip():
        user_content = (
            f"Conversation context so far:\n{history_summary.strip()}\n\n"
            f"Current query:\n{query}"
        )

    try:
        client = _get_router_client()
        response = client.messages.create(
            model=ROUTER_MODEL,
            max_tokens=250,
            temperature=0,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_content}],
        )
        raw = "".join(
            block.text for block in response.content if getattr(block, "type", "") == "text"
        ).strip()
        raw = _FENCE_RE.sub("", raw).strip()
        data = json.loads(raw)

        route = data.get("route", "agent")
        if route not in _VALID_ROUTES:
            route = "agent"
        confidence = float(data.get("confidence", 0.0))
        reason = str(data.get("reason", ""))
        target_documents = data.get("target_documents", [])
        if not isinstance(target_documents, list):
            target_documents = []
        target_documents = [str(d) for d in target_documents]

        decision = RouteDecision(
            route=route,
            confidence=confidence,
            reason=reason,
            target_documents=target_documents,
        )
    except Exception as exc:
        return RouteDecision(
            route="agent",
            confidence=0.0,
            reason=f"classifier failure fallback ({exc})",
            target_documents=[],
        )

    # Conservative bias: low-confidence fast_path/multi_doc decisions fall
    # back to agent — never to a shallower tier.
    if decision.route == "fast_path" and decision.confidence < ROUTER_FAST_PATH_THRESHOLD:
        return RouteDecision(
            route="agent",
            confidence=decision.confidence,
            reason=(
                f"confidence {decision.confidence:.2f} below fast_path threshold "
                f"{ROUTER_FAST_PATH_THRESHOLD} — {decision.reason}"
            ),
            target_documents=decision.target_documents,
        )

    if decision.route == "multi_doc" and decision.confidence < ROUTER_MULTI_DOC_THRESHOLD:
        return RouteDecision(
            route="agent",
            confidence=decision.confidence,
            reason=(
                f"confidence {decision.confidence:.2f} below multi_doc threshold "
                f"{ROUTER_MULTI_DOC_THRESHOLD} — {decision.reason}"
            ),
            target_documents=decision.target_documents,
        )

    return decision


if __name__ == "__main__":
    _TEST_QUERIES = [
        "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?",
        "What ventilation rate does AS 1668.2 require for an open plan office?",
        "Does NSW require additional smoke alarm provisions under the NCC?",
        "Compare the outdoor air requirements of AS 1668.2 with the NCC for the same space type.",
        "What does AS 1668.2, AS 3500.1, and the NCC each require regarding mechanical "
        "services penetrations through fire-rated construction?",
        "What does AS 3500.4 defer to for TMV outlet temperature, and what does that say?",
        "Size a copper pipe for 12 private WCs and 12 basins, confirm AS 3500.1 velocity compliance.",
        "AS 1668.2 and the NCC both deal with carpark ventilation -- which one actually "
        "governs, and how do I reconcile them if they conflict?",
        "What is required?",
    ]
    print("Meridian — query router smoke test")
    print("=" * 60)
    for q in _TEST_QUERIES:
        decision = classify_query(q)
        print(f"\nQuery: {q}")
        print(f"  route={decision.route} confidence={decision.confidence:.2f}")
        print(f"  reason={decision.reason}")
        print(f"  target_documents={decision.target_documents}")
