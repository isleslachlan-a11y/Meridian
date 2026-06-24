# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## Project Identity

**Product name:** Meridian (codebase root: `Xpert/`)
**Purpose:** A discipline-specialist AI assistant for building services engineers — answers compliance questions with clause citations, performs engineering calculations, and manages firm-specific knowledge.

Three integrated capabilities served from a single Streamlit app:
1. **Standards Specialist** — RAG-powered agent on NCC, AS/NZS, CIBSE, BSRIA, AIRAH documents. Cites exact clauses. Never fabricates.
2. **Calculator Library** — Python calculators for pipe sizing, ventilation, psychrometrics, drainage, heat load, refrigerant charge.
3. **Knowledge Hub** — Browseable knowledge card library (Pinterest-style grid) plus document upload and vector index management. Cards stored in `knowledge_cards.json`.

---

## Tech Stack — Do Not Deviate

| Layer | Technology | Version |
|---|---|---|
| Frontend | Streamlit | ≥1.32 |
| LLM (standard/detailed) | Anthropic Claude API | `claude-sonnet-4-6` |
| LLM (concise fast path) | Anthropic Claude API | `claude-haiku-4-5-20251001` |
| Agent framework | LlamaIndex ReActAgent | ≥0.10 |
| Embeddings | HuggingFace BGE | `BAAI/bge-small-en-v1.5` — free, local, no API cost |
| Vector store | LlamaIndex SimpleVectorStore (default) / FAISS IVF-PQ (optional) | Built-in or faiss-cpu |
| Reranker | sentence-transformers CrossEncoder | `cross-encoder/ms-marco-MiniLM-L-6-v2` (optional) |
| PDF processing | `rag/pdf_utils.py` (pdfminer + pymupdf) | Custom tiered extractor — do NOT use default pypdf |
| Calculations | Pure Python | ≥3.11 |
| Env management | python-dotenv | Current |

**Why `bge-small-en-v1.5`:** Runs locally, no per-token cost. Index built once and reused.
**Why mode-differentiated models:** Concise path uses Haiku for ~3-5s first-token latency; Sonnet for standard/detailed depth. Do not substitute or collapse to a single model.

---

## Running the Project

```bash
# First time setup
cd meridian
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env — add ANTHROPIC_API_KEY

# Build all indexes (after adding PDFs to documents/)
python -c "from rag.indexer import rebuild_all_indexes; rebuild_all_indexes()"

# Rebuild a specific index only
python -c "from rag.indexer import rebuild_index; rebuild_index('documents/standards', 'index_storage/standards')"

# Launch (run from the repo root — engine code (agent/, rag/, calculators/, utils/,
# config.py) stays at the root; only the Streamlit presentation layer moved into
# streamlit_app/ during the Prompt 27 FastAPI/Next.js migration)
streamlit run streamlit_app/app.py

# LAN access
streamlit run streamlit_app/app.py --server.port 8501 --server.address 0.0.0.0

# Diagnose PDF extraction quality (run after adding new documents)
python diagnose.py

# Verify retrieval is working after index rebuild
python verify.py

# (Optional) Convert SimpleVectorStore indexes to FAISS IVF-PQ for near-instant cold start
# Run once after building indexes; orchestrator auto-detects and uses FAISS when present
python scripts/rebuild_indexes.py

# FastAPI backend (Prompt 27 Phase 1) — also run from meridian/ as cwd, same reason as above.
# No frontend yet (Phase 2) — exercise it directly, e.g. curl -N -X POST localhost:8000/query ...
uvicorn backend.app.main:app --reload --port 8000
```

**Required environment variable:**
```
ANTHROPIC_API_KEY=sk-ant-...
```

**Windows note:** launch via `venv\Scripts\python.exe -m streamlit run streamlit_app\app.py` rather than a bare `streamlit` shim — avoids an `openpyxl`/pandas import path issue seen with some venv installs. Always invoke from the repo root (`meridian/`) as the working directory, even though the entry script now lives one level deeper — `config.py`'s `DOCS_DIR`/`INDEX_DIR` and every `agent.*`/`rag.*`/`calculators.*` import resolve relative to cwd, not relative to `streamlit_app/app.py`'s own location.

**`.streamlit/config.toml`** sets `fileWatcherType = "none"`. Required because `llama-index-embeddings-huggingface` pulls in `transformers`, whose vision submodules import `torchvision` at load time and trigger Streamlit's watcher into a flood of `ModuleNotFoundError` noise. Hot reload is not needed for this app — do not re-enable without addressing that first.

---

## Project Structure

