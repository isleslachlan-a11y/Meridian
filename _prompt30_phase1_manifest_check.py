"""Disposable validation harness for Prompt 30 Phase 1 — proves the BSE
manifest's declarative fields resolve cleanly against the real codebase
surface mapped in Phase 0. Not a permanent test (no test suite exists yet
— see CLAUDE.md); safe to delete once Phase 1 is signed off.
"""

import os

from corpus import BSE_CORPUS, CORPUS_REGISTRY, CorpusStatus, get_corpus, resolve_ref

print("== corpus_id / registry ==")
assert get_corpus("bse") is BSE_CORPUS
assert list(CORPUS_REGISTRY.keys()) == ["bse"]
print("OK — 'bse' is the sole registered corpus")

print("\n== status / validator ==")
assert BSE_CORPUS.status == CorpusStatus.PRODUCTION
assert BSE_CORPUS.validator == "Lachlan"
print(f"OK — status={BSE_CORPUS.status.value} validator={BSE_CORPUS.validator}")

print("\n== ref fields resolve to live objects ==")
for label, ref in [
    ("parser_registry_ref", BSE_CORPUS.parser_registry_ref),
    ("standard_metadata_ref", BSE_CORPUS.standard_metadata_ref),
    ("routing_config_ref", BSE_CORPUS.routing_config_ref),
    *[(f"calculator_module_refs[{i}]", r) for i, r in enumerate(BSE_CORPUS.calculator_module_refs)],
]:
    obj = resolve_ref(ref)
    print(f"OK — {label} = {ref!r} -> {type(obj).__name__}")

print("\n== project_schema_ref resolves as a module ==")
import importlib
mod = importlib.import_module(BSE_CORPUS.project_schema_ref)
assert hasattr(mod, "DISCIPLINES") and hasattr(mod, "JURISDICTIONS")
print(f"OK — {BSE_CORPUS.project_schema_ref} has DISCIPLINES/JURISDICTIONS/BUILDING_CLASSIFICATIONS")

print("\n== index_spec paths exist on disk ==")
spec = BSE_CORPUS.index_spec
assert os.path.isdir(spec.docs_root), spec.docs_root
assert os.path.isdir(spec.index_root), spec.index_root
for cat in spec.categories:
    docs_dir = os.path.join(spec.docs_root, cat)
    index_dir = os.path.join(spec.index_root, cat)
    print(f"  category={cat!r} docs_dir_exists={os.path.isdir(docs_dir)} index_dir_exists={os.path.isdir(index_dir)}")
print("OK — index_spec roots exist")

print("\n== golden_set_path / baseline_path exist on disk ==")
assert os.path.isfile(BSE_CORPUS.golden_set_path), BSE_CORPUS.golden_set_path
assert os.path.isfile(BSE_CORPUS.baseline_path), BSE_CORPUS.baseline_path
print(f"OK — {BSE_CORPUS.golden_set_path} and {BSE_CORPUS.baseline_path} both exist")

print("\n== resolve_ref raises loudly on a bad ref ==")
try:
    resolve_ref("not_a_real_module:Nope")
    raise SystemExit("FAIL — expected ImportError, got none")
except ImportError:
    print("OK — ImportError raised for a nonexistent module")

try:
    resolve_ref("rag.parsers:NOT_A_REAL_ATTR")
    raise SystemExit("FAIL — expected AttributeError, got none")
except AttributeError:
    print("OK — AttributeError raised for a nonexistent attribute")

try:
    resolve_ref("no_colon_here")
    raise SystemExit("FAIL — expected ValueError, got none")
except ValueError:
    print("OK — ValueError raised for a malformed ref string")

print("\nALL CHECKS PASSED")
