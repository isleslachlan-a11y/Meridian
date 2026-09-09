# CHANGELOG.md

Chronological build log for Meridian, extracted from `CLAUDE.md` to keep that file focused on
current-state guidance. Each entry below describes what a given prompt/phase did and how it was
verified *at the time* — dates, intermediate phase results, superseded designs, and one-off
validation-run outcomes. Current architecture facts derived from this work (what exists today,
how to use it, hard constraints) live in `CLAUDE.md` instead — this file is a historical record,
not a reference doc. Where a design here was later superseded (e.g. Prompt 31's file-backed
`accounts.py`), the entry says so; do not treat superseded entries as instructions for new work.

---

**Prompt 27 — Streamlit → Next.js/FastAPI migration (Phases 1-3 complete; Knowledge Hub carve-out).**
Transport-and-presentation migration only; the RAG/agent/calc engine is frozen and byte-for-byte
unchanged (see the migration's own hard constraints for the full list). `streamlit_app/` (above)
was step one — the existing flat app moved there intact, verified booting and all three pages
rendering via a headless-browser pass. Phase 1 (`backend/` — FastAPI) is built: `backend/app/main.py`
(lifespan calls the existing `warm_up()`), `routers/{health,query,feedback,calculators}.py`, plus an
additive `GET /calculators/meta` endpoint (option lists sourced directly from calculator constants,
for frontend dropdowns). Phase 2 (`frontend/` — Next.js 16/React 19/Tailwind v4) is built: chat UI
(`components/Chat.tsx`) consuming the `/query` SSE stream, citation+bold-markdown rendering plus the
`RESPONSE_DISCLAIMER` footer (`components/MessageContent.tsx`), feedback buttons
(`components/FeedbackButtons.tsx`), and calculator forms for all 9 endpoints
(`components/CalculatorForm.tsx` + `MultiZoneForm.tsx`, schemas in `lib/calculators.ts`) — including
a `fixture_counts` field type for the pipe-sizing calculator's fixture schedule (a real structural
gap caught by side-by-side testing against Streamlit, not present in the other 8 calculators, which
were verified field-for-field against `backend/app/calc_models.py` and found to match exactly or
intentionally omit only optional advanced overrides).

**Phase 3 sign-off (2026-06-25):** all four required validations passed against the live FastAPI
backend — (1) the golden-set eval harness run over HTTP (`scripts/_prompt27_phase3_eval_via_api.py` —
joins `retrieved_chunks` back from `logs/query_log.jsonl` by `query_id`, since `/query`'s SSE payload
intentionally never serialises full instrumentation onto the wire) reproduces `evals/baseline.json`
with zero migration-introduced regressions — the one route-guard deviation (V2-3 escalating to
`fast_path_escalated`) was confirmed via a parallel in-process run to be the same pre-existing
synthesis-confidence flake already documented in that case's `gap_note`, not new; (2) fresh per-route
latency samples (`scripts/_prompt27_phase3_latency_check.py`) show concise/fast_path/multi_doc all
improved (-20% to -40%) vs the Phase 1 baseline, agent route showed a +31% delta on a 6-sample median
that's within the same high run-to-run variance (~33% CV) the Phase 1 baseline itself exhibited on
3 samples — read as noise, not a regression, but worth re-checking once more usage accumulates;
(3) `feedback_to_eval.py`/`error_analysis.py`/`routing_report.py`/`timing_report.py`/training data
export all operate correctly on FastAPI-produced logs, including the new `fast_path_escalated`/
`multi_doc_escalated` route labels; the Phase 1 concurrency harness (25 concurrent `/feedback` POSTs)
re-passed live; (4) `scripts/_prompt27_phase3_calculator_parity.py` confirms all 9 calculator
endpoints return byte-identical output to a direct in-process call with the same arguments.

**System of record:** Next.js (`frontend/`) + FastAPI (`backend/`) is now the system of record for
Standards Specialist and Calculators. `streamlit_app/` is being kept running, but **only for
Knowledge Hub** (`streamlit_app/pages/03_Knowledge_Hub.py` — card browse grid, PDF upload/index
rebuild, firm rules, feedback log) — Knowledge Hub has no Next.js equivalent yet and was out of
scope for Phase 2, so full Streamlit removal is deliberately not happening. Do not treat
`streamlit_app/pages/01_Standards_Specialist.py` or `02_Calculators.py` as load-bearing going
forward; they're left in place only because they share a Streamlit process with Knowledge Hub.
Porting Knowledge Hub to the new stack is its own future prompt, not bundled into this one.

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

Known gaps from Phase 1, status after Phase 2/3: the `multi_doc`/`fast_path` escalation invariant
was re-verified live in Phase 3 via real `/query` calls (zero leakage across ~30 live calls plus the
mocked unit test) — no longer just code-reading. `session_start`/`session_end` usage-log lifecycle
events (frontend-lifecycle concepts — app open/close) are still **not wired** from any backend
route or from `frontend/components/Chat.tsx` — Phase 2 built the query/feedback/calculator surface
only; this remains open for whoever next touches usage-log lifecycle tracking, not closed by Phase 2
having shipped a frontend.

**Prompt 28 — public `/demo` landing page + demo-request capture.** Fully additive marketing
surface: `frontend/app/(marketing)/demo/` (own nav/chrome, no shared `(app)` header, no live
backend calls on load) plus a single new endpoint, `POST /demo-request`
(`backend/app/routers/demo_request.py`), backed by `backend/app/demo_request_logging.py` — an
append-only `logs/demo_requests.jsonl`, same convention as `feedback.jsonl`/`query_log.jsonl`. No
auth, no project scoping, no interaction with the RAG/agent engine. `email-validator` was added to
`requirements.txt` because the request model uses Pydantic's `EmailStr`.

