"""Disposable validation harness for Prompt 31 Phase 2 -- proves the five
required gate-integrity cases for the account -> corpus resolution layer.
Not a permanent test (no test suite exists yet -- see CLAUDE.md); safe to
delete once Phase 2 is signed off.

Registers one throwaway draft corpus (cloned from BSE_CORPUS via
dataclasses.replace -- real, resolvable refs, only corpus_id/status
differ) and writes a temporary scratch accounts file pointing two test
accounts at it (one correctly requesting validation, one deliberately
misconfigured to request production against a draft corpus), so the
resolution layer is exercised against a genuinely valid manifest and a
real (if scratch) accounts file -- not stub data. Cases (a)/(c)/(d) use
the REAL accounts.json and the real get_request_context(), since that
function is pinned to the real file by design and proving cases against
it is more meaningful than a synthetic copy. Case (b) calls
resolve_account()+bind_corpus() directly against the scratch file (the
same two-step sequence get_request_context() runs internally) since that
function intentionally has no path override for production use.
"""

import dataclasses
import json
import os

from backend.app.accounts import (
    DEFAULT_ACCOUNT_ID,
    AccountsFileError,
    UnknownAccountError,
    resolve_account,
)
from backend.app.context import get_request_context
from corpus import BSE_CORPUS, CorpusStatus, register_corpus
from corpus_gate import BindingMode, CorpusBindingError, bind_corpus


def _expect_raises(label, fn, exc_type):
    try:
        fn()
    except exc_type as exc:
        print(f"OK — {label} raised {exc_type.__name__}: {exc}")
        return
    raise SystemExit(f"FAIL — {label} did not raise {exc_type.__name__}")


SCRATCH_DIR = os.path.join(os.environ.get("TEMP", "."), "meridian_prompt31_phase2_check")
os.makedirs(SCRATCH_DIR, exist_ok=True)
TEMP_ACCOUNTS_PATH = os.path.join(SCRATCH_DIR, "accounts_test.json")

# A throwaway, otherwise-real draft corpus.
test_draft = dataclasses.replace(BSE_CORPUS, corpus_id="test-draft-31", status=CorpusStatus.DRAFT)
register_corpus(test_draft)

with open(TEMP_ACCOUNTS_PATH, "w", encoding="utf-8") as f:
    json.dump(
        {
            "tester-draft-31": {
                "tenant_id": "tester-draft-31",
                "corpus_id": "test-draft-31",
                "requested_binding_mode": "validation",
            },
            "tester-draft-31-misconfigured": {
                "tenant_id": "tester-draft-31-misconfigured",
                "corpus_id": "test-draft-31",
                "requested_binding_mode": "production",
            },
        },
        f,
    )

print("== (a) BSE account resolves to BSE production, serves exactly as before ==")
ctx = get_request_context(x_meridian_account_id=None)
assert ctx.tenant_id == "default"
assert ctx.user_id == "lachlan"
assert ctx.corpus_id == "bse"
assert ctx.binding_mode == BindingMode.PRODUCTION
assert ctx.corpus_watermark is False
print(f"OK — no-header request resolves to {ctx} (matches the pre-Prompt-31 pinned stub exactly)")

print("\n== (b) account on a draft corpus resolves as validation, watermarked; "
      "production binding to that same draft corpus still fails at the gate ==")
assignment = resolve_account("tester-draft-31", path=TEMP_ACCOUNTS_PATH)
binding = bind_corpus(assignment.corpus_id, assignment.requested_binding_mode)
assert binding.mode == BindingMode.VALIDATION
assert binding.corpus_status == CorpusStatus.DRAFT
assert binding.watermark is True
print(f"OK — 'tester-draft-31' resolves+binds as {binding} (watermark=True, non-production)")


def _misconfigured_production_bind():
    bad_assignment = resolve_account("tester-draft-31-misconfigured", path=TEMP_ACCOUNTS_PATH)
    bind_corpus(bad_assignment.corpus_id, bad_assignment.requested_binding_mode)


_expect_raises(
    "resolving+binding 'tester-draft-31-misconfigured' "
    "(accounts file requests production against a draft corpus)",
    _misconfigured_production_bind,
    CorpusBindingError,
)

print("\n== (c) account referencing a non-existent corpus_id fails informatively ==")
_expect_raises(
    "get_request_context(account='illustrative-structural-tester') against the REAL accounts.json",
    lambda: get_request_context(x_meridian_account_id="illustrative-structural-tester"),
    KeyError,
)

print("\n== (d) unknown account identifier fails loudly, no BSE fallback ==")
_expect_raises(
    "get_request_context(account='nobody-onboarded') against the REAL accounts.json",
    lambda: get_request_context(x_meridian_account_id="nobody-onboarded"),
    UnknownAccountError,
)

print("\n== (e) malformed accounts file fails at load ==")
bad_files = {
    "invalid_json.json": "{not valid json",
    "missing_field.json": json.dumps({"x": {"tenant_id": "t"}}),
    "bad_mode.json": json.dumps({"x": {"tenant_id": "t", "corpus_id": "bse", "requested_binding_mode": "nope"}}),
    "not_an_object.json": json.dumps(["not", "an", "object"]),
}
for name, content in bad_files.items():
    path = os.path.join(SCRATCH_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    _expect_raises(
        f"resolve_account(..., path={name!r})",
        lambda p=path: resolve_account(DEFAULT_ACCOUNT_ID, path=p),
        AccountsFileError,
    )

print("\nALL CHECKS PASSED")
