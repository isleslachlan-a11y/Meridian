"""Drawing Library Phase B -- isolation check.

Proves backend/app/routers/drawings.py and backend/app/drawings_store.py
import nothing from the ReAct agent, the standards retriever, corpus_gate,
or the SSE marker/Answer pipeline (architectural invariant #4). Uses `ast`
to parse each file's actual import statements rather than a text grep, so it
can't be fooled by a comment/docstring mentioning one of the forbidden names
(this module's own docstring and comments do, deliberately, to document why).

Run from meridian/ as cwd:
    ./venv/Scripts/python.exe _drawings_phaseB_isolation_check.py
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

FILES = [
    Path("backend/app/routers/drawings.py"),
    Path("backend/app/drawings_store.py"),
]

# Prefix-matched against every imported module name.
FORBIDDEN_PREFIXES = [
    "agent",              # ReAct agent / orchestrator / direct_retriever / tools
    "rag",                # standards retriever / indexer / router
    "corpus_gate",        # corpus status/binding gate
    "backend.app.sse",    # SSE event formatting
    "backend.app.query_logic",  # Answer marker/escape pipeline
]


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                modules.add(node.module)
    return modules


def main() -> None:
    failures: list[str] = []

    for path in FILES:
        if not path.exists():
            failures.append(f"{path}: file not found")
            continue
        modules = _imported_modules(path)
        for mod in sorted(modules):
            for forbidden in FORBIDDEN_PREFIXES:
                if mod == forbidden or mod.startswith(forbidden + "."):
                    failures.append(f"{path}: forbidden import '{mod}' (matches '{forbidden}')")
        print(f"{path}: imports = {sorted(modules)}")

    if failures:
        print(f"\n{'-'*60}")
        print(f"FAILED -- {len(failures)} isolation violation(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("PASSED -- no imports from agent/rag/corpus_gate/sse/query_logic in either file.")


if __name__ == "__main__":
    main()
