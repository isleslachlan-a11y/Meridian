"""
Meridian — Query router.

classify_query(query, history_summary) decides whether a query can be
answered by the single-pass fast path (one retrieval round, one streamed
synthesis call — see agent/direct_retriever.py answer_fast_path()) or needs
the full ReActAgent (multi-step retrieval + reasoning).

Implemented as a single Haiku call that returns ONLY a JSON object. Any
parse or API failure falls back to route="agent" — the router is
conservative by design: an uncertain query should go to the agent, never
the fast path.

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

# document_id values that match keys in rag.indexer._custom_node_cache
# (custom-parsed documents — see agent/direct_retriever.py _DOCUMENT_PATTERNS).
# The router is told to use these exact strings in target_documents when the
# query clearly targets one of these documents, so answer_fast_path() can
# route straight to get_custom_retriever() for that document.
_KNOWN_CUSTOM_DOCUMENTS: list[str] = [
    "AS 1668.2-2012",
    "AS 1668.4-2012",
    "NCC 2022 Volume One",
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

    route: str = "agent"  # "fast_path" | "agent"
    confidence: float = 0.0
    reason: str = ""
    target_documents: list[str] = field(default_factory=list)


_SYSTEM_PROMPT = f"""You are the query router for Meridian, a building services \
engineering assistant for Australian standards compliance (NCC, AS/NZS \
standards, CIBSE, BSRIA, AIRAH).

Classify the user's query into exactly one route:

"fast_path" — single retrieval round + one streamed synthesis call. \
Choose fast_path only when ALL of the following hold:
  - The query concerns a single concept within a single document family \
(one standard, or one NCC state-schedule lookup for one jurisdiction).
  - It is phrased as a direct lookup, definition, or single-value/clause \
request.
  - It does NOT require comparison between standards, multi-step reasoning, \
a calculation, or cross-referencing between two or more standards.

"agent" — full multi-step ReAct agent. Choose agent when ANY of the \
following hold:
  - Two or more standards or document families are implicated.
  - The query uses comparative or conditional language ("compare", "vs", \
"difference between", "if... then", "which is better").
  - The query combines a clause/value lookup with a calculation request.
  - The target document or scope is ambiguous, unclear, or too broad for a \
single retrieval round.
  - The query is a follow-up question that depends on earlier conversation \
context to resolve its subject.

Known document families — when the query clearly targets one of these, use \
the EXACT string below in target_documents:
{chr(10).join(f"  - {d}" for d in _KNOWN_CUSTOM_DOCUMENTS)}
For design guides (CIBSE, BSRIA, AIRAH DA manuals) or any query that does \
not clearly match one of the documents above, leave target_documents empty.

Respond with ONLY a JSON object — no markdown code fences, no preamble, no \
text outside the JSON. Format exactly:
{{"route": "fast_path" | "agent", "confidence": <0.0-1.0>, "reason": \
"<one sentence>", "target_documents": [<string>, ...]}}

--- Examples ---

Query: "What is the minimum residual pressure required at the furthest \
fixture under AS 3500.1?"
{{"route": "fast_path", "confidence": 0.95, "reason": "Single-value lookup \
within one standard.", "target_documents": ["AS/NZS 3500.1:2021"]}}

Query: "What ventilation rate does AS 1668.2 require for an open plan \
office?"
{{"route": "fast_path", "confidence": 0.95, "reason": "Single table lookup \
within one standard.", "target_documents": ["AS 1668.2-2012"]}}

Query: "Does NSW require additional smoke alarm provisions under the NCC?"
{{"route": "fast_path", "confidence": 0.85, "reason": "Single-jurisdiction \
NCC state schedule lookup.", "target_documents": ["NCC 2022 Volume One"]}}

Query: "What does AS/NZS 3500.4 require for hot water storage temperature?"
{{"route": "fast_path", "confidence": 0.95, "reason": "Single clause lookup \
within one standard.", "target_documents": ["AS/NZS 3500.4:2021"]}}

Query: "Compare the outdoor air requirements of AS 1668.2 with the CIBSE \
Guide A recommendations for an office."
{{"route": "agent", "confidence": 0.95, "reason": "Comparison across two \
document families.", "target_documents": []}}

Query: "Size a copper cold water pipe for 12 private WCs and 12 basins, \
then confirm the velocity complies with AS 3500.1."
{{"route": "agent", "confidence": 0.9, "reason": "Calculation combined with \
a compliance check.", "target_documents": []}}

Query: "What is required?"
{{"route": "agent", "confidence": 0.9, "reason": "Ambiguous scope — no \
identifiable standard or topic.", "target_documents": []}}

Query: "Walk me through all AS 1668.4 requirements for natural ventilation \
arrangements in a Class 2 building, including exceptions."
{{"route": "agent", "confidence": 0.92, "reason": "Comprehensive multi-clause \
coverage request.", "target_documents": ["AS 1668.4-2012"]}}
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
    """Classify a query as "fast_path" or "agent" via a single Haiku call.

    Args:
        query:           The clean user question (no injected instructions).
        history_summary: Short plain-text summary of recent conversation
                          turns, or "" for a fresh conversation. Used so
                          follow-up questions that depend on prior context
                          are routed to the agent.

    Returns:
        A RouteDecision. On ANY parse or API failure, returns
        route="agent", confidence=0.0, reason="classifier failure fallback".
        If the classifier returns "fast_path" with confidence below
        ROUTER_FAST_PATH_THRESHOLD, the route is downgraded to "agent"
        (conservative bias).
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
            max_tokens=200,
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
        if route not in ("fast_path", "agent"):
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

    # Conservative bias: low-confidence fast_path decisions fall back to agent.
    if decision.route == "fast_path" and decision.confidence < ROUTER_FAST_PATH_THRESHOLD:
        return RouteDecision(
            route="agent",
            confidence=decision.confidence,
            reason=(
                f"confidence {decision.confidence:.2f} below threshold "
                f"{ROUTER_FAST_PATH_THRESHOLD} — {decision.reason}"
            ),
            target_documents=decision.target_documents,
        )

    return decision


if __name__ == "__main__":
    _TEST_QUERIES = [
        "What is the minimum residual pressure required at the furthest fixture under AS 3500.1?",
        "What ventilation rate does AS 1668.2 require for an open plan office?",
        "Does NSW require additional smoke alarm provisions under the NCC?",
        "Compare the outdoor air requirements of AS 1668.2 with CIBSE Guide A for an office.",
        "Size a copper pipe for 12 private WCs and 12 basins, confirm AS 3500.1 velocity compliance.",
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