```
meridian/                           # repo root = app root (still true post-Prompt-27)
├── streamlit_app/                  # Streamlit presentation layer — moved here intact during the
│   │                               # Prompt 27 migration (git mv, history preserved); everything else
│   │                               # below stayed at the repo root because backend/ (FastAPI, being
│   │                               # built alongside it) needs to import agent/rag/calculators/utils
│   │                               # too. Always run `streamlit run streamlit_app/app.py` from THIS
│   │                               # (meridian/) directory as cwd — see "Running the Project".
│   ├── app.py                      # Streamlit entry point — home screen only
│   ├── session_state.py            # Shared KEY_* constants (legacy — pages use own _init_session_state())
│   └── pages/
│       ├── 01_Standards_Specialist.py  # Chat interface — primary product page
│       ├── 02_Calculators.py           # Structured calculator forms (8 tabs) — resolves the
│       │                               # hvac_psych dir and the two reference HTML tools via
│       │                               # `dirname(__file__)/../../...` (two levels back to repo root)
│       └── 03_Knowledge_Hub.py         # Browse (card grid) + Manage (upload/index) — toggled by button
│
├── backend/                        # FastAPI (Prompt 27 Phase 1) — imports agent/rag/calculators/utils
│   └── app/                        # below unchanged; also run from meridian/ as cwd (uvicorn backend.app.main:app)
│       ├── main.py                 # FastAPI app + lifespan (calls warm_up()); CORS for localhost:3000 dev only
│       ├── query_logic.py          # process_query() — owns all three marker/escape mechanisms server-side
│       ├── dual_logging.py         # Writes both logs/query_log.jsonl AND usage_logs/sessions.jsonl + feedback.jsonl
│       ├── sse.py                  # SSEEvent -> "event: x\ndata: {...}\n\n" formatting
│       ├── context.py              # RequestContext stub (D1 — single-tenant)
│       ├── calc_models.py          # Pydantic request models, one per calculators/*.py function
│       └── routers/
│           ├── health.py           # GET /health
│           ├── query.py            # POST /query (SSE)
│           ├── feedback.py         # POST /feedback (both ID systems)
│           └── calculators.py      # POST /calculators/* — 9 thin wrappers, one per ALL_CALC_TOOLS entry
│
├── config.py                       # Central config dataclass + retrieval profiles, loaded from .env
├── diagnose.py                     # Classify all PDFs and preview extracted text
├── verify.py                       # Run 5 test queries to confirm retrieval post-rebuild
├── .env                            # NEVER commit
├── .env.example                    # Commit this — template only
│
├── knowledge_cards.json            # Flat JSON store for Browse-mode knowledge cards
├── .streamlit/
│   └── config.toml                 # fileWatcherType = "none" — see Running the Project; resolved
│                                    # relative to cwd (meridian/), not relative to app.py, so it did
│                                    # NOT need to move into streamlit_app/ alongside app.py
├── logs/
│   ├── retrieval_misses.log        # Queries matching MISS_PATTERNS — index coverage gaps
│   └── timeout.log                 # Agent timeout events
├── scripts/
│   ├── rebuild_indexes.py          # Convert SimpleVectorStore → FAISS IVF-PQ for mmap cold start
│   ├── inspect_index.py            # Inspect index contents and metadata
│   ├── evaluate_metadata.py        # Evaluate metadata coverage across indexed documents
│   ├── routing_report.py           # Summarise logs/query_log.jsonl — route distribution, router confidence, fast-path escalation rate
│   ├── timing_report.py            # Summarise logs/query_log.jsonl — latency percentiles, per-stage timings, cache hit rate
│   ├── preprocess_pdf.py           # Re-save a PDF via pikepdf (disable object streams, normalize content) — fixes pdfminer/pdfplumber hanging on AS/NZS 3500.3:2021 p.2+
│   ├── _as3500_smoke_test.py       # Synthetic smoke test for rag/parsers/as3500.py (hand-built page dicts, no source PDF needed)
│   ├── _ncc_vol3_smoke_test.py     # Synthetic smoke test for rag/parsers/ncc_vol3.py (46 assertions, no Vol3 PDF needed)
│   ├── _ncc_vol2_smoke_test.py     # Synthetic smoke test for rag/parsers/ncc_vol2.py
│   ├── run_evals.py                # Run evals/golden_set.jsonl through the real pipeline; regression-checks against evals/baseline.json (real API cost)
│   ├── feedback_to_eval.py         # Join feedback.jsonl (negative) ↔ logs/query_log.jsonl on query_id; print golden-set case templates
│   ├── error_analysis.py           # Mine negative feedback for systemic issues — rate tables by route/mode/source_doc, plus clustering once ≥30 negatives
│   ├── export_training_data.py     # Export training_data/retrieval_pairs.jsonl + router_examples.jsonl (no training code)
│   └── _prompt18*.py … _prompt24_carpark_tests.py, _prompt24_tmv_tests.py # Disposable dev validation harnesses, one set per prompt that needed one — not general tooling
│
├── evals/
│   ├── golden_set.jsonl             # Curated regression cases — commit this (the regression contract)
│   ├── baseline.json                # Pass/fail snapshot per case — commit this; updated by promoting known_gap cases
│   └── runs/                        # Per-run output from scripts/run_evals.py — gitignored (real query/response data + API spend)
│
├── agent/
│   ├── orchestrator.py             # run_query() generator, build_agent(), warm_up(), per-query instrumentation; also defines CONCISE_SYSTEM_PROMPT and _MODE_CONFIGS
│   ├── prompts.py                  # SYSTEM_PROMPT (ReActAgent only), RESPONSE_MODES, GROUNDING_INSTRUCTION
│   ├── tools.py                    # ALL_CALC_TOOLS as FunctionTools (10 tools)
│   ├── preprocessor.py             # detect_query_context(), preprocess_query()
│   ├── memory.py                   # build_context_window(), extract_topics(), rolling session summarisation
│   ├── direct_retriever.py         # answer_fast_path() — single-pass hybrid BM25+vector, no ReAct; FastPathEscalate
│   ├── state_detector.py           # detect_state(), is_ncc_query() — NCC state-schedule query scoping
│   └── response_cache.py           # ResponseCache — session-scoped LRU (100-entry) for the Standards page
│
├── rag/
│   ├── indexer.py                  # build_or_load_index(), rebuild_index(), get_query_engine(), get_custom_retriever(), rebuild_all_indexes()
│   ├── router.py                   # classify_query() — Haiku-based fast_path/agent router; RouteDecision, ROUTER_FAST_PATH_THRESHOLD
│   ├── pdf_utils.py                # Tiered PDF extractor (digital/scanned_ocr/unreadable)
│   ├── metadata_map.py             # STANDARD_METADATA — filename → standard/discipline/publisher
│   ├── parsers/                    # Document-specific parsers — see "Document-Specific Parser Architecture"
│   ├── query_cache.py              # Legacy MD5-keyed response cache — superseded by agent/response_cache.py
│   └── retriever.py                # STUB — not yet implemented; do not use
│
├── utils/
│   ├── export.py                   # generate_calculation_note() — plain-text calc note export
│   ├── knowledge_cards.py          # Card CRUD (load/save/search) against knowledge_cards.json
│   ├── card_extractor.py           # AI extraction of cards from text/PDFs via claude-sonnet-4-6
│   ├── seed_cards.py               # Curated starter cards — run once to populate on first deploy
│   ├── usage_logger.py             # start_session/log_query_response/log_feedback/log_correction
│   ├── query_logger.py             # QueryRecord, log_query(), new_query_id() — per-query routing/timing/token log → logs/query_log.jsonl
│   └── training_data_exporter.py   # Export sessions.jsonl → training_data/ for fine-tuning
│
├── calculators/
│   ├── ventilation_natural.py      # AS 1668.4—2012 — STUB ONLY, not yet implemented
│   ├── ventilation_mechanical.py   # AS 1668.2
│   ├── as3500_pipe_sizing_ht.py    # AS 3500.1 — pressure drop table method
│   ├── hot_water.py                # AS 3500.4
│   ├── drainage.py                 # AS 3500.2
│   ├── stormwater.py               # AS 3500.3
│   ├── heat_load.py                # AIRAH DA09 Section 9 — room sensible/latent heat loads
│   ├── psychrometrics.py           # AIRAH DA09 — Carrier Simplified Method (full ADP/ESHF)
│   ├── as5149_refrigerant_charge_calculator.py  # AS 5149 — refrigerant charge limits
│   ├── location_data.py            # AIRAH location design conditions DB (reads from data/)
│   ├── "as3500_pipe_sizing_calculator (1).py"  # STRAY DUPLICATE — older/incomplete draft superseded by as3500_pipe_sizing_ht.py; unreferenced, safe to delete
│   └── hvac_psych/                 # Standalone Tkinter psychrometric chart app — NOT part of Streamlit
│       ├── main.py                 # Entry point: python calculators/hvac_psych/main.py
│       ├── psychrometrics.py       # Core psychrometric property calculations
│       ├── hvac_calcs.py           # HVAC-specific calculations (loads, ADP, ESHF)
│       ├── solver.py               # Iterative ADP solver
│       ├── chart.py                # Matplotlib psychrometric chart rendering
│       ├── gui.py                  # Tkinter UI
│       ├── constants.py            # Physical constants and defaults
│       └── utils.py                # Shared helpers
│
├── data/                           # AIRAH design condition spreadsheets (3 vintage files)
├── documents/                      # Licensed PDFs — NEVER commit
└── index_storage/                  # Auto-generated vector indexes — NEVER commit
```

Root-level `_promptN_*.py` files (currently spanning prompts 19c through 26, e.g.
`_prompt23_vol2_survey.py`, `_prompt25_multidoc_validation.py`) and their captured
`*_out.txt`/`partN_out.txt`/`*_out.json` outputs follow the same disposable-validation-harness
pattern as `scripts/_prompt18*.py`/`_prompt19*.py` above, just run from the project root —
safe to ignore or delete once the rollout they validated is merged.

