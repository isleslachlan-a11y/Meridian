"""Disposable validation harness for Prompt 30 Phase 2 — proves the
status gate's four required cases, plus a few adjacent sanity checks.
Not a permanent test (no test suite exists yet — see CLAUDE.md); safe to
delete once Phase 2 is signed off.

Registers two throwaway corpora (test-draft / test-validated) by cloning
BSE_CORPUS's refs via dataclasses.replace() — their *_ref fields are real
and resolvable, only corpus_id/status differ, so the gate is exercised
against genuinely valid manifests rather than stub data.
"""

import dataclasses

from corpus import BSE_CORPUS, CorpusStatus, register_corpus
from corpus_gate import BindingMode, CorpusBindingError, bind_corpus, promote_corpus


def _expect_raises(label, fn, exc_type):
    try:
        fn()
    except exc_type as exc:
        print(f"OK — {label} raised {exc_type.__name__}: {exc}")
        return
    raise SystemExit(f"FAIL — {label} did not raise {exc_type.__name__}")


# Two throwaway, otherwise-real corpora at different statuses.
test_draft = dataclasses.replace(BSE_CORPUS, corpus_id="test-draft", status=CorpusStatus.DRAFT)
test_validated = dataclasses.replace(BSE_CORPUS, corpus_id="test-validated", status=CorpusStatus.VALIDATED)
register_corpus(test_draft)
register_corpus(test_validated)

print("== (a) production binding to a draft corpus fails ==")
_expect_raises(
    "bind_corpus('test-draft', PRODUCTION)",
    lambda: bind_corpus("test-draft", BindingMode.PRODUCTION),
    CorpusBindingError,
)

print("\n== (b) production binding to a validated-but-not-production corpus fails ==")
_expect_raises(
    "bind_corpus('test-validated', PRODUCTION)",
    lambda: bind_corpus("test-validated", BindingMode.PRODUCTION),
    CorpusBindingError,
)

print("\n== (c) validation binding to a draft corpus succeeds, flagged non-production ==")
binding = bind_corpus("test-draft", BindingMode.VALIDATION)
assert binding.mode == BindingMode.VALIDATION
assert binding.corpus_status == CorpusStatus.DRAFT
assert binding.watermark is True, "expected watermark=True (non-production / unverified) for a draft corpus"
print(f"OK — binding={binding} (watermark=True is what Phase 3 will log as 'unverified')")

print("\n== (d) direct draft -> production promotion fails ==")
_expect_raises(
    "promote_corpus('test-draft', PRODUCTION, golden_set_evidence='whatever')",
    lambda: promote_corpus("test-draft", CorpusStatus.PRODUCTION, golden_set_evidence="whatever"),
    CorpusBindingError,
)
# Confirm it fails even with evidence supplied -- there is no override.
_expect_raises(
    "promote_corpus('test-draft', PRODUCTION) with no evidence either",
    lambda: promote_corpus("test-draft", CorpusStatus.PRODUCTION),
    CorpusBindingError,
)

print("\n== adjacent sanity checks (not in the required four, but exercise the same gate) ==")

# Production binding to an actually-production corpus succeeds, no watermark.
prod_binding = bind_corpus("bse", BindingMode.PRODUCTION)
assert prod_binding.watermark is False
print(f"OK — production binding to 'bse' (status=production) succeeds, watermark=False: {prod_binding}")

# Validation binding to an already-production corpus is permitted and not watermarked
# (it's not a "draft corpus pending validation" anymore).
val_binding_on_prod = bind_corpus("bse", BindingMode.VALIDATION)
assert val_binding_on_prod.watermark is False
print(f"OK — validation binding to a production corpus succeeds, watermark=False: {val_binding_on_prod}")

# Unknown corpus_id raises loudly (KeyError from corpus.get_corpus(), not swallowed).
_expect_raises(
    "bind_corpus('does-not-exist', PRODUCTION)",
    lambda: bind_corpus("does-not-exist", BindingMode.PRODUCTION),
    KeyError,
)

# Promoting draft -> validated WITHOUT evidence is rejected.
_expect_raises(
    "promote_corpus('test-draft', VALIDATED) with empty evidence",
    lambda: promote_corpus("test-draft", CorpusStatus.VALIDATED, golden_set_evidence="   "),
    CorpusBindingError,
)

# Promoting draft -> validated WITH evidence succeeds (one step, as designed).
promoted = promote_corpus(
    "test-draft", CorpusStatus.VALIDATED,
    golden_set_evidence="scripts/run_evals.py run 2026-06-29, 16/16 pass, see _prompt30_phase2_gate_check_out.txt",
)
assert promoted.status == CorpusStatus.VALIDATED
print(f"OK — 'test-draft' promoted draft -> validated with evidence: status={promoted.status.value}")

# Now validated -> production (the only legitimate path to production) succeeds.
promoted2 = promote_corpus("test-draft", CorpusStatus.PRODUCTION)
assert promoted2.status == CorpusStatus.PRODUCTION
print(f"OK — 'test-draft' promoted validated -> production: status={promoted2.status.value}")

# A same-status / backwards / skip-a-step transition is rejected too.
_expect_raises(
    "promote_corpus('test-validated', VALIDATED) (no-op transition)",
    lambda: promote_corpus("test-validated", CorpusStatus.VALIDATED, golden_set_evidence="x"),
    CorpusBindingError,
)

print("\nALL CHECKS PASSED")
