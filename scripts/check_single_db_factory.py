"""Single connection factory, Phase 4 -- CI check.

Fails if any Python file outside `db.py` constructs a Postgres connection
(a `psycopg2.connect(...)` call, or a locally-defined `_connect()` function
-- the exact shape the eight pre-refactor copies all took). This is the
structural enforcement Phase 4 asks for: "convention did not prevent this
[incident] and will not prevent it again" -- a human remembering to import
from `db.py` is exactly the thing that already failed once, when
`entitlements.py` fixed its connection recipe and nobody noticed
`pg_store.py` never got the same fix. This check makes a second copy fail
CI instead of relying on anyone noticing.

Grep-based, not AST-based -- the prompt's own Phase 4 explicitly says a
grep-based check is sufficient, and a textual `psycopg2.connect(` or
`def _connect(` match is unambiguous enough here not to need more.

Scope: `backend/`, `utils/`, `scripts/` (this directory), and repo-root
`.py` files that do NOT start with `_`. Root-level files starting with `_`
(`_promptN_*.py`, `_phaseN_apply.py`, etc.) are this repo's own established
convention for disposable, one-off dev/validation scripts (see CLAUDE.md's
note on them, and `.dockerignore`'s matching exclusion patterns) -- they are
never imported by the running application and are documented as safe to
ignore or delete once the rollout they validated has merged. Gating CI on
them would create ongoing friction for zero runtime safety benefit. This is
a deliberate scope decision, not an oversight -- Phase 0's own reconnaissance
found one of them (`_prompt32_phase3_check.py`) already carrying the stale,
pre-fix connection recipe; that file was deleted as part of this same phase
specifically so the exemption doesn't end up quietly hiding a known-bad
example (see CLAUDE.md's Postgres Connections section).

Run: python scripts/check_single_db_factory.py
Exit 0 = clean, exit 1 = violation(s) found (prints each one).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# The one legitimate location, plus this checker's own file (whose
# docstring above necessarily quotes the patterns it looks for). Neither is
# ever flagged.
FACTORY_FILE = REPO_ROOT / "db.py"
THIS_FILE = Path(__file__).resolve()

# Directories whose .py files are all in-scope (recursively).
SCOPED_DIRS = ["backend", "utils", "scripts"]

_VIOLATION_PATTERNS = [
    re.compile(r"psycopg2\.connect\s*\("),
    re.compile(r"^\s*def\s+_connect\s*\(", re.MULTILINE),
]


def _iter_scoped_files() -> list[Path]:
    files: list[Path] = []
    for dirname in SCOPED_DIRS:
        d = REPO_ROOT / dirname
        if d.is_dir():
            files.extend(sorted(d.rglob("*.py")))
    # Repo-root .py files, excluding the disposable "_"-prefixed convention
    # and the factory itself.
    for f in sorted(REPO_ROOT.glob("*.py")):
        if f.name.startswith("_"):
            continue
        if f == FACTORY_FILE:
            continue
        files.append(f)
    return files


def check() -> list[str]:
    """Return a list of human-readable violation descriptions -- empty
    means clean.
    """
    violations: list[str] = []
    for path in _iter_scoped_files():
        if path.resolve() == THIS_FILE:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for pattern in _VIOLATION_PATTERNS:
            for match in pattern.finditer(text):
                line_no = text.count("\n", 0, match.start()) + 1
                rel = path.relative_to(REPO_ROOT)
                violations.append(f"{rel}:{line_no}: {match.group(0).strip()}")
    return violations


def main() -> None:
    violations = check()
    if violations:
        print(
            "FAILED -- Postgres connection constructed outside db.py "
            f"({len(violations)} violation(s)):",
            file=sys.stderr,
        )
        for v in violations:
            print(f"  {v}", file=sys.stderr)
        print(
            "\ndb.py is the single connection factory for this project -- see its own "
            "docstring and CLAUDE.md's Postgres Connections section for why. Import "
            "get_connection() from db.py instead of constructing a connection here.",
            file=sys.stderr,
        )
        sys.exit(1)
    print("OK -- no Postgres connection construction found outside db.py.")


if __name__ == "__main__":
    main()
