"""Model registry, Phase 2 -- CI check.

Fails if any Python file outside `models.py` contains a quoted Claude model
ID literal (e.g. `"claude-sonnet-4-6"`). `models.py` is the single registry
of every model ID this codebase is allowed to reference -- every call site
must resolve its model via `resolve_model()`/`resolve_model_key()`, never by
hardcoding the string again. This is the structural enforcement of that rule
("no literal claude-* model string outside the registry module"), matching
this repo's own established convention of a grep-based CI checker per
single-source-of-truth invariant (see `scripts/check_single_db_factory.py`
for `db.py`'s equivalent).

Grep-based, not AST-based -- a quoted `claude-(haiku|sonnet|opus)-...` token
is unambiguous enough here not to need more. Deliberately scoped to *quoted
string literals only* (`"claude-sonnet-4-6"`, not a bare prose mention like
"a single claude-haiku call" in a docstring) -- plenty of legitimate
docstrings/comments across this codebase reference a model by name for
explanatory purposes without constructing a real literal a caller could pass
to the Anthropic SDK, and flagging those would be noise this check has no
business generating.

Run: python scripts/check_no_literal_models.py
Exit 0 = clean, exit 1 = violation(s) found (prints each one).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# The one legitimate location, plus this checker's own file (whose docstring
# above necessarily quotes the pattern it looks for).
REGISTRY_FILE = REPO_ROOT / "models.py"
THIS_FILE = Path(__file__).resolve()

# tests/test_models.py and tests/test_models_env_override.py legitimately
# assert resolve_model()'s *output* against expected literals (including
# deliberate "a raw model ID is never a valid override"/bad-registry-key
# rejection cases) -- that is the tests verifying the registry and its
# Phase 5 env-override layer are correct, not a second copy of either.
# Excluded for the same reason THIS_FILE is excluded from
# check_single_db_factory.py's own scan.
TEST_FILES = frozenset(
    {
        (REPO_ROOT / "tests" / "test_models.py").resolve(),
        (REPO_ROOT / "tests" / "test_models_env_override.py").resolve(),
    }
)

# Quoted string literal only -- e.g. "claude-sonnet-4-6" or 'claude-opus-5'.
# Requires the closing quote to match the opener so a stray apostrophe in
# prose can't accidentally close the match early.
_VIOLATION_PATTERN = re.compile(
    r"""(["'])claude-(?:haiku|sonnet|opus)-[a-zA-Z0-9.-]+\1"""
)

# Root-level "_"-prefixed disposable dev/validation scripts are this repo's
# established exemption from strict checks (see check_single_db_factory.py's
# own identical exemption and CLAUDE.md's note on the convention) -- never
# imported by the running application, safe to ignore or delete once the
# rollout they validated has merged.
_EXCLUDED_DIR_PARTS = {"venv", "node_modules", ".git", "__pycache__"}


def _iter_scoped_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(REPO_ROOT.rglob("*.py")):
        rel = path.relative_to(REPO_ROOT)
        if any(part in _EXCLUDED_DIR_PARTS for part in rel.parts):
            continue
        if rel.parts and rel.parts[-1].startswith("_"):
            continue
        # A "_"-prefixed *directory* anywhere in the path (e.g. a disposable
        # scratch subfolder) is exempt the same way root "_"-prefixed files
        # are -- matches this repo's own scratch-script convention.
        if any(part.startswith("_") and part != rel.parts[-1] for part in rel.parts[:-1]):
            continue
        files.append(path)
    return files


def check() -> list[str]:
    """Return a list of human-readable violation descriptions -- empty
    means clean.
    """
    violations: list[str] = []
    for path in _iter_scoped_files():
        resolved = path.resolve()
        if resolved == REGISTRY_FILE.resolve() or resolved == THIS_FILE or resolved in TEST_FILES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for match in _VIOLATION_PATTERN.finditer(text):
            line_no = text.count("\n", 0, match.start()) + 1
            rel = path.relative_to(REPO_ROOT)
            violations.append(f"{rel}:{line_no}: {match.group(0)}")
    return violations


def main() -> None:
    violations = check()
    if violations:
        print(
            "FAILED -- literal Claude model ID found outside models.py "
            f"({len(violations)} violation(s)):",
            file=sys.stderr,
        )
        for v in violations:
            print(f"  {v}", file=sys.stderr)
        print(
            "\nmodels.py is the single model registry for this project -- see its own "
            "docstring for the version-explicit key convention. Add/confirm the model in "
            "MODEL_REGISTRY and resolve it via resolve_model()/resolve_model_key() instead "
            "of hardcoding the string here.",
            file=sys.stderr,
        )
        sys.exit(1)
    print("OK -- no literal Claude model ID found outside models.py.")


if __name__ == "__main__":
    main()
