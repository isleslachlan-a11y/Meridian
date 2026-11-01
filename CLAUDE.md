# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.
It describes current-state architecture, commands, and hard constraints only. For the chronological
build log of past feature work (migration phases, verification runs, superseded designs), see
`CHANGELOG.md`.

---

## Project Identity

**Product name:** Meridian (codebase root: `Xpert/`)
**Purpose:** A discipline-specialist AI assistant for building services engineers — answers compliance questions with clause citations, performs engineering calculations, and manages firm-specific knowledge.

Three integrated capabilities. Capabilities 1-2 are served by a Next.js (`frontend/`) + FastAPI
(`backend/`) stack — the system of record; capability 3 is still Streamlit-only (see `CHANGELOG.md`,
"Prompt 27") pending its own port:
1. **Standards Specialist** — RAG-powered agent on NCC, AS/NZS, CIBSE, BSRIA, AIRAH documents. Cites exact clauses. Never fabricates.
2. **Calculator Library** — Python calculators for pipe sizing, ventilation, psychrometrics, drainage, heat load, refrigerant charge.
3. **Knowledge Hub** — Browseable knowledge card library (search-first masonry grid) plus document upload and vector index management. Cards live in tenant-scoped Postgres `public.knowledge_cards` (migrated from the flat `knowledge_cards.json`, which is now a backup only — see "Knowledge Hub" section below). Read-only browse is served by Next.js at `/knowledge`; upload/index management and card authoring (add/edit/delete) remain Streamlit-only.

**Workspace** (`frontend/app/(app)/workspace/`) is the primary product surface tying 1-2 together: a
project-scoped conversational UI where every conversation belongs to an engineering project
(jurisdiction, building classification, location), answers stream in with an inspectable
clause-level sources panel and inline calculator cards, and engineers can tag-and-search non-obvious
calls via decision capture. See `CHANGELOG.md` ("Prompt 29") for the phase-by-phase build history —
it is additive on top of 1-2's existing engine, not a fourth pipeline.

---

## Product Scope — Company Brain, Not Generic Search

Meridian's direction: a company brain for engineering consultancies — the standards corpus as the
verified base layer, firm judgement layered on top with its own trust tier, clause-anchored and
version-aware. This section is the standing guardrail against two specific drift directions found
tempting in feature work: growing into generic enterprise search, and growing standalone surfaces
that duplicate what belongs inside the brain. Read this section before proposing a new feature, not
just before touching intake code — it governs product shape, not one subsystem.

**Admissibility test.** Anything ingested or stored as knowledge must be anchorable to a clause, a
project, or a decision. If it can't be, it doesn't belong in Meridian. Enforced today at the
`source_type` layer (see "Document Intake — Source-Type Tagging and Admissibility") for documents
submitted through the Tenant Document Intake Queue — a closed seven-value set, no `other`/`general`
value by design. **Known, pre-existing gap, confirmed via Phase 0 recon of this section, not fixed
here** (no behavioural changes were in scope for writing this section): Streamlit's Knowledge Hub
still has two upload paths that predate this rule and do not enforce it — "Upload PDF" (Manage mode's
AI card-extraction flow, `streamlit_app/pages/03_Knowledge_Hub.py`, discipline-tagged only, no
clause/project/decision anchor) and "Upload PDF(s)" (the raw `documents/<category>/` corpus-ingestion
flow feeding the manual `rebuild_index()` runbook). Closing that gap is a real, separately-scoped
follow-on — do not assume the admissibility test already holds everywhere just because it holds for
one intake path.

**Not generic enterprise search.** Do not add broad crawlers or connectors — SharePoint, OneDrive,
Google Drive, email, Aconex — whose output isn't typed and anchored. An integration is admissible
only when it feeds a real, closed `source_type` (or a future one added deliberately, never a
catch-all). None of these connectors exist in this codebase today (confirmed via search); if one is
ever proposed, it must name which `source_type` it produces before being built.

**Project is the unit of work.** New features attach to projects (`public.projects`, see "Workspace
Project Reconciliation"), not to an individual user's conversation.

**No standalone learning surface.** Onboarding and learning are served by reading firm decisions and
precedent in context — the Firm Precedent Register, decision capture, calc-chain review — not by a
separate LMS. Proposals for courses, modules, or quizzes as their own surface are out of scope.
Confirmed via direct search that no such surface exists anywhere in this codebase today (the only
"quiz"/"lesson" hits anywhere are unrelated incidental phrasing — `ExtractionCard.tsx`'s informal
"confirmation quiz" naming and "lessons learned" as ordinary firm-knowledge copy) — this is a standing
prohibition on building one, not a description of something removed.

**Firm knowledge never binds.** Firm precedent informs; only normative sources (and, once built, a
project-scoped client-requirement tier) bind through `corpus_gate`. `knowledge_cards.trust_tier` has
no `normative` value at all, by construction — see "Firm Trust Tier".

**Capture is a by-product of review, not a standalone chore.** Prefer capture paths that fall out of
existing workflow — calc-chain review, RFI responses, decision capture — over a dedicated "save this"
surface asking an engineer to do extra work outside what they were already doing.

---

## Tech Stack — Do Not Deviate

| Layer | Technology | Version |
|---|---|---|
| Frontend (Standards Specialist, Calculators) | Next.js | 16 (App Router), React 19, Tailwind v4 |
| Frontend (Knowledge Hub browse) | Next.js | 16 (App Router), `/knowledge` |
| Frontend (Knowledge Hub upload/manage/authoring) | Streamlit | ≥1.32, write-path only |
| API layer | FastAPI | ≥0.110, served via uvicorn |
| LLM (standard/detailed) | Anthropic Claude API | `claude-sonnet-4-6` (code default — resolved via `models.py`'s registry, see "Model Registry" below) |
| LLM (concise fast path) | Anthropic Claude API | `claude-haiku-4-5-20251001` (code default — same registry) |
| Agent framework | LlamaIndex ReActAgent | ≥0.10 |
| Embeddings | HuggingFace BGE | `BAAI/bge-small-en-v1.5` — free, local, no API cost |
| Vector store | LlamaIndex SimpleVectorStore (default) / FAISS IVF-PQ (optional) | Built-in or faiss-cpu |
| Reranker | sentence-transformers CrossEncoder | `cross-encoder/ms-marco-MiniLM-L-6-v2` (optional) |
| PDF processing | `rag/pdf_utils.py` (pdfminer + pymupdf) | Custom tiered extractor — do NOT use default pypdf |
| Calculations | Pure Python | ≥3.11 |
| Env management | python-dotenv | Current |
| Auth / identity | Supabase | JWT Bearer (ES256/HS256 via JWKS) + Postgres entitlement tables |
| Conversation persistence (tenant-scoped) | Supabase Postgres | `conversations`/`messages` tables — direct `psycopg2`, no ORM |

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

# Launch the CURRENT system of record (Standards Specialist + Calculators) -- two processes,
# both run from meridian/ as cwd:
uvicorn backend.app.main:app --reload --port 8000      # FastAPI backend
cd frontend && npm run dev                              # Next.js frontend, http://localhost:3000

# Launch Streamlit -- needed ONLY for Knowledge Hub now (see "Prompt 27" note below); its
# Standards Specialist / Calculators pages still work but are no longer the system of record.
# Engine code (agent/, rag/, calculators/, utils/, config.py) stays at the meridian/ root;
# only the Streamlit presentation layer moved into streamlit_app/ during the Prompt 27 migration.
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
```

**Required environment variables** (see `.env.example`):
```
ANTHROPIC_API_KEY=sk-ant-...                 # LLM calls
NEXT_PUBLIC_SUPABASE_URL=https://...         # Supabase project URL (auth + DB)
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=eyJ...  # Supabase anon key (browser-safe)
SUPABASE_SECRET_KEY=eyJ...                   # Supabase service role key (backend only, never browser)
SUPABASE_DATABASE_PASSWORD=<password>        # Direct Postgres password for entitlement reads
```

**Frontend commands** (run from `frontend/`):
```bash
npm run dev     # dev server, http://localhost:3000
npm run build   # production build
npm run lint    # ESLint
npx tsc --noEmit  # TypeScript type-check (no dedicated npm script)
```

**Local dev port is pinned to 3000, deliberately — do not remove `-p 3000` from `dev`/`start` in
`frontend/package.json`.** Next.js's dev server auto-retries on `port+1` (up to 10 times) when its
port is occupied, *unless* the port was explicitly specified (via `-p`/`--port` or the `PORT` env
var), in which case it fails loudly instead (`EADDRINUSE`, non-zero exit) — verified directly against
`next/dist/cli/next-dev.js`'s `allowRetry = portSource === 'default'`. `backend/app/main.py`'s CORS
`allow_origins` is a hardcoded `["http://localhost:3000", "http://127.0.0.1:3000"]` (dev-only; single
origin is real via Caddy in production, so no cross-origin CORS is needed there — see "Auth &
Entitlements" below). If port 3000 is already taken by something else and the dev server is allowed to
silently drift to 3001, every API call CORS-fails, and the browser's `fetch()` throws
`TypeError: Failed to fetch` — indistinguishable, from the frontend's own error surface, from the
backend being down entirely. Confirmed live (Query history load failure fix): unpinned `next dev` with
port 3000 occupied starts cleanly on 3001 with only a warning; a real CORS preflight from that origin
against a running backend gets `400 Disallowed CORS origin`; pinning the port makes Next.js refuse to
start at all instead, which is the correct failure mode — loud and immediate, at `npm run dev` time, not
a cryptic network error minutes later in an unrelated part of the app. If you ever need a different
port, change it explicitly in **both** `package.json`'s `-p` flag and `backend/app/main.py`'s
`_DEV_ORIGINS` — never rely on Next.js's implicit fallback.

**`NEXT_PUBLIC_API_BASE` configuration contract** (`frontend/lib/api.ts`): `API_BASE =
process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000"`. This is a build-time env var baked into
the client bundle — every request in the app is an absolute URL built from it (`${API_BASE}${path}`),
never an implicit same-origin relative path. **The `?? "http://localhost:8000"` fallback is silent
by design today, not yet hardened** — if the var is genuinely absent at build time, the app will not
fail loudly; it will bundle `http://localhost:8000` and only surface as a confusing
`TypeError: Failed to fetch` for whoever loads the built app somewhere that value doesn't resolve. This
was investigated as a candidate root cause for the query-history load failure and ruled out for that
specific incident (the actual cause was the port/CORS coupling above), but the fallback itself remains
a known, un-hardened gap — flagged here rather than fixed speculatively, since Phase 1 of that fix was
scoped to the confirmed cause only. Local dev: set explicitly in `frontend/.env.local` (gitignored, not
committed) to `http://localhost:8000`, matching the backend command below.

**Correction to the "Deployment" note directly below**: as of this writing, `Dockerfile.api`,
`docker-compose.yml`, `Caddyfile`, `frontend/Dockerfile`, and `DEPLOY.md` exist **only on the unmerged
`deploy/single-vps-tester-gate` branch** — none of them are on `main`. The paragraph below describes the
intended/designed architecture; verify with `git show main:DEPLOY.md` (or equivalent) before assuming
any of it is actually present in a given checkout.

**Windows note:** launch via `venv\Scripts\python.exe -m streamlit run streamlit_app\app.py` rather than a bare `streamlit` shim — avoids an `openpyxl`/pandas import path issue seen with some venv installs. Always invoke from the repo root (`meridian/`) as the working directory, even though the entry script now lives one level deeper — `config.py`'s `DOCS_DIR`/`INDEX_DIR` and every `agent.*`/`rag.*`/`calculators.*` import resolve relative to cwd, not relative to `streamlit_app/app.py`'s own location.

**`.streamlit/config.toml`** sets `fileWatcherType = "none"`. Required because `llama-index-embeddings-huggingface` pulls in `transformers`, whose vision submodules import `torchvision` at load time and trigger Streamlit's watcher into a flood of `ModuleNotFoundError` noise. Hot reload is not needed for this app — do not re-enable without addressing that first.

### Deployment (single-VPS, tester gate)

`Dockerfile.api`, `frontend/Dockerfile`, `docker-compose.yml`, `Caddyfile`, and `docker/api-entrypoint.sh`
(repo root) containerize `api`+`web` behind Caddy (automatic HTTPS, single origin — no CORS). No `db`
service: Postgres is Supabase-managed, reached over the network. `documents/`/`index_storage/` are
mounted read-only volumes, populated on the host — never baked into the image. Full step-by-step runbook
(VPS provisioning, `.env` population, build-off-box-vs-on-box tradeoff, DNS/TLS) is in `DEPLOY.md` —
manual, human-run, nothing in it is executed by Claude Code.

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
│       ├── query_logic.py          # process_query() — owns all three marker/escape mechanisms server-side,
│       │                           # plus the "sources"/"calculation" SSE events (Prompt 29 Phase 2/3)
│       ├── dual_logging.py         # Writes both logs/query_log.jsonl AND usage_logs/sessions.jsonl + feedback.jsonl
│       ├── sse.py                  # SSEEvent -> "event: x\ndata: {...}\n\n" formatting
│       ├── context.py              # RequestContext — JWT-verified, Supabase-backed (Prompt 32 Phase 3).
│       │                           # FastAPI Depends: verifies Bearer JWT → entitlement check via Postgres
│       │                           # → corpus gate. Two headers: Authorization (required) and
│       │                           # X-Meridian-Corpus-Id (optional, defaults to "bse"). All failures loud —
│       │                           # no BSE fallback. Replaced the file-backed accounts.py layer (Prompt 31,
│       │                           # now deleted).
│       ├── jwt_verify.py           # verify_jwt() — Supabase JWT verification via JWKS (no per-request
│       │                           # Supabase round-trip; key set cached 10 min). Raises AuthenticationError
│       │                           # → 401. Reads NEXT_PUBLIC_SUPABASE_URL from env.
│       ├── entitlements.py         # list_authorized_corpora(user_id) — direct psycopg2 connection to
│       │                           # Supabase Postgres. Tables: public.app_users (user_id→tenant_id),
│       │                           # public.tenant_corpora (tenant_id→corpus_id). Raises UnknownTenantError
│       │                           # or EntitlementError → both map to 403. Replaced accounts.py (Prompt 31).
│       ├── denial_logging.py       # log_denial() — appends to logs/corpus_denials.jsonl on any auth/
│       │                           # entitlement failure (called from context.py where user/tenant context
│       │                           # is available, before re-raising). Never raises.
│       ├── calc_models.py          # Pydantic request models, one per calculators/*.py function
│       ├── projects_store.py       # Engineering-project CRUD — Postgres-backed (public.projects/public.clients,
│       │                           # Workspace project reconciliation) as of that prompt, replacing the original
│       │                           # flat projects.json (Prompt 29 Phase 1). get_project(project_id) keeps its
│       │                           # exact original no-tenant-arg signature so conversations.py/decisions.py below
│       │                           # needed no changes. See "Workspace Project Reconciliation" below.
│       ├── client_store.py         # Client (firm's customer) CRUD — public.clients. find_or_create_client_cur()
│       │                           # is the cursor-based half projects_store.py calls inside its own create/update
│       │                           # transaction; list/get/create/update_client() are the standalone GET/POST/PATCH
│       │                           # /clients surface. See "Workspace Project Reconciliation" below.
│       ├── decisions_store.py      # Decision-capture CRUD + substring search — flat decisions.json (Phase 3) — NEVER commit
│       ├── conversations_store.py  # Project-scoped chat history — flat conversation_messages.json (Phase 4) — NEVER commit
│       ├── pg_store.py             # Tenant-scoped conversation persistence in Supabase Postgres (Prompt 33) —
│       │                           # assert_conversation_owner(), list_conversations(), list_conversations_by_project(),
│       │                           # get_conversation_with_messages(), persist_query(). Runs ALONGSIDE
│       │                           # conversations_store.py, not instead of it — see "Prompt 33" below for why the
│       │                           # two conversation stores are scoped differently. persist_query()'s project_id
│       │                           # parameter (Workspace project reconciliation) is CREATE-path-only and
│       │                           # persistence-only — see "Workspace Project Reconciliation" below.
│       ├── demo_request_logging.py # Append-only logs/demo_requests.jsonl for the public /demo-request form (Prompt 28)
│       └── routers/
│           ├── health.py           # GET /health
│           ├── me.py               # GET /me/corpora — list corpora the authenticated user's tenant can access
│           ├── query.py            # POST /query (SSE) — QueryRequest.project_id (Workspace project reconciliation)
│           │                       # is NOT the same field as project_info; see "Workspace Project Reconciliation" below
│           ├── feedback.py         # POST /feedback (both ID systems)
│           ├── citation_events.py  # POST /citation-click — fire-and-forget viewer-outcome telemetry (see "Prompt 36")
│           ├── calculators.py      # POST /calculators/* (9 thin wrappers) + GET /calculators/meta — see calc_extraction.py
│           │                       # below for a route-collision gotcha on POST /calculators/execute
│           ├── calc_extraction.py  # POST /calculators/extract, POST /calculators/execute — see "Calculator extraction
│           │                       # service" below; the /execute handler here is currently SHADOWED by calculators.py's
│           │                       # own /execute (registered first in main.py) — do not assume this handler runs
│           ├── projects.py         # GET/POST /projects, GET/PATCH /projects/{id}, GET /projects/{id}/conversations,
│           │                       # GET /projects/{id}/calc-chains — Postgres-backed, see "Workspace Project
│           │                       # Reconciliation" below
│           ├── clients.py          # GET/POST /clients, GET/PATCH /clients/{id} — no delete/archive (clients aren't
│           │                       # a lifecycle entity; only projects are)
│           ├── decisions.py        # GET/POST /projects/{id}/decisions, GET /decisions/{id} (?q= substring search)
│           ├── conversations.py    # GET/POST /projects/{id}/messages — project-scoped, client-driven (Phase 4)
│           ├── conversations_pg.py # GET /conversations, GET /conversations/{id} — tenant-scoped, server-driven,
│           │                       # backed by pg_store.py (Prompt 33); no frontend consumer yet
│           ├── documents.py        # GET /documents/page?document_id=&page= — PDF page PNG server (Prompt 36)
│           └── demo_request.py     # POST /demo-request — public marketing form, no auth/project scoping
│
├── frontend/                       # Next.js 16/React 19/Tailwind v4 (Prompt 27 Phase 2) — the
│   │                               # system of record for Standards Specialist + Calculators as of
│   │                               # Phase 3 sign-off. Run `npm run dev` from THIS directory
│   │                               # (cd frontend first); reads NEXT_PUBLIC_API_BASE from .env.local.
│   │                               # `AGENTS.md` (imported by frontend/CLAUDE.md) warns this Next.js major
│   │                               # version has training-data-breaking API changes — check
│   │                               # node_modules/next/dist/docs/ before assuming an API shape.
│   ├── app/
│   │   ├── layout.tsx               # Root shell — Cormorant/Inter/JetBrains Mono fonts
│   │   ├── (app)/                   # Shared-header route group (Prompt 29) — chat/calculators/workspace
│   │   │   ├── layout.tsx           # § header nav shared by this group
│   │   │   ├── page.tsx             # Standards Specialist (renders components/Chat.tsx)
│   │   │   ├── calculators/page.tsx # Calculator Library (renders components/CalculatorsTabs.tsx)
│   │   │   ├── settings/page.tsx    # Account settings — shows authenticated user email + corpus list
│   │   │   │                        # via GET /me/corpora; also has sign-out button
│   │   │   └── workspace/                  # Workspace — project-scoped conversational UI
│   │   │       ├── layout.tsx              # Renders ProjectRail.tsx once, shared by both routes
│   │   │       │                           # below so switching projects never re-mounts the rail
│   │   │       ├── page.tsx                # Empty/first-run state — no project selected yet
│   │   │       └── [projectId]/page.tsx    # Per-project view: ProjectContextForm.tsx +
│   │   │                                   # DecisionsList.tsx (sidebar) + WorkspaceConversation.tsx
│   │   ├── (auth)/                  # Auth route group (Prompt 32) — invite-only, no sign-up affordance
│   │   │   ├── layout.tsx           # Centred single-card shell, no app header
│   │   │   ├── login/page.tsx       # Email + password login via Supabase signInWithPassword
│   │   │   ├── forgot-password/page.tsx # Sends Supabase password-reset email
│   │   │   └── set-password/page.tsx    # Handles the recovery link; sets new password
│   │   ├── auth/confirm/route.ts    # Server route handler for Supabase auth callback (PKCE)
│   │   └── (marketing)/demo/        # Public landing page route group (Prompt 28) — own nav/chrome,
│   │       └── page.tsx             # no shared (app) header; no live backend calls except DemoRequestForm
│   ├── components/
│   │   ├── Chat.tsx                 # SSE streaming chat client; mode selector; RESPONSE_DISCLAIMER footer
│   │   ├── MessageContent.tsx       # Citation (.clause-ref) + **bold** inline rendering
│   │   ├── FeedbackButtons.tsx      # Thumbs up/down -> POST /feedback
│   │   ├── CalculatorsTabs.tsx      # Tab switcher; fetches GET /calculators/meta once
│   │   ├── CalculatorForm.tsx       # Generic schema-driven form (8 of 9 calculators) incl. the
│   │   │                            # fixture_counts field type (pipe sizing's fixture schedule)
│   │   ├── MultiZoneForm.tsx        # Special-cased repeating-zone-row form
│   │   ├── ResultDisplay.tsx        # Generic recursive result-dict renderer
│   │   ├── workspace/               # Prompt 29 — the project-scoped Workspace surface
│   │   │   ├── ProjectRail.tsx          # Project list/switcher sidebar
│   │   │   ├── ProjectCreateForm.tsx    # New-project form (name/client/discipline/jurisdiction/...)
│   │   │   ├── ProjectContextForm.tsx   # Edit an existing project's context fields (PATCH /projects/{id})
│   │   │   ├── WorkspaceConversation.tsx # Project-scoped chat — loads/persists via /projects/{id}/messages
│   │   │   ├── SourcesPanel.tsx         # Renders the "sources" SSE event — clause/document/normativity,
│   │   │   │                           # strictly from what retrieval returned (never asserts unconfirmed)
│   │   │   ├── ClauseDetail.tsx         # Expanded single-source view (text_snippet, page_number, etc.)
│   │   │   ├── CalculatorCard.tsx       # Inline calc card from the "calculation" SSE event — Edit/Save
│   │   │   │                           # always round-trips through the real /calculators/* endpoint
│   │   │   ├── DecisionCaptureButton.tsx # Opens DecisionCaptureForm for the current answer
│   │   │   ├── DecisionCaptureForm.tsx   # POST /projects/{id}/decisions (title + rationale + citations)
│   │   │   ├── DecisionsList.tsx        # GET /projects/{id}/decisions?q=... — substring search UI
│   │   │   ├── PdfViewerPanel.tsx       # Prompt 36 — right-side split panel rendering a cited PDF page
│   │   │   └── ExtractionCard.tsx       # Renders the "calc_extraction" SSE event — see "Calculator extraction service"
│   │   └── marketing/               # Prompt 28 — /demo landing page sections (Hero, Nav, Footer,
│   │       └── ...                  # CapabilityOverview, Showcase, CredibilityStrip, FAQSection,
│   │                                # CtaBand, BuiltForMarquee, DemoRequestForm -> POST /demo-request)
│   └── lib/
│       ├── api.ts                   # streamQuery/postFeedback/postCalculator/getMeCorpora/postCitationClick/
│       │                            # executeCalculator/getDocumentPage — API_BASE from env
│       ├── sse.ts                   # streamSSE() — fetch+ReadableStream SSE-over-POST parser
│       ├── types.ts                 # TS mirrors of backend Pydantic models, incl. CalcExtractionResult
│       ├── calculators.ts           # CalculatorSchema[] — one entry per endpoint, field defs mirror calc_models.py
│       ├── citations.ts             # Prompt 36 — parseCitationText()/resolveCitation() citation→PDF-region resolver
│       ├── normativity.ts           # Maps a source's is_normative/normative_uncertain to display label/styling
│       ├── followups.ts             # Suggested-follow-up-question heuristics for the Workspace conversation
│       └── supabase/
│           ├── browser.ts           # createClient() for client components — createBrowserClient from @supabase/ssr
│           └── server.ts            # createClient() for server components/routes — createServerClient from @supabase/ssr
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
│   ├── timeout.log                 # Agent timeout events
│   ├── corpus_denials.jsonl        # Auth/entitlement failure log (Prompt 32) — NEVER commit
│   └── demo_requests.jsonl         # Demo form submissions (Prompt 28) — NEVER commit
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
│   ├── calc_extraction.jsonl        # Golden cases for services/calc_extraction.py — separate from golden_set.jsonl,
│   │                                # which regression-tests retrieval/routing, not NL-to-calculator-params extraction
│   ├── run_calc_extraction.py       # Runs calc_extraction.jsonl through services.calc_extraction.extract() in-process
│   │                                # (not via HTTP — POST /calculators/extract has no other caller either; see
│   │                                # "Calculator extraction service" below)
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
│   ├── registry.py                 # CalculatorSpec/ParamSpec self-describing schema layer over the functions
│   │                                # above, for services/calc_extraction.py — see "Calculator extraction service"
│   ├── units.py                    # convert()/UnitConversionError — server-side unit normalisation, used only by
│   │                                # the extraction path; ALL_CALC_TOOLS callers still pass values pre-converted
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
├── services/
│   └── calc_extraction.py          # extract() — NL turn text → structured calculator params, no execution.
│                                    # See "Calculator extraction service" below.
├── supabase/
│   ├── config.toml                 # Supabase CLI project config
│   └── migrations/                 # 0001_entitlement_schema.sql (Prompt 32), 0002_conversations.sql (Prompt 33)
│                                    # — applied directly via psycopg2 (_prompt33_phase1_apply.py), not `supabase db push`
├── data/                           # AIRAH design condition spreadsheets (3 vintage files)
├── documents/                      # Licensed PDFs — NEVER commit
└── index_storage/                  # Auto-generated vector indexes — NEVER commit
```

Root-level `_promptN_*.py` files (currently spanning prompts 19c through 26, e.g.
`_prompt23_vol2_survey.py`, `_prompt25_multidoc_validation.py`) and their captured
`*_out.txt`/`partN_out.txt`/`*_out.json` outputs follow the same disposable-validation-harness
pattern as `scripts/_prompt18*.py`/`_prompt19*.py` above, just run from the project root —
safe to ignore or delete once the rollout they validated is merged.

## Multi-Tenancy & Corpus Architecture

Two independent axes — never collapse them:
- **Corpus** — a discipline body-of-knowledge (standards + validated parsers + golden set + calculators + routing config), signed off by a domain expert. Building services (BSE) is one corpus; a structural or conveyor discipline would be another. A corpus is not an enterprise.
- **Tenant** — an enterprise/firm bound to one corpus, carrying its own private overlay (projects/decisions/conversations are tenant overlay, not corpus content).

**`corpus.py`** (repo root, alongside `config.py`) — `CorpusManifest` (frozen dataclass: `corpus_id`, `version`, `status` — `CorpusStatus.DRAFT`/`VALIDATED`/`PRODUCTION` — `validator`, plus `index_spec`, `routing_config_ref`, `calculator_module_refs`, `parser_registry_ref`, `standard_metadata_ref`, `golden_set_path`, `baseline_path`, `project_schema_ref`) and `IndexMaterializationSpec`. Manifest fields are either plain data or `"module.path:object_name"` import-path strings; `resolve_ref()` dereferences one via `importlib`, raising loudly (`ImportError`/`AttributeError`/`ValueError`) on a stale ref. `BSE_CORPUS` is the only populated entry (`status: production`), registered into `CORPUS_REGISTRY` via `register_corpus()`; `get_corpus(corpus_id)` raises `KeyError` on an unknown id.

`index_spec` is a **materialization spec, not a pointer to a shared singleton index** — a corpus names the parsers + standard set (the recipe); every tenant binding materializes its own index instance from its own licensed documents (copyright reasons — a corpus index must never be served as a shared parsed derivative across tenants). For BSE today this resolves to the pre-existing `config.py` `DOCS_DIR`/`INDEX_DIR` and `rag/indexer.py` `CATEGORIES` — one instance, identical to pre-corpus-abstraction behaviour.

`routing_config_ref`/`calculator_module_refs`/etc. are **named pointers only** — nothing in `rag/`, `agent/`, `calculators/`, or `backend/` reads from `CORPUS_REGISTRY` yet outside `corpus_gate`/`RequestContext`. Per-corpus index isolation, routing externalisation, and a calculator registry are not built — do not assume they exist because `corpus.py`/`corpus_gate.py` exist.

**`corpus_gate.py`** (repo root) enforces the one safety property this abstraction exists for: **no production tenant is ever served from a non-production corpus.** All rules fail loudly via `CorpusBindingError` — never a silent fallback.
- `BindingMode.PRODUCTION` — `bind_corpus(corpus_id, PRODUCTION)` raises unless `status == production`. Draft and validated are both rejected.
- `BindingMode.VALIDATION` — permitted against any status (for a discipline tester validating a corpus). Deliberately not named "demo" — unrelated to the public `/demo` marketing page or `POST /demo-request`. Returns `CorpusBinding.watermark = True` whenever the bound corpus isn't yet `production` — every response served through it must be visibly marked as draft/unvalidated.
- `promote_corpus(corpus_id, target_status, golden_set_evidence="")` advances status **one step at a time only** (`draft → validated → production`) — any non-adjacent transition raises unconditionally, including a direct `draft → production` jump regardless of evidence. Promoting to `validated` requires non-empty `golden_set_evidence`. This module does not itself invoke `scripts/run_evals.py` — `golden_set_evidence` is the caller's attestation that the harness already passed.

**Prohibitions:**
- Never reference the BSE corpus as a global — always go through `corpus_id` via `corpus.get_corpus()`.
- Never model a corpus index as a shared singleton served across tenants.
- Never allow `status` to transition `draft → production` without passing through `validated`.

---

## Auth & Entitlements

Supabase JWT Bearer auth + direct Postgres entitlement reads (`psycopg2`, no ORM) gate every protected FastAPI route. There is no file-backed accounts layer — a prior `accounts.py`/`accounts.json` design was fully retired in favour of the below; do not recreate it.

**Per-request flow** (`get_request_context()`, `backend/app/context.py` — a FastAPI `Depends` used by all protected routers):
1. Reads `Authorization: Bearer <jwt>` and `X-Meridian-Corpus-Id` (default `"bse"`) headers.
2. `verify_jwt()` (`backend/app/jwt_verify.py`) verifies the Supabase-issued JWT via JWKS (cached 10 min, no per-request Supabase round-trip). Raises `AuthenticationError` → 401.
3. `list_authorized_corpora(user_id)` (`backend/app/entitlements.py`) does two Postgres queries: `public.app_users` (user_id → tenant_id) and `public.tenant_corpora` (tenant_id → corpus_ids). Raises `UnknownTenantError`/`EntitlementError` → both 403.
4. `corpus_gate.bind_corpus()` enforces the status gate.
5. Any failure is written to `logs/corpus_denials.jsonl` (`denial_logging.log_denial()`, never raises) before re-raising, while user/tenant context is still available.

`RequestContext` carries `tenant_id`, `user_id`, `corpus_id`, `binding_mode` (`BindingMode`), `corpus_watermark` (bool) — all fully resolved on every call. `logs/query_log.jsonl` (`utils/query_logger.py`'s `QueryRecord`) carries the same four fields as plain strings/bool. It also carries `role` (`'tester' | 'admin'`) and `is_platform_staff` (bool) — added for the Tenant Document Intake Queue's auth gates; both were already resolved inside `get_request_context()` for the binding-mode decision but never exposed on the dataclass until a second consumer needed them. See "Tenant Document Intake Queue" below.

**Supabase Postgres tables** (managed in the Supabase dashboard, not this repo): `public.app_users` (user_id → tenant_id), `public.tenant_corpora` (tenant_id → corpus_id, one row per authorized corpus).

**Auth frontend** (`frontend/app/(auth)/`): login/forgot-password/set-password via `@supabase/ssr` `createBrowserClient`. Invite-only, no sign-up affordance. `/auth/confirm` handles the PKCE callback. `GET /me/corpora` lists the authenticated user's authorized corpora (used by `settings/page.tsx`).

**Prohibitions:**
- Never disable or bypass JWT verification — there is no dev mode that skips auth; use a real (even free-tier) Supabase project locally.
- Never expose `SUPABASE_SECRET_KEY` or `SUPABASE_DATABASE_PASSWORD` to the browser — only `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (anon key) belongs in browser-visible env vars.
- Never add per-user standard/calculator overrides to the Supabase tables or `RequestContext` — corpus content stays manifest-level, gated by `corpus_gate`; entitlement tables express only the commercial boundary.
- The entitlement gate (`entitlements.py`, commercial boundary) and the status gate (`corpus_gate.py`, correctness boundary) are intentionally separate — never conflate or merge them.
- `logs/corpus_denials.jsonl` must never be committed — contains real user_id/tenant_id.

---

## Postgres Connections

**Every Postgres connection in this project is constructed in exactly one place: `db.py` (repo root).**
`get_connection()` is the only function anywhere allowed to know a Postgres host, port, or username
format. `entitlements.py`, `pg_store.py`, `profile_store.py`, `drawings_store.py`, `precedent_store.py`,
`knowledge_hub_store.py`, `calc_chain_store.py`, `document_intake_store.py`, and `utils/knowledge_cards.py`
all import it — none of them construct a connection of their own. **Adding a second connection recipe anywhere else is an
architectural violation, not a style preference.** This rule exists because it was violated once,
silently, and took down `GET /conversations` in production-shaped conditions: `entitlements.py` fixed a
broken direct-connection recipe and documented the fix in its own docstring, but `pg_store.py` kept an
independent copy of the *old* recipe, and nobody knew the two had diverged until it started throwing
`psycopg2.OperationalError` on every request. Convention (two files that happen to agree) does not
prevent this; a single shared factory does.

**Three connection modes** — `MERIDIAN_PG_CONNECTION_MODE`, one of:

| Mode | Path | Supports |
|---|---|---|
| `pooler_session` (recommended default) | Supavisor session-mode pooler, port 5432 | IPv4-safe. Full session-level Postgres — `LISTEN`/`NOTIFY`, session-scoped `SET`, advisory locks, cursors spanning transactions. |
| `pooler_transaction` | Supavisor transaction-mode pooler, port 6543 | IPv4-safe. **No** session-level features — see above. `db.py` refuses to resolve this mode at startup if code requiring one of them exists (`_SESSION_FEATURE_DEPENDENCIES`); none does today. |
| `direct` | `db.<ref>.supabase.co`, port 5432, user `postgres` | Full session-level Postgres, same as `pooler_session` — but **IPv6-only**. Confirmed not to resolve on at least one real local dev machine; may or may not resolve from a given VPS/region — never assume it works somewhere just because it might. This is the original outage's root cause, still fully supported as a deliberate, explicit choice (e.g. for a pooler incident), never reached by accident. |

**Resolution rules, all structural, not conventions:** missing entirely → the one named default,
`pooler_session` (`db.py`'s `_DEFAULT_MODE`, set once, never repeated inline elsewhere). Present but not
one of the three values → `RuntimeError` at resolution time, halting the process — never a warning,
never a silent fallback to the default. **There is no fallback between modes, ever, anywhere in `db.py`**
— `get_connection()`'s `psycopg2.connect()` call has no surrounding `try/except`; a failed connection in
the configured mode raises the real error to the caller, full stop. A pooler outage silently becoming a
direct connection would be an invisible behaviour change and an unmonitored capacity change — the
structural prohibition exists so that can't happen, not just so it's unlikely to.

**Startup, not first-request:** `announce_mode()` resolves + validates + logs the active mode once
(`[db] Postgres connection mode: ...`, stderr — appears in `docker compose logs api`).
`check_connection()` goes further — one real connection, one `SELECT 1`, through the factory — so a
genuinely unreachable database (bad password, blocked egress, a paused Supabase project) is caught at
boot, not on whatever request happens to hit it first. Both are called explicitly from
`backend/app/main.py`'s `lifespan()` (before `warm_up()`) and from `utils/knowledge_cards.py`'s own
import-time block (Streamlit has no lifespan hook of its own) — never automatically inside
`get_connection()` itself, since "at startup" means tied to the process's real startup point, not to
whenever the first query happens to run. `lifespan()` also calls `pg_store.check_persistence_path()`
right after `check_connection()` — `SELECT 1` proves connectivity only, never the actual
tables/trigger/grants the write path depends on; see "Silent Failure Audit" below for what it checks
and why connectivity and write-path health are genuinely separate questions.

**Enforced, not remembered:** `scripts/check_single_db_factory.py` (grep-based, zero dependencies) fails
CI (`.github/workflows/db-factory-check.yml`, runs on every push/PR to `main`) if any `.py` file under
`backend/`, `utils/`, `scripts/`, or the repo root (excluding `db.py` itself and the disposable,
`_`-prefixed one-off scripts already exempted elsewhere in this file) constructs a `psycopg2.connect(...)`
or defines its own `_connect()`. This is the mechanism that would have caught the original incident
before it shipped.

**Environment configuration:** `MERIDIAN_PG_CONNECTION_MODE` is set explicitly in every environment —
local dev (`.env.example`), Docker Compose (`.env` on the VPS, read into the `api` container via its
existing `env_file: .env` — a runtime var, not a `NEXT_PUBLIC_*` build-arg). **Local dev and production
run the same mode (`pooler_session`) by default, deliberately** — divergent defaults would mean testing
locally stops validating production behaviour, which is exactly how the original broken recipe survived
undetected. See `DEPLOY.md`'s own Postgres-connection-mode section for the full per-environment table and
the pooler-incident switch procedure (including why `docker compose up -d api`, not `restart`, is required
to pick up a changed value).

**A general lesson from the same incident, worth restating on its own:** a browser console error
reading "No 'Access-Control-Allow-Origin' header is present" is **not proof CORS is misconfigured.** An
unhandled backend exception produces the identical symptom — Starlette's `ServerErrorMiddleware` sits
*outside* `CORSMiddleware` in the stack, so a 500 generated by an exception nothing caught never passes
back through `CORSMiddleware` and carries no CORS headers at all, indistinguishable from the real thing
in the browser's console. Check the backend's own logs for a traceback before assuming a frontend/CORS
problem.

---

## Conversation Persistence (two independent stores)

| Store | Scope | Driven by | Endpoints |
|---|---|---|---|
| `backend/app/conversations_store.py` (flat `conversation_messages.json`) | Per-**project** | Client — POSTs each settled message after the fact | `GET/POST /projects/{id}/messages` |
| `backend/app/pg_store.py` (Supabase Postgres) | Per-**tenant** | Server — `dual_logging.py`'s `log_completed_query()` calls `persist_query()` automatically after every `/query` stream completes | `GET /conversations`, `GET /conversations/{id}` |

Both stay live — one is not a migration path for the other. Postgres schema: `public.conversations` (`id`, `tenant_id` FK, `title`, `primary_standard`, `project_id` nullable FK → `public.projects` `ON DELETE SET NULL` — Workspace project reconciliation, persistence-only, see that section below, null for every conversation until a real caller sets it — timestamps) and `public.messages` (`id`, `conversation_id` FK ON DELETE CASCADE, `role` CHECK IN `('user','assistant')`, `content`, `payload jsonb` — sources/calculations/route/route_confidence/detected_standards/binding_mode/corpus_watermark/query_id). An AFTER INSERT trigger bumps the parent conversation's `updated_at`. RLS is enabled with no policies — FastAPI reads via the service-role key (bypasses RLS), so this is defense-in-depth only; access control is still `RequestContext`/`corpus_gate`.

`pg_store.persist_query()` always runs inside a `try/except` in `dual_logging.py` — a Postgres failure here must never surface to the client (it runs after streaming has ended). That failure is no longer silent, though — see "Silent Failure Audit" below for what it's logged/counted/surfaced as instead, and why "must not fail the query" and "must not be visible at all" are different requirements. `assert_conversation_owner(conversation_id, tenant_id, user_id)` is called *before* streaming starts in the `/query` handler, so a cross-tenant OR non-owner `conversation_id` fails fast (403/404) rather than after tokens have been sent — its signature and behaviour were extended by "Conversation Ownership and Visibility" below; this line is stale as a description of tenant-only checking, kept only as the pointer into that section.

`GET /conversations`/`GET /conversations/{id}` now have a real frontend consumer — `AppRail.tsx`'s `HistorySection.tsx` (App Shell Consolidation) — this store is no longer write-only in practice; the line above stating otherwise was stale.

`pg_store.py` gets its Postgres connection from `db.py`'s `get_connection()`, same as every other
Postgres-backed module — see "Postgres Connections" above for the full single-connection-factory rule,
the incident that produced it, and the general "a CORS error in the console doesn't prove CORS is
misconfigured" lesson that came out of diagnosing it. `frontend/lib/api.ts`'s `jsonFetch()` logs the
attempted URL, page origin, and response status (or the raw error, if none arrived at all) to the
console on every failure, and warns loudly at module load if the resolved `NEXT_PUBLIC_API_BASE` origin
doesn't match the page's own origin — both specifically so the next occurrence of this failure class,
whatever its real cause, identifies itself immediately instead of requiring the same from-the-wire
diagnosis again. The user-facing message is unaffected either way.

---

## Conversation Ownership and Visibility

Every `public.conversations` row has a real owner and a real visibility. Before this feature, neither
concept existed: every conversation was visible tenant-wide to any member, and
`assert_conversation_owner()` — despite its name — only ever checked `tenant_id`, never who actually
created the row. This closes that gap and adds a `private`/`tenant` visibility choice on top of it.

**Premise correction, found in Phase 0 of this feature, before any code was written.** An earlier,
separately-scoped prompt ("Project-scoped visibility — shared threads by default") assumed conversations
already had an owner concept to build a visibility layer on top of. Phase 0 found the opposite: no
`created_by` column existed anywhere, and every thread was already tenant-wide visible with no write gate
beyond tenant membership. That prompt was superseded by this one, which does three things in order of
dependency: (1) establish ownership (`created_by`), (2) close the open write path that ownership without
enforcement would otherwise leave in place, (3) add the visibility layer on top of a real owner concept.

### Schema — two migrations, in dependency order

**`supabase/migrations/0016_conversations_ownership.sql`** — adds `conversations.created_by uuid NULL
REFERENCES auth.users(id) ON DELETE SET NULL`.

**A real, empirically-proven design correction from the prompt's own original wording.** The prompt's own
draft schema called for a `NOT VALID CHECK` constraint (`created_by IS NOT NULL`, added `NOT VALID` so the
56 pre-existing null-`created_by` rows wouldn't fail validation at ADD-TIME). Before writing the real
migration, this was tested directly against a throwaway Postgres temp table — and found broken: `NOT VALID`
only skips the ADD-time bulk validation scan; the constraint is still re-evaluated against the *new* row
image on **every subsequent UPDATE**, even one that touches an unrelated column. This would have broken
`messages_bump_conversation`'s trigger-driven `updated_at` bump for all 56 legacy rows the moment any of
them received a new message. The fix: a `BEFORE INSERT OR UPDATE` trigger
(`conversations_created_by_guard` / `reject_conversation_created_by_violation()`), which can see both `OLD`
and `NEW` and therefore express the real rule a CHECK constraint structurally cannot:

```sql
IF NEW.created_by IS NULL AND (TG_OP = 'INSERT' OR OLD.created_by IS NOT NULL) THEN
    RAISE EXCEPTION 'conversations.created_by is required for a new conversation and can never be
        unset from an existing owner ...';
END IF;
```

Reading this precisely: a `created_by IS NULL` row is a **legacy, grandfathered value that may itself
continue to be updated on unrelated columns** — but it is never a *target* state for a write. A new
conversation must always be created with a real owner (`INSERT ... created_by IS NULL` always rejected);
an existing owner may never be unset (`UPDATE` from non-null to null always rejected); an *existing*
null-`created_by` row may be updated on other columns freely (`TG_OP = 'UPDATE'` with `OLD.created_by IS
NULL` and `NEW.created_by` still `NULL` never fires the guard). Proven live against the real table, not a
temp table: an `INSERT` with `created_by=NULL` raises; an `UPDATE` unsetting a real owner raises; an
`UPDATE` to an unrelated column on a real pre-existing null-`created_by` row succeeds unchanged. This is a
genuine, reported deviation from the prompt's own literal instruction — the stated intent ("structural
guarantee for new rows, permissive for legacy null rows") is what was built; the specific mechanism named
in the prompt could not deliver it.

Attribution for the 56 pre-existing rows was investigated and found impossible, not skipped: `utils/
query_logger.py`'s `QueryRecord` carries no `conversation_id` field at all (confirmed via grep, zero
matches), so there is no join key back to a real user for any historical row. Every pre-existing row's
`created_by` stayed `NULL` — this is the grandfathered state the trigger's second branch exists for.

**`supabase/migrations/0017_conversations_visibility.sql`** — adds `conversations.visibility text NOT
NULL CHECK (visibility IN ('private', 'tenant'))`, deliberately with **no DB-level `DEFAULT`** — every
insert site must set it explicitly, matching this codebase's "no silent fallback" posture; a future
insert site that forgets to pass it gets a loud `NOT NULL` violation, never a silently-defaulted value.
**All 56 existing rows were backfilled to `'tenant'`, not `'private'`** — this preserves their actual
current behaviour (already tenant-wide visible, and ownerless, so there is no real "owner" for whom
`'private'` could even mean anything) rather than retroactively hiding real historical conversations from
the whole tenant as a side effect of adding a column.

First real per-row RLS policies on `conversations`/`messages` (`conversations_visibility_select`,
`conversations_owner_insert`, `conversations_owner_update`, `messages_visibility_select`,
`messages_owner_insert` — the message policies reach the parent conversation via an `EXISTS` subquery,
same as `public.messages` has no `tenant_id` of its own by design, see "Conversation Persistence" above).
**Same caveat as every other RLS policy in this codebase**: FastAPI's service-role connection (`db.py`)
bypasses these entirely — they are real and DB-enforced, but defense-in-depth against a future direct-
Postgres-as-authenticated-user path, not what actually gates today's requests. That gating is
`pg_store.py`'s own application-layer SQL, below.

### The corrected rule set (this is the actual behavioural contract, not just the schema)

- A new conversation attached to a project (`project_id` set) is `visibility='tenant'`; one created
  without a project is `visibility='private'`. Computed **server-side, inside `persist_query()` itself**,
  from `project_id` alone — never accepted as a parameter, never taken from the client, no code path can
  call this function with an explicit visibility override.
- **Only the owner changes visibility.** Attaching a private thread to a project does **not** change its
  visibility — `set_conversation_visibility()` takes no `project_id` parameter at all, by design, so the
  two actions can never be conflated.
- **Tenant-visible threads are read-only to non-owners.** Being listable/readable never implies writable —
  proven as two structurally distinct properties in `tests/test_conversation_ownership_visibility.py`
  (`test_tenant_visible_readable_by_non_owner` passing while `test_tenant_visible_write_still_denied_for_
  non_owner` also passes, on the same row).
- **A `created_by IS NULL` conversation is tenant-owned**: any tenant member may read and write it, per
  the grandfather clause above — this decays naturally as legacy rows age out or (if a future feature ever
  allows it) get claimed; nothing purges or migrates them proactively as part of this feature.

### `pg_store.py` — the real gate, since RLS is bypassed

`assert_conversation_owner(conversation_id, tenant_id, user_id)` — **a genuinely renamed-by-behaviour
function**: from Prompt 33 through this feature's own Phase 2, it checked tenant membership only, despite
its name always having claimed to check ownership. As of this feature's Phase 3, it does what its name
says: raises `ConversationNotFoundError` (no such row), or `ConversationAccessError` for either a
cross-tenant row *or* a same-tenant row owned by a different, real user. A `created_by IS NULL` row never
raises for any same-tenant caller. **Confirmed via a full caller audit before changing this**: `routers/
query.py`'s `POST /query` handler is the only real call site in the whole codebase — this was the "close
an open write path" half of the feature, a deliberate, flagged behaviour change on an already-live
endpoint, not a new one.

`list_conversations(tenant_id, user_id, limit, offset)` / `list_conversations_by_project(tenant_id,
project_id, user_id)` / `get_conversation_with_messages(conversation_id, tenant_id, user_id)` — all three
now take `user_id` and apply the identical three-way filter the RLS policy above expresses declaratively:
`created_by = user_id OR created_by IS NULL OR visibility = 'tenant'`. **`get_conversation_with_messages()`
closes a second, distinct open read path** found while extending it for this feature: before this change,
`GET /conversations/{id}` scoped by `tenant_id` alone, so any tenant member could read the full message
content of *any* conversation in the tenant regardless of visibility, the moment `visibility` existed as a
concept at all — "tenant-visible threads are read-only to non-owners" presupposes non-owners can read
*tenant-visible* ones, not that everyone can read everything. A row invisible to `user_id` returns `None`
here, indistinguishable from a genuinely missing row — same "don't leak UUID existence" posture the
original cross-tenant-only version already had, just now extended to the visibility axis too.

Every row returned by these three functions also carries `is_owner` (bool — mirrors
`assert_conversation_owner()`'s exact permission rule: `True` for the real owner or a grandfathered
null-`created_by` row), `author_display_name`, and `author_initials` — see `_attach_author_info()` below.

`set_conversation_visibility(conversation_id, tenant_id, user_id, visibility)` — owner-only, reusing
`assert_conversation_owner()`'s exact rule rather than re-deriving it (so the write gate and the
visibility gate can never independently drift apart). `visibility` must be exactly `'private'` or
`'tenant'`; anything else raises `ValueError` before any connection is even opened.

### Author attribution — `profile_store.compute_initials()` / `get_display_names()`

A JWT only carries the *requesting* user's own claims — showing who authored someone *else's* tenant-
visible thread needs a way to look up an arbitrary other user's display name. `backend/app/routers/me.py`
already had `_compute_initials()`/`_extract_display_name()` for the caller's own avatar (reading the
caller's own JWT `user_metadata` claim); this feature generalised the initials half into
`profile_store.compute_initials()` (moved, not duplicated — `me.py` now imports the shared function) and
added `profile_store.get_display_names(user_ids: list[str]) -> dict[str, str | None]`, which reads
`auth.users.raw_user_meta_data` directly via Postgres for arbitrary user ids — the same underlying column a
JWT's `user_metadata` claim is generated from, just reachable for someone who isn't the current caller.
Checks both `"full_name"` and `"name"` keys, same as `_extract_display_name()`; returns `None` (never a
fabricated fallback) for any user id with no matching key, no `auth.users` row, or an empty input list.
**Confirmed live**: every real user in this environment today has `raw_user_meta_data = {"email_verified":
true}` only — no `full_name`/`name` set for anyone — so `author_display_name`/`author_initials` correctly
render as unattributed for all real data right now; this is the honest degrade the feature's own rule
requires ("threads with no recorded author display as unattributed, never invented"), not a bug.

`pg_store._attach_author_info(rows, user_id)` batches one `get_display_names()` call per distinct
`created_by` in a result set (never one call per row) and computes `is_owner`/`author_display_name`/
`author_initials` for every row returned by the three read functions above.

### A real bug found and fixed at boot, the moment this feature's own migrations landed

`pg_store.check_persistence_path()` (Silent Failure Audit's boot-time write-path proof, see below) runs
the exact `INSERT` shape `persist_query()` uses, inside a rollback-only transaction, to prove the write
path is genuinely usable before the app finishes starting. Its own `INSERT INTO conversations` predated
`created_by`/`visibility` and never supplied either — the first real restart after 0016/0017 landed, this
correctly (and loudly) failed application startup: `conversations_created_by_guard` rejected the
two-column probe insert exactly as designed, since `created_by IS NULL` on `INSERT` is never a valid
target state. Fixed by reproducing `persist_query()`'s real CREATE-path shape exactly — resolving a real
`user_id` from `public.app_users` for the same tenant the probe already selects, and inserting with
`project_id=NULL, created_by=<that user>, visibility='private'` (matching `persist_query()`'s own "no
project_id → private" rule). If the chosen tenant genuinely has no `app_users` member (a fresh-install
edge case, same posture as the existing "no tenants at all" skip), this logs and returns rather than
raising — not a broken persistence path, nothing to exercise yet. Verified live, both the failure (before
the fix, a real restart) and the fix (after it, `[pg_store] persistence path check passed` at boot,
confirmed via a full uvicorn restart, not just a standalone function call).

### API and frontend

`backend/app/routers/conversations_pg.py`'s `ConversationSummary` gained `project_id`, `created_by`,
`visibility`, `is_owner`, `author_display_name`, `author_initials` (the first four were already read by
`pg_store.list_conversations()` before this feature but silently dropped by the old, narrower Pydantic
response model — this closes that too). New `PATCH /conversations/{id}/visibility` (owner-only, 403 for
anyone else, 422 for an invalid `visibility` literal). `backend/app/routers/projects.py`'s `GET
/projects/{id}/conversations` now threads `ctx.user_id` through — every project-attached conversation is
`visibility='tenant'` by construction, so this endpoint's listing itself is unfiltered by ownership; only
`is_owner`/author fields are newly resolved per row.

`frontend/components/HistorySection.tsx` / `frontend/components/workspace/ProjectHistoryPanel.tsx` — a
small lock glyph on a private row (which, by construction, only ever appears in the *viewer's own* list,
since no one else can see a private thread) and, for a tenant-visible row the viewer doesn't own, "by
{author}" text (display name, falling back to initials, falling back to "unattributed" — never a
fabricated name).

`frontend/components/Chat.tsx` — a per-conversation visibility indicator + owner-only toggle ("Make
visible to firm" / "Make private"), rendered once a conversation actually exists (`conversationId` set);
best-effort on failure (leaves the prior state displayed rather than optimistically claiming success). A
non-owner viewing a tenant-visible thread sees the same indicator with no toggle, and the entire composer
`<form>` is replaced by a `role="status"` read-only notice naming the owner — not a disabled form, since a
disabled composer invites "why can't I type here" in a way a plain notice doesn't (same reasoning as this
codebase's other `role="status"`-not-`"alert"` persistent-content-state conventions).

**A genuine premise gap, found and reported rather than built around**: the prompt's own "new-conversation
flow: when a project is selected, show 'Visible to your firm' with a toggle to make it private" could not
be built as specified — `Chat.tsx` has no project selector at all today, and `project_id` is never sent to
`POST /query` from any frontend surface (confirmed via grep) — this matches the pre-existing, independently
documented fact under "Workspace Project Reconciliation" above ("no caller passes a real `project_id` to
`POST /query` yet ... a deliberately separate, not-yet-scoped decision"). The owner-only visibility toggle
on an *existing* conversation (above) covers the same underlying capability without a project-selection UI
that doesn't exist yet; wiring a real project picker into the composer remains that separate, still-needed
piece of work.

### Tests — real Postgres, not RLS, and why

`tests/test_conversation_ownership_visibility.py` is the **first `tests/` module in this codebase with a
real Postgres dependency** — every other permanent test module here (`test_models.py`, `test_no_literal_
models.py`, `test_firm_trust_tier_corpus_gate.py`, `test_project_id_inertness.py`, `test_document_intake_
source_type.py`) is DB-free by design (pure logic or source-scan). Ownership/visibility is fundamentally
row-level runtime behaviour — no source-scan or pure-function check can prove it. Its live test class
(`LiveConversationOwnershipVisibilityTests`) is `unittest.skipUnless`-gated on a successful real connection
+ a real `public.app_users` row at import time, so a checkout without `.env`/Supabase access still runs
`python -m unittest discover -s tests` cleanly — it skips this file's live cases rather than failing them.
**Deliberately exercises `pg_store.py`'s own functions directly, never RLS** — per this feature's own
explicit instruction: RLS is bypassed entirely by the service-role connection every one of these functions
already uses, so an RLS-only suite would pass while proving nothing about the actual live request path (a
real, separate, disposable RLS proof — `supabase-py`, anon key, a genuine authenticated session — already
exists per this codebase's established convention, see `_conversation_ownership_phase2_apply.py`/
`_firm_trust_tier_rls_live_check.py`). Covers: cross-tenant read/write/listing denial, same-tenant private
read/write/visibility-change denial for a non-owner, the same three allowed for the real owner, tenant-
visible read-allowed-but-write-still-denied for a non-owner (proving the two are independent, not that one
implies the other), a real owner flipping visibility both directions, a real project-attached conversation
defaulting to `'tenant'`, and — using a genuine pre-existing grandfathered row, read-only, never mutated —
that a `created_by IS NULL` conversation is readable/writable by an arbitrary same-tenant member. Every
conversation this suite creates is deleted in its own `tearDown`; the grandfathered-row cases are the only
ones that touch real historical data, and only ever via reads.

**Golden-set eval deliberately not run for this feature** — same established deferral convention as
Workspace Project Reconciliation/Document Intake above: zero files in `agent/`/`rag/`/`services/`/
`calculators/` changed for this feature (confirmed via `git status`), so there is nothing a live,
paid pipeline run could regress-test that isn't already covered by the structural/live-DB evidence above.
Flagged here, not silently skipped, for whoever next has budget for a full paid run.

---

## Silent Failure Audit — Write-Path Failure Visibility

**The incident this closes.** The connection-factory outage documented above (`pg_store.py` keeping a
stale connection recipe) took out both the read path and the write path at the same time. Only the read
path said so — `GET /conversations` threw and surfaced a visible 500. The write path's own `try/except`
in `dual_logging.py` caught the identical failure and printed it to stderr: not leveled, not counted, not
surfaced to the user. Queries silently stopped saving for an unknown window until the read-path symptom
got reported separately and the two were connected by re-deriving the affected window empirically
(cross-referencing `logs/query_log.jsonl` against live Postgres via `payload->>'query_id'`, not from git
history — there was only ever one commit for `pg_store.py`, already broken).

**The rule: the `try/except` on a write path stays. The silence goes.** A caught exception that
persists/logs data must never be swallowed to a bare `print()`/`pass` — it must route through
`persistence_failures.record_persistence_failure(operation, exc, **context)` (repo root, alongside
`db.py` and for the same reason — imported bare by both `backend/app/*.py` and `utils/*.py`, which has
no dependency on `backend/`). It logs at real `ERROR` level via Python's stdlib `logging` module — a
deliberate, narrowly scoped departure from this codebase's otherwise-universal `print(..., file=sys.stderr)`
convention, introduced only for this mechanism, not applied retroactively to pre-existing print
statements elsewhere — and increments a per-operation counter (`_failure_counts`, a module-level dict
behind a `threading.Lock()`) so a single blip is distinguishable from a sustained outage without reading
logs line by line. `GET /health`'s `persistence_failures` field exposes the live counts
(`get_persistence_failure_counts()`) — absent key = that operation has never failed since process
startup; counts reset on restart, deliberately (this answers "is this happening right now," not "what's
the all-time total").

**"Must not fail the user's request" and "must not be visible" are different requirements — only the
first one holds, and conflating them is the exact mistake that shipped.** The answer already streamed;
a persistence failure must never turn into an error response — the try/except's presence is correct, not
the defect. But the user must still be able to tell, quietly, that this specific turn wasn't saved. Every
write-path swallow Phase 0 of this audit surfaced got the same treatment, not just `persist_query()`:

| Site | Was | Now |
|---|---|---|
| `utils/query_logger.py` (`log_query`, `log_calc_extract`, `log_calc_execute`, `log_citation_click`) | `print(..., file=sys.stderr)` | `record_persistence_failure("query_logger.<fn>", exc, query_id=...)` |
| `backend/app/dual_logging.py` (`pg_store.persist_query()`) | `print(..., file=sys.stderr)` | `record_persistence_failure("pg_store.persist_query", exc, query_id=..., tenant_id=..., conversation_id=...)` |
| `backend/app/denial_logging.py` (`log_denial`) | bare `except Exception: pass` — completely silent | `record_persistence_failure("denial_logging.log_denial", exc, reason=..., user_id=..., tenant_id=...)` |
| `frontend/components/workspace/WorkspaceConversation.tsx`'s `persist()` (`POST /projects/{id}/messages`) | `.catch(() => {})` — completely silent | sets `historyNotSaved` on the message so the render below can surface it |

**A second, previously-undiscovered defect was found and fixed in the same pass, not named by the
original audit but the exact mirror-image of its concern**: `dual_logging.py`'s call to
`usage_logger.log_query_response()` had *no* `try/except` at all — the opposite problem, not swallowed
but unguarded, so a `sessions.jsonl` write hiccup (a background logging concern) would propagate up
through `log_completed_query()` and get caught by `routers/query.py`'s outer `except Exception` guard,
mis-surfacing as a full SSE `"error"` event to a user who already had their complete, correct answer.
Fixed by giving it its own `try/except` routed through `record_persistence_failure()`, same as every
other site — `log_completed_query()`'s return type is now honestly `tuple[str | None, str | None]`;
`log_id` was previously documented as "always a non-empty string," which was true only because this
exact failure mode hadn't been considered.

**The user-visible signal.** `"done"` SSE event's `conversation_id` (already nullable, pre-existing —
see "Conversation Persistence" above) and `log_id` (newly nullable) are the two failure signals; both
flow through untouched (`null` serializes correctly, no frontend logic change needed for the JSON shape
itself). `Chat.tsx` renders a `role="status"` (never `role="alert"` — that's reserved for stream
failures, see "Standards Specialist Theming") notice — "Not saved to conversation history — this answer
is still complete and correct" — when `done.conversation_id === null`.

**`WorkspaceConversation.tsx` deliberately does NOT reuse that same check.** Its actual saved history is
`conversations_store.py`'s project-scoped store (`POST /projects/{id}/messages`, client-driven,
completely independent of `pg_store`) — `done.conversation_id` is pg_store's tenant-scoped store, which
this surface has never had a frontend consumer for (see "Conversation Persistence"). Reusing Chat.tsx's
check here would have been actively misleading: a pg_store failure says nothing about whether
Workspace's real save succeeded. While wiring this, a second, previously-undiscovered silent swallow was
found in `WorkspaceConversation.tsx`'s own `persist()` — its `.catch(() => {})` matched the exact pattern
this whole audit exists to close, just in the frontend. Fixed the same way: still swallowed (a failed
history save must not break the live conversation), no longer invisible — sets `historyNotSaved` on the
message, rendered as "Not saved to project history — this answer is still complete and correct," keyed
off the write path that's actually relevant to this surface.

**Recovering what was already lost.** `_silent_failure_audit_phase2_reconcile.py` (repo root, disposable,
same one-off-script convention as `_knowledge_hub_phase2_migrate_data.py` — dry-run by default,
`--execute` required to write) backfilled every `logs/query_log.jsonl` entry with a real `tenant_id` and
no error that had no matching Postgres row (`payload->>'query_id'` cross-reference) — 24 records across
two tenants, recovered 24/24. It does **not** reconstruct `sources`/`calculations`/`detected_standards` —
`query_log.jsonl` never captured that data outside Postgres, and every reconciled payload says so
explicitly (`"reconciled": true` + a `reconciliation_note` field) rather than defaulting those to `[]`
and letting a future reader mistake "unknown" for "genuinely had none." Conversation grouping is also
unrecoverable (`QueryRecord` carries no conversation/session linkage) — every reconciled query became its
own standalone single-turn conversation. Idempotent: safe to re-run, verified live (0 reconcilable on a
second dry-run immediately after execution, and again after Phase 3's own testing).

**Boot-time detection of the write path itself, not just connectivity.** `db.py`'s `check_connection()`
(above) proves a connection can be opened and a trivial query run — it never touches the tables the write
path actually depends on. `pg_store.check_persistence_path()`, called from `backend/app/main.py`'s
`lifespan()` right after `check_connection()`, runs the exact `INSERT` shape `persist_query()` uses
(`conversations` → `messages` ×2, exercising the `messages_bump_conversation` trigger for real) against a
real tenant pulled from `public.tenants`, inside a rollback-only transaction — proves table shapes,
`INSERT` grants, and the trigger are all intact, then leaves zero trace. A genuinely broken write path
(missing table, broken trigger, insufficient grant, schema drift) now halts the app at boot, same as a
broken connection already does, instead of failing silently on every completed query afterward. If
`public.tenants` has zero rows (a genuinely fresh install with nothing to test against), it logs and
returns rather than raising — that's not a broken persistence path, there's nothing to exercise yet.
Verified live via `_silent_failure_audit_phase4_verify.py` (repo root, disposable): a forced write-path
failure raises uncaught through `check_persistence_path()` while still closing/rolling back the
connection; the zero-tenant-rows branch returns cleanly without attempting a write.

---

## PDF Source Viewer

Clicking a citation `[Standard Cl. X.Y.Z]` in the Workspace conversation opens a right-side split panel showing the source PDF page as a PNG, with a highlight marker at the cited clause's position. Resizable, zoomable, and expandable — see "PDF Viewer Controls" below for the mechanics; this section covers the base fetch/positioning pipeline those controls sit on top of.

- `GET /documents/page?document_id=<id>&page=<n>` (`backend/app/routers/documents.py`) — entitlement-gated PNG server, same `get_request_context()` chain as `/query`. Slices one page via PyMuPDF (`fitz`) at a fixed `_RENDER_SCALE = 2.0` (144 DPI effective — see "PDF Viewer Controls" for why this is a real ceiling on zoom, not just a rendering detail). Applies a diagonal "UNVERIFIED CORPUS" watermark (`fitz.TextWriter + morph=(pivot, fitz.Matrix(45))` — `page.insert_text(rotate=45)` raises `ValueError`, only multiples of 90 are accepted) when `ctx.corpus_watermark` is True. Always `Cache-Control: no-store`. `_build_doc_file_map()` discovers files by scanning `documents/**/*.pdf` and reading `parser.document_id` — no hardcoded filenames.
- `frontend/lib/citations.ts` — `parseCitationText()` splits a citation into `standard`/`clause_id`; `resolveCitation(citationText, sources)` looks up the matching `SourceItem` and returns `ok: true` with a `HighlightRegion`, or `ok: false` with reason `"not_in_sources"` or `"no_position"`.
- `frontend/components/workspace/PdfViewerPanel.tsx` — fetches the page PNG as a blob URL (no pdfjs). Overlay geometry is computed in **pixels** from `bbox × rendered image size`, not CSS percentages (`height: auto` containers make % unreliable) — rendered size is now `naturalSize × effectiveZoom` (derived, see "PDF Viewer Controls"), not a separately-measured value. `useLayoutEffect` scrolls to the clause anchor once per `(documentId, page)`, guarded so a later zoom change never re-triggers it.
- Hosted inside `frontend/components/workspace/ResizablePdfPane.tsx` (Chat.tsx's citation-click split view, and `RightPanelTabs.tsx`'s "Clause" tab in Workspace) or `frontend/components/calcChains/CalcStepClauseViewer.tsx`'s own fixed slide-over (calc-chain clause lookups) — three consumers of the same `PdfViewerPanel`, never three copies of it.
- `POST /citation-click` (`backend/app/routers/citation_events.py`) — fire-and-forget telemetry per citation click, appended to `logs/query_log.jsonl` via `log_citation_click()`. Always returns `200 {ok: true}` — must never interrupt the click UX.

**Two hard invariants — never collapse or bypass:**
1. **Positioning comes from the structured `sources` SSE payload only** (`ParsedChunk.bbox` → `context_nodes` → `_build_sources_payload()` → `SourceItem.bbox` → `resolveCitation()`). Never parse the inline `[Standard Cl. X.Y.Z]` text for coordinates — it's LLM-generated and carries no positional data.
2. **`not_in_sources` and `no_position` are distinct unavailable states, never collapsed.** `not_in_sources` → amber notice, no panel. `no_position` (`SourceItem` found, `bbox=null`) → panel opens to `page_number`, marker omitted, sky-blue notice. A generic merged "can't show source" message is prohibited.

---

## PDF Viewer Controls (resize, zoom, expand)

**Rendering approach, and why zoom is achievable at all.** The viewer is not an iframe, PDF.js, or `react-pdf` — it's a server-rendered PNG (`GET /documents/page`) shown as a plain `<img>`. There's no cross-origin viewer chrome to fight, so CSS-driven zoom on that `<img>` is legitimate here, unlike the "fake zoom on an iframe" trap a native-viewer embed would have meant (scaling the viewport, not the document, producing a blurry, mis-scrolled result). **The one real constraint this DOES introduce**: the backend always renders at one fixed scale (`_RENDER_SCALE = 2.0`, 144 DPI). Zoom is a pure CSS multiplier against the image's own `naturalWidth`/`naturalHeight` — 1.0 = that native raster. Past roughly 150–175%, the image visibly softens: there is no extra source detail beyond the fixed render scale to zoom into. This was a deliberate choice over re-rendering the page server-side at a higher scale per zoom level (more accurate at high zoom, but a network round-trip per zoom-level crossing and a new backend parameter) — flagged as a known follow-on if real usage shows 175% isn't sharp enough, not built speculatively.

**Resize** (`ResizablePdfPane.tsx`) — one shared wrapper backing all split-view hosts (previously `Chat.tsx` and `RightPanelTabs.tsx` each hardcoded an identical `lg:w-[440px]` `<aside>` independently). `role="separator" aria-orientation="vertical"`, focusable, draggable (pointer events, `touch-none` so touchscreens don't fight the browser's own scroll gesture) and keyboard-adjustable (`ArrowLeft`/`ArrowRight` ±24px, `Home`/`End` to the bounds). Width clamps to `[320px, min(720px, containerWidth − 360px)]` — the second term of the max is a live measurement of the split-row's own width at drag-start, so the answer column can never be squeezed to uselessness on a narrower viewport just because the pane's own static max would otherwise allow it. Persists via `localStorage` (`meridian.pdfPane.width`), the same direct-namespaced-key convention as `meridian.rail.pinned`/`meridian-theme` — no new storage abstraction introduced for this alone. Hydrated post-mount in a `useEffect` (not a lazy initializer) to avoid an SSR/hydration mismatch, the same pattern `AppRail.tsx`'s own pinned-state hydration already uses — and, like that one, this trips the `react-hooks/set-state-in-effect` lint rule; accepted for the same structural reason (localStorage genuinely doesn't exist during SSR), not silently left unexplained.

**Only interactive at `lg:` and up** — below that breakpoint the pane stacks below the answer column (no side-by-side boundary to drag). `lg:h-screen` on the pane itself, independent of whatever the surrounding row/page does for its own height — this is what makes "fit page" well-defined (a real, stable, measurable bound to fit against) instead of circular (a container whose height is derived from the very image trying to fit it). This is a *narrower, different* mechanism from the height-chain contract documented under "App Shell Consolidation" above — that one is about the shared shell's own dead-space bug (scoped to Workspace); this one gives a specific leaf component its own independent viewport-locked height without touching the surrounding page's layout model at all. The one place this needed a companion change: `Chat.tsx`'s own chat-content column gets `lg:self-start`, opting it out of the split row's default `align-items: stretch` — without that, the row's height (now driven by the pane's `h-screen`) would stretch the chat column to match too, silently changing that page's existing auto-height/document-scroll behaviour as a side effect of adding zoom. `WorkspaceConversation.tsx`'s own chat column does **not** get this treatment — it's already meant to stretch, per the height-chain contract's own Workspace fix.

**Zoom** (`PdfViewerPanel.tsx`) — discrete steps `[50, 67, 75, 90, 100, 110, 125, 150, 175, 200]%`, not a fixed increment, so stepping "in" from an odd fit-derived percentage lands on a round number. `zoomMode` is `"fit-width"` (default) / `"fit-page"` / `"custom"`; the first two are **derived every render** from live `naturalSize`/`containerSize` measurements, never frozen into a stored number, so resizing the pane while fit-width is active recomputes it automatically — resize and zoom are independent, and resizing never silently resets zoom. Zoom resets to fit-width only when `documentId` changes (a genuinely new document); a `page`/`bbox` change within the same document (another citation in the same standard) keeps whatever zoom the reader already set — implemented as a render-time prop comparison (`RightPanelTabs.tsx`'s own tab-auto-activation pattern), not a `useEffect`, so it doesn't add a new `set-state-in-effect` instance for a case React's own docs treat as the canonical "don't use an effect for this" example.

Zoom-in/out/reset are keyboard shortcuts (`+`/`-`/`0`) attached to the viewer's own root element, so they only fire when focus is somewhere inside the viewer (React's bubbling), never a global `window` listener — they can never hijack the browser's own zoom shortcuts elsewhere on the page. `Ctrl`/`Cmd`+scroll zooms too, via a **native** (non-React-synthetic) `wheel` listener registered `{ passive: false }` specifically so `preventDefault()` reliably blocks the browser's own zoom gesture — a React `onWheel` handler's passive behaviour isn't guaranteed the same way. Un-modified scroll is never intercepted. **Zoom anchors on the viewport centre for button/keyboard zoom, or the cursor for scroll-zoom** — never the document origin: before applying a new zoom, the current document-space position under the anchor point is computed from `scrollLeft`/`scrollTop` and the old zoom; after the size updates, `scrollLeft`/`scrollTop` are recomputed so that same document position lands back under the same anchor point, in a `useLayoutEffect` keyed on the new effective zoom (runs after the DOM update, before paint — no visible jump).

**Expand** (`PdfViewerPanel.tsx`) — self-contained: `expanded` is local state, so toggling it swaps only the outer wrapper (inline pane vs. `fixed inset-0 z-50` overlay) while the exact same inner element tree (header, toolbar, scroll body, image, overlay marker) is reused by React's normal reconciliation — scroll position, zoom, and the already-fetched image all survive the transition for free, nothing is handed off or re-fetched. `role="dialog" aria-modal="true"`, a real focus trap (Tab/Shift+Tab cycling, `keydown` listener registered in the capture phase), `Escape` closes and restores focus to whatever triggered expand. This is the first genuinely multi-control modal in this codebase — `TermsGate.tsx`'s own dialog has exactly one focusable element and never needed a trap; do not assume one exists elsewhere just because this one does. The answer being verified stays reachable via Escape (one keystroke back to the split view where it's visible alongside the pane) rather than needing to be shown simultaneously inside the expanded overlay itself.

**Licensing posture — checked, not changed.** No iframe/native PDF viewer chrome exists anywhere in this pipeline, so there's no default browser download/print/"open in new tab" button to worry about (the concern a native-viewer embed would raise). The one residual, pre-existing, unrelated-to-this-feature affordance: it's a plain `<img>`, so a user can still right-click → "Save image as" on the currently-visible page. Not touched — reported per this feature's own Phase 0 instruction, not fixed here.

---

## Eval Bbox Coverage Guard

`scripts/run_evals.py` asserts that `context_nodes` for a fixed set of guarded golden-set cases carry the correct bbox state (non-null for text clause anchors, null for table chunk anchors) — an exit-code-1 invariant, not a one-time observation.

`_BBOX_GUARDS` maps `case_id → (document_id, clause_id, expect_non_null)`. `check_bbox_guard()` checks the matching node in `context_nodes` (not `retrieved_chunks` — `context_nodes` is the final post-rerank/post-table-injection set the LLM actually saw). Fires only when the node IS present (absence is caught by the existing `retrieval_hit` check). Bbox validity: 4-tuple, all values in [0,1], x0<x1, top<bottom. Only `baseline_pass` cases contribute to `exit_code=1`, same convention as `route_guard`.

| Case | `(document_id, clause_id)` | Parser | Expected |
|------|---------------------------|--------|----------|
| B2 | `("AS 1668.2-2012", "3.3.2.2")` | AS16682Parser | non-null |
| B3 | `("AS/NZS 3500.1:2021", "3.3.2")` | AS35001Parser | non-null |
| B4 | `("AS/NZS 3500.4:2021", "1.11.2")` | AS35004Parser | non-null |
| V2-1 | `("NCC 2022 Volume Two", "H3D6")` | NCCVol2Parser | non-null |
| B5 | `("NCC 2022 Volume One", "QLD::G1P2")` | NCCVol1Parser (state schedule) | non-null |
| B8 | `("AS/NZS 3500.2:2021", "6.6.1")` | AS35002Parser | **null** (Table 6.6.1) |

B7 (AIRAH) and B1 are excluded — see `scripts/run_evals.py` for why.

**Do NOT modify parsers, the indexer, or the emit path in response to a guard failure.** A failure means the parser stopped emitting bbox for a clause it previously covered — investigate and fix the parser. Do not adjust the guard to match degraded output.

---

**Calculator extraction service (no prompt number found in source — `services/calc_extraction.py`
has no dated docstring).** A second, parallel path to `ALL_CALC_TOOLS` (`agent/tools.py`) for
turning a natural-language turn into calculator inputs. The two paths solve different problems —
do not conflate them:

| Path | Trigger | Who decides to call it | Executes? |
|---|---|---|---|
| `ALL_CALC_TOOLS` (`agent/tools.py`) | ReActAgent mid-reasoning, standard/detailed `agent` route | The agent, as one tool call among several | Yes — the tool call *is* the calculation |
| `services/calc_extraction.py` `extract()` | `query_logic.py` classifies the turn as route `calc_imperative` | A single `claude-haiku-4-5-20251001` call, structured tool-schema output | **No — extraction and execution are separate steps** |

`extract(turn_text, recent_history, binding) -> ExtractionResult` is read-only by design (see the
module's own invariants): it never computes a result, never performs unit conversion itself (that's
`calculators/units.py`'s `convert()`, applied server-side after extraction), and never
auto-executes a calculator. Every extracted field carries `needs_confirmation=True` regardless of
source, and missing required inputs are reported as missing rather than defaulted. `query_logic.py`
emits the result as a `calc_extraction` SSE event; `frontend/components/workspace/ExtractionCard.tsx`
renders it with an explicit confirm/edit step before anything is executed.

`calculators/registry.py` (`CalculatorSpec`, `ParamSpec`, `available_specs(binding)`) is a
self-describing schema layer wrapping the same nine calculator functions already in the "Calculator
Standards Mapping" table below — it does not add new calculators, only tool-call metadata
(units, allowed values, min/max) and entitlement gating via `CorpusBinding`.

**Known bug — route shadowing on `POST /calculators/execute`.** `backend/app/routers/calc_extraction.py`
defines its own `POST /calculators/execute` (expects `{calculator_id, confirmed_inputs, query_id}`),
but `backend/app/routers/calculators.py` already defines `POST /calculators/execute` too (expects
`{calculator_id, inputs}`) and is registered first in `main.py`. FastAPI matches routes in
registration order, so `calculators.py`'s handler always wins — `calc_extraction.py`'s `/execute` is
currently unreachable. The frontend's `executeCalculator()` (`lib/api.ts`) posts the
`calculators.py`-shaped body, so this hasn't caused a visible failure, but the two handlers are not
interchangeable (only one carries `query_id`-linked provenance back to the extraction). Fix before
building anything that depends on `calc_extraction.py`'s `/execute` actually running — either mount
it under a distinct path or remove the duplicate route from `calculators.py`.

`POST /calculators/extract` has no route collision, but also currently has no frontend caller — the
Workspace UI gets extraction results via the `/query` SSE stream (`calc_extraction` event), not this
endpoint directly. It's exercised today only by `evals/run_calc_extraction.py`, which calls
`services.calc_extraction.extract()` in-process (bypassing HTTP entirely), and `evals/calc_extraction.jsonl`
(the golden set for this path — separate from `evals/golden_set.jsonl`, which regression-tests
retrieval/routing, not NL-to-params extraction).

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

**Per-query instrumentation & logging** — `agent/orchestrator.py` keeps a module-level `_current_instrumentation` dict for the single in-flight query (`reset_query_instrumentation(model)` / `get_query_instrumentation()`), collecting `retrieved_chunks`, `context_nodes` (Prompt 29 — the exact final chunk set the LLM context was built from, vs. `retrieved_chunks`' raw retrieval hits), `calculations` (Prompt 29 — one entry per calc tool call: `{tool_name, inputs, result}`), `tool_calls`, `agent_iterations`, `timings_ms` (retrieval/agent_loop/synthesis), and `token_counts` (input/output/cache_read/cache_write, extracted from `message_delta` SSE events via `_accumulate_token_usage()`). `_record_retrieval()` / `_record_context_nodes()` / `_record_calculation()` / `_record_tool_call()` populate it from `run_query()`, `agent/direct_retriever.py` (`answer_fast_path()`/`answer_multi_doc()`), and `agent/tools.py`'s calc adapters — the direct-retriever paths call `reset_query_instrumentation()` themselves since they bypass `run_query()`. After each query, `pages/01_Standards_Specialist.py` (Streamlit) or `backend/app/query_logic.py` (FastAPI) builds a `QueryRecord` (`utils/query_logger.py`) — including `route`/`route_confidence`/`route_reason` from the `RouteDecision` — and appends it to `logs/query_log.jsonl` via `log_query()`; logging failures go to stderr only and never break the response. `scripts/routing_report.py` and `scripts/timing_report.py` summarise this log (route distribution, fast-path escalation rate, latency percentiles, per-stage timings, cache hit rate).

**`/query` SSE event types** (`backend/app/query_logic.py` `process_query()`, formatted by `backend/app/sse.py`): `meta` (route/confidence/reason/detected_standards/is_calculation_request, emitted once up front), `token` (one per streamed response chunk), `correction` (ReAct self-correction — see below), `sources` and `calculation` (Prompt 29 — emitted once, after generation completes, built from `context_nodes`/`calculations` instrumentation), `error`, and `done` (always last — query_id/route/elapsed_ms/first_token_ms/error). `frontend/lib/sse.ts` parses these; `frontend/lib/types.ts` mirrors their payload shapes.

**ReAct response extraction** — `extract_final_answer()` in `pages/01_Standards_Specialist.py` uses `rfind("Answer:")` to strip the ReAct reasoning trace, returning only the final answer block. Uses `rfind` (not `find`) so self-correction steps — where the agent produces an intermediate wrong answer then corrects it — return only the final corrected answer. `answer_fast_path()` output has no `Answer:` marker — its stream IS the final answer.

**Agent call pattern inside `run_query()` (`agent` route, standard/detailed):**

The agent runs in a daemon worker thread; tokens arrive via `queue.Queue`. The main generator drains the queue with a deadline-based timeout (`drain_deadline_s`), so `agent_budget_s` fires correctly even before the first token. The worker calls `agent.run(user_msg=full_query, max_iterations=N)` (LlamaIndex 0.14 Workflow API) and streams `AgentStream` events.

**Retrieval miss logging** — `logs/retrieval_misses.log` captures queries where the response matches `MISS_PATTERNS`. These are not cached. Check this file to identify index coverage gaps. Timeout events go to `logs/timeout.log`.

---

## Model Registry

`models.py` (repo root, alongside `config.py`/`db.py`/`corpus.py`) is the single source of truth for
every Claude model ID this codebase uses. Before this module, model strings were eight independent
literals scattered across `agent/orchestrator.py`, `agent/direct_retriever.py`, `rag/router.py`,
`services/calc_extraction.py`, `rag/indexer.py`, and `utils/card_extractor.py` — no shared source of
truth, and two real, separately-found bugs this refactor fixed as it went (see "Gaps fixed" below).
Every call site resolves its model via `resolve_model(role, mode)`/`resolve_model_key(role, mode)` —
never a bare literal. `scripts/check_no_literal_models.py` (also runnable as
`tests/test_no_literal_models.py`) enforces this by grepping the whole tree (excluding `models.py`
itself and its own test files) for a quoted `claude-(haiku|sonnet|opus)-...` literal, same convention
as `scripts/check_single_db_factory.py`'s enforcement of `db.py`'s single-connection-factory rule.

**Registry keys are version-explicit, on purpose.** `"sonnet"`/`"opus"` are deliberately NOT valid
keys — a bare generation name would silently repoint to whatever Anthropic calls "the current Sonnet"
the next time this file is touched for an unrelated reason, exactly the unmonitored drift this module
exists to prevent. `MODEL_REGISTRY` maps a fixed key (`"haiku-4-5"`, `"sonnet-4-6"`, `"sonnet-5"`,
`"opus-5"`) to one concrete, dateless model ID. Dateless IDs from the Claude 4.6 generation onward are
themselves fixed snapshots — they never silently improve; pre-4.6 short aliases DO float to the latest
dated snapshot and carry their own retirement dates (check Anthropic's model deprecation page before
assuming any ID here is permanent).

**Two independent configuration axes — do not conflate them, same rule as every other two-axis split
in this codebase (corpus vs. tenant, entitlement gate vs. status gate, etc.):**
- `MODE_MODEL_DEFAULTS` — mode-**dependent** synthesis roles only (`DIRECT_RETRIEVAL_SYNTHESIS`,
  `REACT_SYNTHESIS`). One entry per `(mode, role)` pair, all three modes, both roles — startup
  validation enforces completeness of this table.
- `FIXED_ROLE_MODELS` — mode-**invariant** roles (`QUERY_CLASSIFIER`, `EXTRACTION`,
  `KNOWLEDGE_CARD_EXTRACTION`, `HYDE`). `resolve_model()` still validates `mode` for these (an unknown
  mode always raises, regardless of role), but the mode value plays no part in resolution — a fixed
  role resolves the same key under `concise`/`standard`/`detailed` alike.

**Current defaults reproduce the pre-refactor literals exactly — this was a relocation, not an
upgrade.** `MODE_MODEL_DEFAULTS["detailed"]` deliberately still resolves to `sonnet-4-6`, not `opus-5`
— bumping detailed-mode synthesis to Opus is a future, separate, deliberate decision, tested via the
env-var override below before ever becoming a new code default.

**Fail-loud contract, enforced structurally, not by convention.** `resolve_model(role, mode,
override=None)` never returns `None` and never passes an unchecked value through — its return is
always a value actually present in `MODEL_REGISTRY`. An unknown `mode`, a non-`ModelRole` `role`, or an
`override`/env-override value that isn't a real registry key all raise `ModelResolutionError`
immediately — `override` (and the env-override mechanism below) must be a registry **key**
(`"opus-5"`), never a raw model ID string; this is the structural guard that keeps any future
request-body-sourced value from ever flowing through as an arbitrary model string. `resolve_model_key()`
returns the key itself (`"sonnet-4-6"`) instead of the concrete ID, for logging call sites that want the
short, human-readable form rather than reverse-looking-up a key from an ID (fragile if two keys ever
pointed at the same ID). `models._validate_registry()` runs unconditionally at import time — completeness
of `MODE_MODEL_DEFAULTS`/`FIXED_ROLE_MODELS` across every `ModelRole`, every registry value resolving to
a real model ID, and the sampling-params check below all fail the *import*, not the first request.

**Sampling-parameters validation.** Sampling parameters (`temperature`/`top_p`/`top_k`) are deprecated
from Claude Opus 4.7 onward — the API returns 400 on any non-default value, and `anthropic` Python SDK
v1.0+ removes them from the request type entirely (`TypeError` at call time, before any network round
trip — see `requirements.txt`'s own pin, `anthropic>=0.91,<1.0`, with its explanatory comment).
`ACCEPTS_SAMPLING_PARAMS: dict[str, bool]` classifies every registry key; `DETERMINISTIC_SAMPLING_ROLES
= {QUERY_CLASSIFIER, EXTRACTION}` are the two roles whose call sites (`rag/router.py`'s
`classify_query()`, `services/calc_extraction.py`'s `extract()`) pass `temperature=0` for deterministic
output — removing that `temperature=0` was explicitly considered and rejected (routing/extraction
determinism is diagnostic-critical), so the registry must never let either role resolve to a
non-sampling-capable model. Startup validation checks this for the hardcoded `FIXED_ROLE_MODELS`
defaults; the Phase 5 env-override validation (below) checks it again for any env override of either
role — pointing the classifier or extraction role at a 4.7+ model must fail at boot in both cases,
never surface as a runtime 400 the first time someone asks a question.

**Environment-variable model overrides — config-sourced, no code change or restart-with-edit needed.**
Two naming forms:
- Mode-dependent role: `MERIDIAN_MODEL__{MODE}__{ROLE}`, e.g. `MERIDIAN_MODEL__DETAILED__REACT_SYNTHESIS=opus-5`.
- Fixed role (mode plays no part in resolving it, so its override skips the mode segment):
  `MERIDIAN_MODEL__{ROLE}`, e.g. `MERIDIAN_MODEL__QUERY_CLASSIFIER=sonnet-4-6`.

Resolution order, most specific wins: an explicit per-call `override` argument (unchanged, Phase 1) →
an env override → the hardcoded code default. `models._parse_env_overrides()`/`_validate_env_overrides()`
run unconditionally at import time (same "fail at import, not first request" contract as
`_validate_registry()` above) — an unrecognised `MODE`/`ROLE` segment in the variable *name*, a value
that isn't a real registry key, or a `DETERMINISTIC_SAMPLING_ROLES` override pointed at a
non-sampling-capable model all halt the process at boot. A typo'd variable name is treated as a
configuration mistake, not silently ignored as "not for us." `HYDE` is resolved at `rag/indexer.py`'s
IMPORT TIME (`Settings.llm`, fixed for the process's lifetime — see `FIXED_ROLE_MODELS`'s own comment)
— an env override targeting it therefore only takes effect on the next process restart, never
mid-session, same as changing its code default would.

`models.announce_resolved_models()` logs the fully resolved `(mode, role) → model ID` table once, at
process startup, flagging which entries are env-overridden — same convention as `db.py`'s
`announce_mode()`. Called from `agent/orchestrator.py`'s `warm_up()`, the one startup hook already
shared by both `backend/app/main.py`'s FastAPI `lifespan()` and Streamlit's own startup path, so one
call site covers both surfaces. Model config *validation* already happened earlier, unconditionally, at
`models.py`'s own import time — this call is for the log line only, never called automatically at
import (printing on every bare `import models`, including every test run and disposable script, would
be noise, not a startup announcement).

**Server access is the authorisation boundary for this mechanism today — deliberately, not an
oversight.** There is no operator endpoint, no JWT role check, no UI for setting these env vars; anyone
who can set the process's environment can override any role's model. Both the endpoint half and any UI
are explicitly deferred to the admin portal's platform-staff role — a separate, not-yet-scoped piece of
work — and must not be built as a side effect of unrelated work (see Hard Constraints above).

**Two real gaps found and fixed while building this registry, not just reported:**
- **Gap A (silent mode fallback)** — `_MODE_CONFIGS.get(mode, STANDARD_CONFIG)` in both `build_agent()`
  and `run_query()` (`agent/orchestrator.py`) silently converted an unrecognised mode into `"standard"`
  before `resolve_model()` ever saw it, defeating its own fail-loud guarantee at the one call site
  feeding it a mode value. Replaced with direct indexing (`_MODE_CONFIGS[mode]`) — an unknown mode now
  raises `KeyError` immediately, the same "no silent fallback" reasoning as every other gate in this
  codebase.
- **Gap B (missing mode threading, real behavioural change)** — `answer_fast_path()`/`answer_multi_doc()`
  (`agent/direct_retriever.py`) had no `mode` parameter at all; both always synthesised with
  `STANDARD_CONFIG` regardless of the query's actual mode. This meant **detailed-mode `fast_path`/
  `multi_doc` queries were silently capped at `max_tokens=2048`** (standard's budget) instead of
  detailed's `4096`. Both functions now take `mode: str = "standard"` and resolve
  `ModelRole.DIRECT_RETRIEVAL_SYNTHESIS` for the real mode — the one deliberate, golden-set-visible
  behavioural change in this whole refactor, not a pure relocation like everything else.
- **A third, adjacent leak found and fixed during the Settings.llm audit below**: `make_knowledge_tool()`'s
  `search_fn()` (`agent/orchestrator.py`) had an exception-driven fallback that, on any error in its
  retrieve-and-rerank path, silently fell through to `engine.query()` — which implicitly reads
  LlamaIndex's global `Settings.llm` (permanently pinned to `ModelRole.HYDE`, not the mode-resolved
  `REACT_SYNTHESIS` model). Invisible today only because `HYDE` and default `REACT_SYNTHESIS` happen to
  resolve to the same model; a future detailed-mode `REACT_SYNTHESIS` override would have caused one
  ReAct tool call mid-run to silently synthesise on the un-overridden HyDE model instead. Fixed:
  standard/detailed now surface a retrieval error instead of falling through — that `engine.query()`
  path is reachable only for concise mode (itself almost never reached, see below). Every other
  LlamaIndex component on the `/query` path was audited and confirmed clean: `ReActAgent` always
  receives an explicit `llm=`; `AutoMergingRetriever`/`get_custom_retriever()`/`answer_fast_path()`/
  `answer_multi_doc()` all call `.retrieve()` only, never `.query()`; `HyDEQueryTransform`/
  `TransformQueryEngine` (the actual `Settings.llm`-consuming component) is currently dead code — HyDE
  application is disabled in `get_or_build_query_engine()`.

**Concise mode's `REACT_SYNTHESIS` entry exists for completeness, not reach.**
`MODE_MODEL_DEFAULTS["concise"][ModelRole.REACT_SYNTHESIS]` is populated even though concise mode
cannot structurally reach the ReAct agent path through any code path today — confirmed directly in
`_resolve_route()` (`if mode == "concise": return "concise", None, None, None`, checked before any
`force_route` override) and `run_query()` (the `mode == "concise"` branch calls `_run_concise_direct()`
and returns before the ReAct-agent code is ever reached). A hole in the table for "unreachable today"
would need special-casing `resolve_model()`'s own completeness guarantee around a reachability fact
that could change — completeness costs nothing and needs no such carve-out.

**Downstream consumers, also updated as part of this registry:**
- **Process-scoped/session caches now key on the resolved model, not just `(mode, query)`.**
  `agent/orchestrator.py`'s `_query_cache`/`_cache_key()` and `agent/response_cache.py`'s
  `ResponseCache` (Streamlit's session-scoped LRU) both take a `model_id` alongside `mode`/`query` —
  without this, a cached response from before an override was applied (or after one was removed) would
  be served under a different model's identity than the one that actually produced it. The Streamlit
  page's session cache is checked *before* the router decides `fast_path`/`multi_doc`/`agent`, so it
  can't know the real synthesis role yet at check time — `_session_cache_model_identity(mode)`
  combines both roles that could plausibly produce a response for that mode into one composite
  identity, so an override to *either* role conservatively invalidates the whole mode's cache rather
  than risking a stale-model misattribution.
- **`logs/query_log.jsonl` (`QueryRecord`, `utils/query_logger.py`) gained two fields**:
  `model_synthesis_key` (the registry key, e.g. `"sonnet-4-6"`, alongside the pre-existing
  `model_synthesis` literal) and `model_classifier` (the resolved `QUERY_CLASSIFIER` model — but
  **only when `classify_query()` actually ran** for that query; `None` for concise mode or a
  sidebar/`force_route="agent"` skip, same "absent means it didn't happen" convention
  `stage_timings_ms` already established, never a fabricated value for a classifier call that never
  happened). No `override_active` field yet — deferred until an override source exists that can make
  it true in a way worth logging distinctly from reading the model IDs themselves.
- `scripts/run_evals.py --mode` was already pinned explicitly (composer-redesign era, see "Composer &
  Mode Contract" above); this registry adds explicit model resolution at every eval call site
  (`classify_query(..., mode=mode)`, `reset_query_instrumentation(resolve_model(...), resolve_model_key(...))`,
  `answer_fast_path(..., mode=mode)`) so a run's output is fully reproducible from its own recorded
  mode — it never inherits a frontend default or ambient env override silently.

**Tests** (stdlib `unittest`, matching this codebase's zero-new-dependency convention —
`tests/test_models.py` is the first real test module in this project):
`tests/test_models.py` (resolution contract, startup validation against deliberately-broken registries
injected via keyword-only parameters), `tests/test_models_env_override.py` (env-var parsing, override
validation, and live `resolve_model()` resolution including the "explicit per-call override still wins
over an env override" precedence case), `tests/test_no_literal_models.py` (the source-tree scan). Run:
`venv/Scripts/python.exe -m unittest discover -s tests -v` from `meridian/`.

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

## Composer & Mode Contract

Response mode (`concise` / `standard` / `detailed` — see "Agent Architecture" above for what each one
actually changes) is a fully explicit, end-to-end request parameter. This section is the canonical
reference for its contract; the values, model mapping, and retrieval-depth differences are unchanged
by anything documented here.

**The three permitted values are `concise`, `standard`, `detailed` — never `simple`.** Worth recording
explicitly: a prompt for the composer redesign specified `simple` as one of the three values. Phase 0
of that work found no trace of `"simple"` anywhere in the codebase — frontend `ResponseMode` type,
backend `QueryRequest.mode` Pydantic `Literal`, `agent/orchestrator.py`'s `_MODE_CONFIGS`,
`config.py`'s `SIMILARITY_CUTOFF_CONCISE`, `scripts/run_evals.py`'s `--mode` choices, and this file's
own extensive prior documentation all use `concise`. Confirmed via explicit sign-off before building
anything: `"simple"` was the prompt's own shorthand for the existing fast tier, not a rename
directive. If a future prompt uses "simple" again, treat it the same way — verify against the actual
`ResponseMode`/`Literal` types before assuming a rename is wanted; do not silently invent a fourth
value or silently rename the existing one.

**Fail-loud is structural, not application code.** `backend/app/routers/query.py`'s
`QueryRequest.mode: ResponseMode = DEFAULT_MODE` is a Pydantic `Literal["concise", "standard",
"detailed"]` — any other value fails the request with an automatic 422 before the route handler ever
runs. `DEFAULT_MODE = "standard"` is a named module-level constant (not an inline literal) applied
whenever a request omits `mode` entirely — this is Pydantic's own default-value behaviour, not a
fallback anything in this codebase computes. `backend/app/query_logic.py`'s `process_query()` takes
the same three-value `Literal` as a plain parameter (duplicated, not imported from `routers/query.py`,
since that module already imports `query_logic` — importing back would be circular) with no default
of its own; by the time `mode` reaches it, `routers/query.py` has already resolved a concrete value.

**Logged per query, already.** `utils/query_logger.py`'s `QueryRecord.response_mode` field, populated
by `dual_logging.py`'s `log_completed_query(mode=...)` on every completed query — this predates the
composer redesign; it's restated here as part of the one canonical mode contract, not introduced by
it.

**`scripts/run_evals.py` pins mode explicitly — never inherits a UI default.** `--mode` (default
`"standard"`, `choices=["concise", "standard", "detailed"]`) is applied uniformly to every case in a
run; this script has no code path that reads the frontend's own default or any per-request UI state.
As of the composer redesign, the run output (`evals/runs/{timestamp}.json`) and `baseline.json` both
record which mode produced them — previously a flat array/object with no run-level mode field at all,
so two run files with different `--mode` values were indistinguishable without cross-referencing shell
history. This flag's default (`"standard"`) is chosen to match `DEFAULT_MODE` above deliberately, but
the two are independent, hand-maintained constants in separate files — this script never imports the
app's default, so keeping them in sync is a convention, not an enforced coupling.

**The composer owns every conversation-scoped control — mode selector, "sources in scope."** Per the
App Shell Consolidation's own rule (see that section above): conversation-scoped controls belong in
`Chat.tsx`'s composer, never the sidebar; account-scoped controls belong in the sidebar's pinned
bottom region, never the composer. The mode `<select>` lives in the composer, resets to
`DEFAULT_MODE`'s frontend mirror (`useState<ResponseMode>("standard")`) on every fresh conversation
because `chat/[conversationId]/page.tsx` remounts `Chat.tsx` per `key={conversationId}` (Mode Control
fix, unchanged by the composer redesign) — never persisted to a profile, never carried across
conversations.

**Composer redesign, additive to the above:** the hardcoded `SUGGESTED_QUESTIONS` example-question
chips are deleted, not hidden (confirmed via grep: referenced nowhere else in the frontend — no
tests, no onboarding). Replaced by a rotating placeholder (`lib/useRotatingPlaceholder.ts`) cycling
three strings that describe the *shape* of what can be asked, typed/deleted character by character,
respecting `prefers-reduced-motion` (shows the first string statically, no timer) and pausing/clearing
the instant the field is focused or non-empty. `MeridianIdleCursor.tsx` (the § mark that used to sit
left of the input) is deleted, not merely unmounted — it was its own sole remaining consumer once
removed from here, so no orphaned component survives. The input is a `<textarea>` now (was a single-
line `<input>`), auto-growing up to `COMPOSER_MAX_HEIGHT_PX` with internal scroll beyond that; Enter
submits, Shift+Enter inserts a newline (`<textarea>` never submits its form on Enter by default, unlike
the old `<input>`, so this is now handled explicitly). The send button is an arrow icon
(`SendIcon`/`SendLoadingIcon`, both hand-rolled inline SVG — there is no icon package dependency
anywhere in this project) with `aria-label` carrying the accessible name the icon itself doesn't.

---

## Answer Surface Chrome

Cleans up per-answer chrome on the two Next.js conversational surfaces that render it —
`Chat.tsx` (Standards Specialist) and `WorkspaceConversation.tsx` (Workspace), both duplicating the
same three elements independently before this prompt. Streamlit's `01_Standards_Specialist.py` carries
its own independent copy of all three and is deliberately untouched — legacy, not system-of-record,
per its own designation elsewhere in this file.

**Routing telemetry is logged regardless of UI visibility — this is structural, not a convention to
remember.** `Detected: {standards} · route: {route}` is no longer rendered by default in either
Chat.tsx or WorkspaceConversation.tsx; both gate it behind `NEXT_PUBLIC_DEBUG_ROUTING === "1"`
(build-time env var, same convention as `NEXT_PUBLIC_API_BASE`) rather than deleting the render path
outright. The persisted values (`logs/query_log.jsonl`'s `route`/`detected_standards` fields, read by
`scripts/routing_report.py`) are written server-side by `query_logic.py`/`dual_logging.py` from
`outcome.route`/`.detected_standards` — this happens independent of the `meta` SSE event's presence or
of anything any frontend does with it. There is no code path by which hiding or showing the chip can
affect the log. Confirmed live: `routing_report.py` runs unchanged against the existing 217-record log
after this change, with `route` present on every `QueryRecord`-shaped line.

**Corpus-trust signalling and generic legal notices are separate components with independent
visibility conditions — never conflate them, never let one gate the other.** This distinction predates
this prompt (see "Standards Specialist Theming"'s citation-resolution vs. corpus-trust colour axes)
but is restated here because a plausible-sounding UI cleanup ("stop repeating the disclaimer on every
answer") could easily have collapsed the wrong one:

- **Signal A — corpus trust state** (`corpus_gate.bind_corpus()`'s `watermark` → `RequestContext.corpus_watermark`).
  **Answer-scoped, not session-scoped, as of the "relocate the composer line" prompt** — see "Answer-Scoped
  Corpus Watermark" below for the full contract. Its visible surfaces today are `AnswerCorpusWatermark.tsx`
  (a real, per-request signal rendered directly on the answer) and the backend-rendered PNG watermark on
  cited PDF pages (`documents.py`). **Never hover-gated, never dismissible, never behind a
  click-to-reveal affordance.**
- **Signal B — the generic verification obligation** ("Preliminary reference only…", `RESPONSE_DISCLAIMER`
  in `frontend/lib/responseDisclaimer.ts`, the single source of truth replacing what were two
  byte-identical hardcoded copies in Chat.tsx and WorkspaceConversation.tsx). Traced and confirmed via
  Phase 0 recon: this string has never referenced `corpus_watermark`/`binding_mode`/any `corpus_gate`
  output — its render condition was always `!m.streaming && !m.error && m.content`, unconditional. The
  two signals were already structurally independent before this prompt; this work only removed Signal
  B's per-answer repetition, never touched Signal A.

Signal B now has two parts, both required, neither optional:
1. **Sign-off gate** (`frontend/components/TermsGate.tsx`, mounted once in `(app)/layout.tsx`, wrapping
   every authenticated page). Renders `children` unconditionally and immediately — no blank-screen flash
   for the common case (already-accepted user) — with a blocking `role="dialog"` overlay appearing only
   once `GET /me/profile` confirms `terms_accepted_version !== terms_current_version`. No dismiss
   affordance other than "I understand and accept" (`POST /me/profile/accept-terms`). A failed profile
   fetch does not block (matches every other `GET /me/profile` consumer's silent-failure posture,
   e.g. `AccountFooterPopover.tsx`) — the next successful page load still catches a genuine outstanding
   acceptance, this is not a bypass.
2. **Persistent per-answer affordance** (`frontend/components/VerificationNoticeIcon.tsx`) — a small
   `aria-label="Verification notice"` icon, top-right of each assistant answer, revealing
   `RESPONSE_DISCLAIMER` on hover, focus, or click (click matters because hover doesn't exist on touch).
   Replaces the old always-visible prose block; consumes no vertical space when closed.

### Answer-Scoped Corpus Watermark

**The incident this closes.** `SourcesInScope.tsx` used to render one line above the composer,
`§ Sources in scope: Building Services Engineering [Unverified]`, combining two signals with
completely different rules into one element: corpus *scope* (informational chrome — which authorities
can answer) and corpus *status* (the watermark `corpus_gate` requires whenever a query is bound
against a non-`production` corpus). A badge above an empty input box, before a question has even been
asked, doesn't travel with the artifact it's meant to qualify — a screenshot of an answer carries none
of it. Confirmed via direct code/live-request audit before touching anything: no answer-scoped watermark
existed anywhere in this codebase at the time — `MetaEventData`/`DoneEventData` carried no
`corpus_watermark` field, and neither `Chat.tsx` nor `WorkspaceConversation.tsx` rendered anything
about corpus trust on the answer itself. Removing the composer line first, without building the
answer-scoped replacement first, would have been exactly the trust-tier laundering failure this
codebase enforces against structurally — unverified output indistinguishable from production output.
The replacement was built and proven live (a real JWT for the `pw-verify-test` tester account —
`app_users.role == "tester"` forces `BindingMode.VALIDATION` unconditionally, see `context.py` — 
streamed against the running backend; `meta`'s `corpus_watermark` came back `true`, and
`logs/query_log.jsonl`'s matching record confirmed `corpus_watermark: true` was still logged) before
the composer line was removed.

**The two signals, now genuinely independent, never to be recombined:**
- **Corpus status is answer-scoped, never composer-scoped, never hover-gated or dismissible.**
  `query_logic.py`'s `process_query()` takes an explicit `corpus_watermark: bool` parameter (the
  caller's already-resolved `RequestContext.corpus_watermark` — this function never calls
  `bind_corpus()` itself, only relays the decision) and includes it in the `"meta"` SSE event, emitted
  before any answer tokens so the badge can appear the instant an answer starts streaming, not only
  once it's finished. `frontend/components/AnswerCorpusWatermark.tsx` renders unconditionally (no
  hover/click reveal, no dismiss) whenever the owning message's `corpusWatermark` is `true` — captured
  from `meta.corpus_watermark` for a live turn, or from the persisted record for a reloaded
  conversation (`ConversationMessagePayload.corpus_watermark` for pg_store-backed `/chat/[id]` reloads;
  `MessageRecord.corpus_watermark`, newly added to `conversations_store.py`'s flat-JSON schema and
  `MessageCreate`/`persist()`, for Workspace's project-scoped history). Both conversational surfaces
  (`Chat.tsx`, `WorkspaceConversation.tsx`) wire this identically — chrome fixes are duplicated across
  both by established convention, and this is a correctness signal, not chrome, so leaving one surface
  unmarked was never an option.
- **Corpus scope is informational and may be presented on demand.** `SourcesInScope.tsx` now carries
  scope only ("Sources in scope: {corpus label}"), rendered as a quiet icon + on-demand popover
  (hover/focus/click, same reveal mechanics as `VerificationNoticeIcon.tsx`) sitting alongside the mode
  selector in the composer, not a permanent line above it. It reads only `GET /me`'s `corpus_id` now —
  `binding_mode` was removed from this component entirely, since status no longer has any presence
  here at all.
- **The two must never be rendered as a single combined element again — this codebase already shipped
  that defect once, in `SourcesInScope.tsx`'s old composer line.** If a future change wants to show
  scope and status together "for convenience," that is precisely the mistake to recognise and refuse.

**Colour note, reported not redesigned:** `not_in_sources` (citation resolution) is **not** amber —
`--color-citation-unresolved` is red, permanently, by explicit prior design (see the Hard Constraints
list). The two genuine amber meanings in the answer surface are precedent-tier citations
(`--color-precedent`, tokenized) and this corpus-status watermark
(`AnswerCorpusWatermark.tsx`/`PdfViewerPanel.tsx`'s notice, both raw `amber-800`/`amber-50`/`amber-200`
— `--color-corpus-status-validated` measures 3.0:1 as text and fails WCAG AA, a known, already-documented
gap, so the raw values already proven to pass contrast elsewhere in this codebase are reused rather than
adopting a token that would regress it). These two remain visually distinguishable by shape and context
(dashed panel vs. solid always-on label) but that separation is coincidental, not structural, since the
watermark bypasses the semantic-token system entirely — worth a future cleanup, not attempted here.

**Terms-acceptance schema and versioning contract.** `supabase/migrations/0008_terms_acceptance.sql`
adds `terms_accepted_version text` and `terms_accepted_at timestamptz` to the existing
`public.user_profiles` (not a new table — same "per-user, non-entitlement-critical" bucket that
table's own `0007` migration already established; `corpus_gate`/`app_users`/`tenant_corpora` are
untouched). No CHECK constraint on `terms_accepted_version` — versioning is enforced in application
code (`backend/app/profile_store.py`'s `TERMS_VERSION` constant is the sole source of truth for
"current"), not the schema, since a schema-level enum would need its own migration on every terms text
change. `get_terms_acceptance(user_id)`/`record_terms_acceptance(user_id)` (`profile_store.py`) are the
only read/write paths; `record_terms_acceptance()` always records the CURRENT version — there is no
parameter to accept an older or arbitrary one. `GET /me/profile`'s `ProfileInfo` carries both
`terms_accepted_version` (nullable — null means never accepted, the normal state for every user who
existed before this migration) and `terms_current_version`, so the frontend compares them itself
rather than trusting a server-computed boolean, and never hardcodes the current version string.
`POST /me/profile/accept-terms` takes no body — there is nothing to accept except "the terms as they
exist right now". Bumping `TERMS_VERSION` is the sole, sufficient mechanism to re-prompt every user
regardless of what they previously accepted — confirmed live via a rollback-safe functional proof
against a real `app_users` row (`get_terms_acceptance` → `None`, `record_terms_acceptance` →
`get_terms_acceptance` returns the new version, prior state restored after the proof).

**Feedback controls** (`FeedbackButtons.tsx`, shared by both surfaces) — emoji thumbs replaced with
hand-rolled inline SVG (`ThumbUpIcon`/`ThumbDownIcon`, same convention as `SendIcon`/`PersonIcon`
elsewhere; no icon package exists in this project to reuse). Pine green (`text-pine-700`) for
active/rated, muted for rest. Unrated controls are `opacity-0`, revealed via Tailwind's
`group-hover`/`group-focus-within` (the assistant message wrapper carries `group` — both Chat.tsx's
and WorkspaceConversation.tsx's) plus `pointer-coarse:opacity-100` (Tailwind v4's built-in
pointer-media variant, no config needed — same "no custom media query" convention already established
for `motion-reduce:`) so touch, which has no hover, shows them permanently. Once a rating is given, the
component switches to a dedicated always-visible branch (never opacity-gated) — a user must be able to
see what they already rated without hovering. `aria-pressed` reflects state; native `<button>` elements
are Tab-reachable and Enter/Space-activatable with no custom key handling needed. Persistence and
destination of the feedback signal (`POST /feedback` → `log_feedback_both_schemas()` →
`feedback.jsonl`, joined to `logs/query_log.jsonl` by `query_id`, feeding `scripts/feedback_to_eval.py`
and `scripts/error_analysis.py`) is byte-for-byte unchanged — only the rendering changed.

---

## Response Animation (backed by real SSE stage events)

Replaces the old time/state-based "Preparing your answer…"/"Thinking…" static strings with staged
progress driven entirely by real pipeline transitions. The premise, restated because it governs every
rule below: an in-progress indicator that isn't tied to real backend state is fabricated feedback —
the same class of problem as an unresolved citation rendered as resolved. If the animation implies
stages, the stages must be real, and must come from the backend, never invented client-side.

**Stage enumeration** (`agent/stage_events.py`'s `STAGE_IDS`, closed set) — `routing`, `retrieval`,
`reranking`, `calculation`, `synthesis`. Each is a real, traced pipeline transition, not a
UI-convenience label:

| Stage | Always present? | Source |
|---|---|---|
| `routing` | Conditional — standard/detailed only, skipped when `mode == "concise"` or `force_route == "agent"` | `query_logic.py`'s `process_query()`, wrapping the real `classify_query()` Haiku call directly (no engine change — this is the one stage that runs before any engine call resets the shared instrumentation dict) |
| `retrieval` | Always present on any route that produces a real answer | `answer_fast_path()`/`answer_multi_doc()`'s explicit retrieval call; `_run_concise_direct()`'s own; the ReAct agent route's knowledge-base tool calls (once per iteration that calls one), via `_instrument_tool()` |
| `reranking` | fast_path/multi_doc only — **concise mode never reranks** (confirmed against the pre-existing reranker documentation above); folded into `retrieval`'s timing for the agent route, since `make_knowledge_tool()` reranks inside the same tool call with no separately observable boundary | `answer_fast_path()`/`answer_multi_doc()`'s explicit `_rerank()` call |
| `calculation` | Conditional — agent route only, when a calc tool is actually invoked (0–N times) | `_instrument_tool()`, same mechanism as `retrieval` for the agent route, distinguished by tool name (knowledge-base tools end in `_knowledge_base`; everything else wrapped by `_instrument_tool()` is one of `ALL_CALC_TOOLS`) |
| `synthesis` | Present on every route that streams a real answer | fast_path/multi_doc/concise: the explicit Anthropic streaming call. Agent route: the ReAct loop's final cycle, detected via the SAME `Answer:` marker boundary `_stream_agent_or_concise()` already used for trace-suppression — no engine change needed for this one either |

**Deliberately NOT represented as stages, and why** (Phase 0 findings, not oversights):
- **`corpus_gate` resolution** — `bind_corpus()` runs in `backend/app/context.py`'s `get_request_context()`
  FastAPI dependency, before `process_query()` (and hence the SSE stream) exists at all. Structurally
  impossible to emit an in-stream event for.
- **Citation resolution** — `build_sources_payload()` is in-memory dict-building over already-retrieved
  nodes, negligible time, nothing real to animate. The PDF viewer's `resolveCitation()` is client-side,
  happens later on a citation click, unrelated to this in-flight-query animation.
- **`calc_imperative` extraction** — a real Haiku call, but out of this feature's scope: it's the
  separate `calc_extraction` SSE event pathway with its own short deterministic ack text, not a token
  stream this animation covers.

**SSE event schema** — one new event type, additive to the existing stream (`meta`/`token`/`correction`/
`sources`/`calculation`/`calc_extraction`/`calc_offer`/`precedent`/`error`/`done` are all unchanged):
```
event: stage
data: {"stage": "retrieval", "transition": "started", "ts_ms": 342.1}
```
`transition` is `"started"` or `"completed"`. `ts_ms` is milliseconds since that request's own
`process_query()` call began (`time.perf_counter()`-based) — one shared clock per query, not
wall-clock. `agent/stage_events.py`'s `StageEvent` dataclass is the sole constructor for this shape —
**fail loud, structurally, not by convention**: an unrecognised `stage` or `transition` raises
`ValueError` at construction time, in the thread/call that produced it, before it can ever reach the
SSE client. `frontend/lib/types.ts`'s `StageEventData` mirrors the wire shape; `stage` stays a plain
`string` there rather than a hand-maintained literal union, since the Python side is already the
single enforced source of truth for validity.

**Mechanism — why this needed a queue/instrumentation bridge, not just more `yield` statements.**
`answer_fast_path()`/`answer_multi_doc()`/`_run_concise_direct()` are plain synchronous generators —
for these, `StageEvent` objects are yielded interleaved with `str` tokens directly in the same
generator, and `query_logic.py`'s `_stream_direct()`/`_stream_agent_or_concise()` `isinstance()`-check
each yielded item before treating it as text. The ReAct agent route is different: `build_agent()`
caches and reuses one agent per mode across many queries, so `_instrument_tool()`'s tool-call wrapper
(applied once, at agent-build time) has no reference to any single query's own SSE plumbing to push
into directly. Solved by extending the SAME module-global per-query instrumentation dict
(`agent/orchestrator.py`'s `_current_instrumentation`, already used for `retrieved_chunks`/`tool_calls`/
`calculations`) with a `stage_events` list — `_instrument_tool()`'s wrapped calls append to it (thread-safe
under the GIL, reset fresh every `run_query()` call, same as every other instrumentation field) and
`run_query()`'s own worker-thread-draining loop polls it once per iteration (bounded by that loop's
existing ~1s poll granularity, same bound every token already has) and yields any new entries as
`StageEvent` objects alongside tokens.

**Hard rule: progress indication is event-driven only.** Enforced on both sides, not merely convention:
- **No timer-based advancement, anywhere.** `frontend/components/StageProgress.tsx` has no
  `setInterval`/`setTimeout` driving what's rendered — every render is a pure function of the `stages`
  prop, updated only when a real `"stage"` SSE event arrives (see the diagnostic-only timer exception
  below, which affects a console warning, never what's displayed).
- **No optimistic pre-rendering.** A stage is never shown before its own `"started"` event exists in
  the received log — there is no fixed stage list ticked off as assumed-in-progress.
- **A recurring stage is honest, not a regression.** The ReAct route can retrieve more than once across
  iterations; `StageProgress.tsx`'s `deriveStatuses()` flips a stage from `"done"` back to `"active"` on
  a repeat `"started"`, since the backend genuinely did start that stage again — never collapsed to a
  single fixed row per stage id.
- **Degrade honestly, loudly, once.** A query that finishes its pre-token phase having received zero
  stage events (an older backend, or a route that emits none — `out_of_scope`, `calc_imperative`'s brief
  ack) falls back to the same static `.meridian-cursor.is-loading` treatment the old code used, and
  `StageProgress.tsx` logs one `console.warn` on unmount if that happened — a diagnostic signal only,
  never rendered to the user and never altering what's shown.
- **Recede without layout shift — a deliberate, narrower choice than a full cross-fade.** The caller
  (`Chat.tsx`/`WorkspaceConversation.tsx`) keeps the exact same hard swap the old static string used
  (`StageProgress` OR the streamed answer, never both mounted at once) rather than overlapping them for
  a true cross-fade — mounting both simultaneously risks exactly the layout shift this prompt explicitly
  prohibits if their natural heights differ even briefly. The "quiet transition" requirement is met
  instead by each stage row's own entrance animation (`.stage-row`, a 250ms opacity/translateY reveal) —
  the prompt's own stated alternative to a cross-fade. `prefers-reduced-motion` drops that animation
  (and the active-stage pulse) to an instant state change, never removing the state change itself.

**Per-stage latency in `query_log.jsonl`** — `QueryRecord.stage_timings_ms` (new field,
`utils/query_logger.py`), populated by `compute_stage_timings_ms()` from the query's raw `stage_events`
log. Sums duration across every occurrence of a stage id (not just the first — a stage repeating across
ReAct iterations means real total time spent, not one sample), rounded to 0.1ms. A stage that never ran
for a given query is **absent from the dict, never zero-filled** — `"reranking"` missing on a
concise-mode query stays honestly distinguishable from a reranking stage that somehow completed in
0ms. `dual_logging.py` wires this in at the same call site as every other `timings_ms`-adjacent field.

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

- **Never commit** `.env`, `documents/`, `index_storage/`, `usage_logs/`, `training_data/`, `projects.json`, `decisions.json`, `conversation_messages.json`, `logs/corpus_denials.jsonl`, `logs/demo_requests.jsonl`
- **Never hardcode a literal Claude model ID string anywhere outside `models.py`.** Every call site resolves its model via `resolve_model()`/`resolve_model_key()` — see "Model Registry" below. Enforced in CI-style fashion by `scripts/check_no_literal_models.py` (also runnable as `tests/test_no_literal_models.py`), not just by convention.
- **Never substitute models by editing a call site.** The concise path defaults to `claude-haiku-4-5-20251001`; standard/detailed default to `claude-sonnet-4-6` — do not collapse the split to a single model, latency budget depends on it. A *deliberate, authorised* deviation from these defaults is the env-override mechanism (`MERIDIAN_MODEL__{MODE}__{ROLE}`/`MERIDIAN_MODEL__{ROLE}`, see "Model Registry" below), never a direct edit to `MODE_MODEL_DEFAULTS`/`FIXED_ROLE_MODELS` masquerading as a call-site fix, and never a raw model-string literal reintroduced at the call site itself.
- **Never point `ModelRole.QUERY_CLASSIFIER` or `ModelRole.EXTRACTION` (`DETERMINISTIC_SAMPLING_ROLES`) at a registry key with `ACCEPTS_SAMPLING_PARAMS = False`** (a Claude 4.7+ generation model) — both call sites pass `temperature=0` for deterministic output and would get a runtime 400/`TypeError`, not a graceful degradation. Enforced structurally at import time by `models.py`'s own startup validation, for both the hardcoded defaults and any env override of either role — never weaken this to a warning.
- **The model-override operator endpoint, its JWT/role check, and any admin UI for it remain deliberately unbuilt** — only the env-var-sourced override (`MERIDIAN_MODEL__*`, server-access-gated) exists today. Do not build the endpoint/UI half as a side effect of unrelated work; it is deferred to the admin portal's platform-staff role, a separate, not-yet-scoped piece of work.
- **Never increase** `chunk_size` above 512; current value is **384** — rebuild indexes after any change
- **Never call** `build_agent()` from pages directly — call `run_query()` (ReActAgent/concise) or `answer_fast_path()` (`fast_path` route), which handle routing, caching, instrumentation, and agent lifecycle
- **Standard mode `max_iterations` is 3** (reduced from 6 for performance; queries the router classifies as `fast_path` use `answer_fast_path()` and bypass ReAct entirely). Never reduce below 3. Never reduce detailed mode below 12.
- **Never lower `ROUTER_FAST_PATH_THRESHOLD` (0.8)** in `rag/router.py` without evaluating the false-fast-path rate via `scripts/routing_report.py` — the router is conservative by design; uncertain queries must fall back to the full ReActAgent
- **Never pass the full unbounded `messages` list to the agent** on long conversations — use `build_context_window()` from `agent/memory.py`
- **Never display `full_query` in the chat UI** — always display only the clean user prompt
- **Never use** `WidthType.PERCENTAGE` in docx output — breaks in Google Docs
- **Never use** unicode bullet characters in docx — use `LevelFormat.BULLET`
- **Project/decision/conversation data (Prompt 29) is the one deliberate exception to statelessness** — `projects.json`/`decisions.json`/`conversation_messages.json` persist real client/project data by design (Workspace's whole point is project-scoped persistence) and must never be committed (see above). Outside of those three stores, still never persist user data or project details — the rest of Meridian (chat-only Standards Specialist, Calculator Library, usage/eval logs) remains stateless per session.
- **Firm Precedent Register is additive + non-blocking** — the register (`public.decisions`, `precedent_store.py`, `routers/precedents.py`) must never alter, delay, reorder, or block the standards citation path. Any lookup failure or timeout: log loudly, emit nothing to the client — the standards answer must be provably unaffected either way. Never inject precedent into the token stream; it is a separate `precedent` SSE event emitted only after the answer stream completes.
- **Precedent is tenant data, never corpus** — never touch `corpus_gate`, the corpus manifest, or the production status gate for anything precedent-related. No new binding modes. Precedent blocks must always be visually distinct from standard citations and carry a demo/unverified watermark — never render precedent in a way that implies it is verified firm practice.
- **Manual precedent entry mints `status = 'demo'` only** — `POST /decisions` (precedent register) forces `status='demo'` server-side regardless of payload; there is no verification workflow. Never add one as a side effect of unrelated work. `clause_refs` are format-checked only, never validated against the corpus.
- **No second FAISS index / no semantic retrieval for precedent** — matching is clause-ID exact join first (array overlap on `clause_refs`), keyword fallback over `decision_statement` only if zero clause matches. Do not add embeddings or a vector index for this table.
- **Side-rail nav is chrome only (Prompt 32)** — `frontend/components/AppRail.tsx`/`ContextBar.tsx` and `backend/app/routers/me.py`'s `GET /me` must never gain logic that touches `corpus_gate`, retrieval, calculators, or binding — they only read the outputs those systems already produce (`RequestContext.binding_mode`, `tenant_name`), never decide anything. Never implement or alter conversation-persistence schema/endpoints as part of nav work. Never rename or delete `frontend/components/OldTopTabNav.tsx` — it is the pre-rail top-tab nav, deliberately retained-but-unmounted; removing it is a separate, explicit decision, not a nav-refactor side effect. The context bar carries context only, never navigation — do not add surface links to it. Never hardcode tenant/binding display values — always read them from `GET /me`/`RequestContext`, never fake a fallback.
- **Knowledge Hub cards never render through the normative citation path** — `ClauseDetail.tsx`, `.clause-ref`, and the normative/guidance/uncertain badge are reserved for backend-verified `SourceItem`/`context_nodes` from real retrieval. A knowledge card's `source`/`source_page` is self-entered (typed into a Streamlit form) — it must always render as plain text, never through that component or class, in any current or future Knowledge Hub surface.
- **`knowledge_cards.json` is a backup only** — Postgres `public.knowledge_cards` is the single source of truth as of the Knowledge Hub migration. Never reintroduce the JSON file as a write target for any code path, present or future.
- **Never delete the Streamlit Knowledge Hub** — it remains the sole write-path (upload, index management, card add/edit/delete) until a dedicated write-path prompt lands for Next.js. Do not decommission or unlink it as a side effect of unrelated work.
- **The Next.js Knowledge Hub (`/knowledge`) is read-only** — no add/edit/delete UI, no write endpoint. Do not add one without that being its own deliberate, separately-authorised prompt — see "Deferred" in the Knowledge Hub section below.
- **Postgres connections are constructed in exactly one module: `db.py`.** Never write a second `psycopg2.connect(...)` call or a local `_connect()` helper anywhere else — import `get_connection()` from `db.py` instead. This rule exists because it was violated once already: `entitlements.py` fixed a broken connection recipe and `pg_store.py` silently kept the old one, which took down `GET /conversations` in production-shaped conditions. `scripts/check_single_db_factory.py` enforces this in CI — see "Postgres Connections" above for the full incident, the three connection modes, and the no-fallback-between-modes rule.
- **A `try/except` on a write path must never swallow silently — route it through `persistence_failures.record_persistence_failure(operation, exc, **context)`.** The `try/except` itself is correct and must stay (a persistence failure must never fail the user's already-completed request); a bare `print()`/`pass` in its place is the defect, not the catch. This rule exists because the connection-factory outage above took out the write path identically to the read path, but only the read path said so — the write path's swallow hid it until the two symptoms were connected separately. See "Silent Failure Audit" below for the full incident, every site fixed, and the "must not fail" vs "must not be visible" distinction that governs this.
- **Calc-chain clause resolution has exactly one resolver** — `rag/indexer.py`'s `resolve_clause(document_id, clause_id)` is the sole authority for whether a calc-chain input step's candidate clause reference is known to the corpus. `corpus_gate` is a *different* gate (whole-corpus servability, checked earlier in the request) — never conflate the two, and never add a second resolver or a "trust the typed text" fallback anywhere in `calc_chain_store.py` or its callers.
- **A calc-chain step may never be persisted `trust_tier='normative'` without a resolved corpus binding with positional provenance** (`document_id`, `clause_id`, and `page` all non-null) — enforced structurally by the `calc_steps_normative_requires_binding` DB CHECK constraint (`supabase/migrations/0006_calc_chains.sql`), not merely by convention in `calc_chain_store.py`. An unresolved or fabricated clause reference must persist `trust_tier='precedent'` + `unverified_reference=true`, never rejected and never upgraded to normative by any later step.
- **Compute steps invoke calculators only through the existing execute path** — `add_compute_step()` calls `calculators.registry.get_spec()` + `services.calc_extraction.normalise_confirmed_inputs()`, the same functions `POST /calculators/execute` uses, in-process. Never perform model arithmetic or a new/parallel compute path for calc-chain steps.
- **Finalized calc chains are immutable — edits fork, never mutate.** Once `public.calc_chains.status='finalized'`, no code path may `UPDATE` that chain's own rows or its steps. `add_input_step()`/`add_compute_step()`/`add_decision_step()` must fork to a new `draft` version (`_fork_if_finalized()`) before inserting, setting the prior chain's `superseded_by` — this is the sole mechanism for progressing a finalized chain, never a re-finalize or in-place edit action.
- **Semantic colour tokens are the only permitted colour reference in components.** No hex, `rgb()`, `hsl()`, or raw Tailwind colour utility (`amber-*`, `red-*`, `sky-*`, etc.) may appear in a component outside the exceptions named in "Colour Token System" below. `frontend/app/globals.css` is the single source of truth for every token, in both `:root` (light) and `[data-theme="dark"]`.
- **Four independent colour axes exist — never conflate them.** *Corpus trust* (closed set of two: `--normative` pine/solid, `--precedent` amber/dashed — a third requires review, no generic `--info`/`--warning` slot exists by design); *citation resolution* (`--citation-resolved` has no token and renders as ordinary text, `--citation-no-position` sky, `--citation-unresolved` red); *field-provenance* (`--field-*`); *corpus/binding status* (`--corpus-status-*`). A component reaching for `--precedent` to express a corpus-status or field-provenance state is a category error, not a style choice.
- **`--citation-unresolved` is red and must never be amber.** It is Meridian's hallucination signal — a citation the model produced that retrieval cannot account for. Rendering it in precedent-amber makes a fabricated citation visually indistinguishable from a legitimate firm precedent, which is the exact laundering the calc-chain schema CHECK constraints exist to prevent, arriving through the colour layer instead. Structural invariant, not a stylistic preference.
- **Precedent surfaces are never flattened onto the normative plane.** `PrecedentPanel.tsx`/`PrecedentBadges.tsx` keep their own cordoned border/fill in every surface they appear on; the answer container they may sit beside/inside must never share their background.
- **No status or progress string may be rendered that does not correspond to a stage the pipeline actually reports.** The SSE stream currently emits no in-progress stage events (see "Standards Specialist Theming" below) — a single honest static string is correct; a timer cycling through invented stage names is not, regardless of how plausible the copy reads.
- **The Meridian cursor's animation is CSS-only, transform-based, and suppressed under `prefers-reduced-motion`.** The `§` glyph is never rotated (asymmetric side bearings make its ink box ≠ its em box, so rotation visibly wobbles it off-centre). No `requestAnimationFrame`, no JS-computed position, ever, in the token-delta path.
- **No unused colour token.** A token with no call site is an attractor for scope-drift — the next component needing *some* similar colour will reach for it, and its meaning becomes whatever that component does. Delete it; add it back, named for what the new call site actually does, when a real one demands it.
- **`--citation-unresolved` carries a border style distinct from both normative-solid and precedent-dashed** (currently dotted) — border style is a load-bearing channel in this grammar, not decoration; a hue change alone was judged insufficient to keep the hallucination signal distinguishable from precedent at a glance.
- **`role="alert"` is reserved for stream failures.** A persistent, non-failure state of a piece of content (`not_in_sources`, future abstention states) is `role="status"` — it does not interrupt, because it is the product working, not the product breaking.
- **Before using any colour token as text, check its contrast — a token existing and being audited for its *original* call site does not guarantee it clears 4.5:1 at a *new* one.** Two real failures were caught this way: `--color-accent` (2.02:1) and `--color-corpus-status-validated` (3.0:1) both fail as text despite being legitimately audited tokens; see "Standards Specialist Theming" below for the still-open resolution.
- **`document_submissions` must never become a second source of truth for corpus status.** Once a submission is linked (`corpus_id`/`corpus_document_id` both set), its caller-facing state is read live through `corpus.get_corpus(corpus_id)` via `document_intake_store.py`'s `resolve_submission_state()` — never copied, cached, or mirrored back onto the row's `state` column, and never read directly from `state` once a link exists. An unresolvable `corpus_id` must raise (`AmbiguousCorpusLinkError` → 500), never silently fall back to the stored `state` string. See "Tenant Document Intake Queue" above for the full invariant and its one known, accepted limitation (corpus-level, not document-level, granularity).
- **The Tenant Document Intake Queue's platform-staff operator endpoint, JWT/role UI, and any admin-portal frontend beyond the firm-admin upload/list surface remain deliberately unbuilt.** `is_platform_staff` gates the existing transition/reject/link endpoints only; staff act through the API directly. Do not build a platform-staff UI, a broader admin portal, seat/licence management, billing, calculator management, automated parser invocation, or notification-on-state-change as a side effect of unrelated work — each is explicitly deferred, named in "Tenant Document Intake Queue" above.
- **`public.knowledge_cards.trust_tier`/`source_origin` are immutable after insert.** The `knowledge_cards_trust_tier_immutable` trigger rejects any `UPDATE` to either column — a future verification/promotion workflow must be a new column, never a mutation of these two. `'normative'` is not a legal `trust_tier` value on this table and must never become one — nothing populates `knowledge_cards` from the corpus pipeline, and allowing it would open exactly the laundering path the anti-laundering CHECK (`knowledge_cards_firm_precedent_requires_tenant_authored`) exists to prevent. See "Firm Trust Tier" above.
- **`corpus_gate.py` must never gain a trust-tier or row-level check of any kind.** Its API is whole-corpus-only (`bind_corpus`/`promote_corpus`, both keyed by `corpus_id`) by design — confirmed structurally in "Firm Trust Tier" above and enforced by `tests/test_firm_trust_tier_corpus_gate.py`. Firm content is excluded from the normative binding path by being absent from the retrieval pipeline entirely (`knowledge_cards` is not an index category), never by a `corpus_gate` rejection. Do not add one, even for a plausible-sounding reason — this is the exact "stop and report, don't add a parallel check" case a prior prompt anticipated and this codebase now has a permanent regression test for.
- **Any table whose RLS policy resolves the caller's tenant via a subquery against `public.app_users` depends on `app_users_self_select` (`0012_app_users_self_select.sql`).** Without it, `app_users` (RLS-enabled, otherwise zero policies) silently empties that subquery for every authenticated caller, making the dependent policy deny everyone rather than scope by tenant — a real bug found and fixed while verifying "Firm Trust Tier"'s own RLS policy, which also silently broke the pre-existing `document_submissions` policy the same way. Never verify a new tenant-scoping RLS policy by checking `pg_policies` alone — prove it under a real authenticated session (`supabase-py`, anon key, sign-in), the same way `_firm_trust_tier_rls_live_check.py` does, or it can pass review while being non-functional.
- **`public.projects`/`public.clients` (Workspace project reconciliation) is the one project entity — `projects.json` is retired.** Reintroducing a second project store anywhere — a new JSON file, a parallel Postgres table, a per-feature cache shaped like a project — is an architectural violation, not a style choice. `backend/app/projects_store.py`'s `get_project(project_id)` keeps its original no-tenant-arg signature deliberately; never change it without updating `conversations.py`/`decisions.py`, which both depend on that exact contract.
- **`project_id` on `conversations`/`calc_chains` is persistence-only with respect to the engine — it must never be read by anything in `rag/`, `services/`, `calculators/`, `agent/direct_retriever.py`, or the bulk of `agent/orchestrator.py`, still enforced structurally by `tests/test_project_id_inertness.py`'s signature and full-source-scan checks.** Never conflate it with `project_info` (`backend/app/routers/query.py`'s pre-existing, unrelated field, which IS deliberately injected into `full_query` for the LLM) — see "Workspace Project Reconciliation" above for the full distinction. **Superseded in two specific respects by Decision Retrieval (2026-10-01):** `backend/app/query_logic.py` and `agent/orchestrator.py` are deliberately *not* asserted fully inert to project-derived data anymore — `query_logic.py` may receive a `decision_ranking_context` bundle (project attributes resolved in `routers/query.py`, never re-queried or extended inside `query_logic.py`) and pass it, before any engine call, to `orchestrator.set_decision_lookup_context()`; `orchestrator.py` alone then holds it in module state, readable only inside the one function that injects the firm-precedent block into a synthesis prompt. The narrowed, still-enforced invariant (project data may reach only the decision lookup, never retrieval/reranking/routing/synthesis-of-normative-content) is asserted by two AST-based tests, not a substring grep, one per file — see "Decision Retrieval" below and "Workspace Project Reconciliation"'s own supersession note for the full reasoning, including why the old blanket claims were retired rather than kept green by a naming trick, and why this note itself was revised once already when its first version understated orchestrator.py's own footprint.
- **`calc_chains.project_id` is set at insert only, never mutated by an `UPDATE`.** It is carried forward by `_fork_if_finalized()`'s existing copy-forward column list, exactly like `tenant_id`/`corpus_id`/`title` already were — never given its own separate update path, and never redesign the fork-on-write mechanism itself as a side effect of this.
- **`document_submissions.source_type` is a closed seven-value set with no `other`/`general` value — never add a catch-all.** A document that doesn't fit one of the seven existing values needs a new, deliberately-scoped source type (its own decision, its own mapping entry), never a generic bucket. This is a structural enforcement of Meridian's product-scope boundary (every document must anchor to a clause, a project, or a firm decision), not just a data-modelling preference.
- **A submission's trust tier is always derived from `source_type` via `resolve_tier()`/`SOURCE_TYPE_TIER_MAP` (`backend/app/document_intake_store.py`) — never stored on `document_submissions`, never accepted from the client.** There is no `trust_tier`/`origin_marker` column on that table by design; `POST /document-submissions` accepts those two field names only so their presence can be rejected (422), never silently ignored. Do not add a stored tier column to this table "for convenience" — see "Document Intake — Source-Type Tagging and Admissibility" for why that would be a pure drift risk with no benefit.
- **`document_submissions.source_type` is immutable after insert**, enforced by the `document_submissions_source_type_immutable` trigger — the same structural pattern as `knowledge_cards_trust_tier_immutable`. Never add a code path that updates it, even for an admin "fix a miscategorised upload" flow; the correct fix is a new submission.
- **Promotion of a document-intake submission into a `public.knowledge_cards` row is not built and must not be added as a side effect of unrelated work.** "Derived at intake, stored at promotion" is the standing rule for when that prompt does land: the tier is computed live from `source_type` at intake time, and only becomes a stored, immutable value on `knowledge_cards` (via that table's own existing trigger) at the point of promotion — never before.
- **`public.corpus_documents` is descriptive identity and edition ONLY — it must never gain a status, trust-tier, or servability column of any kind.** A registry that grows a status field is the exact parallel-authority violation Firm Trust Tier already caught once in `corpus_gate`, rebuilt in a new location. `corpus_gate.bind_corpus()` remains the sole binding authority, whole-corpus-only. `corpus_gate.py` and `backend/app/corpus_document_registry.py` must never import each other — enforced by `tests/test_corpus_document_registry_boundary.py`.
- **`corpus_documents.edition`/`standard_id` are supplied explicitly, by hand, in `_corpus_document_registry_phase2_reconcile.py`'s `RECONCILIATION_DATA` — never parsed or inferred from a filename or `document_key`.** Three incompatible year-embedding conventions and one document family with no year anywhere already exist in this codebase's own real documents; a parser for this would guess wrong. A missing edition halts reconciliation; it is never defaulted or invented.
- **The current-edition mechanism (`corpus_documents.is_current` + the `corpus_documents_one_current_edition` partial unique index) is the one definition of "current version" — any future feature needing that concept consumes it via `resolve_document(tenant_id, standard_id=...)`, never re-derives it.** The DB enforces at most one current row per `(tenant_id, standard_id)`; "at least one" is reconciliation's own invariant, not a second DB mechanism — do not add one without genuine need.
- **`resolve_document()` (`backend/app/corpus_document_registry.py`) returns identity/edition fields only — no servability/status/tier field exists on the row, and none may be added to its return shape.** Clause-level position stays `rag/indexer.py`'s `resolve_clause()`'s job, unchanged — never merge the two resolvers, and never make either call `corpus_gate`.
- **A new `public.conversations` row must always be created with a real `created_by` — never re-introduce a code path that inserts one with `created_by IS NULL`.** Enforced structurally by the `conversations_created_by_guard` trigger (`0016_conversations_ownership.sql`), not merely by convention in `pg_store.py` — an `INSERT` supplying `NULL` raises loudly. A `created_by IS NULL` row is a legacy, grandfathered value only; it must never become a way to intentionally create an "unowned" conversation going forward.
- **`conversations.created_by` can never be unset from an existing owner once set — no `UPDATE` may set it back to `NULL`.** Enforced by the same trigger. If a future feature needs to transfer or revoke ownership, that is a new, deliberately-scoped decision — never a silent nulling of this column.
- **`conversations.visibility` is computed exactly once, server-side, inside `pg_store.persist_query()`, from `project_id` alone (`'tenant'` if set, else `'private'`) — never accepted as a request parameter, never defaulted at the DB level (there is deliberately no `DEFAULT` on this column).** The only other place visibility may change is the owner-only `set_conversation_visibility()`/`PATCH /conversations/{id}/visibility` path. Never add a second call site that sets or infers visibility.
- **Attaching a conversation to a project must never implicitly change its visibility, and changing visibility must never touch `project_id`.** These are two independent actions on purpose — `set_conversation_visibility()` takes no `project_id` parameter, by design. Never merge them into a single call or endpoint.
- **`assert_conversation_owner()`, `list_conversations()`, `list_conversations_by_project()`, and `get_conversation_with_messages()` must never regress to tenant-only scoping.** All four apply the same three-way rule (owner, grandfathered `created_by IS NULL`, or `visibility='tenant'`) — this is what actually gates the live request path, since RLS is bypassed by the service-role connection every one of them uses (see "Conversation Ownership and Visibility" above). Narrowing any of the four back to a bare `tenant_id` check — even for an apparently-unrelated refactor — silently reopens a real cross-user read/write leak inside a single tenant, exactly the class of bug this feature exists to close.
- **Author attribution (`author_display_name`/`author_initials`) must never be fabricated.** `profile_store.get_display_names()` returns `None` for a user with no `full_name`/`name` set — render that as "unattributed," never a guessed name derived from an email address or organisation. A thread with `created_by IS NULL` must likewise never be attributed to anyone.
- **`decision_records`/`decisions`/`decisions.json` are three separate, unrelated systems that all happen to share the word "decision" — never merge, rename, or cross-call between them, and never reuse `decisions_store.py`/`decisions.py`/`routers/decisions.py`/bare `/decisions` as a name for anything in the `decision_records` feature.** See "Decision Records" above for the full collision history (this has already happened once before, between the other two).
- **A `decision_record_anchors` row must never be created from a citation the caller cannot prove was resolved server-side.** `decision_record_store.resolve_anchor()` MUST call `corpus_document_registry.resolve_document(tenant_id, ...)` before `rag.indexer.resolve_clause()`, in that order, always — `resolve_clause()`'s own cache is process-global, not tenant-scoped, so reversing this order silently reopens cross-tenant clause resolution with no test failing until someone re-checks it specifically. `tests/test_decision_records.py` is the permanent regression guard for this exact ordering.
- **A `decision_record_anchors` row's admissibility bar is page-required, bbox-optional — never tighten this back to requiring bbox.** A resolved-but-no-bbox clause (e.g. a table-only clause) is a legitimate anchor, matching `calc_steps_normative_requires_binding`'s own precedent; excluding it would silently make every table-anchored decision impossible to capture, including from the frontend's own `extractResolvedAnchors()` pre-fill, which deliberately does not reuse `resolveCitation()`'s stricter `ok: true` (bbox-required) state for this exact reason.
- **`decision_records`/`decision_record_anchors` rows are permanent — there is no `DELETE` path, enforced by `decision_records_undeletable`/the anchors' own append-only trigger, for every connection role including service-role.** Never add one. A correction is a new `decision_records` row with `superseded_by` set on the row it replaces (once the promotion gate exists), never an `UPDATE`/`DELETE` of an existing row's content. Any script or test that creates real `decision_records` rows against a live tenant must account for this being permanent — see `tests/test_decision_records_live.py`'s own header comment for the raw-SQL-plus-rollback technique that avoids it.
- **`decision_records.question`/`.decision`/`.rationale` become immutable the moment `status` leaves `'candidate'`, and `.trust_tier`/`.source_origin` are immutable from the moment of insert.** Both are enforced by DB triggers, not just application code — never bypass either by writing raw SQL that skips `decision_record_store.py`'s own functions outside of the disposable/test scripts already exempted elsewhere in this file.
- **`card_gate.py` is the sole authority for status transitions on any tenant-knowledge card table (`decision_records` today) — never `UPDATE` a card's `status` column directly from anywhere else.** Enforced structurally by both the `decision_records_status_transition_guard` DB trigger (the `SET LOCAL app.pending_transition_id` backstop) and `tests/test_card_gate_boundary.py`'s grep-based scan. See "Promotion Gate" below.
- **`card_gate.py` must never call, import, or be called by `corpus_gate.py`, and must never gain any influence over normative binding.** Its entire API is card-review-lifecycle only (`transition()`/`get_transition_history()`), keyed by `(card_kind, card_id, tenant_id)` — the same "two independent authorities, never conflated" pattern already established between `corpus_gate`/`resolve_clause()`/`resolve_document()`. A card reaching `canonical` status changes nothing about what the standards answer stream can cite.
- **`calc_snapshot` is a recognized `card_kind` value with no backing table — `_CARD_KIND_TABLE_MAP` deliberately omits it, and `transition()` raises `CardKindNotYetImplementedError` for it.** `public.calc_chains.status` (`draft`/`finalized`) is a separate, already-complete lifecycle incompatible with the 6-value card-gate machine — never wire it into `card_gate`, and never add a `calc_chains` row to `_CARD_KIND_TABLE_MAP`. The real future path is a finalized calc chain being materialized into a *separate* card row, a deferred Knowledge-Hub-fold follow-on.
- **`actor_kind` must never be accepted from an HTTP request body.** `CardTransitionRequest` has no `actor_kind` field and uses `extra="forbid"` — `routers/cards.py` hardcodes `actor_kind="user"` server-side on every call. If a future `"system"` actor is ever needed (e.g. an automated promotion), that caller must invoke `card_gate.transition()` in-process, never through this endpoint.
- **Capabilities (`can_review`/`can_approve`) are always re-resolved live from `public.app_users` inside `transition()` itself — never trust a capability value passed in by the caller, cached from an earlier check, or read from a JWT claim.** This is what makes same-card separation (see below) and every other capability check structurally unspoofable.
- **Same-card separation — the actor who authored a card's own `candidate→reviewed` transition can never also perform that same card's `reviewed→canonical` transition — is enforced only on that one edge, inside `transition()`, by a live query against `card_transitions`.** Never relax this to "any reviewer/approver pair" or extend/restrict it to other edges without re-deriving the rule from the status machine in "Promotion Gate" below.
- **`card_transitions` rows are permanent and append-only — the `card_transitions_append_only` trigger rejects every `UPDATE`/`DELETE`, for every connection role.** Never add a correction path that mutates a transition row; a wrong or accidental transition is represented by a later, real transition, not a fix to the historical record.
- **`calc_reviews.snapshot_id` must always reference a *finalized* `calc_chains` row — reviewing a draft chain is rejected structurally, not just by convention.** Enforced by the `calc_reviews_validate_insert` DB trigger and, first, by `calc_review_store._require_finalized_snapshot()`. Never weaken this to "any chain" — a draft's content can still change in place, so a review attached to one would have no stable target.
- **`calc_reviews` rows are permanent and append-only except `promoted_decision_id`, which may be set exactly once (`NULL` → a real value) and never changed again.** Enforced by `calc_reviews_append_only`. Never add an edit/delete path for a review's own verdict or comment — a correction is a new review row, never a mutation of an existing one.
- **A promoted decision's anchors must always be validated against the snapshot's own resolved (`trust_tier='normative'`) input-step citations — never trust a client-supplied `(document_id, clause_id)` pair, and never derive an anchor from drafted or hand-typed text.** `calc_review_store.promote_review()`'s anchor list comes solely from the caller's explicit `selected_anchors` argument; `tests/test_calc_reviews_live.py`'s `test_clause_reference_mentioned_only_in_drafted_text_is_never_auto_anchored` is the permanent regression guard for this exact property.
- **`services/calc_review_drafting.py` must never gain a Postgres connection, and its tool schema must never gain a clause-reference/anchor field.** Both are structurally enforced today (no `get_connection`/`psycopg2` import in the module at all; the tool schema has exactly `{question, decision, rationale}`) and proven by `tests/test_calc_review_drafting.py`. This is the real guarantee behind "a draft never persists without the promote call" and "the model can never produce a citation" — not application-level discipline alone.
- **The `_conn` testing-only seam on `card_gate.transition()`, `calc_review_store.create_review()`, and `calc_review_store.promote_review()` must never be passed by a real caller.** Each function's own docstring says so explicitly. It exists solely so a permanent regression suite can exercise real validation logic against live Postgres inside a rollback-only transaction, for tables whose real rows can never be deleted.
- **A `[decision:<id>]` span must never fall into the clause-citation resolution path, in either frontend parser.** `citations.ts`'s `resolveCitation()` and `MessageContent.tsx`'s citation-class assignment both have an early, explicit branch (`isDecisionCitation()`/`parsed.kind === "decision"`) that runs BEFORE any `.clause-ref`/hallucination-notice logic — enforced by a permanent regression test (`citations.decision-citation.test.mts`), not merely by the branch existing today. Rendering a legitimate firm-precedent citation as Meridian's red hallucination signal is precisely inverted meaning — the worst failure mode this feature could ship, and the reason the test exists at all, not just the branch.
- **`_inject_decision_precedent_context()` (and anything that calls `lookup_canonical_decisions()`) must only ever read the `synthesis` bucket when building the model's prompt.** `additional`/`earlier_edition`/`needs_review` are side-panel-only by construction — never add a code path that injects any of the other three buckets into a synthesis prompt, regardless of how plausible-sounding the reason (e.g. "show the user why it's excluded" belongs in the frontend side panel, never in what the model sees).
- **`--color-decision-block` is not, and must never become, a fifth corpus-trust-axis value.** A `decision_records` row is a firm POSITION about a corpus source, not a source in the corpus — it has no legitimate claim on the axis that is deliberately closed at three (`--normative`/`--precedent`/`--color-firm-precedent`). This token is block-level container chrome only; a citation inside a decision's own rationale text keeps its normal corpus-trust colour, unchanged.
- **`agent/normative_claim_check.py`'s anti-laundering check never auto-rewrites an answer and never blocks/fails a query.** It is a heuristic flag for visibility (logged loudly, recorded in instrumentation) — treating a flagged sentence as ground truth, or wiring it to alter/withhold the response, would be a new, unreviewed decision, not an extension of what this module was built to do.
- **Decision Retrieval is excluded from `agent/orchestrator.py`'s `_run_concise_direct()` — do not silently wire it in as a side effect of unrelated concise-mode work.** This is a deliberately named, golden-set-tracked gap (`DR4`, shared with the Firm Precedent Register's identical, older gap), not an oversight; closing it is its own, separately-scoped prompt (it needs real design for how/whether a firm-precedent block fits concise mode's much shorter output, not just a call-site addition).

---

## Promotion Gate — `card_gate` as sole authority for tenant knowledge status

Generic, DB-and-Python-enforced status-transition authority for tenant-authored knowledge cards —
review lifecycle only, never a normative-binding decision. `decision_records` (see "Decision Records"
above) is the first real `card_kind`; `calc_snapshot` is registered as a recognized kind but has no
backing table yet (see below) — the mechanism is built generic over card kind from day one, not
retrofitted once a second kind exists.

**The one property this whole feature exists for, stated the same way `corpus_gate.py`'s own opening
line states its property**: no card's `status` column is ever written except through `card_gate.transition()`,
and every transition it performs is permanently logged in `card_transitions`, with the acting user's
live-resolved capability and (on the one edge where it matters) same-card separation checked before the
write, never after.

### The status machine (6 statuses, 8 edges)

```
candidate ──review──▶ reviewed ──approve──▶ canonical
    │                     │                     │
  reject                reject              needs_review (flag for re-review)
    ▼                     ▼                     │
 rejected              rejected          ┌───────┴────────┐
                                          ▼                ▼
                                     canonical         superseded
                                     (re-approve)   (retire, no successor edge)
                                                          ▲
                                                          │
                                                     canonical
                                                  (direct supersede)
```

The 8 edges: `candidate→reviewed`, `candidate→rejected`, `reviewed→canonical`, `reviewed→rejected`,
`canonical→needs_review`, `needs_review→canonical`, `needs_review→superseded`, `canonical→superseded`.
Every other `(from, to)` pair — including any attempt to leave `rejected`/`superseded`, or to skip a
step (`candidate→canonical` directly) — raises `IllegalTransitionError`. The 6 statuses widen
`decision_records.status`'s original `CHECK` (which pinned it to `'candidate'` only, named
`decision_records_status_candidate_only` specifically so this feature could `DROP`/`ADD` it by name —
see "Decision Records" above) to `decision_records_status_check CHECK (status IN ('candidate',
'reviewed', 'canonical', 'needs_review', 'superseded', 'rejected'))`.

**The machine is mirrored independently in two places, by design, kept in sync by convention** — the
same duality pattern `document_intake_store.py`'s `SOURCE_TYPE_TIER_MAP` already established for a
different closed set: `card_gate.py`'s Python `_STATUS_MACHINE` dict (the one place application logic
reads it) and `0019_card_gate.sql`'s `card_transitions_pair_check` CHECK constraint (a 16-tuple
`IN`-list covering both `'decision'` and `'calc_snapshot'` × the 8 edges each — the DB backstop, which
must independently reject the same illegal pairs even if `card_gate.py` itself were bypassed).

### Schema (`supabase/migrations/0019_card_gate.sql`)

`public.card_transitions` — `id`, `tenant_id` FK→`tenants`, `card_kind` text, `card_id` uuid
(**no FK** — polymorphic across card kinds, the same "no stable target table to reference" reasoning
`document_submissions.corpus_document_id`/`calc_steps.document_id` already established elsewhere in
this codebase for a free-text/untyped identity), `from_status`, `to_status`, `actor_kind` (default
`'user'`), `actor_id` (FK→`auth.users`, nullable), `note` (nullable), `created_at`. Four CHECK
constraints: `card_transitions_actor_kind_check` (`'user'`/`'system'` only),
`card_transitions_actor_id_matches_kind` (`'user'` requires `actor_id` set, `'system'` requires it
null), `card_transitions_pair_check` (the 16-tuple machine mirror above), and
`card_transitions_note_required_check` (`btrim(note) <> ''` required for any transition *into*
`'rejected'`, or for `needs_review→canonical` specifically — a re-approval after a flagged re-review
needs the same accountability a rejection does).

**Append-only, unconditionally**: `card_transitions_append_only`/`reject_card_transitions_mutation()`
rejects every `UPDATE`/`DELETE`, same structural pattern as `decision_record_anchors`'s own append-only
trigger — no grandfather-clause branch, since every `card_transitions` row is append-only from this
table's first row.

`public.app_users` gained `can_review boolean NOT NULL DEFAULT false` and `can_approve boolean NOT NULL
DEFAULT false` — additive booleans on existing tenant membership, per the prompt's own recommended
capability model, not a new role value and not a new table. Deliberately orthogonal to `role`
(`'tester'`/`'admin'`, binding-mode-relevant — see "Auth & Entitlements") and to `is_platform_staff`
(cross-tenant, Tenant Document Intake Queue) — three independent boolean/enum axes on the same row,
none of them derivable from the others.

### The DB backstop — `SET LOCAL` + `current_setting()`, not a bare `EXISTS`

`enforce_decision_record_status_transition()` / `decision_records_status_transition_guard` (a `BEFORE
UPDATE` trigger on `decision_records`) is the structural guarantee that `card_gate.transition()`'s own
Python validation can never be bypassed by a stray `UPDATE decision_records SET status = ...` from
anywhere else — including future code that forgets this rule exists. A bare `EXISTS (SELECT 1 FROM
card_transitions WHERE card_id = NEW.id AND from_status = OLD.status AND to_status = NEW.status)` was
considered and rejected: it would pass for a **stale, previously-real** transition row of the same
`(from, to)` pair (e.g. a genuine `needs_review→canonical` transition logged during an earlier review
cycle), letting a later, unrelated direct `UPDATE` "reuse" that old row's existence to skip logging a
new one. The real mechanism: `card_gate.transition()` issues `SET LOCAL app.pending_transition_id =
'<uuid>'` immediately before **both** the `card_transitions` INSERT and the card table's own status
`UPDATE`, in the same transaction; the trigger checks `current_setting('app.pending_transition_id',
true)` matches a `card_transitions` row inserted in *this* transaction with exactly this `card_id`/
`from_status`/`to_status`. Proven live, not just designed: reusing a stale transition id for a
different, wrong `(from, to)` pair on a follow-up direct `UPDATE` correctly fails.

### `card_gate.py` (repo root, alongside `corpus_gate.py`/`db.py`/`models.py`)

```python
_KNOWN_CARD_KINDS = frozenset({"decision", "calc_snapshot"})
_KNOWN_STATUSES = frozenset({"candidate", "reviewed", "canonical", "needs_review", "superseded", "rejected"})
_KNOWN_ACTOR_KINDS = frozenset({"user", "system"})
_CARD_KIND_TABLE_MAP: dict[str, str] = {"decision": "decision_records"}   # calc_snapshot deliberately absent
```

Exception hierarchy, all under `CardGateError`: `UnknownCardKindError`, `UnknownStatusError`,
`UnknownActorKindError`, `CardKindNotYetImplementedError` (raised for `calc_snapshot` — recognized as a
valid kind, just has no backing table yet), `CardNotFoundError`, `IllegalTransitionError`,
`InsufficientCapabilityError`, `SameCardSeparationError`, `NoteRequiredError`, `InvalidSuccessorError`.

`_TransitionRule` (frozen dataclass: `requires_any_of`, `note_required`, `allow_system_actor`,
`same_card_separation`) and `_STATUS_MACHINE` (one rule per edge) are the Python mirror of the DB's
`card_transitions_pair_check` — `reviewed→canonical` is the sole edge with `same_card_separation=True`.

`transition(card_kind, card_id, to_status, *, tenant_id, actor_kind="user", actor_user_id=None,
note=None, successor_card_id=None, _conn=None) -> dict` — every unknown-value/malformed-input check
(`UnknownCardKindError`/`UnknownStatusError`/`UnknownActorKindError`/actor-kind-vs-actor-id mismatch/
`CardKindNotYetImplementedError`/successor-required-vs-forbidden) raises **before** `get_connection()`
is ever called — proven by `tests/test_card_gate.py`'s 8 DB-free tests. Once past validation: `SELECT
... FOR UPDATE` the card row (tenant-scoped), look up the edge in `_STATUS_MACHINE` (unknown pair →
`IllegalTransitionError`), live-query `app_users` for the acting user's `can_review`/`can_approve`
against `rule.requires_any_of` (→ `InsufficientCapabilityError`), same-card-separation query when
`rule.same_card_separation` (→ `SameCardSeparationError`), note-required check (→ `NoteRequiredError`),
successor validation for `to_status="superseded"`, then `SET LOCAL` + the `card_transitions` INSERT +
the card table's status `UPDATE` (setting `superseded_by` too when superseding), all in the caller's
transaction.

**`_conn` is a testing-only seam, not a general parameter — its own docstring says so explicitly
("never pass this from a real caller").** When provided, `transition()` uses the caller's connection
instead of opening its own, and never commits or closes it (`owns_connection = _conn is None` gates
both). This lets `tests/test_card_gate_live.py` wrap a call to the **real** `transition()` function —
exercising real SQL, real capability queries, real same-card-separation logic — inside its own
`SAVEPOINT`/`ROLLBACK`, proving genuine behaviour against live Postgres without ever committing
permanent data. This matters specifically because `decision_records`/`card_transitions` rows are both
undeletable by design (see "Decision Records" above) — without this seam, a permanent regression suite
covering `card_gate` would either need to accept permanent test rows on every CI run (unacceptable at
scale) or fall back to mocking, which proves nothing about the real trigger/constraint interaction this
feature's entire value proposition depends on.

`get_transition_history(card_kind, card_id, tenant_id) -> list[dict]` — a plain read against
`card_transitions`, tenant-scoped. Raises `UnknownCardKindError` for a bad kind, but **not**
`CardKindNotYetImplementedError` for `calc_snapshot` — a read against a kind with zero rows is
harmless and correctly returns `[]`; only a *write* needs a backing table to write to.

### Capability model and same-card separation

`can_review`/`can_approve` are plain, additive booleans on `app_users` — the prompt's own recommended
model, confirmed over the alternative (a separate `card_reviewers` table) because a reviewer/approver
is a property of tenant membership, not a card-specific grant, and this codebase already has exactly
one place tenant membership lives. **A user can hold both flags simultaneously** (a small firm with
few staff) — this is legal and expected; same-card separation is enforced *per card*, not by forbidding
a user from ever holding both capabilities.

**Same-card separation, precisely**: on the `reviewed→canonical` edge only, `transition()` queries
whether the acting user is the `actor_id` of *this specific card's own* `candidate→reviewed`
`card_transitions` row. If so, `SameCardSeparationError` — the same person cannot review and approve
their own review of the same card, even if they hold both capabilities. A different reviewer's
`reviewed→canonical` approval on the same card succeeds normally, as does the same user's approval on
a *different* card they didn't review. **No override exists for small pilot firms** — confirmed with
the user explicitly during Phase 0; separation is always enforced, full stop.

**Proving this required a genuine second, distinct real actor** — `app_users.user_id` has a real FK to
`auth.users(id)`, so a synthetic/fake uuid can never stand in for a second reviewer/approver in a live
test. `tests/test_card_gate_live.py` creates a real throwaway Supabase auth account
(`admin_client.auth.admin.create_user()`/`delete_user()`, the same pattern `_card_gate_phase2_live_check.py`
established during development) for its distinct-actors happy-path test, and separately grants the
existing test user *both* capabilities for the same-card-separation test specifically — granting only
`can_review` would make that test fail on `InsufficientCapabilityError` instead of
`SameCardSeparationError`, testing the wrong rule (a real bug caught and fixed during Phase 2 of this
feature's own development).

### API (`backend/app/routers/cards.py`)

| Endpoint | Notes |
|---|---|
| `POST /cards/{kind}/{card_id}/transition` | Body: `to_status`, `note`, `successor_card_id` — **no `actor_kind` field**, `extra="forbid"`. Server hardcodes `actor_kind="user"`. |
| `GET /cards/{kind}/{card_id}/transitions` | Full transition history for one card, tenant-scoped. |
| `GET /review-queue` | The acting user's own review queue — see below. |

`_map_card_gate_error()` is the one shared exception→HTTP mapper: `CardNotFoundError`→404,
`InsufficientCapabilityError`/`SameCardSeparationError`→403, everything else (`IllegalTransitionError`,
`NoteRequiredError`, `InvalidSuccessorError`, `UnknownStatusError`, `CardKindNotYetImplementedError`)→422.

`decision_record_store.list_review_queue(tenant_id, user_id)` — resolves the caller's live capabilities,
unions the matching statuses (`candidate` if `can_review`; `reviewed` + `needs_review` if `can_approve`),
batch-fetches the matching `decision_records` rows, their anchors, and author display names (never a
per-row round trip). **A real bug found and fixed here**: the anchors query originally compared a
Python list of `str` decision ids against a real `uuid` column with no cast
(`psycopg2.errors.UndefinedFunction: operator does not exist: uuid = text`) — fixed with an explicit
`WHERE a.decision_id = ANY(%s::uuid[])` cast.

### Tenant capability management (`backend/app/tenant_members_store.py`, `routers/tenant_members.py`)

The **first tenant-scoped member-management surface in this codebase** — Phase 0 confirmed no
"list tenant members" endpoint existed anywhere before this feature. `GET /me/tenant-members` (any
tenant member may list, for visibility) and `PATCH /me/tenant-members/{user_id}` (admin-only,
`_require_admin(ctx)` — 403 if `ctx.role != "admin"`) with a partial-update body (`can_review`/
`can_approve`, either or both, `extra="forbid"`). `list_tenant_members()`/`set_member_capabilities()`
are tenant-scoped by construction, using `profile_store.get_display_names()`/`compute_initials()` (the
same author-attribution helpers "Conversation Ownership and Visibility" built) for display names.

### Frontend

`StatusChip.tsx` — deliberately **neutral styling for every status except `rejected`**, which reuses
the pre-existing generic `--color-error` token. Explicitly flagged, not a silent omission: this
codebase's four governed colour axes (corpus trust / citation resolution / field-provenance /
corpus-binding-status — see "Standards Specialist Theming") don't cover "review workflow state," and
adding a fifth axis needs its own review per Hard Constraints — this follows the exact precedent
`SubmissionStateBadge.tsx` (Tenant Document Intake Queue) already established for an identical
"workflow state doesn't fit the four axes" situation.

`CardTransitionControls.tsx` — `ACTIONS_BY_STATUS` (candidate: Review/Reject; reviewed: Approve/Reject;
needs_review: Approve-only, note required) is a **UX courtesy mirror only, never authoritative** — the
server's own rejection (422/403) is the real enforcement, consistent with this codebase's established
"app-layer validation is a courtesy, the DB/server is the real authority" convention (see "Workspace
Project Reconciliation" for the same pattern elsewhere). Two-state component (action buttons /
note-entry form); `onTransitioned` triggers the parent's refetch.

`frontend/app/(app)/review-queue/page.tsx` — fetches `getReviewQueue()` + `listProjects()` (name
resolution), renders each item with its question/decision/rationale/clause anchors/project/author/
source and embeds `CardTransitionControls`. Sidebar entry added to `AppRail.tsx`'s `NAV_ITEMS`, same
minimal-addition pattern established by the Firm Precedent Register / Tenant Document Intake Queue
sidebar entries.

`SettingsFooterPopover.tsx` gained a `TeamCapabilitiesSection()` — fetches the caller's own profile,
renders **`null` entirely** (not disabled/greyed) for a non-admin caller, matching the backend's own
403 boundary; for an admin, lists tenant members with inline `can_review`/`can_approve` checkboxes
calling `updateTenantMemberCapabilities()` per toggle.

### Tests

`tests/test_card_gate.py` (8, DB-free) — every validation-before-DB-touch path: unknown card kind/
status/actor_kind, actor_id/actor_kind mismatches, `superseded_by` presence/absence rules,
`calc_snapshot` correctly raising `CardKindNotYetImplementedError`.

`tests/test_card_gate_boundary.py` (2, DB-free) — a grep-based structural guard proving no code outside
`card_gate.py` writes a card table's `status` column directly, plus a non-vacuity check using a
**synthetic** offending string (not `card_gate.py`'s own source — its real `UPDATE` uses an f-string
`public.{table}` table-name interpolation a literal-text grep can't recognize, so the sanity check
can't reuse the module's own source without producing a false pass).

`tests/test_card_gate_live.py` (9, live Postgres, **permanent regression suite, zero new rows per
run**) — full happy path with two genuinely distinct real actors (`candidate→reviewed→canonical→
needs_review→canonical`), supersession + `superseded_by`, illegal-pair rejection, insufficient-
capability rejection, same-card-separation rejection, a raw-SQL direct status `UPDATE` bypassing
`card_gate` correctly failing the DB backstop trigger, `card_transitions` rejecting `UPDATE`/`DELETE`,
and content immutability firing once a card leaves `candidate`. Uses the `_conn` seam
(`SAVEPOINT`/`ROLLBACK`) throughout — despite exercising real capability checks against a genuine
second Supabase auth account created/deleted per run, it leaves zero permanent rows, unlike this
feature's own disposable Phase 1–4 verification scripts (`_card_gate_phase1_apply.py` through
`_card_gate_phase4_tenant_members_check.py`), which did commit a small, accepted number of permanent
rows into `pw-verify-test` per this codebase's established convention.

**Golden-set eval deliberately not run** — same established deferral convention as every other
non-retrieval feature in this codebase (Workspace Project Reconciliation, Document Intake, Conversation
Ownership, Decision Records): zero files in `agent/`/`rag/`/`services/`/`calculators/` changed by this
feature, so there is nothing a paid `scripts/run_evals.py` run would regress-test that this suite
doesn't already structurally cover.

### Deliberately out of scope (per the originating prompt, not started, not scaffolded)

Calc-snapshot promotion into retrieval (a `canonical` card is never read by `agent/`/`rag/` — review
status changes nothing about what the standards answer stream can cite, per the Firm Trust Tier
precedent this feature reuses); tenant-scoped boards; notifications on status change; capture-from-
calc-review as a dedicated surface; decision retrieval (surfacing `canonical` decisions back into the
Standards Specialist answer stream); and version-aware decay. Each would be its own, separately-scoped
prompt — none of the schema or code here leans toward any of them beyond the generic `card_kind`
design already required for `decision`/`calc_snapshot`.

---

## Standards Specialist Theming (light/dark, colour tokens, Meridian cursor)

Presentation-layer prompt: introduced a semantic colour-token layer (app-wide), light/dark themes,
Standards Specialist surface unification (the streamed answer now sits directly in the reading
field instead of inside a `bone` card), the `§` glyph promoted to an animated streaming cursor, and
`Thinking...` replaced with an honest static status string. Additive to retrieval, `corpus_gate`,
and the agent paths throughout — confirmed via `git diff --stat` (empty on `backend/app/query_logic.py`,
`backend/app/sse.py`, `corpus_gate.py`, `rag/`, `agent/`, `calculators/`, `services/`) and, since that
diff also carries substantial pre-existing uncommitted work from earlier sessions, cross-checked via
file mtimes — none of those backend files carry this prompt's own session date.

### Colour Token System

Two-layer system in `frontend/app/globals.css`. **Primitives** (`--color-cream`, `--color-pine-900`,
`--color-ink`, etc.) are the original Prompt-27 brand palette, unchanged, kept as raw values components
should no longer reference directly. **Semantics** sit on top, naming a *role* — `--color-surface`,
`--color-normative`, `--color-precedent-ink`, etc. — so `[data-theme="dark"]` can override the semantic
layer alone, with zero call-site changes.

**Four independent axes, governed separately — never conflate them.** Tokens on different axes may
share a light-mode value by coincidence (several started life as the same stock Tailwind amber); they
must never be aliased to each other, because dark mode moves them independently and they answer
different questions:

1. **Corpus trust** — where content comes from. Three values as of the Firm trust tier prompt (was a
   closed set of two — "a third state requires review before being added," and this was that review):
   `--color-normative` (pine, solid border/fill), `--color-precedent`/`--color-precedent-subtle`/
   `--color-precedent-ink` (amber, dashed), and `--color-firm-precedent`/`-subtle`/`-ink` (bone, solid
   fill, pine-700 border — never dashed, never pine-900-solid, so it stays unambiguous against both of
   the other two at a glance). See "Firm Trust Tier" below for the full reasoning and scope (it is
   `public.knowledge_cards.trust_tier` only — not a change to what `--normative`/`--precedent` mean or
   where they're used elsewhere).
2. **Citation resolution** — whether a citation could be grounded, orthogonal to trust (a citation can
   be normative-and-resolved, normative-and-unresolvable, precedent-and-resolved, etc.).
   `--citation-resolved` has no token at all — a resolved citation is just ordinary `.clause-ref` text.
   `--color-citation-no-position`/`-subtle`/`-ink` (sky) = the citation is verified, its position on the
   page just couldn't be captured. `--color-citation-unresolved`/`-subtle`/`-ink` (red, **dotted
   border**) = Meridian's hallucination signal — the model cited something retrieval never surfaced.
   **This is a permanent, structural invariant, not a styling preference: it must never render in
   amber, and must never be visually confusable with `--color-precedent` even at a fast glance.**
   Rendering a fabricated citation in precedent-amber would make it indistinguishable from a
   legitimate firm precedent — the same laundering the calc-chain schema CHECK constraints prevent,
   arriving through the colour layer instead. Verified live, both themes: solid/dashed/**dotted** border
   styles plus the red/amber hue split together make the two states distinguishable at a glance, not
   just on inspection (see `WorkspaceConversation.tsx`'s `not_in_sources` notice).
3. **Field-provenance** (`--color-field-stated`/`-default`/`-missing`/`-ambiguous`) — where a compute-step
   or extraction-card form value came from. Adopted (`ExtractionCard.tsx`, `ComputeStepForm.tsx`).
4. **Corpus/binding status** (`--color-corpus-status-production`/`-validated`/`-draft`/`-unknown`).
   Adopted (`settings/page.tsx`) except `-validated` — see the contrast finding below.

**Adopted** (both themes): surfaces/text, the full corpus-trust axis, `--color-citation-no-position`
and `--color-citation-unresolved` (all three each), the field-provenance axis, three of the four
corpus-status states, the app shell, every trust-tier call site, `--color-input-surface` (auth pages),
and `--color-on-normative` — see below for the one pairing rule that matters when adopting it.

**No unused tokens.** Every token defined in `globals.css` has at least one real call site as of this
follow-on's completion (`--color-accent` is the sole partial exception — defined and structurally
sound, but not usable as text/border at its two call sites; see below). A token with no call site is
an attractor: the next component needing *some* similar colour will reach for it, and its meaning
becomes whatever that component does. Don't add one speculatively.

**Two real contrast findings, deliberately left unadopted, not silently patched:**
- **`--color-corpus-status-validated` (amber-600) measures 3.0:1 against `--color-surface`** — the
  identical under-the-floor value `--color-precedent` had *before* its own amber-600→700 fix earlier
  in this feature. Fails as text (needs 4.5:1); the pre-existing raw amber-700 it would have replaced
  already cleared that bar. Left on raw Tailwind at all three of its would-be call sites
  (`settings/page.tsx`'s "Validated" badge and "Unverified" chip, `PdfViewerPanel.tsx`'s
  corpus-watermark notice, `ContextBar.tsx`'s validation indicator) rather than shipping a contrast
  regression. `production`/`draft`/`unknown` all measure 4.7–7.2:1 and are fully adopted — this is
  isolated to `-validated` specifically.
- **`--color-accent` (amber-500) measures 2.02:1** against both `--color-surface` and its own
  `amber-50` hover fill — fails even the 3:1 UI-boundary threshold, let alone 4.5:1 for text. The
  original code at both its call sites (`KnowledgeFacetRail.tsx`'s active-tag pill,
  `MessageContent.tsx`'s citation hover/focus) used amber-500 for border and a *separately chosen*,
  much darker amber-900 for text — a single-value token structurally can't reproduce that split.
  Left unadopted at both.

Both need one of: an `-ink` companion token (matching the `--color-precedent-ink` pattern), or the
base value moving darker (matching `--color-precedent`'s own amber-600→700 precedent). Not decided
here — flagged for the next round rather than guessed at.

**A bug pattern hit three times across this feature and its follow-on, worth internalising before
touching any of the above again**: adopting a container's background without *also* converting every
text node inside it — including labels with **no colour class at all**, which silently inherit
`body`'s theme-aware colour rather than staying pinned to their own still-unadopted card — produces
text that's legible in light mode and nearly invisible in dark. Hit on `PrecedentPanel.tsx`'s
decision-statement text, again on `/precedents`' own card list, and a third time as a genuinely
pre-existing bug in `ExtractionCard.tsx`/`ComputeStepForm.tsx`'s field labels (present since `body{}`
first became theme-aware, just never visually tested in dark until this follow-on). When adopting a
surface, every text node inside it — explicitly coloured or not — moves with it in the same edit.
A fourth variant: `--color-on-normative` is calibrated to pair with `--color-normative` specifically
(which lifts in dark) — pairing it with the *static* `--color-pine-900` primitive instead (as the
three auth-page submit buttons initially did) produces dark-on-dark once dark mode lifts one side of
the pair and not the other. If a button's text moves to `--color-on-normative`, its background moves
to `--color-normative`, together, not separately.

### Dark Mode Mechanics

- `[data-theme="dark"]` in `globals.css`, same semantic names as light, no new call sites anywhere.
- `frontend/lib/theme.ts` — `ThemePreference` is `"system" | "light" | "dark"`; **"system" is
  represented by the *absence* of the `meridian-theme` localStorage key**, never a stored literal, so
  a stale value can never linger and diverge from actually following the OS.
  `PRE_HYDRATION_THEME_SCRIPT` is inlined verbatim into `app/layout.tsx` via a `<script
  dangerouslySetInnerHTML>` in `<head>` — runs before hydration, not in a `useEffect`, to avoid a
  flash of the wrong theme. `<html>` carries `suppressHydrationWarning` for this specific, deliberate
  reason (React will otherwise warn that server-rendered markup doesn't match the DOM at hydration
  time — true and expected, since the script's whole purpose is to set `data-theme` in that gap).
- `frontend/components/ThemeToggle.tsx` — three-state control (system/light/dark) in `ContextBar.tsx`,
  not a binary switch, since a binary switch can't express "follow the OS." Listens for
  `prefers-color-scheme` changes and re-applies only when the user is currently on "system" — an
  explicit override is never silently clobbered by an OS-level change.
- **`--color-surface-recessed` inverts its relationship to `--color-surface` between themes** — darker
  than surface in light (chrome recedes), lighter than surface in dark (same "recessed" *reading*,
  opposite *value* direction). `--color-input-surface` is a further, distinct step again — forms need
  to read as raised/interactive, not just "a different flat colour."
- **Dark values were re-derived, not inverted**, and required their own contrast audit — see the
  session's Phase 1/Phase 2 reports for the full hand-computed WCAG ratio table. Two structural
  findings worth preserving here:
  - `--color-on-normative` is **not** cream in dark mode — it's `--color-surface` itself (deep
    charcoal text on lifted pine). Cream-on-lifted-pine measures 2.76:1 and fails outright; this was
    confirmed by computing it, not assumed.
  - Sky (`--color-citation-no-position`) had to be pushed distinctly *blue*, not just *lighter*, in
    dark mode — an earlier candidate value sat too close in luminance to lifted pine and risked the
    teal-convergence failure mode the theming prompt's "Check B" existed to catch. Verified via a
    dedicated swatch render (pine/amber/sky/red side by side in dark), not just the arithmetic.

### The Meridian Cursor

`frontend/components/MeridianMark.tsx` — the `§` glyph, one component replacing five previously
hand-rolled occurrences (`Chat.tsx`, `AppRail.tsx`, `ContextBar.tsx`, `ChainReviewSheet.tsx`,
`CalculatorsTabs.tsx`). No SVG asset exists or was created — this remains the literal Unicode
section-sign character, set in Cormorant. Takes an optional `size`; never sets its own colour,
relying on inheritance from whatever wraps it (every call site already carried the right colour on
that wrapper).

Two independent realisations of the same glyph, per the standing prohibition against JS-computed
position in the token-delta path:

- **`frontend/components/MeridianIdleCursor.tsx`** — a real, focusable `<button>` at the composer
  (mounted only while no query is in flight), with a hover/keyboard-focus tooltip
  ("Hi, I'm Meridian. How can I help?"), `Escape`-dismissible. The glyph itself is `aria-hidden`
  (no semantic content); the button carries its own `aria-label="Meridian"` so a screen-reader user
  tabbing through doesn't land on a silent, focusable dead stop — a deliberate reading of "the idle
  mark is aria-hidden" as applying to the glyph, not the whole interactive control.
- **`.meridian-cursor::after`** (`globals.css`) — the loading/streaming/settled states, a `::after`
  pseudo-element, never an inline `<span>`. Confirmed live: selecting and copying a finished answer's
  text yields no trailing `§` in either the DOM `Selection` or the system clipboard, and the glyph is
  never announced by assistive tech, both because pseudo-element content is outside the accessibility
  tree and outside text selection entirely — not a convention, a property of the mechanism. Applied
  by `Chat.tsx` to the loading placeholder (`is-loading`, breathing pulse — opacity+scale,
  transform-only, never rotated, since `§`'s asymmetric side bearings make rotation wobble it visibly
  off-centre) and by `MessageContent.tsx` to its own answer `<p>` during streaming (`is-streaming`,
  low-amplitude vertical bob, <2px). **Settled has no class of its own** — removing `is-streaming`
  drops opacity back to the base rule's `0`, and only the base rule carries the `transition:
  opacity 400ms ease-out`, so "fade out" and "never stays parked" both fall out of one CSS rule.
  Caught and fixed live: an early version dropped the *entire* `meridian-cursor` class (not just
  `is-streaming`) once a message finished, which deleted the transition along with it — the cursor
  vanished instantly instead of fading. The base class must always stay present; only the state
  class toggles.
- `prefers-reduced-motion: reduce` — loading drops to `opacity: 0` (no static substitute; the status
  text below communicates "something is happening" instead), streaming keeps the glyph visible but
  drops the bob, and idle's blink is dropped too (a deliberate choice, not the only valid one — the
  prompt allowed "blink, or nothing"; picked "nothing" since, unlike the pre-existing marquee which
  pauses on hover, this animation runs continuously beside the primary input control).

### Status Text

`Thinking...` → **"Preparing your answer…"**, one fixed honest string, `role="status"` +
`aria-live="polite"`. Not a per-query or per-route variant, and explicitly not a timer cycling through
invented pipeline stages — confirmed during recon that the SSE stream emits no in-progress stage
events at all (`meta` fires once, after routing has already resolved; nothing marks
retrieval/clause-resolution/drafting as "happening now"). Mount/unmount condition itself was
untouched — already correct before this prompt, since `query_logic.py` buffers the ReAct trace
server-side and never emits a `token` event before its own `Answer:`-marker check passes, so
"first token received" and "marker buffer flushed" are the same instant client-side.

**Named, not solved**: the silent window between `meta` and first token is 30–120s on agent/detailed
routes, and one static string plus a pulsing glyph is thin cover for a wait that long — exactly the
window a user reads as hung. The honest fix is a backend prompt emitting real stage events; `meta`
already carries `route` for free, so even a coarse route-derived line would be truthful without
inventing anything. Not built here, by explicit instruction — flagged both in code (`Chat.tsx`, at
the status-text call site) and here for whenever that prompt is scoped.

**`role="alert"` is reserved for stream failures.** `Chat.tsx`'s `m.error` line and
`WorkspaceConversation.tsx`'s history-load failure use it; nothing else should. A persistent state of
a piece of content that isn't a failure — `WorkspaceConversation.tsx`'s `not_in_sources` notice, any
future abstention/"I don't have enough to answer" state — is `role="status"` (or plain semantic
markup), not `role="alert"`: it doesn't interrupt, because it isn't the product breaking, it's the
product working. This anticipates the agent-exhaustion prompt in particular — whoever wires abstention
there should not reflexively reuse the error region's role.

---

## Side-Rail Navigation Shell (Prompt 32) — SUPERSEDED

**This entire section describes the three-region chrome (feature rail + separate query-history
sidebar + top bar) that the App Shell Consolidation (below) replaced with a single sidebar and no
top bar.** `ContextBar.tsx` and `QueryHistoryPanel.tsx` no longer exist; `AppRail.tsx` now owns all
four shell regions. Kept below as historical record of how the rail arrived at its current shape —
see "App Shell Consolidation" for the current, authoritative contract. Do not use anything below as
a guide to current file structure without cross-checking it against that section first.

Replaced the top-tab header (`frontend/app/(app)/layout.tsx`) with a collapsible left mode rail
(`frontend/components/AppRail.tsx`) + a slim read-only context bar (`frontend/components/ContextBar.tsx`).
Chrome only — no retrieval/corpus_gate/calculators/binding/conversation-persistence changes.

**Rail surfaces — exactly three, on purpose:** Standards Specialist (`/`), Calculators (`/calculators`),
Knowledge Hub (`/knowledge`, internal — retargeted from an external Streamlit link in the Knowledge Hub
migration's Phase 4, see below). **Workspace is deliberately omitted** even though it's
documented elsewhere as Meridian's primary product surface — omitted on explicit instruction, not
oversight; there is currently no rail entry point into `/workspace`. Settings is not a rail item either —
it folds into `ContextBar.tsx`'s account section (shows the signed-in email, links to `/settings`).

**Knowledge Hub link (superseded)** — originally linked out to `NEXT_PUBLIC_KNOWLEDGE_HUB_URL`
(Streamlit) since no Next.js route existed yet. Retargeted to the internal `/knowledge` route once one
did; `KNOWLEDGE_HUB_URL` now lives in `lib/api.ts` and is used only by that page's own
"Manage cards in Streamlit" links, not by the rail. See "Knowledge Hub" below.

**Expand mechanics** — two independent triggers, both able to expand the rail from ~60px (icon-only) to
~210px (icon+label):
- Hover-to-peek, gated behind `window.matchMedia("(pointer: fine)")` — desktop pointers only; never
  triggers from a touch tap.
- Pin toggle at the rail foot, persisted to `localStorage` (`meridian.rail.pinned`) — the primary
  interaction on touch, since touch has no hover. The pin control itself is always rendered (icon always
  visible even when collapsed), so it's reachable without ever expanding the rail first.

Accessibility floor: full keyboard tab order (brand → 3 surfaces → pin), `aria-current="page"` on the
active surface link only (never set on the external Knowledge Hub link), visible `focus-visible` rings
on every interactive rail element, and the width transition drops to `transition-property: none` under
`prefers-reduced-motion: reduce` (Tailwind's `motion-reduce:` variant — no custom media query needed).

**`GET /me`** (`backend/app/routers/me.py`, alongside the pre-existing `GET /me/corpora`) — added for the
context bar's tenant · binding chip. Depends on the existing `get_request_context()` (unmodified),
so `binding_mode`/`corpus_id` are read, never recomputed. `entitlements.get_tenant_name(tenant_id)`
(new, read-only `SELECT name FROM public.tenants`) supplies the display name. Kept as a separate
endpoint rather than folded into `/me/corpora` because that endpoint returns a bare `list[CorpusInfo]`
with an existing consumer (`settings/page.tsx`) — changing its shape would be a breaking change for
no reason.

**Old top-tab nav** — `frontend/components/OldTopTabNav.tsx` is the pre-rail header, extracted verbatim
out of `(app)/layout.tsx` rather than deleted (retained-but-unmounted, per instruction). Nothing imports
it. Left for a manual decision on removal once the rail has been signed off.

**Standards-only query-history panel (Phase 2)** — `frontend/components/QueryHistoryPanel.tsx`, mounted
via `frontend/app/(app)/(standards)/layout.tsx`. This route group (adds no URL segment) wraps only
`(standards)/page.tsx` ("/" — moved here from the old `(app)/page.tsx`) and the new
`(standards)/chat/[conversationId]/page.tsx` — Calculators/Settings/Workspace/Drawing Library sit as
route-group siblings, so the panel is structurally absent there, not conditionally hidden. Consumes the
pre-existing `GET /conversations` (list, Today/Earlier grouped by `updated_at`) and
`GET /conversations/{id}` (detail, loaded on selecting a row) via `frontend/lib/api.ts`'s
`listConversations()`/`getConversation()` — both endpoints existed with no frontend consumer before this.
`primary_standard` is always `null` today (the column is read everywhere but never written by
`pg_store.persist_query()`) — the panel renders it conditionally and never fabricates a value.

`components/Chat.tsx` gained an optional `initialConversationId` prop (set only by the `/chat/[id]`
route): on mount it fetches that conversation's messages via `getConversation()` and reconstructs
`DisplayMessage[]` from each message's `payload` (route/detected_standards/query_id — the same jsonb
shape `dual_logging.py` already writes). It also now threads `conversation_id` through
`QueryRequestBody` (backend `POST /query` already accepted this field, unused by any frontend caller
until now) and captures the server-resolved id from the `"done"` SSE event's `conversation_id` field, so
every turn after the first attaches to the same conversation instead of creating a new one each time.
Since the first turn of a fresh "/" chat creates its conversation row without any navigation happening,
`Chat.tsx` fires a `window` `"meridian:conversation-updated"` event the moment it learns the new id, which
`QueryHistoryPanel.tsx` (a route-group sibling, not an ancestor/descendant) listens for to refetch —
alongside its own per-navigation refetch keyed on `pathname`.

**Known environment characteristic, not a bug:** `GET /me`, `GET /calculators/meta`, and
`GET /conversations/{id}` have all been observed taking several seconds end-to-end in this sandboxed
environment (Postgres round-trip latency), occasionally producing a transient 401 on the very first
authenticated fetch right after a login redirect that self-resolves on the next request. Confirmed via
direct reproduction that this is pre-existing environment/connection latency, not something introduced
by the side-rail or history-panel work — do not "fix" it by adding request-level workarounds as part of
chrome-only nav work.

**Responsive (Phase 3), breakpoint = Tailwind `md` (768px):**
- `AppRail.tsx` renders both the desktop `<aside>` (`hidden md:flex`) and a fixed bottom tab bar
  (`md:hidden fixed bottom-0 inset-x-0`) with the same three surfaces, short labels, and
  `aria-current` logic — no hover/pin state in the bottom-bar variant (always fully labelled, nothing
  to expand). `(app)/layout.tsx`'s `<main>` carries `pb-14 md:pb-0` so content never renders underneath
  the fixed bar.
- `QueryHistoryPanel.tsx` renders three presentations from one component/one fetch state: the desktop
  persistent column (`hidden md:flex`), a slim `md:hidden` trigger bar ("History" button + "+ New
  query") that replaces the column in normal flow, and a full-screen backdrop + slide-in overlay
  (`fixed inset-0`) opened by the trigger button — closes on backdrop tap or on any navigation within
  the route group (a conversation selected, or "+ New query"). `(standards)/layout.tsx` is
  `flex-col md:flex-row` so the trigger bar stacks above content on mobile instead of sitting beside it.
- `ContextBar.tsx`'s tenant · binding chip is `hidden sm:flex` (640px) — confirmed via visual testing
  that showing brand + surface + chip + account together overlaps at ~390px; tenant/binding is still
  visible in full on `/settings`. The account email link truncates (`max-w-[45vw] sm:max-w-none`)
  rather than pushing the row's width.

---

## App Shell Consolidation

Collapses the three-region chrome above (feature rail + separate query-history sidebar + top bar)
into **one sidebar, four regions, no top bar, no divider.** `frontend/components/AppRail.tsx` is now
the entire app shell; `ContextBar.tsx` and `QueryHistoryPanel.tsx` are deleted, not hidden. Layout and
information-architecture only — no retrieval/corpus_gate/calc-engine change.

**The four regions, top to bottom, exactly one scroller:**

1. **Brand mark** (§ + "Meridian") — fixed.
2. **Primary navigation** — fixed. One list now (`NAV_ITEMS`), ending with Precedents — the old
   `RAIL_ITEMS`/`PROVISIONAL_ITEMS` split (its own divider, muted styling for the "provisional" tier)
   is gone; every entry reads the same way. No behavioural change to routing, just presentation.
3. **Conversation history** (`HistorySection.tsx`) — **the only scroller.** `flex-1 min-h-0
   overflow-y-auto` on this region only; regions 1/2/4 are `shrink-0`. The `<aside>` itself is
   `h-screen` (a hard viewport bound, not `min-h-screen`) — required for region 3's `flex-1` to
   actually constrain rather than let the whole column grow past the viewport, which is what "history
   pushes the bottom region off-screen" would look like if this were wrong. **`(app)/layout.tsx`'s
   own outer wrapper is deliberately left at `min-h-screen`, not `h-screen`** — a flex child with an
   explicit height overrides the container's default `align-items: stretch` regardless of the
   container's own height, so the sidebar stays pinned to the viewport independent of how tall any
   given page's content is. Forcing the outer wrapper to `h-screen` too would flip every other page's
   (Calculators, Knowledge, Precedents, Drawings, Workspace) normal document-level scroll into an
   internal-scroll-container model — a materially bigger change than this consolidation's actual
   scope, so left alone.
4. **Pinned bottom region** — fixed. `AccountFooterPopover.tsx` + `SettingsFooterPopover.tsx` + the
   pin control. Always visible regardless of region 3's scroll position, at any history length.

**History is now global, not Standards-only.** The old `QueryHistoryPanel.tsx` was structurally
scoped to `(standards)/layout.tsx` (present only on `/` and `/chat/[id]`). `HistorySection.tsx` is
mounted inside the app-wide `AppRail.tsx`, so it fetches and renders on every route now — the
literal, unambiguous reading of "one sidebar... history directly below Precedents," not a
route-conditional region. Fetch/ordering/grouping logic is unchanged verbatim from
`QueryHistoryPanel.tsx` — only where it renders changed.

**`HistorySection.tsx` is deliberately presentational, not self-fetching.** It's rendered in two
places at once — the persistent desktop column and the mobile drawer — and only one is ever visually
relevant, but the desktop `<aside>` stays *mounted* (just CSS-hidden via `hidden md:flex`) even on a
narrow viewport. Two independently-fetching instances would double the `GET /conversations` request
rate for no reason. `AppRail.tsx` owns the fetch/state (mirroring how it already owns `pinned` /
`drawerOpen`) and passes it down as a `data` prop to both render locations — one fetch, two render
sites, reproducing the property the old single-component `QueryHistoryPanel` got for free from its
own shared `listBody` variable. **`AccountFooterPopover`/`SettingsFooterPopover` do NOT get this same
treatment** — each is still a self-fetching component rendered twice (desktop + mobile drawer), so
opening the mobile drawer re-fetches profile/discipline-options data the (CSS-hidden) desktop
instance already has. Left as a known, minor, accepted tradeoff — those components pre-date this
consolidation and their fetch cost (one-time profile data, not a growing list) is much smaller than
history's; revisit only if it becomes a real problem.

**The old `historyCollapsed` mechanism (`StandardsLayoutContext`) is deleted, not preserved.** It let
`Chat.tsx` ask `QueryHistoryPanel` to hide its desktop column to recover horizontal width for the PDF
source viewer panel — needed because that panel was a *separate* ~256px column competing with
`Chat.tsx`'s own content area for the same horizontal budget the PDF viewer also needed. Now that
history lives inside the rail's own fixed 60–210px footprint (a vertical sub-region, not extra
horizontal width), the content area's available width is `[viewport − rail width]` regardless of
history's scroll state — there is nothing left to recover. Confirmed via this reasoning before
deleting, not assumed.

**Where conversation-scoped vs. account-scoped controls live — the rule that matters going forward:**
- **Conversation-scoped** (mode selector, "sources in scope", anything about *this* answer) — belongs
  in the **composer** (`Chat.tsx`), never the sidebar. `SourcesInScope.tsx` and the mode selector both
  already live there and were left untouched by this consolidation.
- **Account-scoped** (identity, discipline, appearance, sign-out) — belongs in the **sidebar's pinned
  bottom region** (`AccountFooterPopover.tsx` / `SettingsFooterPopover.tsx`), never floating in the
  content area.
- **App-wide status** (which tenant/corpus binding this session is under) — folded into the existing
  `AccountFooterPopover.tsx` rather than given a new standalone icon. It used to live in
  `ContextBar.tsx`'s tenant · binding chip (`GET /me`'s `tenant_name`/`binding_mode`); that popover
  already showed `organisation_name` (the same underlying identity), so `binding_mode` was added
  alongside it — one consistent home, not a second one invented for a single field.

**The real ThemeToggle moved back into `SettingsFooterPopover.tsx`, reversing a prior deliberate
decision — flagged, not silent.** The Account & Settings Chrome Rework's Phase 5 put a disabled
placeholder there on purpose ("dark mode will be specified separately"), since Phase 3 had duplicated
the real control in both places and Phase 5 wanted exactly one working copy, in `ContextBar.tsx`.
Deleting the top bar entirely would have deleted the app's *only* working theme control as a side
effect of a prompt that explicitly promises no behavioural changes — confirmed as a real conflict at
this consolidation's own Phase 0 gate, resolved by explicit confirmation before building it, not
assumed. `frontend/lib/theme.ts` and the light/dark token system are unchanged; this only relocates
the existing, already-functional control to its one remaining home.

**Mobile:** one drawer pattern now, not two. The old bottom tab bar (`AppRail`, 3 items, no
account/settings) and the old `QueryHistoryPanel` trigger-bar-and-overlay are both gone, replaced by
a single small floating trigger (`fixed top-3 left-3`, `md:hidden`) opening a scrim + slide-in drawer
containing all four regions at once. This also fixes a real, previously-undiscovered gap: mobile had
*zero* account/settings access after the Account & Settings Chrome Rework's Phase 4 removed
`ContextBar.tsx`'s account link (that phase's own comment claiming "mobile's account entry point
remains ContextBar.tsx's top-right link" was already stale by the time this consolidation started) —
found during this consolidation's Phase 0 recon, fixed as a natural byproduct of building region 4
into the drawer correctly, not a deliberately separate fix.

**Height-chain contract — who owns viewport height, and the rule that closed the Workspace dead-space
bug.** `AppRail.tsx`'s `<aside>` is the one element with a real, explicit viewport-tied height
(`h-screen`) in the whole shell. `(app)/layout.tsx`'s `<main className="flex-1 min-w-0">` reaches a
genuine 100vh too, but only *indirectly* — it's a flex item next to that `<aside>` under the default
`align-items: stretch`, not because anything sets a height on it directly. That's the one link in the
chain that already worked correctly, confirmed during the incident below rather than assumed.

**The rule this incident established: `<main>` is a plain block element, not a flex/grid container, so
none of its children inherit that stretched height automatically.** A block child sizes to its own
content and stops there — `<main>`'s own surplus height (100vh minus that content) renders as plain
background below it. On a page where everything shares the same flat `--color-surface`, this is
completely invisible — there's no seam, just background matching background. It only becomes a visible
bug when some descendant has a *different* background that's expected to reach the bottom of the
viewport (a sidebar, a recessed panel) but stops short at its own content height instead, leaving a
color-contrasted dead band below it.

**Incident:** `frontend/components/workspace/ProjectRail.tsx` carried `lg:min-h-[calc(100vh-65px)]` —
a leftover offset for the ~65px `ContextBar.tsx` top bar the App Shell Consolidation deleted. Once
that bar was gone, this stale calc capped the whole Workspace row 65px short of the real viewport
height whenever page content was shorter than that, and it was three levels deep
(`workspace/layout.tsx`'s row → `[projectId]/page.tsx`'s row → `WorkspaceConversation.tsx`'s row) —
each one a block child of the level above, so none of them inherited a real height from `<main>` either.
The 65px shortfall was invisible on `ProjectRail`'s own muted `bg-bone`, but sharply visible against
`RightPanelTabs.tsx`'s `bg-surface-recessed` PDF/sources panel, which is what actually got reported.

**The fix, and the rule going forward: a block child that needs to genuinely reach the viewport bottom
gets its own `lg:min-h-screen`, applied at *every* level where the chain crosses a block boundary — not
threaded down as a percentage height from an ancestor.** A `min-height` tied directly to the viewport
(`100vh`) is robust regardless of what any intervening block wrapper does; a percentage-height chain
(`h-full` cascaded down) breaks the instant one link in that chain is an ordinary block element instead
of a sized flex/grid container, which is exactly what happened here three times over. `min-h-screen` is
a floor only — it never clips content taller than the viewport and never introduces a spurious
scrollbar on a page that already fits, so it's safe to apply at multiple nested levels without a
correctness cost. Once each break point in a given tree has its own `lg:min-h-screen`, ordinary flex
`align-items: stretch` (the default, already in use everywhere in this shell) does the rest — no
sibling needs its own min-height once the row containing it has one.

**No layout code reserves space for a top bar — there isn't one.** `ContextBar.tsx` was deleted by the
App Shell Consolidation; nothing after that point should compute an offset, a `calc(100vh - Npx)`, or
any other height expression that assumes a docked top bar exists. If a future change reintroduces
top-bar-shaped chrome, it needs its own new height contract — it must never be approximated by reviving
one of these stale expressions.

---

## Firm Precedent Register (demo-tier)

Tenant-scoped historical engineering decisions, surfaced alongside Standards Specialist answers via
clause-ID join and independently browsable/searchable in their own view. **Demo-tier by design**:
seeded example data + basic manual create only — no passive capture pipeline, no verification
workflow, no validation harness. Purpose is to demonstrate breadth of capability, not to ship a
verified feature (see Hard Constraints above for the non-negotiable behavioural rules this implies).

**Conceptually this is the Knowledge Hub's future "decision records" card type**, given its own
surfacing path only because the Knowledge Hub is still Streamlit-only and mid-migration (see
"Prompt 27" in `CHANGELOG.md`). It is deliberately built self-contained — its own route, its own
sidebar entry, no shared "knowledge base" shell in Next.js — so it can fold into the migrated Hub
later without rework. Do not build a broader knowledge-base section around it in the meantime.

**Naming collision — read before touching either system.** `public.decisions` (this feature) and the
pre-existing project-scoped decision-capture feature (`decisions.json` / `backend/app/decisions_store.py`
/ `GET·POST /projects/{id}/decisions` / `GET /decisions/{id}`, Prompt 29 D4 — see "Conversation
Persistence" section's sibling concepts) share the word "decision" but are otherwise unrelated: one is a
flat-JSON, per-project "tag this answer as a notable call" log; the other is a Postgres, tenant-wide firm
precedent library independent of any project or conversation. To keep them apart in code, this feature's
backend modules are named `precedent_store.py` / `routers/precedents.py`, never `decisions_store.py`/
`decisions.py` (those names are taken). The route paths `GET·POST /decisions` (bare, this feature) do
not collide with `GET /decisions/{id}` (existing feature) at the FastAPI routing level — different path
shapes — but read both docstrings before assuming which "decisions" a given piece of code means.

**Schema (`supabase/migrations/0004_decisions.sql`, applied via `_precedent_register_phase1_apply.py`,
same direct-psycopg2-via-pooler pattern as prior migrations — not `supabase db push`):** `public.decisions`
— UUID PK, `tenant_id` FK to `tenants` (cascade delete, tenant-axis only, never a `corpus_id` column),
`project_name`/`building_type`/`jurisdiction`/`decision_date`/`decision_statement`/`rationale`/`author`
(all `NOT NULL`), `equipment_spec` (nullable), `clause_refs text[]` (format: `"{document_id}::{clause_id}"`,
e.g. `"AS 1668.2-2012::4.4.3"` — the same `"X::Y"` joining convention already used for NCC state-schedule
clause IDs elsewhere in the corpus), `status` (`CHECK IN ('verified','superseded','demo')`, defaults
`'demo'`), `superseded_by` (nullable self-referencing FK, `ON DELETE SET NULL`), `created_at`. Indexes:
`decisions_tenant_idx` (btree) and `decisions_clause_refs_idx` (GIN on `clause_refs`, the Phase 2 exact-join
hot path). RLS enabled, no policies — same service-role-bypasses-RLS defense-in-depth posture as every
other tenant table.

**`status` and `superseded_by` are independent dimensions — do not conflate them.** `status` models a
future verification tier (`verified` vs `demo`) that this prompt does not build a workflow for — manual
entry mints `status='demo'` unconditionally. `superseded_by IS NULL` is the actual "is this precedent
current" signal used by the Phase 2 lookup (`non-superseded` = `superseded_by IS NULL`), independent of
whatever `status` value a row carries. A row can in principle be `status='verified'` AND superseded by a
newer verified row simultaneously once a verification workflow exists — this prompt just doesn't exercise
that combination. Seed data keeps every row (including the demonstrated superseded/superseding pair) at
`status='demo'`, wiring only `superseded_by` to show the model.

**Seed data** (`evals/seed/demo_decisions.jsonl`, 10 rows, `_precedent_register_phase1_seed.py` —
idempotent, dedups by `(tenant_id, project_name, decision_statement)` since there is no drawings-style
seed-marker column here): clause_refs deliberately match clauses already exercised by
`evals/golden_set.jsonl` and the demo query set — `AS 1668.2-2012::4.4.3`/`::3.3.2.2` (carpark, kitchen
exhaust), `AS/NZS 3500.1:2021::3.3.2`/`::4.5` (residual pressure, backflow — the latter is the
superseded/superseding pair), `AS/NZS 3500.4:2021::1.11.1`/`::1.11.2` (TMV, hot water storage),
`AS/NZS 3500.2:2021::6.6.1` (grease arrestor), `NCC 2022 Volume One::E2D12` and
`NCC 2022 Volume Three::B2D5` (carpark exemption, TMV outlet limit), `AIRAH Technical Handbook 4th
Edition::9.4` (heat load). Seeded into both the real tenant (`isleslachlan`) and the `pw-verify-test`
tenant used for Playwright verification (see the side-rail work above) — never into any tenant not
explicitly named on the command line; the script exits loudly rather than guessing when more than one
tenant exists and `--tenant-id` is omitted.

**Backend lookup + endpoints (Phase 2):**
- `backend/app/precedent_store.py` — `lookup_precedents(clause_refs, tenant_id, limit=5)` (clause-ID
  array-overlap join first, `superseded_by IS NULL`; keyword fallback ILIKE over `decision_statement`
  only, using the `document_id` portion of each `clause_ref` split on `"::"`, only if the exact join
  returns zero rows), `search_precedents(...)` (the `GET /decisions` backing query — ILIKE across
  `project_name`/`decision_statement`/`rationale` when `q` is given, exact-match `building_type`/
  `jurisdiction` filters), `create_precedent(...)` (forces `status='demo'` unconditionally — the SQL
  literal never reads a client-supplied status at all), `validate_clause_ref_format(...)` (regex format
  check only, never a corpus existence check).
- `backend/app/routers/precedents.py` — `GET /decisions` (search/list) and `POST /decisions` (manual
  entry, 201, `PrecedentCreate` accepts and silently ignores a `status` field). Both depend on the
  existing `get_request_context()` like every other tenant-scoped endpoint — this is reuse of the
  standard auth dependency, not new corpus_gate involvement.
- **Integration point**: `backend/app/query_logic.py`'s `process_query()` gained an optional
  `tenant_id: str | None = None` parameter (threaded from `query.py`'s `ctx.tenant_id`; the only real
  caller — confirmed via search). Right after the `sources`/`calculation` events and before `done`, if
  `tenant_id` is set, `_build_precedent_clause_refs()` derives `"{document_id}::{clause_id}"` keys from
  the SAME `sources_payload` already built for the `sources` event (no independent retrieval), calls
  `lookup_precedents()`, and — only on a non-empty result — emits a separate `precedent` SSE event.
  The entire block is one `try/except Exception`, logging to stderr and emitting nothing on any
  failure. **Verified live**: a real query resolving to a seeded clause (`AS/NZS 3500.1:2021::3.3.2`,
  residual pressure) correctly emitted the matching "Riverside Residences" precedent, immediately
  followed by a normal `done` event; a query with no seeded match emitted no `precedent` event and
  `done` fired cleanly either way.
- **A real bug was caught and fixed here, worth knowing about**: the first live test emitted `sources`/
  `calculation` correctly but then an `error` event instead of `precedent`+`done` — `created_at` came
  back from Postgres as a native `datetime`, which isn't JSON-serializable, and that failure surfaced
  one stack frame away from this block (at `format_sse()`'s `json.dumps()` call in `query.py`'s shared
  event loop, which also formats `done`), so it was NOT caught by the try/except here and took `done`
  down with it — the opposite of the required behaviour. Fixed two ways: (1) `created_at::text` added
  to `_SELECT_COLUMNS` alongside the existing `decision_date::text`/`superseded_by::text` casts: (2)
  defense-in-depth — the precedent block now does its own `json.dumps(event_data)` round-trip *inside*
  its own try/except before yielding, so any future non-serializable field is caught here rather than
  leaking into the shared SSE-formatting layer. Any future column added to this table's `SELECT` must
  be JSON-primitive (text/number/bool/null/array-of-those) or explicitly cast — this is now enforced
  structurally, not just by convention.

**Frontend (Phase 3):**
- `frontend/components/precedents/PrecedentBadges.tsx` — `DemoBadge`/`SupersededBadge`/
  `SupersededNotice`/`ClauseRefChips`, deliberately reusing the exact dashed-amber-border +
  amber-50-fill + clock-glyph visual grammar `components/drawings/TrustBadge.tsx` already
  established for "unverified tenant precedent" — same kind of thing, same visual language, not a
  new pattern. A row's `SupersededBadge` (muted grey, solid border) is intentionally the visual
  opposite of `DemoBadge` (amber, dashed) so a superseded row never looks live.
- `frontend/components/precedents/PrecedentPanel.tsx` — the "Firm Precedent" panel. Mounted by
  `Chat.tsx` only when a message's `precedents` field is populated (set from the `precedent` SSE
  event — absent otherwise, never an empty-state placeholder). Dismissible (local `useState`, resets
  per page load — not persisted). Always carries the demo badge and an explicit "not a verified
  standards citation" line; never rendered in a way that could imply verified firm practice.
- `frontend/app/(app)/precedents/page.tsx` — standalone register view, built self-contained (its own
  fetching, no shared "knowledge base" shell) per the prompt's information-architecture requirement.
  Search box + `building_type`/`jurisdiction` `<select>` filters (options derived from one unfiltered
  fetch on mount, so they don't shrink to nothing once a filter narrows the visible list) +
  `PrecedentForm.tsx` ("+ New Decision", create-and-read only, no edit/delete UI, client-side
  required-field + clause_ref-format checks mirroring the backend's, which remains the authority).
- **Sidebar entry** — `frontend/components/AppRail.tsx`'s `PROVISIONAL_ITEMS` (`"Drawing Library"` →
  `/drawings` and `"Precedents"` → `/precedents`), rendered in their own small `<nav>` block below a
  visual divider, separate from `RAIL_ITEMS` and the mobile bottom bar. Deliberately NOT merged into
  either — adding more peers to `RAIL_ITEMS` (Prompt 32's own literal 3-item scope) or to the bottom
  bar would be exactly the "pre-empt/restructure the nav-rail layout" that prompt was told not to do.
  Relocating or removing any one of these entries later (e.g. once Drawings/Precedents fold into the
  migrated Knowledge Hub) is a one-array, one-block change. The Drawing Library entry was added
  afterwards, on direct request, following this exact same established pattern — confirming it as the
  precedent to follow for any future minimal sidebar addition, not a one-off.
- **Verified live** (Playwright): sidebar entry present and navigable; a real query resolving to a
  seeded clause renders the dashed-amber "Firm Precedent" panel with the demo badge, dismisses
  cleanly; `/precedents` search and both filters narrow the list correctly; manual creation via the
  form produces a new row carrying the demo badge regardless of input; the seeded superseded row
  renders with a visually distinct solid/muted treatment and its warning notice, never the amber
  "live precedent" styling.
- **Known gap, not built**: precedents are NOT persisted into conversation history (`dual_logging.py`'s
  payload shape was intentionally left untouched — out of this prompt's explicit scope) — reloading a
  past conversation via `/chat/[id]` will never re-show a "Firm Precedent" panel for an earlier turn,
  even if one appeared live when that turn first streamed.

---

## Knowledge Hub — Postgres migration (faithful, not the typed-card architecture)

**This is NOT the typed-card / status-gate / `card_gate` / boards / "company-brain" architecture** —
that stays deferred, behind standards proof-of-value. This migration is scoped narrowly: lift the
*existing* flat-file card shape into tenant-scoped Postgres, nothing more, so the Hub stops being the
lone flat-file holdout beside `conversations`/`drawings`/`decisions`. Streamlit remains the sole
write-path; a read-only Next.js browse tab is a later, separate phase.

**Schema (`supabase/migrations/0005_knowledge_cards.sql`, applied via
`_knowledge_hub_phase2_apply.py`):** `public.knowledge_cards` — UUID PK, `tenant_id` FK→`tenants`
(same cascade-delete pattern as every other tenant table), `title` (NOT NULL), `topic`/`discipline`/
`summary`/`content`/`source`/`source_page` (NOT NULL, default `''`), `tags text[]` (GIN-indexed),
`pinned`/`ai_generated` (bool, default `false`), `colour`/`icon` (nullable — always populated by
`add_card()`'s `setdefault()` logic in practice, but the schema doesn't require it), `created_at`/
`updated_at`. RLS enabled, no policies — same deny-by-default-for-direct-clients posture as every
other table; `utils/knowledge_cards.py` connects with direct database credentials that bypass RLS.

**`utils/knowledge_cards.py` is repointed from JSON to Postgres, contract preserved.** Every function
keeps its exact original signature plus one new trailing optional `tenant_id: str | None = None` —
`streamlit_app/pages/03_Knowledge_Hub.py` and `utils/seed_cards.py` call these functions with zero
tenant args today and are completely unchanged. When `tenant_id` is omitted, `_resolve_tenant()`
reads **`MERIDIAN_DEFAULT_TENANT_ID`** (required env var) — this fails loudly rather than falling back
to "the sole tenant in `public.tenants`", because there is no longer a sole tenant (a second,
`pw-verify-test`, tenant already exists from prior Playwright verification work). Set this env var to
your real tenant's `tenant_id` before running Streamlit's Knowledge Hub.

`search_cards()`'s free-text `query` scoring is deliberately **in-process, not SQL** — `tenant_id` and
the `discipline`/`tags` filters are pushed to the `WHERE` clause (cheap, exact predicates), but the
title=3/tag=2-each/summary=1/content=1 relevance scoring runs in Python over the already-scoped result
set, reusing the exact original scoring code verbatim. Re-deriving that scoring in raw SQL risked
subtle behavioural drift from what Streamlit has always shown; the known data volume (<500 cards per
tenant) makes in-process scoring free in practice. **One pre-existing quirk, preserved deliberately
rather than fixed**: `load_cards()`'s docstring says "pinned first, then `updated_at` descending", but
the actual sort was always ascending overall on `(not pinned, updated_at)` — oldest-updated-first
within each pin tier, not newest-first. The Postgres-backed version reproduces this exact (undocumented,
real) behaviour rather than the docstring's stated intent.

**A real bug was found and fixed via live verification, worth knowing about**: neither
`streamlit_app/app.py` nor `03_Knowledge_Hub.py` imports `config.py` (the module that calls
`load_dotenv()` for the rest of the app) — the JSON-backed card store never needed any env var, so
this gap was invisible. Confirmed live: navigating straight to the Knowledge Hub page as the *first*
page in a fresh Streamlit session raised `MERIDIAN_DEFAULT_TENANT_ID is not set` even with a correct
`.env`, purely because `load_dotenv()` had never run yet in that process. Fixed by calling
`load_dotenv()` directly at the top of `utils/knowledge_cards.py` itself (idempotent, safe regardless
of what else has or hasn't already loaded it) — the module must not depend on some other page having
been visited first in the same session.

**Data migration** (`_knowledge_hub_phase2_migrate_data.py`, `--tenant-id` required, never guessed):
upserts every row from `knowledge_cards.json` (17 cards) into Postgres, on conflict-by-`id` so re-runs
are safe. **`knowledge_cards.json` is retained on disk as a backup only** — never read or written by
`utils/knowledge_cards.py` anymore, and must not be reintroduced as a write target.

**Verified live**: Streamlit's Knowledge Hub Browse mode renders all 17 migrated cards correctly from
Postgres (titles, icons, discipline badges, tags, summaries all match the original JSON exactly);
Manage mode's "+ Add Card" round-trips correctly through the real UI; `update_card()`/`delete_card()`
round-trip correctly via direct function calls. `seed_knowledge_base()` (auto-invoked on every Hub
page load) correctly no-ops once ≥5 cards exist, unaffected by the backend swap.

**Backend read + facet endpoints (Phase 3):**
- `backend/app/knowledge_hub_store.py` — a SEPARATE module from `utils/knowledge_cards.py`, not a
  reuse of its `search_cards()`/`load_cards()`. That module's Streamlit contract (preserved exactly
  in Phase 2) doesn't support the filter set (`topic`/`pinned`/`ai_generated`) or pagination this
  read path needs, and growing new parameters onto a function built for a different caller risked
  the drift Phase 2 was explicitly told to avoid. Same table, two independent focused read
  implementations — the same split `precedent_store.py` already has from `decisions_store.py`.
  `list_cards(...)` (paginated, `ORDER BY pinned DESC, updated_at DESC`) and
  `get_facets(...)` (counts by discipline/topic/tag) share one `_build_where()` filter builder.
- **Free-text search is plain ILIKE, not Postgres FTS** — `title`/`summary`/`content`/`tags` (via
  `unnest`), matched via substring, not the weighted title=3/tag=2/summary=1/content=1 relevance
  scoring `search_cards()` does for Streamlit. This is a new, independent read path built around
  pagination; re-deriving the scoring here would mean fetch-everything-then-paginate-in-Python,
  discarding the point of `LIMIT`/`OFFSET`. No `tsvector` column exists on this table (Phase 2 didn't
  add one) and none was added here.
- **Facet counts never self-filter by their own facet** — `get_facets()` is deliberately scoped by
  `q`/`pinned`/`ai_generated` only, never by `discipline`/`topic`/`tags`. If a facet's own active
  selection narrowed its own count query, every other option in that group would show zero
  (the standard faceted-search self-elimination pitfall) — confirmed live: querying facets after
  seeding 17 cards correctly returns both `mechanical: 9` and `hydraulic: 8` regardless of any
  `discipline` filter applied to `GET /knowledge/cards` in the same request context.
- `backend/app/routers/knowledge.py` — `GET /knowledge/cards` and `GET /knowledge/facets`, both via
  the standard `get_request_context()` dependency (same auth every other tenant-scoped endpoint uses).
  Returns the real card shape only — no `is_firm_overlay`, no `status`, no `clause_refs`.
- **Verified live**: pagination, discipline filtering, and free-text search (`q=duct` correctly
  isolates the one matching card) all confirmed against real seeded data; tenant scoping confirmed
  by querying an empty tenant (`[]` / all-zero facets) before it had any cards.

**Frontend (Phase 4):**
- `frontend/app/(app)/knowledge/page.tsx` — search-first browse tab, single `page.tsx` with no
  dedicated `layout.tsx`, mirroring `/precedents`' structure exactly (Phase 1 finding: inherits
  `(app)/layout.tsx`'s rail + context bar directly). Masonry grid is plain CSS multi-column
  (`columns-* + break-inside-avoid` per card) — no masonry library exists in this project and this
  scope didn't warrant adding one.
- `frontend/components/knowledge/KnowledgeCard.tsx` — one component over the real card shape
  (title/summary/discipline+topic chips/tags/pinned indicator/`ai_generated` badge/colour+icon
  accents). **Hard authority-separation boundary, enforced by a comment at the top of the file**:
  never imports `ClauseDetail.tsx` or `lib/normativity.ts`, never applies `.clause-ref`, never
  renders a normative/guidance/uncertain badge — a card's `source`/`source_page` is a self-entered
  reference (typed into a Streamlit form), not backend-verified `context_nodes`, so it renders as
  plain muted text. Confirmed via grep: the only occurrences of `ClauseDetail`/`normativity`/
  `clause-ref` anywhere under `components/knowledge/` are in that boundary comment itself.
- `frontend/components/knowledge/KnowledgeFacetRail.tsx` — Discipline as the primary facet group
  (larger pills, always visible), Topic (`<select>`) and Tags (toggleable chips, capped to the 20
  most common — this tenant alone has ~60 distinct tags) as secondary, plus a Pinned-only checkbox.
  Facet counts are fetched independently of the card-list filters (see Phase 3's `get_facets()` —
  scoped by `q`/`pinned` only) — **confirmed live**: filtering the card list to `hydraulic` still
  shows `mechanical (9)` in the Discipline group with its correct count, not zero.
- **Sidebar retarget** — `AppRail.tsx`'s `RAIL_ITEMS` "Knowledge Hub" entry now points at `/knowledge`
  (internal `Link`) instead of the external Streamlit URL; `external: true` removed. Retarget only,
  per instruction — `RAIL_ITEMS`'s shape, the mobile bottom bar, and `PROVISIONAL_ITEMS` are
  untouched. `KNOWLEDGE_HUB_URL` moved to `lib/api.ts` (single source), now used only by the
  `/knowledge` page itself for its "Manage cards in Streamlit" links (header + empty state) — Streamlit
  remains the sole write-path.
- **Empty state** — distinct from "this search matched nothing": triggers only when the tenant has
  zero cards AND no filter/query is active (an unfiltered fetch returning `[]`), with an invitation
  plus a link to Streamlit's Manage mode, per the "capture is out of scope, note where it happens
  instead" instruction.
- **Verified live** (Playwright): sidebar entry is internal and highlights as active; all 17 seeded
  cards render correctly (icons, colour-coded discipline badges, topic/tag chips, plain-text source
  lines); free-text search (`q=duct`) correctly isolates the one matching card; the `hydraulic`
  discipline filter correctly narrows to 8 cards while the `mechanical (9)` facet option stays
  visible with its real count.

**Deferred (do not build without a dedicated, separately-authorised prompt):**
- **Manual capture/authoring in Next.js** — `/knowledge` is read-only end to end (no route, component,
  or endpoint here writes). Card creation/edit/delete stays in Streamlit's Manage mode until a
  dedicated write-path prompt lands.
- **The typed-card / status-gate / `card_gate` / boards / "company-brain" architecture** — type
  discriminators (`decision_record`/`clause_annotation`/etc.), a `draft→validated→firm_endorsed`
  status gate, and tenant-scoped boards were the subject of an earlier prompt whose premise didn't
  match this codebase (nothing of that architecture ever existed here — see the Phase 1 ground-truth
  report for that prompt). It remains a possible *later*, *additive* schema evolution on top of
  `public.knowledge_cards` once standards proof-of-value is solid — not started, not scaffolded, and
  this migration does not lean toward it beyond leaving a normal Postgres table it could evolve from.
- **Streamlit Manage-mode decommission** — no plan to retire it exists; it remains the sole write-path
  indefinitely until something explicitly replaces it.

---

## Calculation Chain (`calc_snapshot` — authored, trust-tiered, reviewable)

An ordered sequence of typed steps (`input`/`compute`/`decision`) capturing *why* each figure was
used at decision time, so a peer reviewer can interrogate the reasoning against authoritative
sources. Full prohibition list + regression guard land in a later phase of this same prompt — this
section tracks current build state only.

**A key premise correction, made explicit before any code was written**: clause references do **not**
resolve through `corpus_gate` — that module has no clause-level lookup capability and never did (its
entire API is `bind_corpus()`/`promote_corpus()`, both operating at the whole-corpus status level).
Clause resolution is `rag/indexer.py`'s new `resolve_clause(document_id, clause_id)` — the one exact-
match resolver in this codebase, scanning `_custom_node_cache[document_id]` for a node whose
`clause_id` metadata matches exactly. `corpus_gate.bind_corpus()` still runs, just earlier and for a
different reason — it's the standard servability gate every `get_request_context()` call already
performs, deciding whether the tenant/corpus combination may be served at all, before any clause
lookup happens. Never conflate the two: `corpus_gate` = is this corpus servable; `resolve_clause()` =
does this clause exist, and where.

`resolve_clause()` prefers a non-table match when a clause_id has more than one node (confirmed live:
`AS/NZS 3500.2:2021::6.6.1` has both a text-anchor chunk and its Table 6.6.1 chunk sharing that
clause_id) — a bare clause reference most naturally names the clause's own text, not incidentally one
of its tables. Falls back to a table match only if no text-anchor match exists for that clause_id.

**`_custom_node_cache` is process-global, not tenant-scoped** — keyed by `document_id` only, shared by
every tenant. This is not a new risk `resolve_clause()` introduces: every existing retrieval path
(`get_custom_retriever()`, used by `answer_fast_path()`) already reads from this same cache for all
tenants, because there is currently exactly one corpus materialization (BSE) — true per-tenant
materialization is stated future intent (see "Multi-Tenancy & Corpus Architecture" above), not built.
If that ever changes, `resolve_clause()` is one of the places that will need revisiting.

**Schema (`supabase/migrations/0006_calc_chains.sql`, applied via `_calc_chains_phase1_apply.py`):**
`public.calc_chains` (UUID PK, `tenant_id` FK→`tenants`, `corpus_id` plain text — not a FK, corpora
are `corpus.py`'s in-process registry, not a table — `title`, `status` `draft|finalized`, `version`,
`superseded_by` self-FK matching `decisions.superseded_by`'s versioning shape, `project_id` nullable
FK → `public.projects` `ON DELETE SET NULL` added by the Workspace project reconciliation — set at
insert only, carried forward by `_fork_if_finalized()`, persistence-only, never read by the calc
engine, see that section below) and `public.calc_steps`
(UUID PK, `chain_id` FK→`calc_chains`, `ordinal`, `step_type` `input|compute|decision`, `trust_tier`
`normative|precedent`, `value`/`unit`/`narrative`, binding columns `document_id`/`clause_id`/`page`/
`bbox`, `unverified_reference` bool, `calculator_id`/`execution_id`/`execution_result`).
**`calc_steps` has no `tenant_id` of its own** — scoped via `chain_id`, the same pattern
`public.messages` uses via `conversation_id` rather than duplicating `tenant_id` (0002).

**Two CHECK constraints, both proven live (not just written) via a rollback-only transaction:**
```sql
CONSTRAINT calc_steps_normative_requires_binding
    CHECK (NOT (trust_tier = 'normative' AND (document_id IS NULL OR clause_id IS NULL OR page IS NULL)))
CONSTRAINT calc_steps_decision_not_normative
    CHECK (NOT (step_type = 'decision' AND trust_tier = 'normative'))
```
`bbox` is deliberately **excluded** from the anti-laundering CHECK even for normative rows — the Eval
Bbox Coverage Guard's B8 case (`AS/NZS 3500.2:2021::6.6.1`, a Table chunk) already establishes that a
legitimately normative, verified citation can have `bbox=NULL`; `page` never is. Requiring bbox here
would reject normative table citations the rest of the app already accepts. Confirmed live: a
normative row with `page` set and `bbox=NULL` inserts successfully; an unbound normative row and a
normative decision row both correctly raise `CheckViolation`.

**Backend (Phase 2):** `backend/app/calc_chain_store.py` + `backend/app/routers/calc_chains.py` —
`POST /chains`, `GET /chains/{id}`, `POST /chains/{id}/steps`. Fully additive: does not touch
`POST /calculators/extract` or `POST /calculators/execute`. Compute steps call the **exact same**
functions those routes use (`calculators.registry.get_spec()`, `services.calc_extraction.
normalise_confirmed_inputs()`) in-process — same deterministic path, no model arithmetic anywhere in
this module.

- **Input steps never reject** — an unresolved clause reference persists `trust_tier='precedent'` +
  `unverified_reference=true`, never an error. Confirmed live: a real clause
  (`AS 1668.2-2012::4.4.3`) resolved to `trust_tier='normative'`, `page=45`; a fabricated clause
  (`AS 1668.2-2012::99.99.99`) correctly landed `trust_tier='precedent'`, `page=null`,
  `unverified_reference=true` — both `201`, neither rejected.
- **Compute steps persist `{calculator_id, inputs, result}`, not just a result** — a reviewer asking
  "what did you feed the fan-sizing calc?" needs the inputs, not only the output. `execution_id` is
  minted by this module as the step's own internal identity — `POST /calculators/execute` has no such
  concept to borrow from (confirmed: it returns a bare result dict, nothing else). An unknown
  `calculator_id` fails loud (404), confirmed live. Compute steps are always `trust_tier='precedent'`
  by construction — a deterministic calculation is not a corpus citation.
- **Decision steps** are narrative-only, always `trust_tier='precedent'` — enforced both in the store
  function and, independently, by the DB CHECK constraint (belt-and-braces, not single-point).

**Finalize + versioning (Phase 3):** `POST /chains/{id}/finalize` — validates ordinal continuity
(`calc_chain_store._validate_ordinal_continuity()`: the chain's step ordinals must be an unbroken
`1..N` sequence with no gaps and no empty chain), then sets `status='finalized'`. Does **not** write
into `public.knowledge_cards` — see the scope correction below. `finalize()` is deliberately **not
idempotent**: calling it again on an already-finalized chain is `409`, not a silent no-op (confirmed
live — a real accidental double-call during testing produced exactly this).

**Immutability is fork-on-write, not a soft rule.** `add_input_step()`/`add_compute_step()`/
`add_decision_step()` each call `_fork_if_finalized()` before inserting: if the target chain is
already `finalized`, a new `draft` chain (`version+1`) is created, every existing step is copied into
it verbatim (fresh step ids, identical content), the prior chain's `superseded_by` is set to the new
chain's id, and the new step lands on the new chain instead — the caller finds out via the returned
step's own `chain_id`, which differs from the one they posted to. **Confirmed live, not just
designed**: added a 4th step to a finalized 3-step chain; the response's `chain_id` was a different
UUID (v2). Fetched v1 directly afterward — `status` still `finalized`, `version` still `1`,
`superseded_by` now pointing at v2, and its three step **ids were byte-identical** to before the
fork (nothing UPDATEd or DELETEd). Fetched v2 — `status='draft'`, `version=2`, 4 steps (3 fresh-id
copies with matching content + the new one), `superseded_by=null`. A finalized chain's own rows are
never mutated by anything in this module, ever — the fork *is* the immutability guarantee, not a
convention layered on top of one.

**Scope correction on finalize, applied before this phase started (per direct instruction):** the
original prompt described finalize as materialising a `calc_snapshot`-shaped record directly into
`public.knowledge_cards`. That's deferred to the separate Knowledge-Hub-fold follow-on, where it
belongs alongside `card_gate` and retrieval-exclusion, verified as one unit — not here. Reason: the
moment a finalized chain drops a `draft`-status card into the Hub's card table, correctness depends on
the retrieval path actually filtering on that status to keep firm-authored calc reasoning out of the
normative answer stream. That's a laundering-adjacent risk of exactly the kind this feature exists to
prevent structurally, not by trusting a filter that isn't in scope yet. Phase 3 finalizes into
`calc_chains`/`calc_steps` only; Phase 5's review render reads from those tables directly, so nothing
in this prompt's own scope is lost by deferring the card write.

**Phase 4 — authoring UI, built and verified live.** `frontend/components/calcChains/` —
`ChainBuilder.tsx` (orchestrator: create/load a chain, step-type picker, step list, finalize),
`InputStepForm.tsx`, `ComputeStepForm.tsx`, `DecisionStepForm.tsx`, `CalcChainBadges.tsx`
(`NormativeBadge`/`PrecedentBadge`/`UnverifiedReferenceNotice` — same solid-pine/dashed-amber
grammar as `TrustBadge.tsx`/`PrecedentBadges.tsx`, a new component not an import of either), and
`CalcStepClauseViewer.tsx` (a fixed-position overlay composing the existing `PdfViewerPanel.tsx`
verbatim — no new PDF viewer). Mounted into `frontend/components/CalculatorsTabs.tsx` behind a new
"Single Calculator" / "Calculation Chain" mode toggle, sitting alongside the pre-existing calculator
tab-picker rather than replacing it.

`ComputeStepForm.tsx` is the one genuinely new interaction pattern: it mirrors
`ExtractionCard.tsx`'s stated/default/missing confirmation-quiz visual language (green/amber/red
badges, a per-field "confirm" checkbox for amber fields) but is NOT a reuse of that component and
involves no LLM call anywhere — field metadata comes from `GET /chains/calculator-specs`
(`inspect.signature()` introspection, see Phase 2 above), so "default" here means the calculator
function's own Python default, not an extraction guess. Dimensional fields (`unit` set on the
`ParamSpec`) post as `{value, unit}`; unitless fields (e.g. `n1`) post as a plain scalar — same
distinction confirmed live in Phase 2's backend testing.

`ChainBuilder.tsx` has to handle fork-on-write explicitly: `addChainStep()` returns only the new
*step*, not the chain, so when the returned step's `chain_id` differs from the chain on screen (i.e.
a step was just added to an already-finalized chain, forking it), the component re-fetches the full
chain by the new id rather than appending in place. The Finalize button is disabled (label
"Finalized") once `status==="finalized"` — there is no re-finalize action; the only way to progress a
finalized chain is adding a step, which forks a new draft version automatically.

**Verified live** (Playwright, `pw-verify@meridian.test` / `pw-verify-test` tenant): created a chain;
added a resolved input step (`AS 1668.2-2012::4.4.3`) → rendered with the solid-pine "Normative" badge
and a working "View clause" link; added an unresolved input step (a fabricated clause id) → rendered
with the dashed-amber "Precedent" badge and the amber "Unverified reference" notice, no clause link
(matches `canView = document_id && clause_id && page !== null`); added a compute step
(`as1668_carpark_ventilation`, filled via the stated/default/missing UI) → executed server-side and
rendered its result inline, correctly precedent-tier (a compute step carries no clause binding of its
own, so it can never be normative — structural, not a UI choice); added a decision step → rendered
precedent-tier with its narrative; clicked "View clause" → `CalcStepClauseViewer` opened
`PdfViewerPanel.tsx` showing the resolved page — and incidentally exercised the `no_position` sky-blue
state for real (this clause's node has `bbox=null`), confirming the reused component's two-invariant
handling (see "PDF Source Viewer" above) works correctly through the new wrapper, not just visually;
finalized the chain → status flipped to `FINALIZED`, Finalize button correctly disabled. `npx tsc
--noEmit` and `npm run lint` both clean on every new/changed Phase 4 file (three pre-existing
`react-hooks/set-state-in-effect` lint errors seen in `AppRail.tsx`/`PdfViewerPanel.tsx` are unrelated
prior findings, not introduced here).

**Phase 5 — review render + clause click-through, built and verified live.**
`frontend/components/calcChains/ChainReviewSheet.tsx`, mounted at
`frontend/app/(app)/calculators/chains/[chainId]/page.tsx` (`useParams`, same pattern as
`workspace/[projectId]/page.tsx` — a plain client component doing its own fetch/loading/error
handling, not a server component reading `params` as a promise). Read-only: no add-step
affordances, no finalize button. Reuses `CalcChainBadges.tsx` and `CalcStepClauseViewer.tsx`
verbatim from Phase 4 — no new viewer, no new badge component. `ChainBuilder.tsx` gained a "View
review sheet" link (opens in a new tab, `target="_blank"`) next to the status badge, so the two
surfaces are actually reachable from each other.

Unlike `ChainBuilder.tsx`'s `StepRow` (which truncates a compute step's result to 3 entries for
the compact authoring view), `ChainReviewSheet.tsx`'s `ReviewStepDetail` renders a compute step's
**full** `execution_result` — every entry in both `inputs` and `result`, not a summary — since a
reviewer interrogating the reasoning needs the complete picture, not a preview.

**Superseded-version handling**: when `chain.superseded_by` is set, the sheet shows an amber notice
("This version has been superseded") linking to `/calculators/chains/{superseded_by}` — the same
fork-on-write versioning Phase 3/4 established. A non-finalized (`draft`) chain is still viewable
(the review sheet is reachable by chain id regardless of status) but shows a neutral "still in
draft" notice instead of pretending it's a finalized record.

**Verified live** (Playwright, `pw-verify@meridian.test`): loaded a finalized chain's review sheet
— correct trust-tier badges throughout, full compute-step `Inputs`/`Result` breakdown (all ~10
result fields shown, not truncated), working "View clause" click-through into the same
`PdfViewerPanel.tsx` reused in Phase 4. Then, from `ChainBuilder.tsx`, loaded that same finalized
chain by id and added a decision step — confirmed this forks a new chain id (per Phase 3/4's
fork-on-write). Reloaded the ORIGINAL chain's review sheet — now shows the superseded notice
correctly, and following its link lands on the new (forked) chain's review sheet, which in turn
shows NO superseded notice and the neutral draft notice instead (since only a step was added, not
re-finalized) — confirming the two states are mutually exclusive and correctly wired end to end,
not just individually correct in isolation. `npx tsc --noEmit` and `npm run lint` both clean on
every new/changed Phase 5 file.

**Phase 6 — CLAUDE.md prohibitions + regression guard, built and verified.** Four items added to
the "Hard Constraints" list (see above): the single-resolver rule for clause resolution, the
normative-requires-positional-provenance rule, the compute-steps-route-through-the-execute-engine
rule, and the finalized-chains-are-immutable/fork-only rule — extending the existing list, not
rewriting it.

**Regression guard**: `scripts/run_evals.py`'s `check_calc_chain_resolution_guard()` is a
structural guard on `rag.indexer.resolve_clause()` — confirmed by reading `add_input_step()`
directly that `resolve_clause()`'s return value is the *sole* determinant of `trust_tier`
(`'normative'` iff it returns non-None), so verifying the resolver's own behaviour is sufficient
to guarantee the persisted property without a live Postgres insert into `calc_chains`/`calc_steps`
on every eval run. Unlike the Eval Bbox Coverage Guard above (which piggybacks on a real NL query
case's own instrumentation), there is no natural-language query that exercises "resolve this exact
`(document_id, clause_id)` pair" — so it is wired in as its own golden-set case (`CC1`,
`guard_type: "calc_chain_resolution"`) that `run_one()`/`score_case()` special-case to call the
guard function directly instead of the router/LLM pipeline, costing zero additional Anthropic API
calls beyond whatever the same run already spent loading the standards index for other cases.
Positive anchor: `AS 1668.2-2012` Cl. `4.4.3` must resolve with a non-null page. Negative anchor: a
fabricated clause id (`99.99.99-not-a-real-clause`) must resolve to `None` — if this ever started
"resolving," a fabricated calc-chain input-step reference could launder into `trust_tier='normative'`,
which is exactly the property `calc_steps_normative_requires_binding` exists to prevent. A third
state, `skipped` (the local standards corpus isn't present at all, e.g. a bare CI checkout with no
`documents/`/`index_storage/`), is reported distinctly and never scored as a regression either way.

**Confirmed passing via a standalone in-process check** (`resolve_clause()` called directly against
the real local corpus, no golden-set harness invocation, no API spend, 2026-07-08) — both anchors
behave correctly, and a further sanity pass against a *different* document
(`AS/NZS 3500.1:2021` Cl. `3.3.2` resolves; the same fabricated-style id against it does not; an
entirely unknown document name returns `None`) confirmed the check isn't a tautology. **Left as
`status: "known_gap"` in `evals/golden_set.jsonl`, not `baseline_pass`** — promotion follows this
repo's established convention (see `V2-1`..`V2-5`, `S5`) of requiring an actual
`scripts/run_evals.py` invocation before promoting, and none has been run since this case was
added; the next real (paid) run should show it passing and can promote it then.

Calculation Chain (`calc_snapshot`) is now complete end to end: schema (Phase 1) → step binding +
endpoints (Phase 2) → finalize/versioning (Phase 3) → authoring UI (Phase 4) → review render (Phase
5) → prohibitions + regression guard (Phase 6). Two follow-ons remain deliberately out of scope,
not started, and not scaffolded by anything built here: the Knowledge-Hub-fold (finalize
materialising into `public.knowledge_cards`, gated by `card_gate` — see the Phase 3 scope
correction above for why) and extraction-assisted authoring (paste-working → Haiku proposes typed
steps as a starting point for the author to confirm/edit, never auto-execute) — the latter was
explicitly excluded from this prompt's scope from the outset and nothing above assumes it exists.

---

## Tenant Document Intake Queue

The first surface of the eventual admin portal — lets a firm admin submit licensed standards
documents for indexing, and see where each submission sits. Nothing else from that portal is in
scope: no seat/licence management, no billing, no calculator management, no automated parser
invocation or indexing trigger, no notification/email on state change, no platform-staff frontend
(staff act through the API directly, per explicit instruction), and no change to `corpus_gate`,
parsers, or the calc engine.

**Phase 0 found two real gaps, both explicitly approved before being built, not silently invented:**
no platform-staff (cross-tenant) role existed anywhere in this codebase — only tenant-scoped
`app_users.role` (`'tester' | 'admin'`); and no programmatic file-storage mechanism existed anywhere
— `documents/` (licensed corpus PDFs) is a manually-populated, gitignored local directory, unrelated
to this feature.

### Schema (`supabase/migrations/0009_document_submissions.sql`, `0010_document_submissions_corpus_id.sql`)

**`public.app_users` gained `is_platform_staff boolean NOT NULL DEFAULT false`** — a minimal,
deliberately *orthogonal* marker, not a third `role` value. `role` already has a specific runtime
meaning (binding-mode selection, see "Auth & Entitlements" above) unrelated to cross-tenant platform
access; conflating the two would make `role` mean different things on different code paths. A
platform-staff user still needs some `tenant_id` on their own `app_users` row (that `NOT NULL` is
unchanged) — `is_platform_staff` alone gates their cross-tenant access, not which tenant they're
nominally attached to. `entitlements.list_authorized_corpora()` now returns a 4-tuple
(`tenant_id, role, is_platform_staff, corpus_ids`); both `role` and `is_platform_staff` are exposed on
`RequestContext` (see "Auth & Entitlements" above) — previously resolved internally by
`get_request_context()` but never surfaced, since nothing needed them until this feature.

**`public.document_submissions`** — `tenant_id` (FK → `tenants`, cascade), `uploader_user_id` (FK →
`auth.users`, nullable, `ON DELETE SET NULL` — a submission is a tenant business record that must
survive the uploader's account later being removed, unlike `app_users`' own cascade-on-delete),
`original_filename`, `storage_key`, `content_hash`, `declared_standard` (nullable — conditional on
`source_type`, see "Document Intake — Source-Type Tagging and Admissibility" below;
unconditionally `NOT NULL` only up through this feature's original build), `source_type` (closed
seven-value set, immutable after insert, added by that same later prompt), `project_id` (nullable FK →
`public.projects`, required only for the three project-anchored source types), `submitted_at`, `state`
(`CHECK IN ('submitted', 'received', 'rejected')` — no fourth "linked" value, see the invariant
below), `corpus_id` + `corpus_document_id` (both free text, no FK — no corpus-document registry exists
anywhere in this codebase to reference; `document_id` elsewhere is either Python-side parser metadata
or, in Postgres, an unconstrained free-text column, e.g. `calc_steps.document_id` — this follows that
same precedent), `rejection_reason`.

Four CHECK constraints: rejection reason present iff `state='rejected'`; a rejected submission can
never carry `corpus_document_id` or `corpus_id` (added beyond spec — linking a rejected submission is
nonsensical, same "constrain the impossible combination" pattern as `calc_steps_decision_not_normative`);
`corpus_id`/`corpus_document_id` must be set together or not at all (a linkage with only one of the
two is meaningless); and `UNIQUE(tenant_id, content_hash)`, which makes "reject a duplicate submission"
a real, race-safe DB constraint rather than a check-then-insert.

**`corpus_id` was added in a follow-on migration (0010), not the original 0009** — found while
implementing the status-resolution API, not part of the original Phase 1 report, flagged explicitly
rather than folded in silently. Without it, resolving a linked submission's status would have to guess
which corpus `corpus_document_id` belongs to from the *reading* caller's own request-scoped
`corpus_id` — correct only by coincidence today (exactly one corpus exists) and wrong in general: the
corpus a document was linked against by platform staff must never depend on which corpus a later
reader happens to be querying under. `corpus_id` is set together with `corpus_document_id` by the
link endpoint and read from *there* at resolution time, never re-derived from the caller's context.

### RLS — the first real per-row policies in this codebase

Every existing tenant table (0001–0008) relies solely on RLS-enabled-with-zero-policies plus FastAPI's
service-role connection bypassing RLS entirely, with authorization enforced purely at the application
layer (`RequestContext`) — see "Postgres Connections" above. `document_submissions` has four real
`CREATE POLICY` statements: tenant members `SELECT` their own tenant's rows; tenant admins
(`role='admin'`) additionally `INSERT` for their own tenant; platform staff (`is_platform_staff`)
`SELECT` and `UPDATE` across every tenant. `CREATE POLICY` has no native `IF NOT EXISTS` — idempotency
uses `DROP POLICY IF EXISTS` immediately before each `CREATE POLICY`.

**Important, stated plainly**: FastAPI's connection (`db.py`, service-role) still bypasses these
policies today, same as every other table — they are real and DB-enforced, but currently inert
against this app's actual request path. Application-layer authorization in
`backend/app/routers/document_intake.py` is what actually gates requests; these policies are a second,
defense-in-depth layer against a future direct-Postgres-as-authenticated-user access path, not a
replacement for it.

### No-parallel-status-authority invariant

The queue must never become a second source of truth for corpus status. `state` on the row is the
pre-corpus record only (`submitted`/`received`/`rejected`) — once `corpus_id`/`corpus_document_id` are
set, the caller-facing state is **read live from `corpus.get_corpus(corpus_id)`**, never copied,
cached, or mirrored onto the row. `document_intake_store.py`'s `resolve_submission_state()` is the
*one* place this resolution happens; every read path (tenant-scoped list/get) calls it rather than
reading `row['state']` directly. If `corpus_id` doesn't resolve to a real manifest, this raises
`AmbiguousCorpusLinkError` → the API returns 500 — it never falls back to the stored `state` column.
Verified live: correct resolution in both the unlinked and linked states, and the fail-loud path fires
correctly for a synthetic unresolvable `corpus_id`.

**Known, accepted limitation**: `corpus_gate` has no per-document status concept — only per-corpus
(`CorpusManifest.status` covers an entire corpus, e.g. all of `"bse"`). Resolving a linked
submission's status therefore reports the status of the *whole corpus*, not something specific to
`corpus_document_id`. This satisfies the invariant literally (still no locally-cached status, still
always live) but is a coarser signal than "this document" might imply — the one real corpus today is
uniformly `production`, so every linked submission currently shows the same resolved state regardless
of which document it is.

### API (`backend/app/routers/document_intake.py`, `backend/app/document_intake_store.py`)

All via the existing `get_request_context()` dependency — no new auth path.

| Endpoint | Auth | Notes |
|---|---|---|
| `POST /document-submissions` | `role == "admin"` | Multipart: `file` + `declared_standard`. PDF only, 100MB ceiling. Uploads to Storage before writing the row — a storage failure aborts before any DB write. Duplicate `content_hash` within a tenant → 409, from the DB's own `UniqueViolation`. |
| `GET /document-submissions` | any tenant member | Tenant-scoped list, resolved state per row. |
| `GET /document-submissions/{id}` | any tenant member | 404 (not 403) for a real cross-tenant id — a caller can't distinguish "not found" from "not yours." |
| `POST /document-submissions/{id}/transition` | `is_platform_staff` | Pre-corpus state only; explicitly refuses `state="rejected"` (422, points at the reject endpoint) — that target requires a reason this generic endpoint can't enforce as conditionally-required. |
| `POST /document-submissions/{id}/reject` | `is_platform_staff` | Sets `state='rejected'` + `rejection_reason` atomically — the only path to rejected. Refuses an already-linked submission. |
| `POST /document-submissions/{id}/link` | `is_platform_staff` | Sets `corpus_id` + `corpus_document_id` together. Refuses a rejected submission. Never validates `corpus_document_id` against real corpus content — no registry exists to validate against. |

**No platform-staff list/read endpoint** — out of explicit scope ("no platform-staff frontend; staff
act through the API for now" reads as acting on a *known* id, not discovering one via this API). Staff
currently need an external means (a direct DB query) to find which `submission_id` to act on.

### Storage

`backend/app/document_intake_storage.py` — Supabase Storage via the `supabase` Python package
(already a dependency, previously used only in disposable root-level scripts; this is its first
application-code use). Private bucket `document-submissions`, key convention
`submissions/{tenant_id}/{submission_id}/{filename}`. Chosen over a local mounted volume (Phase 0's
other real option) because it reuses the existing Supabase project with zero new infrastructure and
behaves identically in local dev and the single-VPS deploy. Requires `python-multipart` (new
dependency, `requirements.txt`) for FastAPI's `UploadFile`/`Form` parsing — the first upload endpoint
in this codebase to need it.

### Frontend

`frontend/app/(app)/document-intake/page.tsx` — self-contained, no shared "admin portal" shell (there
isn't one yet). Upload form (`SubmissionUploadForm.tsx`) renders only for tenant admins (`GET
/me/profile`'s `role`), matching the backend's own 403 boundary. List always shows `resolved_state`,
never the raw `state` column. `SubmissionStateBadge.tsx`: pre-corpus states render neutral/muted with
a glyph (rejected uses the pre-existing generic `--color-error` token, not a new colour axis — this
codebase's four governed axes don't cover "workflow state," and adding a fifth needs review per Hard
Constraints); linked submissions reuse the exact `--color-corpus-status-*` tokens
`AccountFooterPopover.tsx`'s own status badge already uses, for their intended meaning. Sidebar entry
added to `AppRail.tsx`'s `NAV_ITEMS` following the exact minimal-addition pattern the Firm Precedent
Register section names as the precedent to follow.

---

## Firm Trust Tier

Schema, enforcement, and a rendering token only — the foundation for Meridian's eventual "company
brain" (firm-authored engineering decisions, design guides, RFI responses, standard details layered
over the standards corpus). No capture UI, no ingestion changes, no retrieval changes; decision
records, intake source-type tagging, a client requirement tier, and a project entity are all
deliberately deferred, not started here.

**Premise correction, found in Phase 0, confirmed before building anything.** There was no pre-existing
unified "corpus trust" column/domain anywhere in this codebase to extend. Three independent,
feature-local mechanisms already existed — `calc_steps.trust_tier` (`normative`/`precedent`,
calc-chain-scoped), `drawings.tier` (`standard_detail`/`project_precedent`, drawings-scoped),
`decisions.status` (`verified`/`superseded`/`demo`, a verification axis, not a trust axis) — plus two
non-DB mechanisms (standards-corpus `is_normative`/`normative_uncertain`, and `firm_knowledge`
retrieval-category membership). None of these is a general "is this content corpus-derived" signal, and
none was touched by this prompt. **`firm_precedent` lives on `public.knowledge_cards`** —
confirmed with the user against an explicit alternative (a brand-new empty table) — because that table
is where CLAUDE.md's own "Knowledge Hub" section already anticipated this evolution ("a possible later,
additive schema evolution on top of `public.knowledge_cards`").

### Schema (`supabase/migrations/0011_knowledge_cards_trust_tier.sql`)

`public.knowledge_cards` gained `trust_tier text NOT NULL DEFAULT 'firm_precedent' CHECK (trust_tier IN
('precedent', 'firm_precedent'))` and `source_origin text NOT NULL DEFAULT 'tenant_authored' CHECK
(source_origin IN ('licensed_corpus', 'tenant_authored'))`. **`'normative'` is not a legal value on this
table at all** — nothing populates `knowledge_cards` from the corpus pipeline (cards are always either
manually authored or AI-extracted into the firm's own distilled summary, never a verbatim corpus
citation) — excluding it from the CHECK is a stronger guarantee than allowing it and requiring
`origin='licensed_corpus'` would be, since it structurally cannot occur, not just constrained not to.
`'precedent'` (bare) is a legal value for future use but has zero real rows today — nothing in the
current capture path sets it.

**Backfill direction is the opposite of what a naive default would suggest, and that's correct.** All
pre-existing rows backfilled to `firm_precedent`/`tenant_authored` — every one of them is firm-authored
by construction (see the `'normative'`-exclusion reasoning above), so `licensed_corpus` would have been
false for this specific table, unlike the two tables (`calc_steps`, `drawings`) that already held a mix
and were correctly left untouched.

**Anti-laundering CHECK**: `knowledge_cards_firm_precedent_requires_tenant_authored` —
`CHECK (NOT (trust_tier = 'firm_precedent' AND source_origin <> 'tenant_authored'))`. `tenant_id` being
`NOT NULL` for every row (since `0005_knowledge_cards.sql`) already structurally guarantees the
"`firm_precedent` implies a real tenant" half of the invariant — no additional CHECK needed for that.

**Trust tier is immutable after insert; promotion is a status change, never a tier change.** A
`BEFORE UPDATE` trigger (`knowledge_cards_trust_tier_immutable` /
`reject_knowledge_card_trust_tier_change()`) rejects any `UPDATE` that changes either `trust_tier` or
`source_origin` — both columns, not just the tier alone, since changing origin post-insert while tier
stays fixed is the same laundering vector through the other half of the pairing. If a future
verification workflow needs "promote this card," it must be a new column (e.g. a status field), never a
mutation of `trust_tier`/`source_origin`.

**Firm content never binds through `corpus_gate`.** Confirmed structurally, not just asserted:
`corpus_gate.py`'s entire API (`bind_corpus`/`promote_corpus`) takes only a `corpus_id`, has no
document/row/tier-shaped parameter anywhere, and its source never mentions `trust_tier` or
`knowledge_cards`. The real reason firm content can't bind normatively is that `knowledge_cards` is
absent from the retrieval pipeline `corpus_gate`'s binding decision is even about — confirmed absent
from both `rag/indexer.py`'s `CATEGORIES` and `corpus.py`'s `BSE_CORPUS.index_spec.categories`. Per
this prompt's own explicit instruction, no parallel check was added to `corpus_gate.py` or anywhere
else — Phase 0 found it has no row-level rejection mechanism at all (whole-corpus API only), and the
prompt said stop and report rather than invent one. Proven as a permanent, dependency-free test module,
`tests/test_firm_trust_tier_corpus_gate.py` (5 tests, no DB connection — matches
`tests/test_models.py`'s convention), not a one-off script, since this is exactly the kind of regression
guard worth keeping if `knowledge_cards` were ever accidentally wired into retrieval later.

**Known, accepted limitation**: `firm_knowledge` (the pre-existing retrieval category — see "Agent
Architecture") ingests tenant content through the generic pipeline with no trust marking beyond
`is_normative` defaulting to null → renders `"uncertain"`. This is the one place tenant content could
plausibly be mistaken for corpus content today, since it shares `SourceItem`/`ClauseDetail.tsx` with
real AS/NCC standards. Flagged, not fixed — retrieval changes are explicitly out of this prompt's scope.

### RLS — and a real bug found and fixed while verifying it

`public.knowledge_cards` gained one real per-row `SELECT` policy (`knowledge_cards_tenant_select`,
scoped by `auth.uid() → app_users.tenant_id`) — the second table in this codebase with a real policy,
after `document_submissions` (Tenant Document Intake Queue). Same caveat as that one: FastAPI's
service-role connection (`db.py`) still bypasses it; `knowledge_hub_store.py`'s own tenant scoping is
what actually gates today's requests.

**A real, structural RLS bug was found and fixed proving this policy under a genuine authenticated
session** (`_firm_trust_tier_rls_live_check.py`, using the existing `pw-verify@meridian.test` /
`pw-verify-test` tester account via `supabase-py`'s anon-key sign-in — the only way to actually exercise
`auth.uid()`, since the service-role connection every other verification script in this codebase uses
bypasses RLS entirely and never sets that claim). Both `document_submissions_tenant_select` and
`knowledge_cards_tenant_select` resolve the caller's tenant by subquerying `public.app_users` inside
their own `USING` clause — but that subquery **also runs under RLS**, and `app_users` has had RLS
enabled with zero policies since `0001_entitlement_schema.sql`. With no `SELECT` policy on `app_users`,
the subquery always returned an empty set for any authenticated caller, making `tenant_id IN (<empty>)`
always false — **for everyone, including reads of the caller's own tenant's data**, not just cross-tenant
reads. This went uncaught for `document_submissions` because that feature's own Phase 1 verification
only checked policy *definitions* existed (`pg_policies`), never tested under a real session — the exact
limitation this feature's own Phase 1 report flagged and then chased down for real.

**Fix**: `supabase/migrations/0012_app_users_self_select.sql` — a narrow self-read policy
(`user_id = auth.uid()`) on `app_users`, letting a user read only their own entitlement row. Applied and
re-verified live: both `knowledge_cards` and `document_submissions` now correctly allow own-tenant reads
and block cross-tenant reads under a real authenticated session. Does not change this app's actual
runtime behaviour — the service-role connection still bypasses RLS either way — but any tenant-scoping
policy anywhere in this codebase that resolves tenancy via `app_users` (all of them, today and future)
now actually works under a real session, not just on paper.

### Enforcement, proven live

`_firm_trust_tier_phase1_apply.py`/`_firm_trust_tier_phase2_apply.py` (disposable, rollback-only
SAVEPOINT proofs via the service-role connection, plus the real authenticated-session RLS proof): insert
`firm_precedent` without `tenant_id` → rejected (`NOT NULL`); insert implying a normative/tenant-authored
conflict, both the literal `trust_tier='normative'` attempt and the `firm_precedent`+`licensed_corpus`
mirror case → rejected (`CheckViolation`); update trust tier, both directions
(`firm_precedent → precedent` and `precedent → firm_precedent`) → rejected (immutability trigger); own-
tenant read of a `firm_precedent` row → succeeds; cross-tenant read of a real `firm_precedent` row → zero
rows, under a real session.

### Rendering token

`frontend/components/knowledge/TrustTierBadge.tsx` — the confirmed token: `firm_precedent` renders solid
bone fill (`--color-bone`, previously never used as a semantic accent — repurposing it here is a
genuinely new, unambiguous signal within the existing palette), solid pine-700 border (lighter than
`--color-normative`'s pine-900, so the two stay distinguishable even solid-vs-solid), ink text, a
distinct ⌂ glyph; `precedent` reuses the existing amber-dashed grammar unchanged. **Throws on an
unrecognised tier** — both at compile time (a TypeScript `never` exhaustiveness assertion) and at
runtime (`throw new Error(...)` in the switch's `default`) — no fallback styling. Wired into
`KnowledgeCard.tsx`'s existing badge row; confirmed and documented inline that this does not cross that
component's pre-existing authority-separation boundary (`ClauseDetail.tsx`/`normativity.ts` remain
untouched and unimported). Legend: one explanatory line in the Knowledge Hub page header (no dedicated
legend component exists anywhere in this design system to extend — kept minimal per the prompt's own
scope). Not wired into any other view, facet, or filter.

### A pre-existing, unrelated bug fixed to make Phase 4 possible at all

`scripts/run_evals.py` could not run a single golden-set case before this prompt's Phase 4 —
`answer_fast_path()`/`answer_multi_doc()`/`run_query()` all interleave `StageEvent` objects with string
tokens (Response Animation), and this harness's five `"".join(generator)` call sites were never updated
to filter them the way `backend/app/query_logic.py`'s own streaming code already does
(`isinstance(item, StageEvent)`). Fixed with one `_join_text_only()` helper applied at all five sites.
Unrelated to trust tier, but blocking — flagged rather than folded in silently. With it fixed, the run
reported 8 nominal `baseline_pass` regressions, all traced to the same root cause: eval-fixture staleness
in `golden_set.jsonl`'s `expected_chunk_ids` (an exact match on a node-build-time ordinal suffix that
drifts across local `index_storage/` rebuilds, e.g. expecting `AS 1668.2-2012::A::0` when the correct
clause is now retrieved as `AS 1668.2-2012::A::63`) — not response-quality regressions (`answer_hit`
passed for 7 of the 8). Zero regressions traced to any code change in this session. Not fixed here
(out of scope for a schema/enforcement/token prompt) — flagged for whoever owns the golden set next.

---

## Workspace Project Reconciliation

Migrates Workspace's project entity from a flat-JSON store (`projects.json`, Prompt 29 Phase 1) to
Postgres (`public.projects`/`public.clients`), and explicitly replaces Phases 1–3 of an earlier,
separately-scoped "Project entity" prompt that was paused at its own Phase 0 once recon found a real
premise collision: Workspace's flat-JSON entity already occupied the exact `/projects` route paths
and `get_project(project_id)` contract that prompt's own Postgres design would have needed. This
prompt is the resolution — one entity, one store, going forward, decided (not reopened) before Phase
1 began.

**`public.projects`/`public.clients` is the one project entity now — `projects.json` is retired, not
kept as a fallback or a second read path.** Reintroducing any second project store — a new JSON file,
a second Postgres table, a per-feature project-shaped cache — is an architectural violation of exactly
the kind this prompt exists to close, not a style choice. See Hard Constraints below.

### Schema (`supabase/migrations/0013_projects_clients.sql`, applied Phase 1)

`public.clients` (`id`, `tenant_id` FK, `name`, `created_at`) and `public.projects` (`id`, `tenant_id`
FK, `name`, `job_number` nullable-unique-per-tenant, `client_id` FK → clients `ON DELETE SET NULL`,
`discipline` CHECK `hydraulic|mechanical|both`, `notes`, `location` nullable, `ncc_building_classes
text[]` CHECK against the full `"1a".."10c"` suffix set, `climate_zone` nullable CHECK `'1'..'8'`
(genuinely new — Phase 0 found no prior structured climate-zone representation anywhere in this
codebase; every earlier reference was free text embedded in a location string), `jurisdiction`
nullable CHECK against the 8 state/territory codes, `status` CHECK `active|archived` (this is
Workspace's "archive not delete" mechanism — there is no `DELETE /projects/{id}` route and never
should be), `created_by` nullable FK → `auth.users` `ON DELETE SET NULL` (Workspace's flat-JSON store
never recorded a creator — nullable rather than backfilled by guessing an identity), `created_at`/
`updated_at`. Plus two additive, nullable `project_id` columns: `public.conversations.project_id`
(`ON DELETE SET NULL`, not CASCADE — archiving/deleting a project must never delete real conversation
history, an orphaned conversation falls into the sidebar's "Unassigned" bucket, it never disappears)
and `public.calc_chains.project_id` (same `ON DELETE SET NULL`, set-at-insert only — see the
`_fork_if_finalized()` note below).

**Real per-row RLS, not RLS-enabled-with-zero-policies** — `clients_tenant_select`/`_insert` and
`projects_tenant_select`/`_insert`/`_update`, all resolving tenancy via the same `app_users`
subquery pattern `document_submissions`/`knowledge_cards` already established, and therefore
depending on `app_users_self_select` (`0012`) the same way those do — see CLAUDE.md's "Postgres
Connections"-adjacent "Firm Trust Tier" section for the incident that makes this dependency
load-bearing, not optional. **Verified under a real authenticated session, not just `pg_policies`
presence, for both tables** — `_project_reconciliation_phase1_apply.py` proved `projects` at
schema-apply time; `_project_reconciliation_phase5_verify.py` (Phase 5) proved `clients` the same
way, since Phase 1 deliberately deferred it (see that migration's own RLS section header comment).
Both: own-tenant insert+read succeeds, cross-tenant read of a real different-tenant row returns zero
rows.

### Data migration (Phase 2, run once, already executed)

`_project_reconciliation_phase2_migrate.py` — reads `projects.json`, inserts into `public.projects`/
`public.clients` inside a single transaction (commit only after `verify()` passes), then archives
`projects.json` (moved, never deleted, to `projects.json.archived-<UTC-timestamp>Z`) only after a
successful commit — file and DB state can never diverge from a partial failure, because the file move
happens strictly after the DB side is already durable. `.gitignore` covers the archived-file pattern
(`projects.json.archived-*`) alongside the pre-existing bare `projects.json` entry — a real gap
(exact-match glob doesn't cover a suffixed filename) caught and closed during this migration, not
before.

Three explicitly-confirmed field decisions, not silent defaults: the one stale pre-tenancy
`tenant_id: "default"` value remapped to the real `isleslachlan` tenant; the free-text `client` value
("JDA" — name-shaped, not prose, so a lossless transform) promoted to a real `clients` row + FK rather
than dropped; the free-text `location` value ("BNE") kept as `projects.location text NULL` rather than
silently discarded, since the original schema draft omitted it despite naming discipline/notes as
"carried over so nothing is lost."

**Not idempotent by design** — `_check_not_already_migrated()` refuses a re-run against ids that
already exist in `public.projects` (`MigrationHalted`, not a silent upsert), rather than risking
duplicate rows. `MigrationHalted` is also raised, before any write, on: an unresolvable `tenant_id`
(no `TENANT_REMAP` entry and no matching `public.tenants` row), an unrecognised `discipline`/
`jurisdiction`/`building_classification`, a missing `id`, an empty `name`, or a missing `created_at`
— halt, never skip, per this prompt's own explicit rule. `verify()` additionally cross-references
`conversation_messages.json`/`decisions.json` for any `project_id` reference that doesn't resolve
against the newly-migrated set, halting the whole migration (still pre-commit) if one doesn't. All
five of these paths — happy path, id-preservation, unmappable-field halt, refuse-duplicate-re-run,
orphan-reference halt — are proven live in Phase 5 (below) against synthetic fixtures, not just
asserted by the one real production run.

### Backward-compatible API boundary (Phase 3) — why the frontend needed near-zero changes

`backend/app/projects_store.py` was fully rewritten to be Postgres-backed, but **`get_project(project_id)`
keeps its exact original signature and contract** (no `tenant_id` argument, returns a dict or `None`)
— `backend/app/routers/conversations.py` and `decisions.py` both call it directly and check
`.get("tenant_id")` themselves, so neither file needed to change at all for this reconciliation.

The API accepts and returns the same legacy-shaped convenience fields the frontend already used
(`client` free text, `building_classification` a single string) at the HTTP boundary, while the real
schema underneath is normalized (`client_id` FK, `ncc_building_classes text[]`) — the transformation
happens server-side (`_find_or_create_client`'s successor, `client_store.find_or_create_client_cur()`,
and `_to_response()`'s `building_classification = ncc_building_classes[0] if ... else ""`). This is
why `ProjectRail.tsx`/`ProjectCreateForm.tsx`/`ProjectContextForm.tsx` needed **zero field-level
changes** — confirmed, not assumed, by reading all three before touching anything: they already
posted/rendered exactly the shape the new store accepts/returns.

`UnrecognisedEnumValueError` → HTTP 422 is `projects_store.py`'s own courtesy validation layer, not
the actual authority — the DB's own CHECK constraints are, per this codebase's established "app-layer
validation is a courtesy for a clear 4xx, the CHECK constraint is what actually can't be bypassed"
convention (see `job_number`/discipline/etc. in "RAG Configuration"-adjacent sections for the same
pattern elsewhere). If the two ever diverge, the CHECK constraint wins.

### Sidebar history grouping (`HistorySection.tsx`) — dormant, not broken

The global conversation-history sidebar groups by `project_id` (with an "Unassigned" bucket) **only
once at least one real conversation carries a non-null `project_id`** — today that's none of them,
since nothing in the frontend calls `POST /query` with a real `project_id` yet (see below). Confirmed
via explicit design choice, not an oversight: showing a permanent "Unassigned" wrapper around every
existing conversation, for data that has always been unassigned, would be a visible UI regression for
zero present benefit. The moment a real caller sets `project_id`, grouping activates automatically
with no further UI change needed. `AppRail.tsx` fetches `listProjects()` once on mount (non-critical —
a fetch failure just leaves the lookup map empty, degrading to the same "no grouping yet" state, never
breaking the primary history feature) to resolve `project_id → project name` for the grouped view.

### `project_id` is persistence-only — the core invariant Phase 4 built and proved

**Two similarly-named but structurally unrelated fields exist on `POST /query`'s `QueryRequest` — do
not conflate them, ever:**
- `project_info` (pre-existing, Prompt 29-era) — a free-text dict (name/number/building_class/
  disciplines/location/jurisdiction) **deliberately injected into `full_query`** for the LLM to read,
  via `query_logic._build_context_prefix()`.
- `project_id` (this reconciliation) — the real `public.projects` FK. Used **only** to attach the
  resulting conversation to a project row, on the CREATE path, inside `pg_store.persist_query()` —
  never read by `process_query()`, never reaches retrieval, routing, or the LLM.

Both `POST /query` and `POST /chains` accept an optional `project_id`, verified against
`get_project(project_id)`'s own `tenant_id` **before any streaming/creation starts** (404 on missing
or cross-tenant, same "fail loud before commit" pattern `conversation_id` ownership already used) —
never trusted from the request body alone. `calc_chain_store.create_chain()` and
`pg_store.persist_query()` both take `project_id` as a plain optional parameter, set once at insert.

**`calc_chains.project_id` is set-at-insert only, never mutated by an `UPDATE`** — enforced the same
way `tenant_id`/`corpus_id` already effectively are on that table (no application code path issues an
`UPDATE` to it after creation, only the one specific `superseded_by` update during a fork). Per
explicit instruction, the fork-on-write immutability mechanism itself (`_fork_if_finalized()`, see
"Calculation Chain" above) was **not redesigned** for this — `project_id` was simply added to its
existing copy-forward column list (`tenant_id`, `corpus_id`, `title` before this) so a finalized
chain's project association survives being forked, rather than silently vanishing on the new draft
version. **Known, accepted, unchanged limitation, restated here because it now also covers
`project_id`**: this immutability is application-code-enforced (the fork *is* the guarantee), not a
DB constraint — same structural gap "Calculation Chain" above already documents for every other
column on this table, not a new one this reconciliation introduces.

**Proven structurally, not just asserted** — `tests/test_project_id_inertness.py` (13 tests, zero DB/
LLM calls, matching `tests/test_firm_trust_tier_corpus_gate.py`'s own pure-source-inspection
convention): every retrieval/routing/synthesis function (`process_query`, `classify_query`,
`answer_fast_path`/`answer_multi_doc`, `run_query`, `build_agent`, `services.calc_extraction.extract`)
is checked both by signature (no `project_id` parameter) and by a full-source string scan of their
whole containing module (`project_id` must not appear anywhere in `query_logic.py`/`router.py`/
`direct_retriever.py`/`orchestrator.py`/`calc_extraction.py` — not just absent from the one function
signature checked, so it can't sneak in via a kwarg dict or `**kwargs` passthrough) — while a mirror
pair of tests confirms `project_id` genuinely IS present on `pg_store.persist_query`/
`dual_logging.log_completed_query`, so the "absence everywhere else" tests aren't vacuously proving a
parameter nobody ever added.

No caller passes a real `project_id` to `POST /query` yet — Workspace's own conversation UI
(`WorkspaceConversation.tsx`) still uses the separate, pre-existing project-scoped flat-JSON store
(`conversations_store.py`, `POST /projects/{id}/messages`), not this endpoint's Postgres persistence
path. Wiring Workspace's UI to actually set `project_id` on this path — or deciding it shouldn't be —
is a deliberately separate, not-yet-scoped decision; this reconciliation's job was the entity and the
persistence-only guarantee, not a conversation-architecture change.

### Superseded in part by Decision Retrieval (2026-10-01) — `query_logic.py` AND `orchestrator.py` are no longer claimed fully inert

**The blanket claim directly above — "never read by `process_query()`, never reaches retrieval, routing,
or the LLM" — stopped being true the moment Decision Retrieval needed project attributes to rank firm
precedent, and the tests that asserted it were retired deliberately rather than kept passing by a naming
trick.** Recorded here, dated, because a reader landing on the paragraph above via search should not take
it at face value going forward without also reading this. **This note was revised once, during Decision
Retrieval's own Phase 2**, after Phase 1's original version of it turned out to understate the real
footprint — see the "revised mid-feature" paragraph below for why, in the same spirit as not letting a
stale claim stand once it's known to be wrong.

**What changed, precisely — and it is NOT confined to `query_logic.py`.** The firm-precedent context block
has to reach the model's own prompt *before* it writes its answer (so it can cite `[decision:<id>]` inline,
per this feature's own Phase 2 spec) — but resolved `(document_id, clause_id)` pairs are only known
*inside* `direct_retriever.py`'s `answer_fast_path()`/`answer_multi_doc()` and mid-loop inside
`orchestrator.py`'s ReAct tool calls, never in `query_logic.py` (which only sees them after the whole
synthesis generator has already finished streaming — confirmed at this feature's own Phase 0). So the
lookup itself had to move into the engine, not stay a `query_logic.py`-only, post-hoc step like the Firm
Precedent Register:
- `backend/app/routers/query.py` resolves a `decision_ranking_context` bundle (the CURRENT query's
  project's `client_id`/`ncc_building_classes`/`climate_zone`/`jurisdiction`) via the same
  `get_project(project_id)` call that already validated ownership there, and passes it into
  `process_query()`.
- `query_logic.py` never receives `project_id` itself, never re-queries `public.projects`, and never
  extends what it does with the bundle beyond one call: `agent.orchestrator.set_decision_lookup_context
  (tenant_id, decision_ranking_context)`, right alongside the pre-existing `set_retrieval_mode(mode)` call
  — **before** dispatching to `answer_fast_path()`/`answer_multi_doc()`/`run_query()`, never as an argument
  to any of the three.
- `agent/orchestrator.py` holds the actual module-level state (`_current_decision_lookup_ctx`), the same
  `_current_mode`-style pattern used throughout this file (agent-caching + `sync_to_async` executor
  threads mean a module global, not a parameter or contextvar, is the only channel that reaches a
  `FunctionTool`'s closure — see that module's own "Per-query instrumentation" comment). It is read in
  exactly one place, `_inject_decision_precedent_context()`, called from `search_fn()` (the ReAct route)
  and from both of `direct_retriever.py`'s synthesis functions (which never touch the identifier
  themselves — they only call the already-confined injection function with `nodes`/`main_context_str`,
  neither of which carries project data).

**What did NOT change, and remains fully, structurally enforced**: `rag/router.py`'s `classify_query()`,
`services/calc_extraction.py`'s `extract()`, and — genuinely, confirmed by direct grep, not merely by
intent — `agent/direct_retriever.py` in its entirety. These three are untouched by Decision Retrieval and
remain exactly as inert as `tests/test_project_id_inertness.py` always asserted. Retrieval, reranking,
routing, and the actual LLM call in every route remain equally untouched — the injection only ever appends
a clearly-labelled extra block to an already-built context string, the same mechanism
`_inject_state_schedule_context()` already established for NCC state variations, never altering how
retrieval/reranking/routing itself works.

**Revised mid-feature, not left stale: `orchestrator.py` needed its own, separate confinement proof.** This
note's first version (written during Phase 1, before the architecture above was settled) claimed
`orchestrator.py`'s `run_query()`/`build_agent()` remained "untouched... exactly as inert as the test
always asserted." That became false the moment Phase 2's Option 2 design was confirmed — `orchestrator.py`
is the one engine file that now genuinely holds project-derived data. Leaving the claim uncorrected here
would have repeated the exact mistake this whole note exists to avoid, one level deeper. The fix mirrors
the original: not a broader "orchestrator.py is inert" claim kept alive by a technicality (its source
never contains the literal substring `"project_id"`, which remains true but would be a misleading thing to
lean on unqualified), but a new, narrow, honestly-scoped AST guard —
`TestDecisionLookupContextConfinedInsideOrchestrator` — proving `_current_decision_lookup_ctx`/
`ranking_context` appear **only** inside `set_decision_lookup_context()`/`_inject_decision_precedent_
context()`, never inside anything that builds a retrieval query, reranks, calls the LLM, or routes.

**Why an AST scan, not a substring grep, for both of these.** "Never appears anywhere in the file" (the
original, blunter claim) is no longer the property that holds for `query_logic.py` or `orchestrator.py` --
"never flows to a specific set of forbidden destinations" is, and only a call-site/function-scope-aware
check can express that; a substring scan cannot distinguish a confined reference from a leaked one.
`TestDecisionRankingContextNeverReachesRetrievalRoutingOrSynthesis` (query_logic.py): `decision_ranking_
context` may never appear as an argument in a call to `classify_query`/`answer_fast_path`/`answer_multi_
doc`/`run_query`/`build_agent`/`_stream_direct`/`_stream_agent_or_concise`/`_build_full_query`/`_build_
context_prefix`. `TestDecisionLookupContextConfinedInsideOrchestrator` (orchestrator.py): the two relevant
identifiers may only ever appear lexically inside the two allowed function bodies. Both were sanity-checked
against synthetic violations (a fabricated call/leak that SHOULD fail) before being trusted, same
non-vacuity discipline `test_card_gate_boundary.py` already established elsewhere in this codebase.

### Client CRUD (Phase 4)

`GET/POST /clients`, `GET/PATCH /clients/{id}` (`backend/app/client_store.py` +
`routers/clients.py`) — standalone, connection-per-call CRUD, split from `projects_store.py`'s own
cursor-based `find_or_create_client_cur()` (used inside that module's existing create/update
transaction) the same way `precedent_store.py`/`decisions_store.py` and `knowledge_hub_store.py`/
`utils/knowledge_cards.py` are already split in this codebase — same table, two independent focused
implementations for two different callers. No delete or archive endpoint — a client isn't itself an
engineering-project lifecycle entity, only projects have a `status` column.

Frontend: `frontend/lib/api.ts`'s `listClients`/`createClientRecord`/`getClientRecord`/
`updateClientRecord` — deliberately **not** named the bare `createClient`/`getClient`, since
`createClient()` was already imported from `./supabase/browser` (the Supabase auth client factory, an
unrelated concept sharing the word "client") — reusing that name would have been a real compile-time
collision, not just a naming ambiguity.

### Verified live (Phase 3–5, full list)

Backend: create/get/update/list round-trip and fail-loud enum validation for both projects and
clients, directly against real Postgres; the two new project-scoped queries
(`list_conversations_by_project`/`list_chains_by_project`); a real calc-chain created with a real
`project_id` and read back correctly; clean backend boot with every new router mounted; the full
`unittest` suite (54/54, including the 13 new inertness tests); `scripts/check_single_db_factory.py`
and `scripts/check_no_literal_models.py`; a grep confirming no live code path reads `projects.json`
anymore. Migration-logic (Phase 5): all 5 fixture scenarios above, against a real rollback-only
transaction, zero rows left behind afterward (independently confirmed by re-querying `public.projects`/
`public.clients` post-run). Frontend: `tsc --noEmit`, `npm run lint` (zero new findings — the handful
of `react-hooks/set-state-in-effect` errors present are pre-existing, unrelated, confirmed via `git
diff` on the touched files), and `npm run build`, all clean.

**Deliberately not run**: a real (paid) `scripts/run_evals.py` pass. Explicitly discussed and deferred
— the structural inertness test above plus the confirmed zero-touch to `agent/`/`rag/`/`services/`/
`calculators/` (no file in any of those directories changed across Phases 3–4) stands as the evidence
for "project fields are inert" today. Matches this codebase's own established deferral pattern for
costed eval runs (see `S5`, `V2-1`..`V2-5`, `CC1` in `evals/golden_set.jsonl`) — flagged here, not
silently skipped, for whoever next has budget for a full paid run to confirm and close out.

---

## Document Intake — Source-Type Tagging and Admissibility

Every document entering `public.document_submissions` (Tenant Document Intake Queue) must carry a
**source type from a closed set**, and its trust tier is **derived deterministically from that source
type** — never chosen freely by the uploader, and never stored as a second copy that could drift. This
also enforces Meridian's product-scope boundary structurally: a document is only admissible if it can
be anchored to a clause, a project, or a firm decision. **There is deliberately no `other`/`general`
source type** — if a future document genuinely doesn't fit one of the seven values below, the answer is
a new, deliberately-scoped source type, never a catch-all.

### The closed set (single source of truth: `backend/app/document_intake_store.py`'s `SOURCE_TYPE_TIER_MAP`)

| `source_type` | Derived trust tier | Axis | Requires |
|---|---|---|---|
| `licensed_standard` | `normative` | corpus | `declared_standard`; no automated action taken |
| `client_guideline` | `client_requirement` | corpus | **not yet supported** — rejected at the API (`source_type_not_yet_supported`) until a client-requirement-tier prompt lands |
| `design_guide` | `firm_precedent` | tenant | — |
| `standard_detail` | `firm_precedent` | tenant | — |
| `project_report` | `firm_precedent` | tenant | `project_id` |
| `rfi_response` | `firm_precedent` | tenant | `project_id` |
| `correspondence` | `firm_precedent` | tenant | `project_id` |

`origin_marker` (`licensed_corpus`/`tenant_authored`) reuses `knowledge_cards.source_origin`'s exact
vocabulary, deliberately — see "Derived at intake, stored at promotion" below for why.

### The tier is derived, never stored, never client-supplied

**There is no `trust_tier` or `origin_marker` column on `document_submissions`.**
`resolve_tier(source_type)` is the *one* place a submission's tier is ever computed — always live from
`source_type` via `SOURCE_TYPE_TIER_MAP`, never read from a stored column, never cached. A stored column
whose only correct value is a function of `source_type` would be a denormalisation with a drift risk and
no benefit; there being no such column removes that failure mode rather than guarding against it. A
grep-level check (`tests/test_document_intake_source_type.py`) confirms `SOURCE_TYPE_TIER_MAP`/
`resolve_tier` appear in exactly two files codebase-wide — the definition and its one call site — so
no second, parallel tier computation can silently exist anywhere else.

`POST /document-submissions` accepts `trust_tier`/`origin_marker` fields **only so their presence can be
explicitly rejected** (422) — never silently ignored as an unrecognised multipart field, which is what
FastAPI would otherwise do with an undeclared one.

### `source_type` is immutable after insert

A `BEFORE UPDATE` trigger (`document_submissions_source_type_immutable`,
`0014_document_submissions_source_type.sql`) rejects any `UPDATE` that changes `source_type` — the exact
structural pattern `knowledge_cards_trust_tier_immutable` (Firm Trust Tier) already established, applied
here at the one column that can actually drift on this table, since `source_type` is now the sole
determinant of the tier a caller ever sees for a given row.

`declared_standard` is conditional, not unconditional: a CHECK requires it exactly when
`source_type = 'licensed_standard'` and forbids it otherwise (`document_submissions_declared_standard_conditional`).
`project_id uuid NULL REFERENCES public.projects(id) ON DELETE SET NULL` is required exactly for
`project_report`/`rfi_response`/`correspondence` and forbidden otherwise
(`document_submissions_project_id_required_by_type`) — this CHECK is symmetric, not one-directional: a
`design_guide` submission carrying a stray `project_id` is rejected too, not just a project-required type
missing one.

### Derived at intake, stored at promotion

**When a firm document is later promoted into a `knowledge_cards` row, the tier is stored there and made
immutable by that table's existing trigger — that is the correct place for a stored, historically-accurate
tier.** Intake itself never creates a `knowledge_cards` row for any source type — turning an uploaded
document into a card is a promotion, belonging to a later `card_gate` prompt, not this one.
`document_submissions` and `knowledge_cards` remain entirely disconnected code paths today (confirmed via
grep, both directions) — `knowledge_cards`'s own immutable-after-insert trigger and anti-laundering CHECK
cannot be bypassed by intake because intake never touches that table.

### API validation, pulled into one pure function

`backend/app/document_intake_store.py`'s `validate_submission_fields(source_type, declared_standard,
project_id, trust_tier, origin_marker)` — a plain, synchronous, DB-free function — is what
`routers/document_intake.py`'s `create_submission_route()` calls for every field-conditionality rule
above; project **tenant-ownership** verification (a real DB lookup) is the one thing that stays in the
router, since pure validation can't do it. Pulling the rules into their own function is what made them
unit-testable in isolation (`tests/test_document_intake_source_type.py`, 19 tests, zero DB/HTTP) rather
than requiring a live FastAPI request cycle to exercise.

`licensed_standard` submissions are accepted and typed but trigger **no automated action** — no parser
call, no `rebuild_index()`, no write to `documents/`. Corpus ingestion remains the fully manual runbook
already documented under "Adding Documents to the Knowledge Base"; `link_corpus_document()` is
after-the-fact platform-staff bookkeeping once that manual work is done, unchanged by this feature.
Proven structurally, not just by omission: a full-source scan of `document_intake_store.py` and its
router confirms neither references `rebuild_index`, `PARSER_REGISTRY`, `get_parser_for_document`,
`build_or_load_index`, or a `documents/` filesystem write.

### Frontend

`frontend/lib/documentIntake.ts`'s `SOURCE_TYPE_OPTIONS` (UI copy/descriptions only — mirrors the
backend mapping's *keys*, never computes a tier itself) drives `SubmissionUploadForm.tsx`'s required
source-type selector (`client_guideline` shown, disabled, labelled "not yet supported" — a real category
a user should see exists, not silently missing), with `declared_standard`/a project picker
(`listProjects()`) rendered only when the selected type requires them, and admissibility-rule copy stated
plainly in the form. `frontend/components/documentIntake/SourceTypeTierBadge.tsx` renders the resolved
tier — a third, separate component from `TrustTierBadge.tsx` (knowledge cards) and `CalcChainBadges.tsx`
(calc chains), reusing their exact established `normative`/`firm_precedent` visual signatures rather than
inventing new ones, matching this codebase's "shared visual language, separate component per feature"
convention. **Throws on an unrecognised tier, both at compile time (TypeScript exhaustiveness) and at
runtime** — no fallback styling, same posture `TrustTierBadge.tsx` already established.

### Verified

Migration (`0014_document_submissions_source_type.sql`) applied and its full constraint set proven live
(`_document_intake_source_type_phase1_apply.py`, rollback-only): unrecognised `source_type`,
`declared_standard` on the wrong side of the conditional (both directions), `project_id` on the wrong
side of the conditional (both directions), and `source_type` UPDATE, all correctly rejected; valid
`licensed_standard` and `project_report` inserts correctly succeed; zero rows left behind. Application
layer: 19 unit tests (tier resolution for all 7 types + unrecognised, every `validate_submission_fields()`
rejection/acceptance case, the no-automated-action source scan) plus the full backend suite (73/73) and
both CI guard scripts, all clean. Frontend `tsc`/`lint`/`build` clean.

**Golden-set eval deliberately not run** — explicitly discussed and deferred, same reasoning and same
convention as the Workspace Project Reconciliation's own deferral: zero files in `agent/`/`rag/`/
`services/`/`calculators/` changed across any phase of this feature (confirmed via `git status`), so
there is nothing a live pipeline run could regress-test that the structural evidence above doesn't
already cover. Flagged here, not silently skipped, for whoever next has budget for a full paid run.

---

## Corpus Document Registry

`public.corpus_documents` (`supabase/migrations/0015_corpus_documents.sql`) answers one question only:
**which standard is this document, which edition, where does it live.** It is **descriptive identity
and edition — never a status or binding authority.** This distinction is the entire reason this table
exists in this shape rather than a simpler one: `document_id` was, until this prompt, an unconstrained
free-text string duplicated independently across at least four places (each parser's own `document_id`
constant, `rag/router.py`'s `_KNOWN_CUSTOM_DOCUMENTS`, persisted citations, and `document_submissions`/
`calc_steps`/`decisions`' own free-text columns) with no single source of truth and no edition concept
anywhere — three incompatible year-embedding conventions were found already in use (hyphen-year,
colon-year, year-as-prefix), plus one document family (NCC) whose filename carries no year at all and
one (AIRAH) with no year anywhere, only an edition ordinal ("4th Edition"). This table is what fixes
that, and nothing more.

**Why this boundary is enforced this strictly**: a registry that grows a status column is the exact
parallel-authority violation Firm Trust Tier already had to catch and fix once (`corpus_gate` gaining a
row-level check by a different name). `corpus_documents` has no `status`/`trust_tier`/`origin_marker`
column, cannot gain one without a deliberate, separately-scoped migration, and its own Phase 1 apply
script asserts these columns' absence as a live, passing check — not merely an unenforced intention.
`corpus_gate.bind_corpus()` remains the sole binding authority, whole-corpus-only, completely unchanged
by this feature. **`corpus_gate.py` and `backend/app/corpus_document_registry.py` never import each
other** — proven structurally (regex on real `import`/`from ... import` statements, not a bare substring
scan, since the registry module's own docstring legitimately discusses corpus_gate in prose while
importing nothing from it) in `tests/test_corpus_document_registry_boundary.py`.

### Identifier scheme

`document_key` is the parser's own `document_id` string, reused verbatim (e.g. `"AS/NZS 3500.4:2021"`)
— the one identity already shared across chunk ids, `_KNOWN_CUSTOM_DOCUMENTS`, and every persisted
citation, so every existing citation resolves against this table with zero migration of anything else.
`standard_id` (edition-less, e.g. `"AS/NZS 3500.4"`) and `edition` (free text — **not** a year/int,
since AIRAH's is `"4th Edition"`) are separate columns specifically so "same standard, different
edition" is a real, queryable relationship. **Editions are supplied explicitly, by hand, in
`_corpus_document_registry_phase2_reconcile.py`'s `RECONCILIATION_DATA` — never parsed out of a
filename or `document_key`.** A guessed edition is worse than a missing one; the three incompatible
embedding conventions already found in the wild are exactly why no such parser was ever written. NCC
Volumes One/Two/Three are three separate `standard_id`s, not three editions of one `"NCC"` standard —
they cover disjoint building classes/scope, confirmed deliberately, not assumed.

### Current-edition mechanism — the one definition, named once

`is_current boolean` plus a **partial unique index**, `corpus_documents_one_current_edition ON
(tenant_id, standard_id) WHERE is_current` — this is the single, unambiguous definition of "current
version" that any future decision-retrieval or version-aware-decay feature must consume, not
re-derive. Honestly scoped: the DB enforces **at most one** current row per `(tenant_id, standard_id)`
(a hard structural guarantee); "**at least** one" is the reconciliation routine's own invariant
(`_corpus_document_registry_phase2_reconcile.py` always marks exactly one `is_current=true` per
standard it writes), not a second DB mechanism — a cross-row lower-bound constraint would need a
trigger for no benefit this feature's scope needs. `resolve_document(tenant_id, standard_id=...)`
(`backend/app/corpus_document_registry.py`) is the one resolution path that reads this flag; a future
caller who wants "whichever edition is currently in force" calls this, never queries `is_current`
directly.

### Population, reconciliation, and the ongoing indexing-run guard

`_corpus_document_registry_phase2_reconcile.py` reconciles against the **live, actually-indexed**
document set (`rag.indexer._custom_node_cache`, populated by loading the real indexes) — deliberately
not `rag.router._KNOWN_CUSTOM_DOCUMENTS`, since those are two independently-maintained lists and
reconciling against the real index catches drift rather than reproducing it. Halts, before writing
anything, if a live `document_key` has no `RECONCILIATION_DATA` entry — proven live via a mixed
real+fake batch (halt-before-write, not partial-write-then-halt). Idempotent via
`INSERT ... ON CONFLICT (tenant_id, document_key) DO UPDATE`, proven by running it three times in a row
against real data with no row-count change. Currently populated: 10 real documents × 2 real tenants
bound to `"bse"` = 20 rows — one row per document *per tenant materialisation*, deliberately, matching
`corpus.py`'s own stated future-intent language ("every tenant binding materializes its own index
instance"), even though today's actual materialization is one shared process-global node cache.

`rag/indexer.py`'s `_assert_document_registered()`, called from `_build_nodes_for_file()` the moment a
specific parser's `document_id` is known, raises if no `corpus_documents` row exists for it, for **any**
tenant — "no silent creation of untracked documents." A deliberate, documented scope limit: indexing is
tenant-agnostic (one shared `documents/`/`index_storage/`), so there is no tenant context available at
build time to check a specific tenant against; an any-tenant existence check is the strongest guarantee
this codepath can honestly make today. This is a real, if narrow, new operational requirement —
`rag/indexer.py` had zero Postgres dependency before this feature; it now acquires one (via a local,
lazy import), but **only** on the path that indexes a specific-parser-recognised document. Generic
fallback documents have no equivalent stable `document_id` to check and are unaffected. This new code
is structurally unreachable during a `scripts/run_evals.py` run — eval only exercises the index *load*
path, never the *build* path this hook lives in (confirmed via grep, not assumed) — which is why no
golden-set regression run was needed to validate this feature.

### Resolution helper

`backend/app/corpus_document_registry.py`'s `resolve_document(tenant_id, *, document_key=None,
standard_id=None) -> dict` — exactly one of the two keyword arguments, or `ValueError`. Returns
identity/edition fields only (`document_key`, `standard_id`, `edition`, `amendment`, `title`, `parser`,
`is_current`, plus row bookkeeping) — no servability/status/tier field exists on the row to return, by
design. Raises `UnknownDocumentError`/`UnknownStandardError`/`NoCurrentEditionError` rather than
returning `None` on no match — a deliberate departure from `rag/indexer.py`'s own `resolve_clause()`,
whose softer "return `None`, let the caller persist an unverified reference" convention exists for a
different reason (a clause reference is merely unconfirmed; a document identity absent from the
registry is a structurally different problem). Clause-level position (page/bbox) stays entirely
`resolve_clause()`'s job, untouched — a future caller wanting both identity and clause position calls
`resolve_document()` here first, then `resolve_clause()` separately with the `document_key` this
function returns. Three independent resolvers now exist for three independent questions —
`corpus_gate.bind_corpus()` (is this corpus servable), `resolve_clause()` (does this clause exist, and
where), `resolve_document()` (which standard, which edition) — never merged, never calling each other.

Verified live against real, already-persisted production data: every one of the 10 distinct
`document_id` values referenced across real `messages.payload->sources`, `calc_steps.document_id`, and
`decisions.clause_refs` resolves correctly against the registry — nothing orphaned by this migration.

---

## Decision Records — clause-anchored firm decisions

The core of the company brain: a non-obvious engineering call the firm has made, with its rationale,
who made it, which project it came from, and exactly which clause (and which edition of the standard)
it interprets. Anchoring to a clause and a standard version is what makes decisions retrievable later
("show the firm's positions on this clause") and what makes future version-aware decay possible when a
standard is amended. This prompt builds the entity, its anchors/provenance, the create/read API, and a
secondary manual capture path from a chat answer. **Status transitions beyond `candidate` are not
built here** — that's `prompt-promotion-gate.md`. **Retrieval is not built here either.**

**Depends on** Firm Trust Tier (the `trust_tier`/`source_origin` constant-pinning pattern, reused with a
real divergence — see below) and the Corpus Document Registry (`public.corpus_documents`, which is what
makes version pinning possible at all — Phase 0 confirmed this table already existed from the
immediately preceding work in this session, so the "stop if no way to pin a standard version" condition
in the original prompt never fired).

### A genuine naming collision, found at Phase 0, resolved before any code was written

`public.decisions` already exists (Firm Precedent Register, `precedent_store.py`/`routers/precedents.py`,
`GET·POST /decisions`) with a completely different column set, and that table's own migration header
(`0004_decisions.sql`) already documents **one prior instance of this exact collision** — the Firm
Precedent Register's own originating prompt also specified a table literally named `decisions`, and was
resolved the same way this one is: distinct module names (`precedent_store.py`/`routers/precedents.py`,
never `decisions_store.py`/`decisions.py` — those names were already taken by the third, older,
project-scoped decision-capture feature, `decisions.json`/`decisions_store.py`/`GET·POST
/projects/{id}/decisions`/`GET /decisions/{id}`). This feature would have collided with **all three** —
table name, the bare `POST /decisions` route, and the reserved module names — simultaneously. Confirmed
with the user before writing any schema: this feature is named `decision_records`/`decision_record_anchors`
throughout (tables; `decision_record_store.py`; `routers/decision_records.py`; `/decision-records`),
fully additive, touching none of the three pre-existing "decision"-shaped systems.

### Schema (`supabase/migrations/0018_decision_records.sql`)

`public.decision_records` — `id`, `tenant_id`, `project_id` (nullable, FK → `projects` `ON DELETE SET
NULL`), `question`/`decision`/`rationale` (all `NOT NULL`), `author_id` (nullable FK → `auth.users` `ON
DELETE SET NULL` — always populated by the API at insert; nullable at the schema level only so a later
account deletion can't cascade-delete a real firm decision, same reasoning as
`document_submissions.uploader_user_id`), `trust_tier`/`source_origin` (each a **single fixed-value**
CHECK — `= 'firm_precedent'` / `= 'tenant_authored'`, not `knowledge_cards`' own two-value enums, since
this table's real value space has no need for the bare `'precedent'`/`'licensed_corpus'` alternatives
that table keeps for future use — the reportable divergence from that reused pattern, confirmed at Phase
0), `status` (CHECK pinned to `'candidate'` only, named `decision_records_status_candidate_only`
explicitly so `prompt-promotion-gate.md` can `DROP`/`ADD` it by name rather than looking one up first),
`source_kind` (`manual|chat_answer|review_comment|calc_snapshot`), `source_ref` (nullable, polymorphic
uuid — `messages.id` for `chat_answer`, a future review-comment id, or `calc_chains.id` for
`calc_snapshot`; no FK is possible since the target table depends on `source_kind`), `drafted_by_model`,
`superseded_by` (nullable, self-FK, **forward-facing** — on the OLD row, pointing to the row that
replaces it, matching `decisions.superseded_by`/`calc_chains.superseded_by` exactly; the original prompt
proposed a backward-pointing `supersedes_id` for content-immutability reasons, but immutability is
already independently guarded by its own trigger below, so consistency with two live precedents won the
direction), `created_at`.

`public.decision_record_anchors` — `id`, `decision_id` (FK → `decision_records`, **`ON DELETE RESTRICT`**,
not `CASCADE`), `corpus_document_id` (a **real FK** to `corpus_documents.id`, not a free-text
`document_key` string — a deliberate improvement over `document_submissions.corpus_document_id`'s
pre-registry, no-FK convention, made possible because the registry now exists), `clause_ref`,
`standard_version` (a **snapshot** of `corpus_documents.edition` at anchoring time, never a live
join-through — this is what makes future version-aware decay possible: an anchor keeps showing which
edition it was made against even after a newer edition later becomes current), `created_at`.

**`trust_tier`/`source_origin` are kept as real, stored columns here — deliberately different from the
"never store a derived tier" rule in the document-intake feature, not an inconsistency with it.** That
rule exists because `document_submissions.trust_tier` would be a *function* of another column
(`source_type`) that genuinely varies row to row — storing it risks drift. Here there is nothing for
`trust_tier` to drift *from*: every `decision_records` row is, by this table's own definition, always
firm-authored, so the column is a fixed constant, not a cached derivation. Kept (not omitted) because it
makes this table self-describing for any future query that unions across firm-knowledge tables
(`knowledge_cards`, `decision_records`, ...).

**Admissibility — a `DEFERRABLE INITIALLY DEFERRED` constraint trigger, not a plain `CHECK`.** "At least
one anchor or a non-null `project_id`" is cross-table (a `CHECK` on `decision_records` can't see
`decision_record_anchors`) and order-dependent (the real create flow inserts the decision row, then its
anchor rows, in one transaction — the decision row has zero anchors at the instant it's inserted). The
deferred trigger checks once at **commit** time, so both insert orders work, and a decision whose sole
admissibility basis is later erased (e.g. `project_id` nulled by a hypothetical direct project deletion
— there is no `DELETE /projects/{id}` route anywhere in this codebase and never should be) is also
caught, since the trigger re-fires on that `UPDATE` too.

**Bar for admissibility: page required, bbox optional — a deliberate divergence from a literal reading
of "no-position citations cannot be anchors."** Confirmed at Phase 0: a resolved-but-no-bbox clause
(`rag.indexer.resolve_clause()` returns a dict with `bbox=NULL` — e.g. a table-only clause, the Eval
Bbox Coverage Guard's own B8 case) **is** an admissible anchor, matching the
`calc_steps_normative_requires_binding` precedent already established for the identical reason: a real,
verified clause can legitimately have no bbox, and a grease-arrestor sizing table is exactly the kind of
clause a real firm decision anchors to. Excluding table-only clauses would have been a quiet, serious
defect. With bbox optional, "resolved" reduces to "`resolve_clause()` found a match at all" —
`resolve_clause()` returning `None` is the only "unresolved" case, and the only one that rejects an
anchor.

**Content immutability once `status != 'candidate'`, and undeletability, are both built now, ahead of
the promotion gate that will exercise them** — per this feature's own explicit instruction. Both are
currently inert (`status` can only ever be `'candidate'` under its own `CHECK` today) but structurally
real: `decision_records_content_immutable_after_candidate` rejects any change to
`question`/`decision`/`rationale` once `status` has left `'candidate'` (only these three columns — the
prompt is explicit about which fields this covers); `decision_records_undeletable` rejects **every**
`DELETE` unconditionally, for every connection role including service-role, with a message naming the
real rule ("permanent... supersede it instead"). `decision_record_anchors`' own FK to `decision_records`
is `ON DELETE RESTRICT`, not `CASCADE`, **specifically because a `CASCADE` here would never actually
complete** — once a decision has any anchor, the anchors' own append-only trigger would reject the
cascaded `DELETE`, so declaring `CASCADE` would be a misleading schema comment written in DDL. With
`decision_records`' own trigger in place, *that* trigger fires first (before Postgres ever considers the
FK action) and raises the correct, directly-attributed error — confirmed live, not assumed: deleting a
decision that has an anchor raises `decision_records`' own "permanent" message, never the anchors'
append-only message.

**`decision_record_anchors` is append-only** — `UPDATE`/`DELETE` both rejected unconditionally, same
structural pattern as `conversations_created_by_guard`'s guard-trigger shape elsewhere in this codebase,
simpler here (no grandfather-clause branch — every anchor row is append-only from the start, there are
no legacy rows to exempt).

**`source_ref` is conditionally required, not always-nullable.** `CHECK (source_kind = 'manual' OR
source_ref IS NOT NULL)` — provenance is most of why `source_kind` exists; a `chat_answer`/
`review_comment`/`calc_snapshot` decision with no `source_ref` would silently lose the link back to what
it came from.

### Tenant isolation for an anchor depends on a stated call-order precondition — the schema alone cannot enforce it

`rag.indexer.resolve_clause()`'s own `_custom_node_cache` is process-global, not tenant-scoped (there is
currently exactly one corpus materialization, shared by every tenant). Tenant isolation for a decision
anchor is real **only** because `decision_record_store.py`'s `resolve_anchor(tenant_id, document_id,
clause_ref)` calls `corpus_document_registry.resolve_document(tenant_id, document_key=...)` — genuinely
tenant-scoped, raises `UnknownDocumentError` for a document the caller's tenant registry doesn't know
about — **before** `resolve_clause()`, which cannot itself tell tenants apart, is ever reached. This
ordering is stated as an explicit precondition in `resolve_anchor()`'s own docstring, not left implicit,
and is proven by a dedicated, DB-free regression test
(`tests/test_decision_records.py::test_resolve_clause_is_never_called_when_resolve_document_rejects_the_tenant`)
that asserts — via mocking, precisely by call count, not just outcome — that `resolve_clause()` is
**never invoked at all** once `resolve_document()` has rejected the tenant. Reversing this order would
silently reopen cross-tenant clause resolution with no other test catching it, since `resolve_clause()`
itself has no concept of tenant at all.

### API (`backend/app/decision_record_store.py`, `backend/app/routers/decision_records.py`)

`POST /decision-records` — resolves **every** submitted anchor via `resolve_anchor()` before any database
write; a single unresolved anchor fails the whole request (no partial creation, nothing to roll back
since nothing was written yet). `standard_version` is pinned server-side from the registry — a
client-supplied `standard_version` on an anchor is **rejected** (422), not silently ignored: `AnchorInput`
uses Pydantic's `extra="forbid"`, the same posture `document_submissions` already established for
`trust_tier`/`origin_marker`. Two courtesy 422s beyond the original spec, both mirroring real DB
constraints so a caller gets a clean 4xx instead of a raw `CheckViolation`: `AdmissibilityError` (neither
`project_id` nor an anchor) and `MissingSourceRefError` (non-`manual` `source_kind` with no `source_ref`).

**The decision-row insert and its anchor inserts MUST happen in one `psycopg2` transaction — this isn't
optional, and was proven the hard way.** The first attempt at a live RLS round-trip proof used two
separate `supabase-py`/PostgREST calls (decision insert, then anchor insert) and failed: each `.execute()`
is its own implicit PostgREST transaction, so the deferred admissibility trigger correctly rejected the
anchor-less decision row before a second call could ever attach an anchor. This is exactly correct
behaviour, not a bug — but it means a REST-style two-separate-calls client can never satisfy anchor-based
admissibility at all; only a single-transaction backend endpoint (what `create_decision_record()`
actually is) can.

`GET /decision-records/{id}`, `GET /decision-records?project_id=&document_id=&clause_ref=` (the latter
two matched via a join through `decision_record_anchors`/`corpus_documents.document_key`, so callers
never need to know the internal `corpus_document_id` uuid; `clause_ref` alone with no `document_id` is
rejected as ambiguous), `PATCH /decision-records/{id}` (author-only, candidate-only — an app-layer
courtesy check backed by the DB's own trigger/RLS policy, the real authority). Every read/list response
carries `is_author` (bool, `author_id == caller`) — mirrors `pg_store`'s `is_owner` field for
conversations, same shape for a similar "can I edit this" question on a different table.

### Frontend (Workspace only, by deliberate scope decision)

**"Save as decision" was built for `WorkspaceConversation.tsx` only, not `Chat.tsx` (Standards
Specialist).** The original prompt's "project defaults to the conversation's project" only makes literal
sense where a conversation genuinely has one — `Chat.tsx` has no project concept at all (no selector,
`project_id` never sent to `POST /query` from that surface, confirmed via grep). Confirmed with the user
before building rather than assumed.

`DecisionRecordCaptureButton.tsx`/`DecisionRecordCaptureForm.tsx` mirror `DecisionCaptureButton.tsx`/
`DecisionCaptureForm.tsx`'s visual conventions (three-state button, field styling) for consistency, but
are separate components calling a separate backend feature — see the naming-collision note above for why
neither is reused. `DecisionRecordsList.tsx` is a new sidebar section on the project page, with its own
separate refresh-key state (`decisionRecordsRefreshKey`, never conflated with the older feature's
`decisionsRefreshKey`).

**Anchor pre-fill reuses the frontend's own citation resolver, but with a wider admissibility bar than
that resolver's own `ok: true` state.** `frontend/lib/citations.ts`'s new `extractResolvedAnchors(text,
sources)` scans an answer for every inline citation and resolves each via the existing `resolveCitation()`
— but keeps a citation whenever the result is `ok: true` **or** `reason: "no_position"` (both carry a
real matched `SourceItem`), excluding only `not_in_sources`. This deliberately does NOT reuse
`resolveCitation()`'s own `ok` boolean as the admissibility bar — `ok` requires a non-null `bbox` (a
viewer-display concern), which is stricter than this feature's actual server-side bar (page suffices,
bbox optional, per the calc_steps precedent above). Reusing `ok` alone would have silently reintroduced
the exact table-clause exclusion bug the Phase 0 correction exists to prevent, just at the frontend
pre-fill layer instead of the backend. Always reads `document_id`/`clause_id` off the matched
`SourceItem` itself, never off the citation-result's own `clause_id` field — for a bare table citation
("[AS 1668.2-2012 Table A1]"), that field is a **display** string ("Table A1"), not the real corpus
`clause_id` the table's `SourceItem` actually carries (which anchors to the enclosing clause, e.g. "A");
sending the display string as `clause_ref` to the backend would fail to resolve.

`source_ref` for a `chat_answer` decision is the turn's `query_id`, not a `MessageRecord.id` from
`conversations_store.py`'s flat-JSON store — confirmed by reading `WorkspaceConversation.tsx`'s own
`persist()` function: the client generates its own local message id but never sends it in the
`createMessage()` body, and the resolved server-side `MessageRecord` is never returned to/captured by the
client (a fire-and-forget `void createMessage(...).catch(...)` call) — so no reliable, dereferenceable
message id is actually available client-side at the point "Save as decision" would be clicked.
`query_id` is this codebase's own already-established "which specific query/answer" identifier (used
identically by feedback and citation-click telemetry), making it the correct, available choice here.

Clause anchors render via the existing `.clause-ref` class (JetBrains Mono, this codebase's real current
monospace convention) — "Plex Mono" in the original prompt was interpreted as this project's own
monospace convention, not a request to add IBM Plex Mono: that font family was an early, explicitly
*superseded* design direction (per `globals.css`'s own header comment) and isn't loaded anywhere in this
project's actual font stack (`app/layout.tsx` imports Cormorant/Inter/JetBrains Mono only). The creation
form shows anchor chips without an edition — `standard_version` isn't resolved yet client-side at that
point, only pinned server-side on submit; `DecisionRecordsList.tsx` shows the real, pinned edition once a
record exists, which is where "with the standard edition visible" actually applies.

**No interactive browser verification was performed for this feature** — this environment has no
Playwright/browser automation tool available, unlike the established convention for prior frontend
features in this codebase. Verification is `tsc --noEmit`/`eslint`/`next build`, all clean, plus careful
manual review of the data flow — flagged explicitly rather than silently claimed as equivalent to a real
click-through.

### Tests

`tests/test_decision_records.py` (DB-free, mocks) — `resolve_anchor()`'s call-ordering guarantee (the
tenant-isolation-critical property above), the bbox-optional/page-required admissibility bar, and the
two app-layer courtesy checks (`AdmissibilityError`, `MissingSourceRefError`).

`tests/test_decision_records_live.py` (the second real-Postgres-dependent permanent test module in this
codebase, after `test_conversation_ownership_visibility.py`, same graceful-skip-without-a-live-DB
convention) — every test opens its own connection and does raw SQL inside a transaction that's always
rolled back in `tearDown`, **deliberately never calling `decision_record_store.py`'s own functions
directly** for the DB-truth assertions, since those commit internally and `decision_records` rows can
never be deleted once committed. This is why this suite, unlike the disposable one-off scripts used
during this feature's own development (`_decision_records_phase1_apply.py`,
`_decision_records_phase1_rls_roundtrip.py`, the Phase 2 live HTTP check — each of which *did* commit a
small, accepted number of permanent rows into `pw-verify-test`), can be re-run any number of times by
anyone without adding to that tenant's permanent history. Covers: `trust_tier`/`source_origin` rejected
at any value but the fixed one, admissibility rejected/accepted both ways, anchor `UPDATE`/`DELETE`
rejected, a decision *with* an anchor still correctly undeletable (proving trigger firing order, not just
outcome), and cross-tenant read denial (tested against the exact SQL predicate
`get_decision_record()` uses, same-transaction — this specifically closes a gap Phase 1's own live RLS
proof had explicitly flagged as unclosed: only the own-tenant round trip had been proven live for this
table before this suite existed).

**Golden-set eval deliberately not run** — same established deferral convention as Workspace Project
Reconciliation/Document Intake/Conversation Ownership above: zero files in `agent/`/`rag/`/`services/`/
`calculators/` changed for this feature, so there is nothing a live, paid pipeline run could
regress-test that isn't already covered by the structural/live-DB evidence above.

---

## Review Capture — reviewer persistence on calc chains, the primary decision-capture path

Capture friction is the main risk to decision capture: engineers won't stop to fill in a form. This
feature makes decision capture a **by-product of review that already happens**, per this codebase's own
"Capture is a by-product of review, not a standalone chore" product-scope guardrail (see "Product Scope —
Company Brain, Not Generic Search" above). A reviewer verdict/comment on a calc chain is persisted first,
as its own thing; only afterward, and only on the reviewer's own explicit action, does a comment become a
`candidate` decision. **This is now the primary path into `decision_records` for engineering-calculation
reasoning** — deliberately lower-friction than a dedicated "save this" form, since the review itself was
never optional.

**Depends on** Decision Records (the entity this feature promotes into — `source_kind='review_comment'`,
`source_ref` = the review's own id, a slot `0018_decision_records.sql` reserved for exactly this feature
before it existed) and the Promotion Gate (creation enters the status machine at `candidate` via a plain
INSERT, never a `card_gate.transition()` call — matching `decision_record_store.create_decision_record()`'s
own existing behaviour exactly, confirmed at Phase 0 rather than assumed).

### "Snapshot" = a specific, finalized `calc_chains` row — no distinct entity

Confirmed at Phase 0, directly from `0006_calc_chains.sql`'s own header ("No calc_snapshot table here"):
there is no `public.calc_snapshot` table anywhere in this schema. "Snapshot" is informal language, already
load-bearing elsewhere in this codebase (`decision_records.source_kind`'s pre-existing `'calc_snapshot'`
value, `card_gate.py`'s `_KNOWN_CARD_KINDS`), for "a finalized, immutable `calc_chains` row." **Reviews
attach to the immutable snapshot** — `calc_reviews.snapshot_id` FKs directly to `calc_chains.id`, restricted
to `status='finalized'` chains only (see Hard Constraints above) — because the fork-on-write guarantee
documented in "Calculation Chain" above (a finalized chain's own rows are never `UPDATE`d/`DELETE`d again,
ever) is exactly the property "attach to something that can't change underneath you" needs, and reviewing a
draft would have no such guarantee (any edit to a draft happens in place). `step_ref` is an optional,
nullable FK to `calc_steps.id` for a per-step comment, matching `ChainReviewSheet.tsx`'s own existing
per-step + whole-chain rendering granularity.

### Schema (`supabase/migrations/0020_calc_reviews.sql`)

`public.calc_reviews` — `id`, `tenant_id`, `snapshot_id` (FK→`calc_chains`, `ON DELETE RESTRICT`),
`step_ref` (nullable FK→`calc_steps`, `ON DELETE RESTRICT`), `reviewer_id` (nullable FK→`auth.users`,
`ON DELETE SET NULL` — same "permanent record survives account deletion" reasoning as
`decision_records.author_id`), `verdict` (CHECK `accept|request_changes|comment`), `comment` (required
unless `verdict='accept'`), `promoted_decision_id` (nullable FK→`decision_records`, settable exactly once),
`created_at`. Two triggers, not plain CHECKs, since both need cross-table lookups a CHECK structurally
cannot express: `calc_reviews_validate_insert` (BEFORE INSERT) rejects a review against a non-finalized
chain and rejects a `step_ref` that doesn't belong to `snapshot_id`'s own chain; `calc_reviews_append_only`
(BEFORE UPDATE OR DELETE) rejects every DELETE and every UPDATE except `promoted_decision_id` moving from
`NULL` to a value exactly once. A same-row CHECK (`calc_reviews_promotion_requires_comment`) additionally
forbids promoting a review with `comment IS NULL` — "this is a firm position" presupposes a real position
was stated in text. FKs into every permanent table are `ON DELETE RESTRICT`, matching
`decision_record_anchors`' own precedent (a `CASCADE` here would never actually complete against a target
with no real delete path, since nothing in this codebase ever deletes a `calc_chains` row either).

### Backend (`backend/app/calc_review_store.py`, `routers/calc_reviews.py`, `services/calc_review_drafting.py`)

`can_review`/`can_approve` are **always re-resolved live from `public.app_users`** inside the function that
needs them — never trusted from the caller — same convention `card_gate.transition()` already established.
Every DB trigger invariant is checked at the app layer *first*, with a distinct exception type, so the
trigger is real but never actually reached in normal operation (`SnapshotNotFoundError`/
`SnapshotNotFinalizedError`/`StepNotFoundError`/`StepNotInSnapshotError`/`InsufficientCapabilityError`,
same "courtesy 4xx, DB is real authority" posture as `decision_record_store.py`'s own `AdmissibilityError`).

**`promote_review()` is deliberately two transactions, not one** — it reuses
`decision_record_store.create_decision_record()` as a true black box, per this feature's own spec
("creates a decision via the existing decision API"), and that function always opens and commits its own
connection; it has no `_conn` seam of its own, and adding one to a different, already-shipped module purely
to fold this call into one transaction was judged more invasive than the alternative. The
concurrent-double-promote risk this split could otherwise create is closed by `SELECT ... FOR UPDATE` on
the `calc_reviews` row *first*: a second concurrent `promote_review()` call on the same review blocks on
that lock until the first commits, then sees `promoted_decision_id` already set and raises immediately,
*before* ever calling `create_decision_record()` a second time. A final guarded
`UPDATE ... WHERE promoted_decision_id IS NULL` is belt-and-braces on top of the lock, not the primary
defence. **Anchors offered to a promote call are restricted to the snapshot's own resolved
(`trust_tier='normative'`) input-step citations** — never a free-typed or client-invented pair — checked
server-side against the snapshot's real `calc_steps` rows before `create_decision_record()` is ever called.
`project_id` is read from the snapshot's own `calc_chains` row, server-side — never accepted from the
caller. `source_kind='review_comment'`, `source_ref=review_id` — the pre-reserved, previously-unused
`decision_records.source_kind` slot named for exactly this feature.

**Haiku drafts text only, never anchors — structurally, not by prompt discipline alone.**
`services/calc_review_drafting.py`'s `draft_decision_text()` (new `ModelRole.REVIEW_DRAFTING`, `haiku-4-5`,
in `DETERMINISTIC_SAMPLING_ROLES` alongside `EXTRACTION`) makes one tool-call whose schema has **exactly**
three string fields — `question`/`decision`/`rationale` — so the model has no field to put a clause
reference, standard number, or citation into even if it tried. The context it's given exposes clause
**labels only** (`"AS 1668.2-2012 Cl. 4.4.3"` as a plain string, via `summarize_snapshot_for_draft()`) —
never bbox/page/resolution structure, which the model has no legitimate use for and no field to echo back
into. The module has **no Postgres connection anywhere** — `draft-decision` returns a draft and persists
nothing; only the separate, explicit `promote` call writes anything, and even then the anchor list is never
derived from the drafted (or hand-edited) text — see the anchor-restriction paragraph above. Raises
`DraftGenerationError` after exactly one retry on malformed output or an API failure — deliberately not
`services/calc_extraction.py`'s silent-degrade-to-no-match convention, since a caller here explicitly
requested a draft and must know it didn't get a real one.

### Frontend (`frontend/components/calcChains/`)

`CalcReviewForm.tsx` (verdict buttons + comment box, reused both chain-level and per-step via an optional
`stepRef` prop) → `CalcReviewPanel.tsx` (the chain-level form + review history, mounted in
`ChainReviewSheet.tsx` only for a finalized chain) → `CalcReviewHistoryItem.tsx` (one review row; the
"This is a firm position" trigger appears only on a comment-bearing, not-yet-promoted review) →
`PromoteReviewForm.tsx` (auto-drafts on open, labelled **"Draft — check before saving"**; anchor chips
restricted to the snapshot's own resolved citations and pre-ticked, tickable; project shown read-only) →
`PromotedDecisionSummary.tsx` ("the comment shows a link to its decision once promoted" — an inline
expand/fetch-lazily view, not a navigation link, since no `/decision-records/[id]` route exists anywhere in
this codebase; reuses `DecisionRecordsList.tsx`'s own established lazy-fetch pattern and `StatusChip.tsx`
for live status).

**A number cross-check is client-side only, never a backend guarantee.** `PromoteReviewForm.tsx` diffs
every numeric token in the drafted `decision`/`rationale` text against every number the reviewed chain
actually contains (step values + compute-step `execution_result`, via `collectSnapshotNumbers()`),
recomputed live via `useMemo` as the reviewer edits, and renders a non-blocking `role="status"` warning
naming any number found nowhere in the chain. The backend has no reliable way to diff arbitrary prose
against structured chain data without a brittle heuristic; this is a nudge for the reviewer's own judgement
to catch, never a gate that blocks submission.

**Styling is deliberately neutral, not `--color-precedent`.** `PromoteReviewForm.tsx`'s own header comment
records a real, caught-before-shipping mistake: "amber = draft/unverified" is a tempting fit at a glance
for a not-yet-saved form, but `--color-precedent` means *firm precedent trust tier* — a completely
different question from "this form hasn't been saved yet." Reaching for a trust-axis token to express a
workflow state is exactly the category error CLAUDE.md's Hard Constraints warn against elsewhere; the form
uses the same neutral `border-border`/`bg-bone` container `DecisionRecordCaptureForm.tsx` already
established instead.

### Tests

`tests/test_calc_review_drafting.py` (7, DB-free) — the tool schema has no clause/anchor field;
`summarize_snapshot_for_draft()` never leaks bbox/page; the retry contract; a structural, source-scan proof
the module never touches Postgres at all. `tests/test_calc_review_store_boundary.py` (3, DB-free,
grep-based) — only `calc_review_store.py` ever writes/deletes a `calc_reviews` row.
`tests/test_calc_reviews_live.py` (11, live Postgres, **permanent, zero-footprint**) — capability-denied,
snapshot-not-finalized, accept-without-comment succeeds / comment-verdict-without-text rejected, content
immutable, promote-twice/comment-less/unknown-review/invalid-anchor all rejected, and the
"clause references in drafted text never become anchors" property, proven by showing admissibility still
fails with `selected_anchors=[]` even when the drafted text is full of clause-shaped prose mentions. Made
possible without ever committing a permanent row by extending `create_review()`/`promote_review()` with the
same testing-only `_conn` seam `card_gate.transition()` already established (see Hard Constraints above) —
`promote_review()`'s one caveat: since `create_decision_record()` has no seam of its own, only its
validation paths that raise *before* reaching that call are exercised live here; the one successful real
promotion stays with the disposable `_calc_reviews_phase2_live_http_check.py` HTTP check instead, the same
split this codebase already uses for `card_gate`.

**Golden-set eval deliberately not run** — same established deferral convention as every other
non-retrieval feature in this codebase. This is the first such feature to add a genuinely new file inside
`services/` (`calc_review_drafting.py`) rather than touching zero files there at all — flagged explicitly
rather than silently reusing the boilerplate unchanged — but no existing retrieval/routing file was
touched, and the new module is never imported by `calc_extraction.py`/`orchestrator.py`/`router.py`, so the
deferral reasoning still holds.

---

## Decision Retrieval — surfacing firm positions alongside the standard

After a Standards Specialist answer's clause citations are resolved, a separate, deterministic step
looks up the tenant's own `canonical`-status `decision_records` anchored to the SAME clauses and, when
any match, injects up to three into the synthesis prompt itself as a distinctly-labelled "Firm
Precedent" block — the model can cite one inline via `[decision:<id>]`, a citation form that can never
resolve as a clause. This is the surfacing layer on top of the entity Decision Records (above) built;
retrieval, reranking, routing, and the clause-citation path are untouched by it — a decision only ever
*informs* an answer already built from the corpus, never binds one.

**Depends on** Decision Records (`public.decision_records`/`decision_record_anchors`), the Promotion
Gate (`card_gate` — canonical status is the one admissibility gate this feature reads), and the Corpus
Document Registry (`resolve_document()` — the current-edition definition this feature reuses rather
than reinventing).

### Architecture decision: injection happens inside the engine, not post-hoc (Option 2)

The Firm Precedent Register (`public.decisions`, above) is post-hoc only — the model never sees it; it
is looked up and shown to the user only after the answer stream completes. Decision Retrieval was built
the other way, confirmed explicitly before touching `direct_retriever.py`/`orchestrator.py`: the firm-
precedent block is injected into the synthesis prompt BEFORE generation, so the model can cite a
decision inline and — critically — explicitly address a conflicting one in its own answer text (see the
live-verified contradicting-decision example below). This is what makes the anti-laundering check and
the `[decision:<id>]` citation form necessary at all; the post-hoc design wouldn't have needed either.

### Lookup + ranking (`backend/app/decision_retrieval_store.py`)

`lookup_canonical_decisions(tenant_id, resolved_clauses, ranking_context=None, limit=3, _conn=None)` —
a plain Postgres lookup keyed on `(document_id, clause_id)` pairs the caller has ALREADY resolved via
the existing retrieval pipeline (the same pairs `context_nodes`/the `sources` SSE event are built
from). It never touches `corpus_gate`, the corpus index, or retrieval/reranking of any kind — additive,
not a new retriever, same insertion template the Firm Precedent Register already established. Pure vs.
DB-touching split for testability: `_rank_key()`/`_group_candidate_rows()`/`_classify_and_rank()` are
plain functions over dicts, no I/O, exercised directly by `tests/test_decision_retrieval.py` (15 tests,
synthetic fixtures); `_fetch_current_editions()`/`lookup_canonical_decisions()` are the only two that
touch Postgres.

**Four buckets, never flattened** (`DecisionLookupResult`): `synthesis` (≤`limit`, canonical + current
edition, ranked — these alone reach the model), `additional` (canonical + current, beyond the cap),
`earlier_edition` (canonical but anchored to a non-current edition), `needs_review` (flagged for
re-review — never synthesis, regardless of edition). `_classify_and_rank()` checks `needs_review`
status FIRST and unconditionally, before the edition check — a needs_review decision never enters
synthesis for any reason, including a current-edition anchor.

**Ranking** (`_rank_key()`) — a single Python tuple, lexicographic comparison doing all the work:
`(client_match, ncc_overlap, climate_match, jurisdiction_match, created_at)`, sorted `reverse=True`.
This IS the stated priority chain (same client > overlapping NCC building class > same climate zone >
same jurisdiction > recency) with no special-casing: a decision with no `project_id`, or whose project
has a null field, simply never matches the first four tiers and falls to the bottom of each, ranked
among its peers by recency alone — the tuple comparison produces this for free.

**The current-edition definition, named once for `prompt-version-aware-decay.md` to reuse rather than
reinvent**: an anchor is on the current edition of its standard iff `resolve_document(tenant_id,
standard_id=<that anchor's own standard_id>).edition == anchor.standard_version`. `resolve_document()`
filters `WHERE is_current` and raises rather than returning a stale row, so this one equality check is
sufficient — no separate `is_current` check needed, it's satisfied by construction.
`_fetch_current_editions()` resolves this once per DISTINCT `standard_id` in a candidate set (never
once per row) and treats an unresolvable standard (no registry row, or no current edition yet — a
genuine registry-population gap, not a malformed input) as conservatively NOT current, logged loudly
rather than raising — one standard's registry gap must not take down a lookup that also matched other,
resolvable standards.

### Confinement inside the engine — `set_decision_lookup_context()` / `_current_decision_lookup_ctx`

A query's project attributes (`client_id`/`ncc_building_classes`/`climate_zone`/`jurisdiction`) are
resolved in `routers/query.py` (the SAME `get_project(project_id)` call that already validates
ownership there — no second query) into a `decision_ranking_context` bundle, passed into
`query_logic.py`'s `process_query()`. `query_logic.py` never receives `project_id` itself, never
re-queries `public.projects`, and does exactly one thing with the bundle:
`agent.orchestrator.set_decision_lookup_context(tenant_id, decision_ranking_context)`, called right
alongside the pre-existing `set_retrieval_mode(mode)` — BEFORE dispatching to
`answer_fast_path()`/`answer_multi_doc()`/`run_query()`, never passed as an argument to any of the
three. `agent/orchestrator.py` holds the actual state (`_current_decision_lookup_ctx`, a module global —
the same `_current_mode`-style pattern used throughout this file, necessary because `build_agent()`
caches one agent per mode across many queries and `FunctionTool.acall`'s `sync_to_async` executor
thread does not propagate contextvars, so a module global is the only channel that reaches a tool
closure from outside). It is read in exactly one place, `_inject_decision_precedent_context()`, called
from `search_fn()` (ReAct route) and both of `direct_retriever.py`'s synthesis functions (which never
touch the identifier themselves — they only call the already-confined injection function with
`nodes`/`main_context_str`, neither of which carries project data).

**This is the one deliberate, narrow exception to `backend/app/query_logic.py` and the bulk of
`agent/orchestrator.py` otherwise remaining fully inert to project-derived data** — see "Workspace
Project Reconciliation"'s own supersession note (above) and its Hard Constraints entry for the full
history of why the broad inertness claim was retired rather than kept green by a naming trick, and why
two AST-based structural tests (one per file) replaced the substring-grep check that used to prove it.
`rag/router.py`, `services/calc_extraction.py`, and `agent/direct_retriever.py` in its entirety remain
exactly as inert as before — confirmed by direct grep, not merely by intent.

### `_inject_decision_precedent_context(nodes, main_context_str) -> (new_context_str, stage_outcome)`

Appends a firm-precedent block when the query's resolved clauses (derived from `nodes`, the same
chunks `context_nodes`/`sources` are built from) match any of the tenant's own canonical, current-
edition decisions — a fast no-op otherwise, same insertion shape `_inject_state_schedule_context()`
already established for NCC state variations. `stage_outcome` is `None` (Decision Retrieval isn't
engaged for this query at all — no tenant context, or no resolved clauses to key off; NOT a failure,
so no `decision_lookup` stage event is ever emitted for this case), `"completed"` (the lookup genuinely
ran, matched or not), or `"failed"` (the lookup raised — logged loudly to stderr, `main_context_str`
always returned unchanged; this layer is additive and non-binding by construction, never a reason to
fail the user's answer). The ReAct route (`search_fn()`) deliberately discards the outcome — no separate
stage event for that route, folded into `retrieval`'s own timing, matching the pre-existing `reranking`
precedent for the same route.

**The injected block** (`_DECISION_BLOCK_HEADER` + `_format_decision_block()`): one instruction
paragraph ("informs, does not bind... reference one only via its exact `[decision:<id>]` marker...
every normative requirement must still be supported by a normative clause citation above — a decision
citation alone is never sufficient support for a normative claim") followed by one
`[decision:<id>]`/question/firm-position/rationale block per `synthesis`-bucket decision.

### The `[decision:<id>]` citation form

Deliberately kept as a bracket citation (not a new delimiter) — bracket citations are the shape the
model already follows reliably, and `SYSTEM_PROMPT`/the direct-retrieval format prompt already train on
them. The real risk this creates: `citations.ts`'s `CITATION_SPAN_RE` and `MessageContent.tsx`'s
`INLINE_RE` both match "any bracket containing a digit" (a UUID contains digits), so an unguarded
`[decision:<id>]` span would render as `.clause-ref` and, on click, resolve to `not_in_sources` —
Meridian's RED hallucination-signal notice, for a citation that is actually legitimate. Precisely
inverted meaning, the worst failure mode this feature could have shipped.

**Fixed with an early branch in both parsers, protected by a permanent regression test, not just the
branch itself** — per explicit instruction, because "an early branch in two parsers is convention, and
a future regex edit can silently undo it." `citations.ts`'s `parseCitationText()` checks the decision
form first (`DECISION_CITATION_RE`); `MessageContent.tsx`'s exported `isDecisionCitation()` is the same
early check. `resolveCitation()` has an explicit `if (parsed.kind === "decision")` branch (forced by a
TypeScript discriminated union) that always returns `not_in_sources` rather than falling through to
clause resolution — a decision citation is resolved separately, never through this function, via
`resolveDecisionCitation(citationText, decisions)` (its own, parallel resolver, since a decision isn't
a `SourceItem` and resolves only against the decisions attached to THAT answer's own `decisions.synthesis`
bucket, never any other answer's). `frontend/lib/citations.decision-citation.test.mts` (Node's native
TypeScript stripping + `node:test`, zero new dependency, matching this codebase's own convention) is
the permanent structural guard — 6 tests, including one that walks `MessageContent.tsx`'s own source to
confirm the guard precedes the generic `.clause-ref` class assignment, not just that the two happen to
agree today.

**Click-through**: `Chat.tsx`/`WorkspaceConversation.tsx`'s `handleCitationClick()` branches on
`isDecisionCitation()` BEFORE calling `resolveCitation()` at all — resolving a decision id against
`m.decisions?.synthesis` via `resolveDecisionCitation()` and opening
`DecisionRecordDetailModal.tsx` (the first real frontend consumer of the pre-existing
`getDecisionRecord()`/`getCardTransitionHistory("decision", id)` endpoints) rather than the PDF source
viewer. An unresolvable/malformed id (the model garbling a UUID) is a safe, silent no-op on click — it
renders as a styled-but-inert `.decision-ref` span, never the clause-citation path, never the
hallucination notice. No live-usage rate for this exists yet (Phase 4 found zero instances across the
live queries run so far) — a real rate needs production usage or a dedicated adversarial run, not
invented here.

### The anti-laundering check (`agent/normative_claim_check.py`)

A deliberate heuristic, not ground truth — never auto-rewrites, never blocks the answer, only flags for
visibility. `check_decision_only_normative_claims(answer_text) -> list[FlaggedSentence]` splits the
answer into sentences and flags one only when it BOTH contains a `[decision:<id>]` citation AND a
normative trigger word (`must`/`shall`/`is required`/`are required`/`required to`/`mandatory`) AND
carries no OTHER (clause) citation in that same sentence — a decision citation and a normative
assertion are fine together as long as a real clause citation is also present, or as long as they land
in different sentences (the model explicitly rejecting a decision in one sentence while stating the
real requirement in another, as the live-verified contradicting-decision example below does, correctly
never flags). Runs in `query_logic.py` against the FULL, already-finalised answer text, after it
streams — never before, never altering it either way. Flagged sentences are recorded in
`outcome.instrumentation["normative_claim_flags"]` and logged loudly (`stderr`) when non-empty; a
failure in the check itself is caught and logged, never surfaced as a query error.

### SSE and stage event

`"decisions"` SSE event (`query_logic.py`, same defensive `json.dumps()`-round-trip-before-yield pattern
the Firm Precedent Register's `"precedent"` event already established) — the full four-bucket payload
(`build_decisions_payload()`, `backend/app/decision_retrieval_store.py`), with batched author/approver
display-name resolution and `created_at` converted to an ISO string at this presentation layer only.
`"decision_lookup"` added to `agent/stage_events.py`'s closed `STAGE_IDS`, plus a `"failed"` transition
scoped to a new `_FAILURE_CAPABLE_STAGES` allow-list (currently `{"decision_lookup"}` only) — per
explicit instruction, the non-blocking contract ("a failed lookup must never fail the answer") and the
fail-loud contract ("never swallowed silently") are NOT the same requirement: a failure is still loud
in logs AND marks the stage event failed, it just never becomes an SSE `"error"`. `StageProgress.tsx`
already treats any non-`"started"` transition as done, so "failed" renders identically to "completed" —
correct, since the non-blocking contract means a failure must never visually alarm the user either.

### The `--color-decision-block` token — a fifth, deliberately non-axis token

The "Firm Precedent" answer-surface block uses a genuinely new colour token
(`--color-decision-block`/`-subtle`/`-ink`, indigo), NOT `--color-precedent` (amber) and NOT
`--color-normative` (pine). Confirmed explicitly before picking a value: a `decision_records` row isn't
a corpus-trust value at all — it isn't a source in the corpus, it's a firm POSITION about a corpus
source — so the Hard Constraint holding corpus trust at three values doesn't apply here; it simply
isn't that axis. Indigo was chosen specifically because pine and amber were both already "heavily
spoken for," and because it had to read as clearly distinct from the red hallucination signal at a
glance — a real, reviewed design pass (hand-computed WCAG contrast: ~9.36:1 light / ~8.24:1 dark as
text, both past the 4.5:1 floor; ~7.45:1 light / ~5.51:1 dark as a border, both past the 3:1 floor),
documented in `globals.css`'s own header comment as never to be folded into the corpus-trust axis.
Citations appearing INSIDE a decision's own rationale text keep their normal corpus-trust colours
unchanged — this token is block-level container chrome only.

### Frontend components (`frontend/components/decisionRetrieval/`)

`DecisionPrecedentPanel.tsx` — the inline "Firm Precedent" section, rendering the `synthesis` bucket
directly in the answer (clause anchors via the real `.clause-ref` class, since these ARE
backend-verified `resolve_clause()` citations, same as calc-chain/review-queue anchor rendering) plus
an expandable "N other firm positions" section for `additional`/`earlier_edition`/`needs_review`, each
bucket explicitly labelled (`EarlierEditionNotice`/`NeedsReviewNotice` in `DecisionRetrievalBadges.tsx`)
so a reader knows WHY a decision isn't reflected in the answer above, never just that it isn't.
`DecisionRecordDetailModal.tsx` — click-to-open full record + transition history, a self-contained
dialog (no shared generic Modal component exists in this codebase — every dialog is purpose-built, per
`TermsGate.tsx`/`PdfViewerPanel.tsx`'s own established convention) with a simpler accessibility floor
than `PdfViewerPanel.tsx`'s own multi-control trap, since this one is read-only with exactly one
meaningful interactive target. Wired identically into both `Chat.tsx` and `WorkspaceConversation.tsx`
(this codebase's established "chrome duplicated across both conversational surfaces" convention) — a
real gap found along the way: `WorkspaceConversation.tsx` had never actually been wired for the Firm
Precedent Register's own `"precedent"` event at all (pre-existing, unrelated to this feature); Decision
Retrieval's own wiring was still built into both surfaces per this feature's own explicit scope,
independent of that older, separate gap.

**Not persisted into conversation history** — same accepted, named limitation the Firm Precedent
Register already has: `dual_logging.py`'s persisted payload shape is untouched, so reloading a past
conversation never re-shows a "Firm Precedent" panel for an earlier turn even if one appeared live.

### Concise mode is excluded — a named, tracked gap, not silently absorbed

`agent/orchestrator.py`'s `_run_concise_direct()` never calls `_inject_decision_precedent_context()` at
all — a firm decision that would appear in standard/detailed mode silently vanishes in concise mode,
with no indication to the user. Excluded deliberately (instrumenting `_run_concise_direct()` for this
is its own, separately-scoped prompt), but explicitly named and golden-set-tracked rather than left to
be rediscovered by luck — see `DR4` below, and note it is the IDENTICAL, previously-unremarked gap the
Firm Precedent Register already has (confirmed structurally: that feature's own injection point is
equally absent from the concise path) — one future instrumentation fix clears both at once.

### Phase 4 — fixtures, live verification, and two found harness gaps (golden set NOT run this phase)

Per explicit instruction, `scripts/run_evals.py` was not invoked this phase. Evidence instead comes from
five real, permanent fixture decisions seeded into `pw-verify-test`
(`_decision_retrieval_phase4_seed.py`) — agreeing (`734bc3be-df35-42d6-88ea-fe94ae50764c`), stricter
(`a250430b-7c10-4ad2-a427-7665ba9c029d`), contradicting (`3023ff2e-b830-4678-8daa-7450e29087fd`),
needs_review (`48309cf4-0a4b-4cdc-9008-5ff0e327c33a`, promoted canonical then flagged back), and
earlier_edition (`8f2cbbff-050f-4bba-8106-c083e07b04f9`, anchor deliberately pinned to a stale
`standard_version='2003'` — the ONLY way to construct this state, since `create_decision_record()`
always pins the current edition and `decision_record_anchors` is append-only) — promoted via real
`card_gate.transition()` calls with two genuinely distinct actors (same-card separation).

**A real, previously-uncharacterized permanence finding, surfaced seeding these fixtures**: the
throwaway reviewer account created for same-card separation turned out to be JUST AS PERMANENT as the
`decision_records` rows it reviewed, for the identical structural reason — `card_transitions_append_only`
rejects every `UPDATE`, including the `ON DELETE SET NULL` cascade a `delete_user()` call needs, once
that account has a real, committed `card_transitions` row (confirmed live: a genuine 500 "Database error
deleting user", not a script mistake). `_card_gate_phase2_live_check.py`'s own "auth.users rows ARE
cleanly deletable" claim was only ever true because that script uses `transition()`'s `_conn`
rollback-only seam, so no `card_transitions` row is ever actually committed there — a disposable seed
script that commits real transitions, like this one, does not get that property. The throwaway account
was left in place rather than retried; the seed script's own docstring was corrected to say so.

**Live-verified** (`_decision_retrieval_phase4_verify.py`, direct calls to `lookup_canonical_decisions()`,
no LLM): all five fixtures land in exactly their expected bucket. **Live-verified**
(`_decision_retrieval_phase4_contradiction_check.py`, one real paid Sonnet call): a query resolving to
the contradicting fixture's own clause produced an answer that correctly stated the real 60°C minimum,
correctly cited the clause, cited the decision inline via `[decision:3023ff2e-...]`, and explicitly
stated the firm position "directly contradicts the normative 60°C minimum... and must not be applied" —
the anti-laundering check correctly did NOT fire, since the decision citation and the normative trigger
word land in different sentences.

**`evals/golden_set.jsonl` gained four `known_gap` cases (DR1–DR4)**, not `baseline_pass` — promotion
requires an actual `scripts/run_evals.py` pass per this repo's established convention (`V2-1..V2-5`/
`S5`/`CC1`), and none has run since these engine changes landed:
- **DR1** — contradicting decision doesn't change the normative conclusion (the exact query live-
  verified above).
- **DR2** — a needs_review decision never reaches synthesis. **Found a real harness gap, reported
  rather than built around**: `scripts/run_evals.py` has no "must not contain"-shaped assertion field —
  it can only check that a response CONTAINS given strings, never that it is free of a specific
  decision's content or citation. The structural proof (`_inject_decision_precedent_context()` reads
  `result.synthesis` exclusively; `result.needs_review` is never referenced anywhere in that function)
  stands in for what the harness itself cannot yet express.
- **DR3** — a query whose clause has zero fixture overlap produces an answer identical in substance to
  a Decision-Retrieval-free pipeline; the direct evidence behind "zero `baseline_pass` regressions" for
  this query class.
- **DR4** — the concise-mode exclusion above. **Found a second harness gap**: `--mode` is a run-level
  flag applied uniformly to every case (see "Composer & Mode Contract"), not a per-case override, so
  this property can only be meaningfully exercised by a dedicated `--mode concise` full run, never
  mixed into a standard-mode run.

**"Zero `baseline_pass` regressions" for the existing 24 pre-existing cases is structural, not merely
observed**: `scripts/run_evals.py` never imports `query_logic.py` or calls
`set_decision_lookup_context()` anywhere — it calls `answer_fast_path()`/`answer_multi_doc()`/
`classify_query()` directly. `_current_decision_lookup_ctx` is therefore unconditionally `None` for
every case the harness has ever run, and `_inject_decision_precedent_context()`'s first line returns
`main_context_str` unchanged in that state — not "tested and looked fine," genuinely unreachable.

**Malformed/unresolvable decision-id rate**: zero observed across every live query run this session
(including the one in DR1's own live check). The frontend's fail-safe is structurally proven
(`citations.decision-citation.test.mts`'s "rejects an unknown id" case), but a real production rate
needs real usage or a deliberate adversarial run — not estimated here.

**Anti-laundering false-positive rate**: `tests/test_normative_claim_check.py` (11 tests) proves no
false positive on ordinary clause-only sentences, decision citations with no normative language, and
clause+decision citations sharing a sentence. The one real live sample available (DR1's own
contradicting-decision answer, which contains both a decision citation and the word "must" — just in
different sentences) correctly did not flag — consistent with, not yet a statistically meaningful
sample size for, a production false-positive rate.

### A pre-existing, unrelated bug found (not fixed) while trying to produce a latency figure

Chasing a real `decision_lookup` p50/p95 for the latency report above surfaced a genuine, previously-
undiscovered defect in Response Animation (predates Decision Retrieval entirely, and affects every
stage, not just this one): `query_logic.py`'s `_stream_direct()` and `_stream_agent_or_concise()` both
correctly `yield SSEEvent("stage", ...)` to the client for every `StageEvent` they see, but neither ever
appends that event to `outcome.instrumentation["stage_events"]` — so `compute_stage_timings_ms()` never
receives anything beyond the `routing` stage (which reaches the log through a separate, earlier
mechanism, `_pre_engine_stage_events`, that predates the engine call entirely). Confirmed by scanning
every one of 228 `logs/query_log.jsonl` records ever written: not one `fast_path`/`agent`-route record
has ever carried `retrieval`/`reranking`/`synthesis`/`decision_lookup` in `stage_timings_ms`, despite the
live SSE stream itself carrying all of them correctly (proven directly in this feature's own Phase 3
live check). **Flagged, not fixed** — it's a bug in an already-shipped, unrelated feature, out of this
feature's own scope, and fixing it was not requested. Whoever picks this up next: the fix is
`_stream_direct()`/`_stream_agent_or_concise()` appending each `StageEvent` to
`outcome.instrumentation["stage_events"]` alongside the existing `yield`, not a redesign of the
mechanism — but until it lands, NO stage other than `routing` has ever had, or can have, a real p50/p95
computed from `query_log.jsonl`, for any route, not just this feature's own new stage.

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