**Prompt 27 — Streamlit → Next.js/FastAPI migration (Phase 1 complete).** Transport-and-presentation
migration only; the RAG/agent/calc engine is frozen and byte-for-byte unchanged (see the
migration's own hard constraints for the full list). `streamlit_app/` (above) was step one —
the existing flat app moved there intact, verified booting and all three pages rendering via a
headless-browser pass. Phase 1 (`backend/` — FastAPI) is built: `backend/app/main.py` (lifespan
calls the existing `warm_up()`), `routers/{health,query,feedback,calculators}.py`. `frontend/`
(Next.js) is Phase 2, not yet started. `streamlit_app/` is kept running and is the system of
record until Phase 3 parity sign-off.

`backend/app/query_logic.py` owns the three marker/escape mechanisms server-side (constraint #4).
Live testing against the real agent route caught two real leak bugs that code review alone had
missed — both fixed and re-verified live, see the module's own docstring/comments for the exact
mechanism: (1) the page's own `_stream_answer()` only ever strips the *first* `Answer:` marker, so
a ReAct self-correction (a second Thought:/Answer: cycle) leaks raw trace text — fixed by detecting
a second cycle marker after streaming has begun and switching to silent buffering, emitting one
`correction` SSE event with the clean final answer once the run completes, instead of relying on
Streamlit's placeholder-repaint trick (which has no SSE equivalent); (2) a cycle marker word can
arrive split across two streamed deltas (e.g. `"Thought"` then `":"` separately) — fixed by
withholding the last 12 characters (`_MARKER_HOLDBACK`, longest marker length) during live
streaming until they're confirmed not to be a marker-in-progress, flushed once on generator
completion. `agent/response_extraction.py` (new) holds the shared `extract_final_answer()` logic —
moved out of `streamlit_app/pages/01_Standards_Specialist.py` (pure move, no behaviour change) so
both frontends use the exact same hedge-detection rather than risking drift between two copies.

`calculators/hvac_psych/__init__.py` (new) is the constraint-#2-permitted additive boundary —
internally does the same `sys.path` trick `pages/02_Calculators.py` already used, just packaged
once so FastAPI gets a clean `from calculators.hvac_psych import ...`. Verified it does not collide
with `calculators/psychrometrics.py` (different file, same basename, different `sys.modules` key —
checked directly: `calculators.psychrometrics` and bare `psychrometrics` coexist fine).

`evals/phase1_latency_baseline.json` (new) — per-route first-token/total latency medians (3 samples
each, distinct queries to avoid `run_query()`'s process-scoped cache producing a false near-0ms
sample on a repeat query), captured via `scripts/_prompt27_latency_baseline.py`. This is the
Phase 3 cutover regression bar constraint #5 asks for. Medians as captured 2026-06-24: concise
first-token ~1.6s / total ~2.7s; fast_path ~6.3s / ~8.1s; multi_doc ~6.8s / ~24.7s; agent ~6.6s /
~26.8s. `multi_doc` was verified live for the first time during this capture (previously only
verified by code-reading, since it's structurally identical to `fast_path`) — zero ReAct-marker
leakage confirmed across all samples on all four routes.

Known gaps deferred past Phase 1: `multi_doc`/`fast_path` escalation invariant was verified via a
mocked `FastPathEscalate` (no live trigger occurred naturally in testing, but the underlying
generators' contract is unmodified and unit-tested); `session_start`/`session_end` usage-log
lifecycle events (frontend-lifecycle concepts — app open/close) are not wired from any backend
route, deferred to Phase 2 when there's an actual frontend lifecycle to hook them to.

---

## Agent Architecture

**Two entry points** — pages never call `build_agent()` directly:
- `run_query(full_query, mode, clean_query, history)` in `agent/orchestrator.py` — generator yielding response tokens. Used for `concise` mode (always) and for the ReActAgent (`agent` route on `standard`/`detailed`).
- `answer_fast_path(query, route_decision, raw_history)` in `agent/direct_retriever.py` — generator yielding response tokens for the router's `fast_path` route on `standard`/`detailed`. Called directly from `pages/01_Standards_Specialist.py`, **before** `run_query()`.

**Query router** — `classify_query(query, history_summary)` in `rag/router.py` decides `fast_path` vs `agent` for `standard`/`detailed` modes (`concise` never enters the router):
- A single `claude-haiku-4-5-20251001` call returns `RouteDecision(route, confidence, reason, target_documents)` as JSON.
- `ROUTER_FAST_PATH_THRESHOLD = 0.8` — a `"fast_path"` decision below this confidence is downgraded to `"agent"`. Any parse/API failure also falls back to `"agent"`. The router is conservative by design: uncertain queries always get the full ReAct agent.
- `target_documents` — when the query clearly targets one of the 8 `_KNOWN_CUSTOM_DOCUMENTS` (e.g. `"AS 1668.2-2012"`, `"NCC 2022 Volume One"`, the four `"AS/NZS 3500.x:2021"` parts), the router names it so `answer_fast_path()` can route straight to `get_custom_retriever()` for that document.
- `rag/router.py` is the **only** `classify_query()` in the codebase. It replaced the old regex-based `agent/query_classifier.py` (`QueryComplexity.SIMPLE/STANDARD/COMPLEX`), which has been deleted.
- Sidebar toggle → `st.session_state.force_agent_route`: when set, the router is skipped and `route="agent"` is forced (useful for debugging/comparing against the fast path).
- `extract_topics()` (`agent/memory.py`) over the last 3 prior exchanges feeds the router's `history_summary` argument, so follow-up questions that depend on conversation context are routed to the agent.

| Mode | Route | Path | Model | First token |
|---|---|---|---|---|
| `concise` | n/a — never routed | `_run_concise_direct()` — AutoMergingRetriever → single streaming Haiku call, no agent loop | `claude-haiku-4-5-20251001` | ~1-3s |
| `standard`/`detailed` | `fast_path` (confidence ≥ 0.8) | `answer_fast_path()` — single retrieval round + one streamed Sonnet call, no ReAct | `claude-sonnet-4-6` | ~8-15s |
| `standard`/`detailed` | `agent` (confidence < 0.8, classifier failure, or forced) | ReActAgent — multi-iteration retrieval + reasoning | `claude-sonnet-4-6` | standard ~30-60s, detailed ~60-120s |

**Concise fast path** — `_run_concise_direct()` in `orchestrator.py`: parallel retrieval via `AutoMergingRetriever` across all indexes → `_build_context_string()` (table-aware, 4000 char budget) → single streaming Haiku call. No tool calls, no agent loop. Uses `CONCISE_SYSTEM_PROMPT` (defined in `orchestrator.py`, not `prompts.py`) — a shorter, table-interpretation-focused prompt separate from `SYSTEM_PROMPT`.

**`fast_path` route** — `answer_fast_path()` in `agent/direct_retriever.py`:
1. `_expand_query()` appends domain-specific BM25 terms (office/carpark/isolation-room/recirculation patterns) for retrieval only — the unexpanded query is used in the LLM message.
2. Resolves `document_id` from `route_decision.target_documents` first, else `_detect_document_id()` (regex over `_DOCUMENT_PATTERNS`) — used for the `custom_bm25` sub-path.
3. `_retrieve_fast_path_parallel()` runs two sub-paths concurrently: `custom_bm25` (`get_custom_retriever(document_id, top_k=12)` — BM25 over that document's flat `ParsedChunk` nodes, only when `document_id in _custom_node_cache`) and `automerge_fusion` (the same AutoMerging + BM25 `QueryFusionRetriever` pipeline as `make_knowledge_tool()`, run across all three category indexes regardless of `document_id`). Results deduped by `node_id`.
4. Cross-encoder reranks to top 12, then `_get_table_candidates()` injects table chunks via metadata filter + keyword overlap (the cross-encoder's 512-token window would otherwise drop large table chunks to their header). Table nodes are sorted first; `char_budget` is 16000 if any table chunks are present, else 8000.
5. Single streaming Sonnet call using `DIRECT_FORMAT_PROMPT + GROUNDING_INSTRUCTION` (both referenced/defined in `direct_retriever.py`).
6. **Escalation** — `FastPathEscalate` is raised, before any token is yielded, when: no indexes are loaded, no relevant context survives retrieval/reranking, or the synthesis call's first chunk is the literal token `INSUFFICIENT_CONTEXT`. `pages/01_Standards_Specialist.py` catches this and transparently re-streams via `run_query()`/ReActAgent, showing "Escalating to detailed analysis...".

**Standard/Detailed ReAct path (`agent` route)** — `build_agent(mode)` (cached per mode in `_cached_agents`): assembles three knowledge base `FunctionTool`s + 10 calc tools → `ReActAgent`. Runs in a worker thread; tokens flow to the page via `queue.Queue` with a deadline-based timeout. Knowledge tools use `make_knowledge_tool()` which retrieves → cross-encoder reranks (top 4) → returns raw context without an internal LLM synthesis call. Agent synthesises from the raw chunks.

**Tools available to the ReActAgent:**
1. `standards_knowledge_base` — retrieve + rerank on standards index
2. `design_guides_knowledge_base` — retrieve + rerank on design guides index
3. `firm_knowledge_base` — retrieve + rerank on firm knowledge index
4. All 10 calculation tools from `ALL_CALC_TOOLS` in `agent/tools.py`

**Mode configs** — `CONCISE_CONFIG` / `STANDARD_CONFIG` / `DETAILED_CONFIG` (collected in `_MODE_CONFIGS`) each define `model`, `max_tokens`, `max_iterations`, `top_k`, `similarity_cutoff`, `agent_budget_s`, and a derived `drain_deadline_s = agent_budget_s + buffer` (15s concise, 30s standard/detailed). `agent_budget_s` is passed to `ReActAgent(timeout=...)` — the agent's own internal limit. `drain_deadline_s` is `run_query()`'s outer queue-drain deadline and is always strictly greater than `agent_budget_s`, so the outer loop can never expire before (or at the same instant as) the agent's own timeout — previously both used the same value and raced, cutting off successful runs mid-synthesis.

**Index loading** — `_cached_load_indexes()` (decorated `@st.cache_resource`): tries FAISS IVF-PQ mmap first (fast, ~1s); falls back to SimpleVectorStore JSON (~45s). Run `python scripts/rebuild_indexes.py` once to enable the FAISS fast path. FAISS files: `faiss.index` + `faiss_id_map.json` per index dir.

**Cross-encoder reranker** — `cross-encoder/ms-marco-MiniLM-L-6-v2` loaded lazily via `sentence_transformers`. Falls back to simple truncation if not installed. Used by the ReAct path's `make_knowledge_tool()` and by `answer_fast_path()`'s `_rerank()`.

**Startup** — `warm_up()` called at app start: triggers `_cached_load_indexes()` then builds the standard agent in a background daemon thread so the first user query doesn't pay cold-start cost.

**Mode-aware retrieval** — `set_retrieval_mode(mode)` sets module-level `_current_mode`. Knowledge base FunctionTools read this at call time to select the matching retrieval profile from `config.py`. No agent rebuild needed when switching modes.

**Query caches (two layers):**
- `orchestrator.py` — process-scoped SHA-256 dict (`_query_cache`), keyed on `mode:query`. Persists for the server process lifetime. Checked first inside `run_query()` — **not** checked by `answer_fast_path()`. Misses are not cached (retrieval gap → may resolve after re-indexing).
- `agent/response_cache.py` — `ResponseCache`, a session-scoped LRU (100-entry, MD5-keyed). Stored in `st.session_state.response_cache`. The Standards Specialist page checks this *before* the router runs, for every mode/route including `fast_path`. Note: `rag/query_cache.py` exists as a legacy module but is no longer the active session cache.

**History trimming (two separate mechanisms):**
- `HISTORY_WINDOW = 6` in `orchestrator.py` — simple slice applied to raw history before any agent/fast-path call. Separate from memory.py summarisation.
- `_clean_history()` in `orchestrator.py` — strips `RESPONSE_DISCLAIMER` blocks from assistant messages (so the API never sees them as conversation content) and enforces alternating user/assistant roles required by the Anthropic API. Used when building messages for both the concise path and `answer_fast_path()`.
- `build_context_window()` in `agent/memory.py` — rolls older exchanges into a summary when `SUMMARY_THRESHOLD=6` is reached, keeping `MEMORY_WINDOW=4` verbatim at the tail.

**Per-query instrumentation & logging** — `agent/orchestrator.py` keeps a module-level `_current_instrumentation` dict for the single in-flight query (`reset_query_instrumentation(model)` / `get_query_instrumentation()`), collecting `retrieved_chunks`, `tool_calls`, `agent_iterations`, `timings_ms` (retrieval/agent_loop/synthesis), and `token_counts` (input/output/cache_read/cache_write, extracted from `message_delta` SSE events via `_accumulate_token_usage()`). `_record_retrieval()` / `_record_tool_call()` populate it from both `run_query()` and `answer_fast_path()` — the latter calls `reset_query_instrumentation()` itself since it bypasses `run_query()`. After each query, `pages/01_Standards_Specialist.py` builds a `QueryRecord` (`utils/query_logger.py`) — including `route`/`route_confidence`/`route_reason` from the `RouteDecision` — and appends it to `logs/query_log.jsonl` via `log_query()`; logging failures go to stderr only and never break the response. `scripts/routing_report.py` and `scripts/timing_report.py` summarise this log (route distribution, fast-path escalation rate, latency percentiles, per-stage timings, cache hit rate).

**ReAct response extraction** — `extract_final_answer()` in `pages/01_Standards_Specialist.py` uses `rfind("Answer:")` to strip the ReAct reasoning trace, returning only the final answer block. Uses `rfind` (not `find`) so self-correction steps — where the agent produces an intermediate wrong answer then corrects it — return only the final corrected answer. `answer_fast_path()` output has no `Answer:` marker — its stream IS the final answer.

**Agent call pattern inside `run_query()` (`agent` route, standard/detailed):**

The agent runs in a daemon worker thread; tokens arrive via `queue.Queue`. The main generator drains the queue with a deadline-based timeout (`drain_deadline_s`), so `agent_budget_s` fires correctly even before the first token. The worker calls `agent.run(user_msg=full_query, max_iterations=N)` (LlamaIndex 0.14 Workflow API) and streams `AgentStream` events.

**Retrieval miss logging** — `logs/retrieval_misses.log` captures queries where the response matches `MISS_PATTERNS`. These are not cached. Check this file to identify index coverage gaps. Timeout events go to `logs/timeout.log`.

---

## PDF Extraction Pipeline

The indexer uses a tiered extraction strategy via `rag/pdf_utils.py`.

**Tiers:**

| Tier | Condition | Extractor |
|---|---|---|
| `digital` | avg > 800 chars/page, word length 4-9, low hyphenation | pdfminer |
| `scanned_ocr` | avg 200-800 chars/page OR unusual word length OR high hyphenation | pymupdf |
| `unreadable` | avg < 50 chars/page OR raw markup detected | ocrmypdf (manual) |

Most AS/NZS standards PDFs from the Standards Australia portal pre-2015 are `scanned_ocr` tier. pymupdf handles these significantly better than pdfminer because it uses a different text extraction path for thin OCR overlays.

Do NOT revert to `SimpleDirectoryReader` without a `file_extractor` — it uses pypdf which fails silently on PostScript-origin PDFs.

**Metadata:** Every indexed chunk carries `standard`, `discipline`, `publisher`, `pdf_tier`, `extractor_used`, `source_file`, `page_number`. Metadata is mapped from the filename via `rag/metadata_map.py`. Add new entries to `STANDARD_METADATA` when indexing new documents.

**Chunking:** `HierarchicalNodeParser` with sizes `[1024, 384, 128]`. Only leaf nodes (128-token) are indexed in the vector store. `AutoMergingRetriever` promotes matched leaf nodes to their parent clause context automatically. BM25 runs against leaf nodes and is fused with vector results via `QueryFusionRetriever` (reciprocal_rerank).

**Important:** `SimilarityPostprocessor` is skipped in hybrid mode — reciprocal_rerank scores top out at ~0.017 (= 1/60), which is always below any cosine-similarity cutoff. The postprocessor only applies in vector-only fallback mode.

**Diagnostics:**
- `diagnose.py` — classify all PDFs and preview extracted text; run after adding new documents
- `verify.py` — test 5 queries after any index rebuild; confirms retrieval is working
- `check_ncc.py` — ad-hoc scratch script for debugging `NCCVol1Parser` against `documents/standards/ncc_vol1.pdf` (hardcoded path, raw `pdfplumber` page dumps); not a general tool, edit in place when chasing a specific NCC parsing issue

---

## RAG Configuration

All values live in `config.py` and are the single source of truth — never hardcode them elsewhere.

Two separate mode config dicts exist — do not confuse them:
- `RETRIEVAL_PROFILES` in `config.py` — controls indexer behaviour (`similarity_top_k`, `bm25_top_k`, `use_reranker`, `use_bm25`, `max_tokens`). Read by `rag/indexer.py` `get_query_engine()`.
- `_MODE_CONFIGS` in `orchestrator.py` — controls agent behaviour (`model`, `max_tokens`, `max_iterations`, `timeout_s`, `top_k`). Read by `run_query()` and `build_agent()`.

Three retrieval profiles (concise/standard/detailed) are defined in `config.py` — they differ in `SIMILARITY_TOP_K`, `BM25_TOP_K`, and `SIMILARITY_CUTOFF`. The active profile is selected at query time via `_current_mode` in `orchestrator.py`.

```python
CHUNK_SIZE       = 384   # HierarchicalNodeParser intermediate level — accommodates full clauses
CHUNK_OVERLAP    = 64
SIMILARITY_TOP_K = 8     # vector retriever result count (standard mode)
SIMILARITY_CUTOFF = 0.15 # SimilarityPostprocessor threshold (standard mode)
BM25_TOP_K       = 8     # BM25 retriever result count (standard mode)
```

**Per-mode similarity cutoffs** — `SIMILARITY_CUTOFF_CONCISE` (0.2), `SIMILARITY_CUTOFF_STANDARD` (0.15), `SIMILARITY_CUTOFF_DETAILED` (0.12), also in `config.py`. Selected by mode in `rag/indexer.py` and applied only in vector-only fallback mode (per the reciprocal_rerank note above) — concise is most selective, detailed most permissive.

**Hybrid retrieval** — `get_query_engine()` in `rag/indexer.py` combines a vector retriever with `BM25Retriever` via `QueryFusionRetriever` in `reciprocal_rerank` mode. BM25 requires nodes in `_node_cache`. On a fresh build, nodes are added during indexing. On a disk-load, `build_or_load_index()` repopulates `_node_cache` from the stored docstore so BM25 is available without a rebuild. If the docstore is empty, `get_query_engine()` falls back to vector-only and logs `"BM25 skipped — no cached nodes"`.

Query engines are cached per `(index_dir, mode)` pair via `get_or_build_query_engine()` — calling `get_query_engine()` directly bypasses this cache.

**Rebuilding indexes:**
```bash
# All indexes
python -c "from rag.indexer import rebuild_all_indexes; rebuild_all_indexes()"

# Single index
python -c "from rag.indexer import rebuild_index; rebuild_index('documents/standards', 'index_storage/standards')"
```

Always rebuild after changing `CHUNK_SIZE` — stale index chunks will mismatch the new size.

**PDF extraction failure symptom:** `diagnose.py` shows BROKEN status, agent returns "structural metadata only" for known clauses. Fix: ensure `pdfminer.six` and `pymupdf` are installed and rebuild all indexes.

---

## Response Quality System

**Response modes** — three modes defined as constants in `agent/prompts.py`:

| Constant | Key | Behaviour |
|---|---|---|
| `RESPONSE_MODES["concise"]` | `"concise"` | One paragraph max, key clause only |
| `RESPONSE_MODES["standard"]` | `"standard"` | Proportionate detail, default |
| `RESPONSE_MODES["detailed"]` | `"detailed"` | Full working, all exceptions, Key Actions list |

Selected via sidebar radio (`key="response_mode"`). Injected into `full_query` at call time — not into the system prompt — so each query carries its own mode instruction independently of conversation history. Also passed to `set_retrieval_mode()` to select the matching retrieval profile.

**Grounding instruction** — `GROUNDING_INSTRUCTION` in `agent/prompts.py` is also injected per-query (not just in `SYSTEM_PROMPT`) to reinforce the citation accuracy rule on every call. This matters because tool calls and multi-step reasoning can cause the system prompt to recede in the model's attention.

**Query preprocessor** — `agent/preprocessor.py`:
- `detect_query_context(query)` — regex-matches known standard codes (AS 1668.x, AS 3500.x, NCC, CIBSE, etc.) and returns `{"detected_standards", "primary_tool", "routing_hint", "is_calculation_request"}`
- `routing_hint` is a plain-text line prepended to `full_query` to nudge the agent toward the correct knowledge base tool
- The `detected_standards` list is displayed as a `st.caption()` indicator in the UI

**Streaming guard** — `st.session_state.streaming` is set `True` before any agent call and `False` in a `finally` block. Subsequent submissions while a stream is active are blocked with `st.warning` + `st.stop()`.

---

## Utilities

**`utils/export.py`** — `generate_calculation_note(messages, project_info) -> str`

Formats the full chat session as a plain-text (80-char-wide) engineering calculation note with:
- Header block: project metadata fields
- DISCLAIMER section
- Deduplicated CITATIONS section (regex: `\[[^\]]*\d[^\]]*\]`)
- Numbered QUERY / RESPONSE conversation log (disclaimer stripped from each response)
- Footer

Called from the sidebar "Export as Calculation Note" button; downloaded as `.txt`.

**`utils/knowledge_cards.py`** — knowledge card CRUD

Cards are stored as a flat JSON array in `knowledge_cards.json` at the repo root. Functions: `load_cards()`, `save_cards()`, `add_card()`, `update_card()`, `delete_card()`, `search_cards()`. `add_card()` auto-assigns `id`, timestamps, `colour` (from `DISCIPLINE_COLOURS`), and `icon` (keyword match from `TOPIC_ICONS`). Sort order: pinned first, then `updated_at` descending.

**`utils/card_extractor.py`** — AI card extraction

Calls `claude-sonnet-4-6` to extract structured knowledge cards from a text chunk. Returns a list of card dicts ready to pass to `add_card()`. Only called from the Knowledge Hub Manage page when the user explicitly requests extraction from an uploaded document.

**`utils/seed_cards.py`** — starter card set

`seed_knowledge_base()` populates `knowledge_cards.json` with manually authored engineering reference cards. Run once on first deploy if the card file is empty: `python utils/seed_cards.py`.

**`agent/memory.py`** — rolling session summarisation

| Constant | Value | Meaning |
|---|---|---|
| `MEMORY_WINDOW` | 4 | Verbatim exchanges kept at the tail |
| `SUMMARY_THRESHOLD` | 6 | Total exchanges before summarisation activates |

`build_context_window(messages)` collapses older exchanges into a single summary `"user"` message (topics + citations extracted), prepended to the last `MEMORY_WINDOW` exchanges. Pass the result to `full_query` construction instead of the raw `messages` list. Never pass the full unbounded history to the agent on long conversations.

---

## System Prompts

**Two system prompts exist — do not conflate them:**

| Constant | Location | Used by |
|---|---|---|
| `SYSTEM_PROMPT` | `agent/prompts.py` | ReActAgent (standard/detailed paths) |
| `CONCISE_SYSTEM_PROMPT` | `agent/orchestrator.py` | Direct Haiku call (`_run_concise_direct`) |

`CONCISE_SYSTEM_PROMPT` is shorter and specialised for table interpretation — it instructs Haiku to extract specific values from table excerpts rather than describing table structure. Edit it in `orchestrator.py`, not `prompts.py`.

`SYSTEM_PROMPT` encodes the agent's behaviour contract. Key rules:

1. Always search the knowledge base before answering compliance questions
2. Cite every clause: `[AS 1668.2 Cl. 4.3.2]` format — never omit
3. **GROUNDING RULE:** Only cite clause numbers retrieved from the knowledge base. If a clause is not found, say so explicitly — never fabricate clause numbers.
4. Distinguish DTS provisions from Performance Solution pathways
5. Flag when site-specific assessment or peer review is required
6. Apply Australian context — climate zones, state NCC amendments
7. SI units throughout: kPa, L/s, kW, °C, mm, m
8. Label rules of thumb as preliminary estimates requiring verification
9. Flag cross-discipline impacts (hydraulic → mechanical → fire)
10. Include WHS implications for installation and commissioning
11. **RETRIEVAL TRANSPARENCY:** State when a query falls outside indexed documents

**Output format rules in the prompt:**
- Compliance queries: Requirement → Clause → Exceptions → Key Notes
- Calculations: Method → Inputs → Working → Result → Assumptions
- Design guidance: Recommendation → Justification → Alternatives → Risks
- Complex responses end with a **Key Actions** bullet list

---

## Streamlit Conventions

- Each page has its own `_init_session_state()` that sets all keys for that page. Session state keys used on the Standards Specialist page:

| Key | Type | Default | Notes |
|---|---|---|---|
| `messages` | list | `[]` | Chat history |
| `pending_prompt` | str\|None | `None` | Set by suggestion buttons |
| `streaming` | bool | `False` | Streaming guard — blocks concurrent submissions |
| `ncc_warning_dismissed` | bool | `False` | Session-scoped banner dismiss |
| `response_mode` | str | `"standard"` | Also managed by sidebar radio widget |
| `session_id` | str\|None | `None` | From `start_session()` in usage_logger |
| `current_log_id` | str\|None | `None` | From `log_query_response()` — needed for feedback/correction |
| `current_query_id` | str\|None | `None` | From `new_query_id()` (`utils/query_logger.py`) — set per query, links to `logs/query_log.jsonl` |
| `force_agent_route` | bool | `False` | Sidebar toggle — forces `route="agent"`, skipping `rag.router.classify_query()` |
| `response_cache` | `ResponseCache` | `ResponseCache(max_size=100)` | Session-scoped LRU — see "Agent Architecture" query caches |

- `st.session_state.messages` = list of `{"role": str, "content": str}` dicts; role is `"user"` or `"assistant"`
- The clean user prompt is stored in `messages` and displayed in chat. The `full_query` (with injected mode/grounding/routing/history) is what the agent receives — **never display `full_query` in the UI**
- Feedback is logged to `feedback.jsonl` (append-only JSONL) — see "Usage Logging & ML Training Pipeline" for schema and how it joins to `logs/query_log.jsonl`
- Only call `st.rerun()` when genuinely necessary

---

## Calculator Standards Mapping

| Calculator | Standard | Key clauses |
|---|---|---|
| `ventilation_natural.py` | AS 1668.4—2012 | Cl. 3.4 (Simple), Cl. 3.2.1/2/3 (arrangements) — **STUB ONLY** |
| `ventilation_mechanical.py` | AS 1668.2-2012 | Table 2 (rates), Cl. 4.3 (OA qty), Cl. 4.4.3 (carpark simple method, L/s) |
| `as3500_pipe_sizing_ht.py` | AS 3500.1—2021 | Pressure drop tables, loading units Table 3.2.1, Cl. 3.4 (velocity), Cl. 3.3.2 (pressure) |
| `hot_water.py` | AS/NZS 3500.4-2021 | Cl. 4.2 (storage sizing), Cl. 10.2 (storage delivery temp), Cl. 1.11.1 (PCA deferral for outlet temp) → PCA B2D5 (outlet temp limit itself) |
| `drainage.py` | AS 3500.2 | DDU method, Table 3.1, Cl. 3.4.1 (grades) |
| `stormwater.py` | AS 3500.3 | Rational method Q=CIA/360 |
| `heat_load.py` | AIRAH DA09 Section 9 | RSH/RLH/RSHF, supply air L/s, component breakdown (solar/people/lights/equip/infiltration) |
| `psychrometrics.py` | AIRAH DA09 Section 9 | Carrier Simplified Method, Equations 4–36, Figure 9.15 — full ADP/ESHF |
| `as5149_refrigerant_charge_calculator.py` | AS 5149 | Table A.1 (toxicity), Table A.2 (flammability), Formulae A.4/A.5 |

`drainage.py` is fully implemented (DDU tables + worked `__main__` example) but, unlike the other calculators above, is **not yet wired into `ALL_CALC_TOOLS` or `pages/02_Calculators.py`** — the agent and Calculator Library page cannot reach it yet. Follow "Adding a New Calculator" steps 5–7 to expose it.

AS 3500 clause numbers above are verified against AS/NZS 3500:2021 (4th ed.) Parts 1, 2 and 4 via the `rag/parsers/as3500.py` parser output (`_SAMPLE_CLAUSES`/`_SAMPLE_TABLES`). Part 3 (stormwater) clause numbers in `stormwater.py` are not yet verified against this edition. Carpark (AS 1668.2-2012 Cl. 4.4.3 / 4.4.4) and TMV/temperature (AS/NZS 3500.4 Cl. 1.11.1 / 3.3 / 10.2 and PCA B2D5) citations domain-verified against PDFs 2026-06-19.

**Critical constants — do not change without checking the standard:**
- Pipe velocity limit: **3.0 m/s** (AS 3500.1 Cl. 3.4)
- Minimum residual pressure: **50 kPa (5 m head)** at furthest/most disadvantaged outlet (AS 3500.1 Cl. 3.3.2)
- Hot water storage: **≥60°C delivery, ≥55°C return** (legionella control) (AS 3500.4 Cl. 10.2 — water-heater/storage delivery temperature)
- Heated-water outlet temperature limit (fixtures): **≤50°C** general; **≤45°C** in aged-care residential, health-care patient-care, early-childhood/school, and designated accessible facilities (normative source: **PCA B2D5** "Maximum delivery temperature", referenced from AS 3500.4 Cl. 1.11.1 which defers to the Plumbing Code of Australia). AS 3500.4 Cl. 3.3 covers TMV *installation* requirements (isolating valves, strainers, cross-flow prevention) — it does NOT set the temperature limit. Note 2 to Cl. 10.2 explains the TMV differential (60°C in / 50°C out, 55°C in / 45°C out) but Cl. 10.2 itself governs water-heater delivery, not outlet limits. NCC 2022 Volume Three (PCA) was ingested 2026-06-21 via `NCCVol3Parser` and B2D5 is directly retrievable (confirmed via `get_custom_retriever("NCC 2022 Volume Three")`) — **but** `evals/golden_set.jsonl` case S5 still fails live (`scripts/run_evals.py`, 2026-06-21): for a natural "AS 3500.4 TMV outlet temperature" query the router resolves `document_id="AS/NZS 3500.4:2021"`, so `answer_fast_path()`'s `custom_bm25` sub-path never searches Vol Three, and `automerge_fusion[standards]` doesn't surface B2D5 into its top-12 for this phrasing either. Until that retrieval-ranking gap closes (see S5 `gap_note`), the system should continue citing the Cl. 1.11.1 deferral and stating the B2D5 values rather than asserting it always cites PCA B2D5 directly — it CAN do so today only when a query explicitly targets NCC Volume 3 / the Plumbing Code of Australia by name.
- Carpark ventilation: **L/s-based airflow rate** (not ACH), either simple-procedure rate (AS 1668.2 Cl. 4.4.3) or detailed contaminant-generation calculation (AS 1668.2 Cl. 4.4.4). AS 1668.2-2012 has **no Section 6 / Cl. 6.3** — that reference is wrong and must not be used. `calculators/ventilation_mechanical.py` `calculate_carpark_ventilation()` implements Cl. 4.4.3 only (simple method = greatest of `400×n1×P`, `2000`, `2.5×A`), gated on eligibility (≤40 spaces, no special vehicle population, no attendant parking) — ineligible inputs return a structured "out of scope" result pointing to the detailed Cl. 4.4.4 method rather than a wrong number. `TABLE_4_1` (parking usage factor P, by usage category — values supplied and verified by Lachlan, 2026-06-23) is now populated: `residential` 0.3, `commercial` 0.5, `retail_food_drink` 0.7, `entertainment_sports` 1.0, `vehicle_depots` 2.4. Callers may pass `usage_category` to look P up, or `parking_usage_factor_p` directly (takes priority if both given) — at least one is required. `vehicle_depots`' P=2.4 assumes vehicles idle for a significant period; the calculator surfaces this as a `usage_category_caveat` in the result and in `_format_carpark()` output rather than applying it silently — see `VEHICLE_DEPOT_CAVEAT`. (Verified against AS 1668.2-2012 PDF, 2026-06-19; carpark calculator corrected 2026-06-22; Table 4.1 populated 2026-06-23.)
- Office OA rate: **10 L/s/person + 0.5 L/s/m²** (AS 1668.2 Table 2)
- Psychrometric air density: **1.20** (OASH = 1.20 × L/s × ΔT)
- Psychrometric latent: **3.0** (OALH = 3.0 × L/s × Δw)

---

## Standalone Tkinter Psychrometric App

`calculators/hvac_psych/` is a **standalone desktop app** — it does not run inside Streamlit and is not wired into the agent tools. Run it directly:

```bash
python calculators/hvac_psych/main.py
```

It renders a full psychrometric chart via Matplotlib and a Tkinter GUI. Modules:

| Module | Role |
|---|---|
| `psychrometrics.py` | Moist-air property calculations (Tdb, Twb, RH, ω, h, Tdp) |
| `hvac_calcs.py` | HVAC loads, ADP, ESHF — mirrors the DA09 methodology in `calculators/psychrometrics.py` |
| `solver.py` | Iterative ADP solver (intersection of ESHF line with saturation curve) |
| `chart.py` | Matplotlib psychrometric chart rendering |
| `gui.py` | Tkinter UI wiring |

**Do not merge this into the Streamlit app** — it depends on Tkinter which is incompatible with server-side Streamlit deployment.

## Location Design Conditions

`calculators/location_data.py` exposes an AIRAH location database for use by heat-load and psychrometric calculators. It merges three AIRAH spreadsheets from `data/` with a most-recent-wins priority rule:

- `data/design_conditions.xlsx` — pre-1990 data
- `data/design_conditions_1990_plus.xls` — 1990 onwards
- `data/design_conditions_2000_2021.xlsx` — 2000–2021 (authoritative, wins on conflict)

**Public API:** `LOCATION_DB`, `list_locations()`, `get_design_conditions(key)`. Solar irradiance (W/m² by orientation) is not in the spreadsheets — capital city values are embedded; all other sites fall back to nearest capital by state.

The `data/` spreadsheets are AIRAH-licensed. Do not commit them to a public repository.

---

## Calculators Already Built — Do Not Rebuild

Two calculators exist as complete HTML files. When implementing their Python equivalents, port the exact methodology:

**`AS1668_4_Ventilation_Calculator.html`** — AS 1668.4—2012 Simple Procedure (Cl. 3.4)
- Three arrangements: Direct (Cl. 3.2.1), Borrowed (Cl. 3.2.2), Flowthrough (Cl. 3.2.3)
- Safety factors: Class 1/2/4 = 5%, Class 5–9 = 10%, Classroom <16yrs = 12.5%
- Borrowed: internal opening = 2 × pct × area_B; external = pct × (area_A + area_B)
- Flowthrough: each external ≥ pct × total combined area; internal per Cl. 2.4.4

**`DA09_Psychrometric_Calculator.html`** — AIRAH DA09 Carrier Simplified Method
- Psychrometric properties via ASHRAE Magnus equations + Sprung psychrometer formula
- ADP computed iteratively — ESHF line intersection with saturation curve
- Case detection: general cooling / high latent (ADP < 5°C) / reheat (ESHF < 0.65) / 100% OA
- Key equations: ERSH (Eq.4), ERLH (Eq.5), ERTH (Eq.6), ESHF (Eq.26), L/s_DA (Eq.36), EDB (Eq.31), LDB (Eq.32)

---

## Adding a New Calculator

1. Create `calculators/{name}.py` with pure Python functions
2. Every function returns a dict with a `clause_ref` key citing the standard
3. Add `format_{name}_result(result: dict) -> str` for agent-readable output
4. Add a `__main__` block with a worked example
5. Wrap as a `FunctionTool` in `agent/tools.py` with a clear, specific tool description
6. Add to `ALL_CALC_TOOLS`
7. Add a tab in `pages/02_Calculators.py`
8. Update the Calculator Standards Mapping table in this file

## Adding Documents to the Knowledge Base

1. Place licensed PDFs in the correct `documents/` subfolder
2. Add filename entry to `rag/metadata_map.py` → `STANDARD_METADATA`
3. Run: `python -c "from rag.indexer import rebuild_index; rebuild_index('documents/standards', 'index_storage/standards')"`
4. Run `python diagnose.py` to confirm extraction tier and text quality
5. Run `python verify.py` to confirm retrieval is working
6. Restart the Streamlit app

**NCC 2022 Volume Three (PCA) — ingested 2026-06-21.** Procedure followed (for reference when
re-ingesting after an ABCB amendment): ran `scripts/preprocess_pdf.py` to strip encryption and
normalise content streams (original moved to `documents/originals/NCC_vol3.pdf`); surveyed the
preprocessed PDF to calibrate `NCCVol3Parser.MAIN_BODY_START_PAGE` (26), `MAIN_BODY_END_PAGE`
(205), and `STATE_PAGE_RANGES` (NSW 217–232, NT 233–238, QLD 239–244, SA 245–258, TAS 259–301,
VIC 302–337, WA 338–343 — WA has no clause-level departures) before rebuilding.
**S5 golden case is NOT yet promoted to `baseline_pass`** — `scripts/run_evals.py` (2026-06-21)
confirms B2D5 is indexed and directly retrievable via `get_custom_retriever`, but the live
`answer_fast_path()` pipeline still doesn't surface it for the natural "AS 3500.4 TMV outlet
temperature" query phrasing (router resolves `document_id="AS/NZS 3500.4:2021"`, scoping
`custom_bm25` away from Vol Three; `automerge_fusion[standards]` doesn't rank B2D5 into its
top-12 either). See S5's `gap_note` in `evals/golden_set.jsonl` — closing this requires either
improving `automerge_fusion` ranking or adding a TMV-specific entry to `agent/direct_retriever.py`
`_QUERY_EXPANSIONS` (same pattern as the existing carpark/office rules) before promotion.

**NCC 2022 Volume Two (BCA, Class 1 and 10) — ingested, routed (Prompt 26, 2026-06-23).**
`rag/parsers/ncc_vol2.py` (`NCCVol2Parser`) is registered in `PARSER_REGISTRY` and
calibrated against `documents/standards/NCC_vol2.pdf` (Prompt 23 — see that file's
module docstring and `scripts/_ncc_vol2_smoke_test.py`). It is already fully indexed
in `rag.indexer._custom_node_cache["NCC 2022 Volume Two"]` (492 nodes) and directly
retrievable via `get_custom_retriever("NCC 2022 Volume Two")` — `rag/metadata_map.py`
having no `ncc_vol2` entry does not block this, since custom-parser nodes are cached
independently of `STANDARD_METADATA` (see "Document-Specific Parser Architecture").
What WAS missing, until Prompt 26, was a *routing path* to it: "NCC 2022 Volume Two"
was absent from `rag.router._KNOWN_CUSTOM_DOCUMENTS` and `agent/direct_retriever.py`'s
`_DOCUMENT_PATTERNS`, so the router never named it and the regex fallback's bare
`\bncc\b` pattern silently misrouted Class 1/10 queries (house, dwelling, carport,
shed, garage, private bushfire shelter) to Volume One's `custom_bm25` sub-path, which
has no Volume Two content. Fixed by:
- Adding "NCC 2022 Volume Two" to `_KNOWN_CUSTOM_DOCUMENTS` plus a disambiguation
  paragraph and few-shot examples in `rag/router.py`'s `_SYSTEM_PROMPT`, covering the
  Class 1/10 → Volume Two split, the **disability-access carve-out** back to Volume
  One (Class 1b, Class 10a, and Class 10b *swimming pools* specifically — verified
  against `NCC 2022 Volume One::A1G2` "Scope of NCC Volume Two", which is broader than
  a naive Class-1b-only carve-out), the cross-volume-topic-no-class-signal case
  (leave `target_documents` empty rather than guess a volume — smoke alarms and fire
  separation both have genuinely distinct, non-duplicate content in Volume One AND
  Volume Two), and the conflicting-signal case (explicit numeric class beats an
  incidental structure noun, e.g. "carport for my Class 2 apartment" → Volume One).
- Inserting two new entries into `agent/direct_retriever.py`'s `_DOCUMENT_PATTERNS`,
  ahead of Volume One's bare `\bncc\b` catch-all: the disability-access carve-out
  pattern (checked first) and a Volume Two class-signal pattern (Class 1/10[abc],
  house/dwelling/townhouse, carport/shed/garage, private bushfire shelter). This is
  the regex fallback only — it does not implement the conflicting-signal precedence
  rule above; that logic lives solely in the LLM router's prompt.
- Five new golden-set cases `V2-1`..`V2-5` in `evals/golden_set.jsonl` (`route_guard:
  true`, `status: known_gap` pending a live `run_evals.py` pass — credit-gated as of
  2026-06-23): Class 1 smoke alarms → Vol Two `H3D6`; garage-top-dwelling fire
  separation → Vol Two `H3D5`; private bushfire shelter → Vol Two `H7F5`/`H7P6`;
  Class 1b disability-access carve-out guard → Vol One `D4D2::214`; Class 2 apartment
  smoke-alarm regression guard → Vol One `S23`.

**Document indexing priority (Phase 1):** NCC Vol. 1, NCC Vol. 3, AS 1668.2, AS 1668.4, AS 3500.1, AS 3500.2, AS/NZS 3666.1, AIRAH DA09

**Phase 3 design guides:** CIBSE A/B/C/F/G/H; BSRIA BG 29/50/2/6/45; AIRAH DA17/DA19/DA20

---

## Usage Logging & ML Training Pipeline

All query-response pairs are logged to `usage_logs/` via `utils/usage_logger.py`.

**Log files:**

| File | Contents |
|---|---|
| `usage_logs/sessions.jsonl` | All events: session_start, query_response, feedback, session_end |
| `usage_logs/retrieved_chunks.jsonl` | Chunks retrieved per query (linked by log_id) |
| `usage_logs/corrections.jsonl` | Engineer corrections (linked by log_id) |

Never commit `usage_logs/` or `training_data/` — these contain project data.

**Integration points:**
- `start_session(project_info)` → call when agent is first built; returns `session_id` stored in `st.session_state`
- `log_query_response(...)` → called after every agent response; returns `log_id` stored as `st.session_state.current_log_id`
- `log_feedback_with_context(log_id, rating, query, response, notes)` → appends a `feedback` event to `usage_logs/sessions.jsonl` only. It no longer writes `feedback.jsonl` — that is `pages/01_Standards_Specialist.py`'s `log_feedback()` (see below).
- `log_correction(log_id, ...)` → called from the "✏ Correct" button inline form in the chat UI
- `end_session(session_id, count)` → called when the user clears the conversation

**`feedback.jsonl` (repo root)** — separate from `usage_logs/`, written by `log_feedback()` in
`pages/01_Standards_Specialist.py`. Current schema (since Prompt 20):
```json
{"timestamp": "...", "query_id": "...", "rating": "positive"|"negative", "notes": "...", "user_id": "lachlan"}
```
`query_id` joins to the matching record in `logs/query_log.jsonl`, which carries `route`,
`response_mode`, and `retrieved_chunks` for that query. 👍 logs immediately; 👎 opens an
optional notes form (Submit or Dismiss both log a `"negative"` entry — Dismiss with an empty
note). Older entries (pre-Prompt-20) use a legacy schema keyed by `log_id` instead of
`query_id` and cannot be joined to `query_log.jsonl` — `scripts/feedback_to_eval.py` and
`scripts/error_analysis.py` count and skip these rather than erroring.

**Training data export:**
```bash
python -c "from utils.training_data_exporter import export_all_training_data; export_all_training_data()"
```
Output in `training_data/`. The Knowledge Hub → Manage → Usage & Training Data tab shows readiness and provides a one-click export button.

**Feedback loop & eval harness (Prompt 20):**
- `scripts/run_evals.py` — runs `evals/golden_set.jsonl` through the real pipeline (router +
  `answer_fast_path()`/`run_query()`), scores each case, and regression-checks against
  `evals/baseline.json`. Makes real Anthropic API calls — has real cost.
- `scripts/feedback_to_eval.py` — joins negative `feedback.jsonl` entries to
  `logs/query_log.jsonl` on `query_id` and prints golden-set case templates for review.
- `scripts/error_analysis.py` — negative-rating rate tables by route/response_mode/source_doc;
  clusters negative queries by embedding similarity once there are ≥30 negative ratings.
- `scripts/export_training_data.py` — exports `training_data/retrieval_pairs.jsonl` and
  `training_data/router_examples.jsonl` from feedback + query log + golden set.

**Thresholds before fine-tuning is worthwhile:**
- Embedding model: 500 rated query-chunk pairs
- Intent classifier: 300 queries with tool call logs
- Correction pairs: 50 engineer corrections

**HyDE query rewriting:**
- Active for `standard` and `detailed` modes; disabled for `concise`.
- Implemented in `rag/indexer.py` `build_hyde_query_engine()`, applied in `get_or_build_query_engine()`.
- Adds ~1-2s per query (one additional LLM call to generate the hypothetical passage).
- `include_original=True` — both the raw query and the hypothetical passage are used for retrieval.
- If `HyDEQueryTransform` import fails, falls back silently to the base engine.

---

## Hard Constraints

- **Never commit** `.env`, `documents/`, `index_storage/`, `usage_logs/`, `training_data/`
- **Never substitute models**: concise path must use `claude-haiku-4-5-20251001`; standard/detailed must use `claude-sonnet-4-6`. Do not collapse to a single model — latency budget depends on this split.
- **Never increase** `chunk_size` above 512; current value is **384** — rebuild indexes after any change
- **Never call** `build_agent()` from pages directly — call `run_query()` (ReActAgent/concise) or `answer_fast_path()` (`fast_path` route), which handle routing, caching, instrumentation, and agent lifecycle
- **Standard mode `max_iterations` is 3** (reduced from 6 for performance; queries the router classifies as `fast_path` use `answer_fast_path()` and bypass ReAct entirely). Never reduce below 3. Never reduce detailed mode below 12.
- **Never lower `ROUTER_FAST_PATH_THRESHOLD` (0.8)** in `rag/router.py` without evaluating the false-fast-path rate via `scripts/routing_report.py` — the router is conservative by design; uncertain queries must fall back to the full ReActAgent
- **Never pass the full unbounded `messages` list to the agent** on long conversations — use `build_context_window()` from `agent/memory.py`
- **Never display `full_query` in the chat UI** — always display only the clean user prompt
- **Never use** `WidthType.PERCENTAGE` in docx output — breaks in Google Docs
- **Never use** unicode bullet characters in docx — use `LevelFormat.BULLET`
- **Never store** user data or project details permanently — Meridian is stateless per session

---

## Document-Specific Parser Architecture

### Overview

The RAG pipeline supports document-specific parsers that replace the generic
pdf_utils tiered pipeline for known documents.

- **Registry:** `rag/parsers/__init__.py` — maps filename substrings to parser classes
- **Base class:** `rag/parsers/base.py` — `DocumentParser` ABC, `ParsedChunk` dataclass
- **Router:** `_build_nodes_for_file()` in `rag/indexer.py` — called per PDF during build

### Current specific parsers

| Parser | File | Document |
|---|---|---|
| `AS16682Parser` | `rag/parsers/as1668_2.py` | AS 1668.2-2012 |
| `AS16684Parser` | `rag/parsers/as1668_4.py` | AS 1668.4-2012 |
| `NCCVol1Parser` | `rag/parsers/ncc_vol1.py` | NCC 2022 Volume One (main body pp. 41–616 + state schedules pp. 632–881) |
| `NCCVol2Parser` | `rag/parsers/ncc_vol2.py` | NCC 2022 Volume Two / Building Code of Australia, Class 1 and 10 buildings — parser built and registered (Prompt 23), calibrated against `documents/standards/NCC_vol2.pdf` (Sections A and H only; main body pp. 32–212 incl. Schedules 1–2; state schedules pp. 220–311 across NSW/NT/QLD/SA/TAS/VIC/WA). Fully ingested — 492 nodes in `rag.indexer._custom_node_cache["NCC 2022 Volume Two"]`, directly retrievable via `get_custom_retriever("NCC 2022 Volume Two")` independent of `rag/metadata_map.py` (which still has no `ncc_vol2` entry — harmless, see "Document-Specific Parser Architecture"). Routed into the app as of Prompt 26 (2026-06-23) — see the "NCC 2022 Volume Two" note above for the router/regex fix. Smoke test: `scripts/_ncc_vol2_smoke_test.py`. |
| `NCCVol3Parser` | `rag/parsers/ncc_vol3.py` | NCC 2022 Volume Three / Plumbing Code of Australia — ingested 2026-06-21; page ranges calibrated against `documents/standards/NCC_vol3.pdf` (preprocessed, original in `documents/originals/`). 468 nodes (382 normative, 52 informative, 34 tables, 163 state schedule across NSW/NT/QLD/SA/TAS/VIC; WA has no clause-level departures). See "S5" in `evals/golden_set.jsonl` for a known retrieval-ranking gap. |
| `AIRAHHandbookParser` | `rag/parsers/airah_handbook.py` | AIRAH Technical Handbook 4th Edition |
| `AS35001Parser` | `rag/parsers/as3500.py` | AS/NZS 3500.1:2021 — Water services |
| `AS35002Parser` | `rag/parsers/as3500.py` | AS/NZS 3500.2:2021 — Sanitary plumbing and drainage |
| `AS35003Parser` | `rag/parsers/as3500.py` | AS/NZS 3500.3:2021 — Stormwater drainage |
| `AS35004Parser` | `rag/parsers/as3500.py` | AS/NZS 3500.4:2021 — Heated water services |

All four AS3500 parsers are thin subclasses of a single configurable
`AS3500Parser(part: int)` in `as3500.py` — document structure (clause
numbering, tables, appendices, commentary) is identical across the four
parts, differing only via `PART_CONFIG[part]` (`document_id`, `title`,
`page_count`).

`NCCVol3Parser` is a subclass of `NCCVol1Parser` — inherits all helpers
(extraction, table-building, state-schedule parsing) and overrides structural
constants plus the main parsing loop for Vol Three differences: `is_normative`
derived from type letter (O/F → False, P/D/V/G → True), Explanatory Information
and Notes blocks tagged via `informative_subtype`, and `NCCVol3ParsedChunk` which
adds `informative_subtype` / `jurisdiction` / `varies_clause_id` to the metadata
pipeline. Smoke test: `scripts/_ncc_vol3_smoke_test.py`.

`NCCVol2Parser` is a subclass of `NCCVol3Parser` (not `NCCVol1Parser` directly) —
reused purely for its refined `_parse_one_state` ToC-skip safeguard and
is_normative-by-type-letter parsing loop shape, not because Volume Two is
semantically "a Plumbing Code". `_parse_document_structure` and `_parse_one_state`
are overridden as full copies-with-modifications rather than parameterising the
parent, following the precedent `NCCVol3Parser` itself set against `NCCVol1Parser`.
Volume-Two-specific differences: Specification sub-clause IDs of the form
`S{n}C{n}` (e.g. `S1C1`), three provenance bracket forms exposed uniformly as
`provenance_2019` (legacy `[2019: ...]`, `[New for 2022]`, and bare `[3.12.0]`-style
ABCB Housing Provisions cross-references), an inline colon-subtitle Explanatory
Information form, and a state-schedule instruction form for inserting an entirely
new top-level state clause. Known gap: "Insert STATE Table/Figure N as follows:"
state-schedule lines are not clause-ID-shaped and are intentionally left unhandled.

Note: AIRAH handbook chunks have `is_normative=False`. Values are industry
reference data / guidance, not regulatory requirements. The agent must
distinguish between AIRAH guidance values and AS standard requirements.

### How it integrates

`_build_nodes_for_file(filepath)` checks `get_parser_for_document(filepath)`. If a
specific parser is found, it calls `parse()` and converts `ParsedChunk` objects to
`TextNode` objects (no `HierarchicalNodeParser`). If not found, `_build_nodes_generic()`
runs the existing pdf_utils + HierarchicalNodeParser pipeline.

Specific-parser `TextNode` objects have no `CHILD` relationship, so `get_leaf_nodes()`
correctly treats them all as leaf nodes. They are indexed in the vector store AND stored
in the docstore. AutoMergingRetriever won't attempt to merge them (no parent node).

Specific-parser nodes are also cached flat, per `document_id`, in `rag.indexer._custom_node_cache`.
`get_custom_retriever(document_id, top_k=12)` in `rag/indexer.py` returns a BM25-only
retriever over that cache — used by `agent/direct_retriever.py`'s `custom_bm25` sub-path
(see "Agent Architecture") to retrieve precisely from one known document (e.g. "AS 1668.2-2012")
when the router or `_detect_document_id()` identifies it.

### NCC Phase 2: State Schedule Architecture

State schedule chunks are parsed from pages 632–881 by `_parse_state_schedules()` /
`_parse_one_state()` in `NCCVol1Parser` and indexed alongside main body chunks.

**State page ranges** (1-indexed PDF page numbers, stored in `NCCVol1Parser.STATE_PAGE_RANGES`):
NSW 632–696 · NT 704–719 · QLD 723–731 · SA 735–763 · TAS 774–827 · VIC 830–860 · WA 867–881.
ACT is NOT parsed — their schedule is maintained at https://www.legislation.act.gov.au/a/2004-11/.
Commonwealth Schedule 3 (617–621) contains footnotes only, not parsed.

**State schedule chunk metadata** (fields on `ParsedChunk` in `base.py`):
- `is_state_schedule: True` — distinguishes from main body chunks in `_custom_node_cache`
- `state`: two/three-letter code e.g. "NSW"
- `state_name`: full name e.g. "New South Wales"
- `modifies_clause`: base clause being modified e.g. "F6D6"
- `modification_type`: "replace_full" | "replace_sub" | "insert" | "new_clause"
- `clause_id` format: `"{state}::{base_clause}"` e.g. `"NSW::F6D6"`

**State injection is QUERY-SCOPED** (not session-scoped):
- `agent/state_detector.py` — `detect_state(query)` returns a state code or None. `is_ncc_query(clause_ids)` returns True when retrieved clauses match NCC main body pattern. Patterns ordered by specificity (multi-word names before abbreviations; "SA" omitted to avoid false positives on BASIX/HVAC acronyms).
- `_inject_state_schedule_context()` in `agent/orchestrator.py` — called inside `make_knowledge_tool()` after the main context string is built:
  - State detected + NCC clauses + matching variations → appends state variation text labelled `[{State} State Schedule Variations]`
  - No state + NCC clauses + variations exist → appends one-line notice listing affected clauses and prompting the engineer to specify their state
  - Non-NCC content or no variations → returns context unchanged (fast no-op)

### NCC parser — extended metadata

`NCCVol1Parser` returns two chunk types:
- **`NCCParsedChunk`** (subclass of `ParsedChunk`, defined in `ncc_vol1.py`) for main body and table chunks — adds `ncc_content_type`, `ncc_part`, `ncc_section`, `legacy_ref`, `state_variations`, `applications_text`.
- **`ParsedChunk`** (base class, `base.py`) for state schedule chunks — uses the five state fields added directly to `ParsedChunk`: `is_state_schedule`, `state`, `state_name`, `modifies_clause`, `modification_type`. All five default to falsy values so existing parsers are unaffected.

### Adding a new specific parser

1. Create `rag/parsers/<name>.py` implementing `DocumentParser`
2. Register it in `PARSER_REGISTRY` in `rag/parsers/__init__.py`
3. Update `_DOCUMENT_PATTERNS` in `agent/direct_retriever.py`
4. Validate with `python -m rag.parsers.<name> <path_to_pdf>`

### ParsedChunk required fields

`document_id`, `clause_id`, `section_title`, `clause_title`, `section_number`,
`is_normative`, `is_commentary`, `is_table`, `is_appendix`.

`to_metadata()` also emits `"standard": document_id` so the chunk is compatible with
the existing metadata pipeline used by `make_knowledge_tool()` in the orchestrator.

### Generic fallback

If `get_parser_for_document()` returns `None`, `_build_nodes_generic()` is called.
This is the existing pdf_utils + HierarchicalNodeParser pipeline — do not modify it
when working on specific parsers.
