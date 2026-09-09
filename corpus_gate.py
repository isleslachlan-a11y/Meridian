"""
Meridian — Corpus status gate (Prompt 30 Phase 2).

Implements the one safety property this whole prompt exists to protect:
no production tenant is ever served from a non-production corpus. There
are exactly two ways to bind to a corpus, and the distinction between them
is the mechanism that lets unvalidated discipline corpora be exercised by
testers without ever risking a production serving path:

  - PRODUCTION binding — a tenant serving its real users. Permitted only
    against a corpus with status PRODUCTION. Rejected for draft/validated.
  - VALIDATION binding — a discipline tester exercising a corpus as part
    of validating it, OR (added for the tester-login prompt) an
    invite-only tester account (app_users.role == "tester"), which
    backend/app/context.py forces into VALIDATION regardless of the
    target corpus's own maturity. Permitted against any status. The
    binding is ALWAYS watermarked non-production — watermark is now
    exactly `mode == VALIDATION` (see bind_corpus() below), not a
    separate corpus-status check, since both callers of VALIDATION mode
    (an unvalidated corpus, or a tester account on any corpus) share the
    same "this response must be visibly unverified" requirement. This is
    behaviour-preserving for every path that already existed before the
    tester-login prompt: PRODUCTION mode was already rejected outright
    unless status == PRODUCTION, so on any previously-reachable path
    `mode == VALIDATION` and `status != PRODUCTION` were already
    equivalent — the only NEW reachable case is VALIDATION mode against
    an already-PRODUCTION corpus (a tester on bse), which now correctly
    still watermarks. (Named "validation", not "demo" — this codebase
    already has an unrelated public marketing page at
    frontend/app/(marketing)/demo/ and a POST /demo-request endpoint;
    reusing "demo" here would conflate a discipline-validation/tester
    serving mode with a landing-page lead form.)

All rules fail loudly (raise CorpusBindingError) — never silently fall
through to a weaker mode or a different corpus.

Promotion between statuses is one step at a time only: draft -> validated
-> production. A direct draft -> production jump always raises, regardless
of any evidence supplied — the only path to production is through
validated. This module does not invoke scripts/run_evals.py itself (the
real golden-set harness makes real Anthropic API calls and has real cost
— see CLAUDE.md); promote_corpus() instead requires the caller to attest,
via golden_set_evidence, that the golden set has already passed at
threshold through that harness, and only enforces the *sequencing* rule.

What this module does NOT do (later-prompt scope — do not extend it here):
thread corpus_id/binding mode through RequestContext, or persist binding
events into logs/query_log.jsonl. That wiring is Prompt 30 Phase 3. The
CorpusBinding this module returns simply carries the fields Phase 3 will
log; nothing here writes to disk.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import Enum

from corpus import CORPUS_REGISTRY, CorpusManifest, CorpusStatus, get_corpus


class BindingMode(str, Enum):
    PRODUCTION = "production"
    VALIDATION = "validation"


class CorpusBindingError(Exception):
    """Raised on any binding or promotion rule violation. Never caught and
    silently downgraded to a weaker mode — callers must handle it
    explicitly or let it propagate."""


_PROMOTION_SEQUENCE = (CorpusStatus.DRAFT, CorpusStatus.VALIDATED, CorpusStatus.PRODUCTION)


@dataclass(frozen=True)
class CorpusBinding:
    """The result of a successful bind_corpus() call. `watermark` is True
    exactly when responses served through this binding must be visibly
    marked as a draft/unvalidated corpus and logged as unverified — Phase 3
    wires this into the actual response/log surface."""

    corpus_id: str
    mode: BindingMode
    corpus_status: CorpusStatus
    watermark: bool


def bind_corpus(corpus_id: str, mode: BindingMode) -> CorpusBinding:
    """The gate. Raises CorpusBindingError if `mode` is PRODUCTION and the
    corpus is not yet status PRODUCTION — this is the structural
    enforcement of "no production tenant is ever served from a
    non-production corpus". VALIDATION mode is permitted against any
    status.

    watermark == (mode == VALIDATION) — not a corpus-status check. This is
    deliberate and behaviour-preserving: PRODUCTION mode is already
    rejected above unless status == PRODUCTION, so on every path that was
    reachable before the tester-login prompt, `mode == VALIDATION` and
    `manifest.status != PRODUCTION` were already logically equivalent.
    Computing watermark from `mode` directly (rather than re-deriving it
    from `manifest.status`) is what makes a NEW case -- VALIDATION mode
    explicitly chosen against an already-PRODUCTION corpus, which
    context.py now does unconditionally for tester accounts -- still
    watermark correctly. A VALIDATION binding must always be identifiable
    as unverified, regardless of whether the underlying corpus happens to
    also be mature enough for PRODUCTION.

    Raises KeyError (from corpus.get_corpus(), already loud) if corpus_id
    is not registered at all.
    """
    manifest = get_corpus(corpus_id)

    if mode == BindingMode.PRODUCTION and manifest.status != CorpusStatus.PRODUCTION:
        raise CorpusBindingError(
            f"Production binding rejected: corpus '{corpus_id}' has status "
            f"'{manifest.status.value}', not 'production'. No production "
            f"tenant may be served from a non-production corpus. Unvalidated "
            f"corpora are reachable only through an explicitly-flagged "
            f"VALIDATION binding."
        )

    watermark = mode == BindingMode.VALIDATION
    return CorpusBinding(
        corpus_id=corpus_id,
        mode=mode,
        corpus_status=manifest.status,
        watermark=watermark,
    )


def promote_corpus(
    corpus_id: str,
    target_status: CorpusStatus,
    golden_set_evidence: str = "",
) -> CorpusManifest:
    """Advance a corpus's status by exactly one step in the sequence
    draft -> validated -> production, returning the updated manifest.

    Always raises CorpusBindingError on any non-adjacent transition — most
    importantly draft -> production directly — regardless of
    golden_set_evidence. There is no override; the only path to production
    is through validated.

    Promoting to VALIDATED additionally requires non-empty
    golden_set_evidence, attesting that the corpus's golden set has already
    passed at threshold via the existing scripts/run_evals.py harness —
    this function does not run that harness itself, only enforces that
    something attesting to a pass was supplied before allowing the step.
    """
    manifest = get_corpus(corpus_id)

    try:
        current_idx = _PROMOTION_SEQUENCE.index(manifest.status)
        target_idx = _PROMOTION_SEQUENCE.index(target_status)
    except ValueError as exc:
        raise CorpusBindingError(f"Unknown status in promotion request: {exc}") from exc

    if target_idx != current_idx + 1:
        raise CorpusBindingError(
            f"Promotion rejected: corpus '{corpus_id}' is '{manifest.status.value}', "
            f"cannot move directly to '{target_status.value}'. Status must advance "
            f"one step at a time: draft -> validated -> production. No direct "
            f"draft -> production jump is permitted, regardless of evidence supplied."
        )

    if target_status == CorpusStatus.VALIDATED and not golden_set_evidence.strip():
        raise CorpusBindingError(
            f"Promotion rejected: corpus '{corpus_id}' cannot reach 'validated' "
            f"without golden_set_evidence attesting a passing run of its golden "
            f"set ({manifest.golden_set_path}) via the existing harness "
            f"(scripts/run_evals.py)."
        )

    updated = dataclasses.replace(manifest, status=target_status)
    CORPUS_REGISTRY[corpus_id] = updated
    return updated