**Prompt 29 — Workspace: projects, sources panel, calculator cards, decision capture, conversation
history.** The largest additive surface since the Prompt 27 migration, built in four phases, all on
top of the `RequestContext` tenant stub (`backend/app/context.py` — `tenant_id` always resolves to
`"default"` today; every new store record carries it so a real multi-tenant cutover later is a
filtering change, not a storage rewrite):
- **Phase 1 — Projects.** `backend/app/projects_store.py` (flat `projects.json`, load-mutate-save-
  the-whole-list, mirroring `utils/knowledge_cards.py`'s pattern) + `routers/projects.py`
  (`GET/POST /projects`, `GET/PATCH /projects/{id}`). A project carries `discipline`
  (`hydraulic`/`mechanical`/`both`), `jurisdiction` (AU state/territory), `building_classification`
  (NCC class, e.g. `"2"`, `"9b"`), `location`, and free-text `notes`. Frontend: `ProjectRail.tsx`,
  `ProjectCreateForm.tsx`, `ProjectContextForm.tsx`.
- **Phase 2 — Sources panel.** `POST /query` accepts an optional `project_info` dict
  (`backend/app/routers/query.py`); `query_logic.py`'s `_build_context_prefix()` turns it into a
  plain-text prefix prepended to `full_query` (project name/number, building class, disciplines,
  location, and now `jurisdiction` too) — **prompt-only**, read by the LLM but **not** wired into
  `agent/state_detector.py`'s `detect_state()`, which still scans the raw `clean_query` text only;
  treat that as a known gap, not a bug, if a project's jurisdiction doesn't trigger NCC state-
  schedule injection on its own. Separately, `agent/orchestrator.py`'s new `_record_context_nodes()`
  records the **exact final chunk set** used to build LLM context — called from
  `make_knowledge_tool()` (agent route) and from `agent/direct_retriever.py`'s `answer_fast_path()`/
  `answer_multi_doc()` — into a new `context_nodes` instrumentation key, deliberately separate from
  the pre-existing `retrieved_chunks` key so nothing that reads `query_log.jsonl`
  (`routing_report.py`, `error_analysis.py`, etc.) is affected. `query_logic.py`'s
  `_build_sources_payload()` dedupes `context_nodes` by `clause_id` (falling back to `chunk_id`),
  keeps the highest-scored copy, sorts by score descending, caps at `_MAX_SOURCES=12`, and is
  emitted as a new `"sources"` SSE event right before `"done"`. `is_normative`/`normative_uncertain`
  are left as `None` when a chunk's metadata doesn't carry them (generic-pipeline chunks vs.
  document-specific-parser chunks — see "Document-Specific Parser Architecture") rather than
  defaulted, so `frontend/lib/normativity.ts` and `components/workspace/SourcesPanel.tsx` can render
  "normativity unconfirmed" instead of guessing. This must keep matching what the model actually saw
  (hard constraint — never surface an unused search hit to the client as if it were cited).
- **Phase 3 — Calculator cards + decision capture.** `agent/tools.py`'s `_record_calc()` is a side-
  channel (local import of `agent/orchestrator.py`'s new `_record_calculation()`, same pattern as
  `direct_retriever.py`'s `_record_retrieval()`/`_record_context_nodes()` — avoids a circular import
  with `orchestrator.py` importing `ALL_CALC_TOOLS` from `tools.py`) called from every calc tool
  adapter, right after the real `calculate_*()` call, recording `{tool_name, inputs, result}` into a
  new `calculations` instrumentation key — never raises, since a logging side-channel must never
  break a calculation. `query_logic.py` emits this as a new `"calculation"` SSE event alongside
  `"sources"`. `components/workspace/CalculatorCard.tsx` renders it inline in the conversation;
  Edit/Save always re-POSTs to the real `/calculators/*` endpoint — never recomputes client-side.
  Decision capture is a separate, simpler feature: `backend/app/decisions_store.py` (flat
  `decisions.json`) + `routers/decisions.py` (`POST /projects/{id}/decisions` with
  `title`/`rationale`/`citations`/optional `query_id`; `GET /projects/{id}/decisions?q=...` is
  **plain case-insensitive substring matching** over title+rationale — not RAG, doesn't touch
  `rag/`/`agent/` at all — per Lachlan's explicit choice to build capture **and** search/retrieval
  in this phase rather than capture-only). Frontend: `DecisionCaptureButton.tsx`/
  `DecisionCaptureForm.tsx`/`DecisionsList.tsx`.
- **Phase 4 — Conversation history.** `backend/app/conversations_store.py` (flat
  `conversation_messages.json`) + `routers/conversations.py` (`GET/POST /projects/{id}/messages`).
  Client-driven and append-only: the client `POST`s each message once it reaches a final state
  (never per streamed token), so `/query`'s SSE streaming behaviour is completely untouched.
  `list_messages_for_project()` sorts chronologically (oldest first — a conversation reads top to
  bottom), unlike `projects_store.py`/`decisions_store.py`'s recency-first list views. Frontend:
  `WorkspaceConversation.tsx` loads a project's history on mount and persists each settled
  message.

`projects.json`/`decisions.json`/`conversation_messages.json` hold real client/project data (unlike
the committed `knowledge_cards.json` seed content) — added to `.gitignore`, **never commit**.

**Prompt 30 — Corpus abstraction (Phase 1 of 4: manifest schema, in progress).** Converts Meridian
from an architecture where the building-services (BSE) corpus is implicitly *the* app into one
where a corpus is a first-class, declarative entity served by reference. Two independent axes, do
not collapse them: **a corpus** is a discipline body-of-knowledge (standards + validated parsers +
golden set + calculators + routing config, signed off once by a domain expert) — building services
is one corpus, a structural or conveyor discipline would be another, and a corpus is *not* an
enterprise. **A tenant** is an enterprise/firm that binds to one corpus and carries its own private
overlay (projects/decisions/conversations above are tenant overlay, not corpus content).
`corpus_id` and `tenant_id` are independent — a corpus must never be keyed to a single tenant, and
a tenant must never be modelled as a corpus.

`corpus.py` (new, repo root — alongside `config.py`, the other singleton-config module) defines the
schema: `CorpusManifest` (frozen dataclass: `corpus_id`, `version`, `status` —
`CorpusStatus.DRAFT`/`VALIDATED`/`PRODUCTION` — `validator`, plus the fields below) and
`IndexMaterializationSpec`. Declarative, not behavioural: manifest fields are either plain data or
`"module.path:object_name"` import-path strings (`resolve_ref()` dereferences one via
`importlib`, raising loudly — `ImportError`/`AttributeError`/`ValueError` — on a stale or malformed
ref; this is also the mechanism the Phase 2 gate will use to prove a manifest's pointers are real).
Dataclasses were chosen over a JSON/YAML manifest file specifically because most fields are
import-path pointers into this codebase, not portable data.

**Two semantics that must not erode as later prompts touch this:**
- The `index_spec` field (`IndexMaterializationSpec`: `docs_root`, `index_root`, `categories`) is a
  **materialization spec, not a pointer to a shared singleton index**. A corpus names the
  parsers + standard set (the recipe); index *instances* are materialized per binding. For BSE
  today this resolves to exactly the pre-existing `config.py` `DOCS_DIR`/`INDEX_DIR` and
  `rag/indexer.py` `CATEGORIES` — one instance, behaviour-identical to today. The reason this
  can't collapse to a shared pointer: for copyright reasons, every production tenant will
  eventually materialize its own index from its own licensed document copies — a corpus index
  must never be served as a shared parsed derivative across tenants. The actual per-tenant
  materialization *build path* is a separate, later production-onboarding prompt; Phase 1 only
  makes the schema able to express the spec.
- `routing_config_ref`/`calculator_module_refs`/`parser_registry_ref`/`standard_metadata_ref`/
  `golden_set_path`/`baseline_path`/`project_schema_ref` are **named pointers only** in this
  prompt. For BSE they resolve to the pre-existing surface mapped in Prompt 30 Phase 0 — most
  importantly, `routing_config_ref="rag.router:classify_query"` resolves to the **Prompt 27 NCC
  routing** (`rag/router.py` + `agent/direct_retriever.py`'s `_DOCUMENT_PATTERNS`), which this
  prompt surveys and points at but does not refactor or touch. Nothing in `rag/`, `agent/`,
  `calculators/`, or `backend/` reads from `CORPUS_REGISTRY` yet — that wiring (per-corpus
  index isolation, routing externalisation, a calculator registry) is explicitly later-prompt
  scope, not this one.

`BSE_CORPUS` is the single populated manifest entry — `status: production`, `validator: "Lachlan"`
— registered into `CORPUS_REGISTRY` via `register_corpus()`; `get_corpus(corpus_id)` looks one up,
raising `KeyError` on an unknown id. `_prompt30_phase1_manifest_check.py` (disposable, same
convention as `scripts/_prompt18*.py` — see "Root-level `_promptN_*.py` files" above) proves every
`*_ref` field resolves to a live object via `resolve_ref()`, `index_spec`'s `docs_root`/`index_root`
exist on disk, `golden_set_path`/`baseline_path` exist, and `resolve_ref()` raises on each of the
three bad-input shapes (missing module, missing attribute, malformed ref string) — confirming the
schema can express BSE cleanly, which was the Phase 1 acceptance bar (if it couldn't, the schema
would be wrong, not BSE).

**Phase 2 — status gate (`corpus_gate.py`, new, repo root).** Implements the one safety property
this whole prompt exists to protect: **no production tenant is ever served from a non-production
corpus.** All rules fail loudly — `CorpusBindingError`, never a silent fallback to a weaker mode or
a different corpus. Two binding modes via `BindingMode` (str enum):
- `BindingMode.PRODUCTION` — a tenant serving real users. `bind_corpus(corpus_id, PRODUCTION)`
  raises `CorpusBindingError` unless the corpus's `status` is exactly `production`. Draft and
  validated are both rejected — there is no partial-credit production binding.
- `BindingMode.VALIDATION` — a discipline tester exercising a corpus as part of validating it.
  Permitted against any status. Deliberately **not named "demo"** — this codebase already has an
  unrelated public `/demo` marketing page (Prompt 28) and a `POST /demo-request` lead-capture
  endpoint; reusing "demo" for a discipline-validation serving mode would conflate the two in logs
  and code. `bind_corpus()` returns a `CorpusBinding` with `watermark: bool` — `True` whenever the
  bound corpus's status is not yet `production`, meaning every response served through it must be
  visibly marked as a draft/unvalidated corpus. **Logging this watermark into
  `logs/query_log.jsonl` is Phase 3's job, not this module's** — `bind_corpus()` only returns the
  flag; nothing in `corpus_gate.py` writes to disk.

`promote_corpus(corpus_id, target_status, golden_set_evidence="")` advances status **one step at a
time only** (`draft → validated → production`, via `_PROMOTION_SEQUENCE`) — any non-adjacent
transition raises `CorpusBindingError` unconditionally, including a direct `draft → production`
jump, **regardless of what evidence is supplied**; there is no override. Promoting to `validated`
additionally requires non-empty `golden_set_evidence`. This module deliberately does **not** invoke
`scripts/run_evals.py` itself — that harness makes real Anthropic API calls and has real cost (see
"Feedback loop & eval harness") — `golden_set_evidence` is the caller's attestation that the harness
has already been run and passed at threshold; `promote_corpus()` enforces only the *sequencing*
rule, not the act of validation itself.

`_prompt30_phase2_gate_check.py` (disposable, same convention as Phase 1's check) proves all four
required cases — (a) production binding to a draft corpus fails, (b) production binding to a
validated-but-not-production corpus fails, (c) validation binding to a draft corpus succeeds with
`watermark=True`, (d) a direct draft→production promotion fails even with evidence supplied — plus
adjacent sanity checks: production/validation binding to an already-production corpus both succeed
with `watermark=False`; an unknown `corpus_id` raises `KeyError` (from `corpus.get_corpus()`,
unmodified); promoting with no evidence is rejected; the legitimate `draft → validated → production`
path (one step at a time, with evidence) succeeds; a same-status no-op promotion is rejected. Test
corpora are real, throwaway clones of `BSE_CORPUS` (`dataclasses.replace()`, different `corpus_id`/
`status`) rather than stub data, so the gate is exercised against genuinely resolvable manifests.

**Phase 3 — thread `corpus_id`/binding-mode through `RequestContext` and the D1 query log.**
`backend/app/context.py`'s `RequestContext` gains `corpus_id`, `binding_mode` (`BindingMode`), and
`corpus_watermark` (bool) alongside the pre-existing `tenant_id`/`user_id`. Per the Phase 0 finding
above, `tenant_id` was not actually reaching `logs/query_log.jsonl` before this phase either —
Phase 3 is the first time *both* `tenant_id` and `corpus_id` land in the log, not an extension of
existing `tenant_id` threading.

This stays a stub exactly as instructed — `get_request_context()` still resolves to the same
pinned `(tenant_id="default", corpus_id="bse")` on every call, no tenant/corpus resolution logic
was built. The one deliberate exception: `get_request_context()` calls the real
`corpus_gate.bind_corpus("bse", BindingMode.PRODUCTION)` on every request (not a hardcoded
`True`/`False`), so the safety property the gate enforces is live on the actual request path, not
just exercised in `corpus_gate.py`'s own tests. For the pinned BSE/production pairing this
resolves instantly and always succeeds with `corpus_watermark=False` — the "runtime no-op" the
brief calls for. If BSE's `status` in `corpus.py` were ever changed away from `production` without
updating this stub, `get_request_context()` would start raising `CorpusBindingError` on every
request rather than silently serving a stale assumption.

`utils/query_logger.py`'s `QueryRecord` gains `tenant_id`, `corpus_id`, `binding_mode` (plain `str`,
unlike `RequestContext`'s typed `BindingMode` — kept consistent with every other field on this
dataclass, e.g. `route`, which are all plain strings, not enums), and `corpus_watermark` (bool),
all defaulted so any existing caller (including `streamlit_app/pages/01_Standards_Specialist.py`,
which never threads a `RequestContext` at all) keeps working unchanged and simply gets the correct
single-tenant/single-corpus defaults. `backend/app/dual_logging.py`'s `log_completed_query()` and
`backend/app/routers/query.py` thread `ctx.tenant_id`/`ctx.corpus_id`/`ctx.binding_mode.value`/
`ctx.corpus_watermark` through into that record — `ctx.binding_mode.value` because `json.dumps`
happens to serialize a `(str, Enum)` member as its plain value correctly on its own (verified), but
`QueryRecord`'s field is typed `str` to match its siblings, so the conversion is made explicit at
the boundary rather than relying on that implicit behaviour.

`_prompt30_phase3_log_threading_check.py` (disposable) proves this end-to-end without making a real
Anthropic API call (a synthetic `QueryOutcome`, not a live query) — confirms `get_request_context()`
resolves the pinned/gate-checked binding, then calls the real `log_completed_query()` and reads the
new line back out of `logs/query_log.jsonl`, asserting `tenant_id`/`corpus_id`/`binding_mode`/
`corpus_watermark` are present and correct *and* that every pre-existing field (`route`/`query`/
`response`/`user_id`) is unaffected. Running it appends one synthetic row (`query="
__prompt30_phase3_check__"`) to `logs/query_log.jsonl` and `usage_logs/sessions.jsonl` — both
already-gitignored, append-only logs, consistent with how those files normally accumulate; flagged
here rather than left implicit.

**Phase 4 — regression gate (complete, 2026-06-29).** Ran the full golden set
(`./venv/Scripts/python.exe scripts/run_evals.py`, real Anthropic API calls, 16 cases) against the
post-Phase-3 codebase and diffed it against both `evals/baseline.json` and the actual baseline-era
run file (`evals/runs/20260624T072504.json` — the run that produced that baseline). Result: **all
16 cases' `(passed, retrieval_hit, answer_hit, route_match)` tuples are identical to baseline, and
every case's `route` and `retrieved_chunk_ids` are byte-identical to the pre-refactor run** —
including `B1`-`B8`, `A1`, and all five `V2-*` NCC Volume Two routing cases. `S4`/`S5` (the
known-gap cases the brief specifically called out) scored `(False, True/False, False, True)`
identically to baseline — not moved in either direction. `V2-3` (`route_guard: true`, `known_gap`)
reproduced the **exact same pre-existing flake** documented in its own `gap_note` since Prompt 26/27
— `route=fast_path_escalated` both before and after this refactor, byte-identical retrieval
(`retrieval_hit=True`, the correct Volume Two chunks) — confirming this is the documented
synthesis-confidence gap, not anything Prompt 30 introduced.

The harness's own exit code was **1**, not 0 — this is expected and is not itself evidence of a
regression: `scripts/run_evals.py`'s `route_guard` check (L301-306) fires unconditionally whenever
`route_match` is `False` on a `route_guard` case, with no exemption for a case already at
`known_gap` status with a documented route deviation — so it fired on `V2-3` here for the identical
reason it would have fired on the original baseline-era run too. The diff that actually matters —
case-by-case score tuples and retrieved chunk IDs against the pre-refactor run — is exactly empty,
which is what "Report the diff (expect none)" above was asking for. `calculators/*.py`/`agent/tools.py`
weren't touched by any phase of this prompt, so calculator output parity needs no re-proof beyond
Prompt 27 Phase 3's existing `_prompt27_phase3_calculator_parity.py`. `rag/router.py` (the Prompt 27
NCC routing config, `_KNOWN_CUSTOM_DOCUMENTS`, `classify_query()`) has **zero diff** against the
last commit — confirmed via `git diff --stat rag/router.py` — and `agent/direct_retriever.py`'s
`_DOCUMENT_PATTERNS` was never opened by any phase of this prompt either (that file's working-tree
diff is entirely pre-existing Prompt 29 instrumentation hooks, unrelated to corpus work).

This closes Prompt 30: the corpus abstraction and its safety gate exist, BSE is the one production
manifest entry, and serving is proven byte-identical to before the refactor.

---

### Prompt 30 — explicit prohibitions (do not violate in later work)

- A corpus is a discipline body-of-knowledge, **not an enterprise**. `corpus_id` and `tenant_id` are
  independent axes — a corpus must never be keyed to a single tenant, and a tenant must never be
  modelled as a corpus.
- The BSE corpus must not be referenced as a global — all corpus access goes through `corpus_id`
  (via `corpus.get_corpus()`), even though today there is only one entry in `CORPUS_REGISTRY`.
- **No production tenant may be bound to a non-production corpus.** Unvalidated corpora are
  reachable only through an explicitly-flagged `VALIDATION` binding (`corpus_gate.bind_corpus()`),
  whose responses must be logged unverified and watermarked (`CorpusBinding.watermark` /
  `RequestContext.corpus_watermark`).
- `status` must never transition `draft → production` without passing through `validated` —
  `corpus_gate.promote_corpus()` enforces this unconditionally, with no evidence-based override.
- A corpus index must never be modelled as a shared singleton served across tenants — the
  manifest's `index_spec` field is a materialization spec (recipe), not a pointer to one shared
  built index. Every tenant binding materializes its own instance.
- This prompt did not externalise per-corpus indices/routing (including the Prompt 27 NCC
  routing, which stays hardcoded in `rag/router.py`/`agent/direct_retriever.py`), build a
  calculator registry, build the parser accelerator, or build the per-tenant index materialization
  build path. Do not assume any of those exist because `corpus.py`/`corpus_gate.py` exist — nothing
  outside those two modules and the `RequestContext`/query-log threading in Phase 3 reads from
  `CORPUS_REGISTRY` today.

**Prompt 31 — Account → corpus resolution layer (Phase 1 of 3: file-backed resolution, in
progress).** Replaces the pinned single-tenant/single-corpus stub `get_request_context()` left
behind in Prompt 30 Phase 3 with a declarative, file-backed lookup — the minimum scaffold to
onboard a handful of discipline testers without an admin UI, a database, or a real auth system.
The binding principle from Prompt 30 is unchanged and load-bearing: **this layer feeds
`corpus_gate`, it never bypasses it.** Resolution only decides which corpus/mode an account is
*requesting*; `corpus_gate.bind_corpus()` remains the sole authority on whether that's *permitted*
— a `requested_binding_mode: "production"` entry in `accounts.json` against a draft corpus would
still be rejected at the gate exactly as before.

`accounts.json` (new, repo root, committed — same status as `knowledge_cards.json`'s seed content,
not `projects.json`'s real client data) is a JSON object keyed by account identifier, each entry
exactly `{tenant_id, corpus_id, requested_binding_mode}` — adding a tester is a one-entry edit, not
a code change. `user_id` is **not** a schema field; it's derived as `user_id = account_id` directly.
The `"lachlan"` entry reproduces the exact `(tenant_id="default", corpus_id="bse",
mode="production")` triple the old stub hardcoded — see `backend/app/accounts.py`'s module
docstring. The `"illustrative-structural-tester"` entry is deliberately kept in the real file (not
just shown in a design doc) as a live template **and** a ready-made fixture for the "references a
non-existent corpus" failure-mode test — `"structural"` has no `CORPUS_REGISTRY` entry, so
resolving this account is *expected* to fail with `KeyError("Unknown corpus_id: 'structural'")`
until a structural corpus is actually built (separate per-vertical work — see the prompt's own
Dependency note; this layer does not shorten that work, it only makes assignment trivial once a
corpus exists).

`backend/app/accounts.py` (new) — `load_accounts()` (re-reads and strictly re-validates the file on
every call; no cache, no CRUD — editing the file takes effect on the next request), `resolve_account
(account_id)`, `AccountAssignment` (frozen dataclass), and two exception types: `AccountsFileError`
(the file itself is broken — missing, invalid JSON, wrong shape, missing/non-string field, invalid
`requested_binding_mode` value) and `UnknownAccountError` (the file is fine; this `account_id` just
isn't in it — **no fallback to `"lachlan"`/BSE on this path**). A third failure mode — an account
naming a `corpus_id` with no manifest entry — is deliberately *not* re-implemented here: it's left
to surface as the existing plain `KeyError` from `corpus.get_corpus()` via `corpus_gate.bind_corpus
()`, reused as-is rather than duplicated.

`backend/app/context.py`'s `RequestContext` dataclass is unchanged in shape (same five fields) but
its defaults are gone — every field is now always fully supplied by `get_request_context()`,
which dropped the four pinned module constants (`DEFAULT_TENANT_ID`/`DEFAULT_USER_ID`/
`DEFAULT_CORPUS_ID`/`DEFAULT_BINDING_MODE`) entirely in favour of the accounts-file lookup, so there
is exactly one source of truth for the default account's values, not two that could drift.
`get_request_context()` now takes an optional `X-Meridian-Account-Id` header (FastAPI `Header`),
defaulting to `accounts.DEFAULT_ACCOUNT_ID` (`"lachlan"`) when absent — every existing caller today
(the Next.js frontend, the Streamlit pages, and `scripts/run_evals.py`, which bypasses this layer
entirely by calling `run_query()`/`answer_fast_path()` directly) sends no such header, so nothing
changes for them: same resolved triple as the old hardcoded stub, confirmed by direct comparison.

**Phase 2 — gate-integrity tests (complete).** `_prompt31_phase2_gate_integrity_check.py`
(disposable, same convention as Prompt 30's checks) proves the five required cases: (a) the
no-header/`"lachlan"` path resolves to `(default, bse, production, watermark=False)` — byte-identical
to the pre-Prompt-31 pinned stub; (b) a throwaway draft corpus (`dataclasses.replace()`'d from
`BSE_CORPUS`, real resolvable refs, only `corpus_id`/`status` differ) resolves via a scratch
accounts file as `VALIDATION` with `watermark=True`, **and** a second scratch-file account that
deliberately misconfigures `requested_binding_mode: "production"` against that same draft corpus
still raises `CorpusBindingError` when resolved+bound — proving the resolution layer cannot
manufacture a side door even when the accounts file itself asks for one; (c) `"illustrative-
structural-tester"` against the **real** `accounts.json` raises `KeyError("Unknown corpus_id:
'structural'")`, exactly the fixture that entry was kept in the file to exercise; (d) an unmapped
account against the real file raises `UnknownAccountError`, no BSE fallback; (e) four malformed-file
shapes (invalid JSON, missing required field, invalid `requested_binding_mode` value, top-level not
an object) all raise `AccountsFileError`. Cases (a)/(c)/(d) deliberately call the real, deployed
`get_request_context()` against the real `accounts.json` rather than a synthetic copy, since proving
the actual shipped path is more meaningful than proving an equivalent. Case (b) calls
`resolve_account()` + `bind_corpus()` directly (the same two-step sequence `get_request_context()`
runs internally) since that function intentionally has no path override for production use.

**Phase 3 — regression gate (complete, 2026-06-29).** Ran the full golden set
(`./venv/Scripts/python.exe scripts/run_evals.py`, real Anthropic API calls, 16 cases) against the
post-Phase-2 codebase. Result: **all 16 cases' `(passed, retrieval_hit, answer_hit, route_match)`
tuples are identical to `evals/baseline.json`, and every case's `route` and `retrieved_chunk_ids`
are byte-identical to the immediately-prior run** (`evals/runs/20260629T121409.json` — Prompt 30
Phase 4's run). `S4`/`S5` unmoved in either direction. `V2-3` reproduced the exact same
`fast_path_escalated` pre-existing flake as both prior runs — harness exit code is **1**, for the
identical pre-existing `route_guard` reason documented in Prompt 30 Phase 4 (not a regression; see
that section for why this exit code is expected and not itself evidence of a problem).
`rag/router.py` and `calculators/` have zero diff; `evals/baseline.json`/`golden_set.jsonl` are
untouched (the harness only read them). Nothing in this prompt's three phases ever touches the
retrieval/routing/calculator code paths — `scripts/run_evals.py` doesn't go through
`RequestContext`/`get_request_context()` at all (confirmed in Phase 0's survey), so this result was
expected rather than a coincidence: the regression gate here is really confirming that fact, not
discovering it.

This closes Prompt 31: account → corpus resolution is file-backed and declarative, BSE serves
byte-identically, and the gate remains the sole authority on every binding.

---

### Prompt 31 — explicit prohibitions (do not violate in later work)

**NOTE: Prompt 32 retired `accounts.json` and `backend/app/accounts.py` entirely**, replacing the
file-backed resolution layer with Supabase JWT auth + Postgres entitlements. The prohibitions below
reflect the Prompt 31 design that was superseded; they are kept for historical context but `accounts.py`
no longer exists in the codebase. See "Prompt 32" below for the current auth architecture.

- The resolution layer feeds `corpus_gate` and never bypasses it — `corpus_gate.bind_corpus()`
  remains the sole authority on binding permission. A draft/validated corpus must resolve only via
  a `VALIDATION` binding; attempting `production` against a non-production corpus is rejected at
  the gate.
- Unknown users, entitlement failures, and references to non-existent corpora all fail loudly —
  there is no silent fallback to any default account or BSE corpus on any failure path.
- This layer does not create corpora, author golden sets, or compose corpus content. Standards and
  calculators remain manifest properties behind the status gate — never user/tenant properties.
- This prompt is inert for any discipline whose draft corpus doesn't exist yet. Standing up a
  discipline's corpus content is separate per-vertical work, gated on that discipline's own
  validator — this layer does not shorten it.

---

**Prompt 32 — Supabase auth + Postgres entitlements (Phases 1-4 complete).** Replaced the
file-backed `accounts.json`/`accounts.py` layer (Prompt 31, now deleted) with real identity:
Supabase JWT Bearer auth for all protected endpoints, and a direct psycopg2 connection to Supabase
Postgres for entitlement reads.

**Auth flow per request:**
1. `get_request_context()` (`backend/app/context.py`) is a FastAPI `Depends` used by all protected
   routers. It reads the `Authorization: Bearer <jwt>` header and `X-Meridian-Corpus-Id` header
   (default `"bse"`).
2. `verify_jwt()` (`backend/app/jwt_verify.py`) decodes and verifies the Supabase-issued JWT via
   JWKS (cached 10 min, no per-request Supabase call). Raises `AuthenticationError` → 401.
3. `list_authorized_corpora(user_id)` (`backend/app/entitlements.py`) does two Postgres queries:
   `public.app_users` (user_id → tenant_id) and `public.tenant_corpora` (tenant_id → corpus_ids).
   Raises `UnknownTenantError` or `EntitlementError` → both 403.
4. `corpus_gate.bind_corpus()` enforces the status gate (same as Prompt 30/31).
5. Every failure is written to `logs/corpus_denials.jsonl` by `denial_logging.log_denial()` before
   re-raising, while user_id/tenant_id context is still available.

**Supabase Postgres tables** (managed in Supabase dashboard, not in this repo):
- `public.app_users`: `user_id` (Supabase `auth.users.id`) → `tenant_id`
- `public.tenant_corpora`: `tenant_id` → `corpus_id` — one row per authorized corpus

**Auth frontend routes** (`frontend/app/(auth)/`): login/forgot-password/set-password pages using
`@supabase/ssr` `createBrowserClient`. Invite-only — no sign-up affordance. The `/auth/confirm`
route handles the Supabase PKCE callback.

**`GET /me/corpora`** (`backend/app/routers/me.py`): lists all corpora the authenticated user's
tenant is authorized to access, with status and watermark flag. Used by `settings/page.tsx`.

**Phase 4 — regression gate (complete).** Full golden set re-run confirmed all 16 cases identical
to baseline; `get_request_context()` is now on the live request path with real JWT verification.

### Prompt 32 — explicit prohibitions (do not violate in later work)

- **Never disable or bypass JWT verification** — `verify_jwt()` must run on every protected request.
  There is no dev mode that skips auth. Use a real Supabase project (even a free-tier one) for local
  development.
- **Never expose `SUPABASE_SECRET_KEY` or `SUPABASE_DATABASE_PASSWORD` to the browser** — these are
  backend-only. `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (anon key) is the only Supabase key that
  belongs in browser-visible env vars.
- **Never add per-user standard/calculator overrides** to the Supabase tables or `RequestContext`.
  Corpus content (standards, calculators, parsers, golden sets) remains manifest-level, gated by
  `corpus_gate`. Entitlement tables express only the commercial boundary (which tenant can access
  which corpus), not composition.
- `accounts.py` and `accounts.json` are deleted. Do not recreate them or reference them in new code.
- The two gates are intentionally kept separate: the entitlement gate (`entitlements.py`) is a
  commercial boundary; the status/binding gate (`corpus_gate.py`) is a correctness boundary. Do not
  conflate them or merge the checks.
- `logs/corpus_denials.jsonl` must never be committed — it contains user_id and tenant_id from real
  auth events.

---

**Prompt 33 — Durable Postgres conversation persistence (Phase 1 complete).** Adds a second,
independent conversation store alongside the Prompt 29 Phase 4 flat-JSON one — **not a
replacement**. The two are scoped differently and both stay live:

| Store | Scope | Driven by | Endpoints |
|---|---|---|---|
| `backend/app/conversations_store.py` (flat `conversation_messages.json`) | Per-**project** | Client — POSTs each settled message after the fact | `GET/POST /projects/{id}/messages` |
| `backend/app/pg_store.py` (Supabase Postgres) | Per-**tenant** | Server — `dual_logging.py`'s `log_completed_query()` calls `persist_query()` automatically after every `/query` stream completes | `GET /conversations`, `GET /conversations/{id}` |

`supabase/migrations/0002_conversations.sql` adds `public.conversations` (`id`, `tenant_id` FK→
`tenants`, `title`, `primary_standard`, `created_at`, `updated_at`) and `public.messages` (`id`,
`conversation_id` FK→`conversations` ON DELETE CASCADE, `role` CHECK IN `('user','assistant')`,
`content`, `payload jsonb` — carries `sources`/`calculations`/`route`/`route_confidence`/
`detected_standards`/`binding_mode`/`corpus_watermark`/`query_id`, `created_at`); an AFTER INSERT
trigger bumps the parent conversation's `updated_at`. RLS is enabled on both tables with no
policies defined — FastAPI reads via the service-role key, which bypasses RLS, so this is
defense-in-depth only, not the access-control mechanism (that's still `RequestContext`/
`corpus_gate`). `pg_store.py` connects the same way `entitlements.py` does (direct `psycopg2`,
`NEXT_PUBLIC_SUPABASE_URL` + `SUPABASE_DATABASE_PASSWORD`) — no new env vars.

`pg_store.persist_query()` is always called from inside a `try/except` in `dual_logging.py` — a
Postgres failure here must never surface to the client, since it runs after streaming has already
ended. `assert_conversation_owner(conversation_id, tenant_id)` is called *before* streaming starts
in the `/query` route handler, so a cross-tenant `conversation_id` fails fast (403/404) rather than
after tokens have already been sent.

**Known gap:** `GET /conversations` / `GET /conversations/{id}` (`routers/conversations_pg.py`) have
no frontend consumer yet — nothing in `frontend/` reads back the Postgres-stored history. This
store is currently write-only in practice.

---

**Prompt 36 — PDF Source Viewer (Phases 1-4 complete, 2026-07-01).** When the agent cites a clause
in the Workspace conversation, clicking the citation `[Standard Cl. X.Y.Z]` opens a right-side
split panel showing the source PDF page rendered as a PNG, with a header-line highlight marker
overlaid at the cited clause's position.

**Architecture:**
- `GET /documents/page?document_id=<id>&page=<n>` (`backend/app/routers/documents.py`) — entitlement-gated PNG server. Runs the same `get_request_context()` JWT+entitlement chain as `/query`. Slices only the one requested page via PyMuPDF (`fitz`) at 2× scale (144 dpi). Applies diagonal "UNVERIFIED CORPUS" watermark text via `fitz.TextWriter + morph=(pivot, fitz.Matrix(45))` when `ctx.corpus_watermark` is True. Returns `Cache-Control: no-store` always. File discovery via `_build_doc_file_map()` — scans `documents/**/*.pdf`, calls `get_parser_for_document()` and reads `parser.document_id`, so the map stays consistent with the parser registry without hardcoding filenames.
- `frontend/lib/citations.ts` — client-side citation→region resolver. `parseCitationText(text)` splits `[Standard Cl. X.Y.Z]` into `standard` and `clause_id` strings; `resolveCitation(citationText, sources)` looks up the matching `SourceItem` in the message's sources array and returns a typed result — `ok: true` with a `HighlightRegion`, or `ok: false` with reason `"not_in_sources"` or `"no_position"`.
- `frontend/components/workspace/PdfViewerPanel.tsx` — right-side split panel. Fetches page PNG → blob URL → `<img>` (no pdfjs). Overlay geometry computed in **pixels** from `bbox × rendered image size` (not CSS percentages — `height: auto` containers make % unreliable). `ResizeObserver` (40ms debounce) updates image size on resize. `useLayoutEffect` scrolls the panel so the cited clause is 10% from the top after the image lays out. Two sub-states rendered distinctly: `no_position` (bbox null — page still shown, notice banner) vs HTTP errors (403/404/400 each get their own message).
- `frontend/components/MessageContent.tsx` — citation `<span>` becomes an accessible `<button>` when `onCitationClick` prop is provided (Workspace only). Backward-compatible — callers without the prop get static `<span>` as before.
- `frontend/components/workspace/WorkspaceConversation.tsx` — wires `onCitationClick` (closure over per-message sources) → `resolveCitation()` → `setActiveViewer()` / `setNotInSourcesNotice()`. Amber auto-dismiss notice (4s) for `not_in_sources` state; `PdfViewerPanel` rendered in a flex row after `SourcesPanel`.
- `frontend/lib/api.ts` — `getDocumentPage(documentId, page)` — authenticated fetch, reads `X-Document-Page-Count` and `X-Corpus-Watermark` response headers.
- `POST /citation-click` (`backend/app/routers/citation_events.py`) — fire-and-forget telemetry, one record per citation click once `resolveCitation()`'s outcome (`ok`/`no_position`/`not_in_sources`) is known. Appends to `logs/query_log.jsonl` (`type="citation_click"`, linked via `query_id`) through `utils/query_logger.py`'s `log_citation_click()`. Always returns `200 {ok: true}` — a telemetry write must never interrupt the click UX.

**Two hard invariants — never collapse or bypass:**
1. **Positioning comes from the structured `sources` SSE payload only.** Clause position data flows from `ParsedChunk.bbox` → `context_nodes` instrumentation → `_build_sources_payload()` → `SourceItem.bbox` in the SSE `sources` event → `resolveCitation()`. Never parse the inline `[Standard Cl. X.Y.Z]` text for coordinates — inline citations are LLM-generated text and carry no positional data.
2. **`not_in_sources` and `no_position` are distinct unavailable states, never collapsed.** `not_in_sources` (no `SourceItem` matching the citation) → amber notice, no panel. `no_position` (`SourceItem` found but `bbox=null`) → panel opens to `page_number`, header marker omitted, sky-blue notice. A generic "can't show source" message that merges both is prohibited.

**Note on watermark implementation:** PyMuPDF's `page.insert_text(rotate=45)` raises `ValueError: bad rotate value` — it only accepts multiples of 90. Use `fitz.TextWriter + morph=(pivot, fitz.Matrix(45))` instead (confirmed working).

---

**Prompt [N] — bbox coverage regression guard (Phase 1 complete, 2026-07-02).** Extends
`scripts/run_evals.py` to assert that the `context_nodes` for guarded golden-set cases carry the
correct bbox state — non-null for text clause anchors, null for table chunk anchors. This turns
"bbox positioning works" from a one-time observation into an exit-code-1 invariant on every eval run.

**Design:**
- `_BBOX_GUARDS` dict in `run_evals.py` maps `case_id → (document_id, clause_id, expect_non_null)`.
- `check_bbox_guard(case_id, instrumentation)` checks the matching node in `context_nodes` (not `retrieved_chunks` — context_nodes is the final set the LLM saw, post-rerank and post-table-injection). Returns None on pass, error string on fail.
- Guard fires only when the node IS present in `context_nodes` — absence is already caught by the existing `retrieval_hit` check.
- Bbox validity: 4-tuple, all values in [0,1], x0<x1, top<bottom.
- Only `baseline_pass` cases contribute to `exit_code=1` — same convention as `route_guard`.
- Summary section printed after the regression check, unconditionally (not gated on baseline existence — it's a structural invariant, not a quality check).

**Guard set (6 cases, 2026-07-02):**

| Case | `(document_id, clause_id)` | Parser | Expected |
|------|---------------------------|--------|----------|
| B2 | `("AS 1668.2-2012", "3.3.2.2")` | AS16682Parser | non-null |
| B3 | `("AS/NZS 3500.1:2021", "3.3.2")` | AS35001Parser | non-null |
| B4 | `("AS/NZS 3500.4:2021", "1.11.2")` | AS35004Parser | non-null |
| V2-1 | `("NCC 2022 Volume Two", "H3D6")` | NCCVol2Parser | non-null |
| B5 | `("NCC 2022 Volume One", "QLD::G1P2")` | NCCVol1Parser (state schedule) | non-null |
| B8 | `("AS/NZS 3500.2:2021", "6.6.1")` | AS35002Parser | **null** (Table 6.6.1) |

B7 (AIRAH) excluded — compound clause_id slug is fragile to topic-detection changes. B1 `(AS 1668.2-2012, "A")` excluded — ambiguous whether the retrieved chunk is Table A1 data or intro text.

**Do NOT modify parsers, the indexer, or the emit path in response to a guard failure.** A failure means the parser already stopped emitting bbox for a clause it previously covered — investigate and fix the parser. Do not adjust the guard to match degraded output.

*(This entry's current-state facts — the guard design, the case table, and the "don't modify parsers" rule — are also preserved verbatim in `CLAUDE.md`'s "Eval Bbox Coverage Guard" section, since they're an active regression contract, not just history.)*
