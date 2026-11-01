"""
Meridian — Calc-review decision drafting service (Review Capture).

draft_decision_text(comment, chain_with_steps) -> DraftDecision

Makes a single claude-haiku call (ModelRole.REVIEW_DRAFTING) with the
reviewer's comment and a plain-text summary of the reviewed calc chain,
returning DRAFT question/decision/rationale text only. Nothing is persisted
here -- the caller (POST /calc-reviews/{id}/draft-decision) returns the
draft directly to the client; nothing is saved until a separate, explicit
POST /calc-reviews/{id}/promote call.

LLM-never-computes, restated for this specific call site:
  - The tool schema has exactly three string fields (question/decision/
    rationale) -- there is structurally no field for a clause reference,
    citation, or number, so the model cannot produce an anchor even if it
    tried to. Anchors are selected separately by the reviewer, from the
    snapshot's own already-resolved citations (see calc_review_store.py's
    promote_review()) -- never parsed out of drafted text.
  - summarize_snapshot_for_draft() exposes clause LABELS only (document_id
    + clause_id as plain strings, e.g. "AS 1668.2-2012 Cl. 4.4.3") -- never
    bbox/page/resolution-status structure, which the model has no business
    seeing or restating.

Fail-loud, no silent degrade -- unlike services/calc_extraction.py (which
returns a conservative no-match result on any failure, since extraction is
an implicit background classification step on every turn), draft_decision_
text() RAISES DraftGenerationError after at most one retry. The caller
explicitly requested a draft and must know it didn't get a real one, not
silently receive empty/fabricated text. Two attempts total (one retry),
per the originating prompt's own "no retry-and-guess loop beyond one
retry" instruction.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import anthropic

from models import ModelRole, resolve_model

_SYSTEM_PROMPT = """\
You help a reviewing engineer turn their calculation-chain review comment into \
a DRAFT firm decision record for a human to check before it is ever saved. You \
are never the one who decides to save it.

Given the reviewer's comment and a plain-text summary of the calculation \
chain's steps (inputs, computed results, and any clause labels already cited \
in it), draft three short text fields:
- question: the compliance/design question this decision answers.
- decision: the firm's position, in plain language.
- rationale: why, referencing the review comment and the chain context you were given.

Rules, none of which you may violate:
1. Use ONLY the comment and chain context given to you. Never invent a clause \
reference, standard number, or numeric value that is not already present in \
what you were given.
2. Do not restate raw calculator output verbatim as if it were policy -- draft \
the REASONING, in the reviewer's own voice where possible.
3. If the comment gives too little to draft a meaningful field, leave that \
field as an empty string rather than inventing content to fill it.
4. Never include a clause reference, citation, or anchor of any kind in any \
field. Anchors are selected separately by the reviewer from the chain's own \
already-resolved citations -- drafting one yourself would be fabricating a \
citation, the one thing this system must never do.
5. Output ONLY the three fields via the draft_decision tool call.\
"""

_DRAFT_TOOL = {
    "name": "draft_decision",
    "description": (
        "Draft question/decision/rationale text fields for a candidate firm "
        "decision record. Text only -- never a clause reference or number not "
        "already present in the given context."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "The compliance/design question this decision answers."},
            "decision": {"type": "string", "description": "The firm's position, in plain language."},
            "rationale": {"type": "string", "description": "Why, referencing the comment and chain context."},
        },
        "required": ["question", "decision", "rationale"],
    },
}

_REQUIRED_FIELDS = ("question", "decision", "rationale")


class DraftGenerationError(Exception):
    """The drafting call failed to produce valid output after one retry -- an
    API failure, or a tool_use response missing one of the three required
    text fields (or mistyping one as non-string). Never silently degraded to
    an empty/partial draft -- the caller must know drafting genuinely
    failed, so the endpoint can surface a clean error rather than a
    plausible-looking but broken draft."""


@dataclass
class DraftDecision:
    question: str
    decision: str
    rationale: str


def _get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))


def summarize_snapshot_for_draft(chain_with_steps: dict) -> str:
    """Plain-text summary of a finalized calc chain's steps, for the drafting
    prompt's context. Clause references appear as LABELS only (document_id +
    clause_id strings) -- see this module's own docstring for why: the model
    must never be shown (or asked to restate) bbox/page/resolution-status
    structure, since it has no legitimate use for it and no field to put it
    in anyway."""
    lines = [f"Chain: {chain_with_steps.get('title') or '(untitled)'}"]
    for step in chain_with_steps.get("steps", []):
        step_type = step.get("step_type")
        ordinal = step.get("ordinal")
        if step_type == "input":
            label = ""
            if step.get("document_id") and step.get("clause_id"):
                label = f" -- cites {step['document_id']} Cl. {step['clause_id']}"
            elif step.get("unverified_reference"):
                label = " -- unresolved/unverified reference"
            value = step.get("value") or ""
            unit = step.get("unit") or ""
            narrative = step.get("narrative") or ""
            text = " ".join(p for p in (str(value), unit, narrative) if p).strip()
            lines.append(f"  Input (step {ordinal}): {text}{label}")
        elif step_type == "compute":
            result = step.get("execution_result") or {}
            summary = result.get("result", result) if isinstance(result, dict) else result
            lines.append(
                f"  Compute (step {ordinal}, calculator={step.get('calculator_id')}): {summary}"
            )
        elif step_type == "decision":
            lines.append(f"  Note (step {ordinal}): {step.get('narrative') or ''}")
        else:
            lines.append(f"  Step {ordinal} ({step_type}): (unrecognised step type)")
    return "\n".join(lines)


def draft_decision_text(comment: str, chain_with_steps: dict, mode: str = "standard") -> DraftDecision:
    """mode is threaded through only so models.resolve_model() can validate
    it -- ModelRole.REVIEW_DRAFTING is a FIXED (mode-invariant) role, same
    pattern services.calc_extraction.extract()'s own mode parameter already
    established for ModelRole.EXTRACTION.

    Raises DraftGenerationError after at most one retry -- see this module's
    own docstring for why this deliberately does NOT match calc_extraction's
    silent-degrade convention.
    """
    snapshot_summary = summarize_snapshot_for_draft(chain_with_steps)
    user_message = f"Reviewer comment:\n{comment}\n\nCalculation chain context:\n{snapshot_summary}"

    last_exc: Exception | None = None
    for _attempt in range(2):
        try:
            client = _get_client()
            response = client.messages.create(
                model=resolve_model(ModelRole.REVIEW_DRAFTING, mode),
                max_tokens=768,
                temperature=0,
                system=[
                    {"type": "text", "text": _SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
                ],
                tools=[_DRAFT_TOOL],
                tool_choice={"type": "tool", "name": "draft_decision"},
                messages=[{"role": "user", "content": user_message}],
            )
            for block in response.content:
                if getattr(block, "type", "") == "tool_use" and block.name == "draft_decision":
                    data = block.input
                    if not isinstance(data, dict):
                        raise DraftGenerationError("draft_decision tool_use input was not an object")
                    missing = [f for f in _REQUIRED_FIELDS if f not in data or not isinstance(data[f], str)]
                    if missing:
                        raise DraftGenerationError(
                            f"draft_decision tool_use output missing/malformed field(s): {missing}"
                        )
                    return DraftDecision(
                        question=data["question"],
                        decision=data["decision"],
                        rationale=data["rationale"],
                    )
            raise DraftGenerationError("no draft_decision tool_use block in the model's response")
        except Exception as exc:  # noqa: BLE001 -- deliberately broad: any failure, API or parse, gets one retry
            last_exc = exc
            continue

    raise DraftGenerationError(f"Drafting call failed after one retry: {last_exc}") from last_exc
