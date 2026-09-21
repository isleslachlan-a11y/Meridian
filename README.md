# Meridian

A discipline-specialist AI assistant for building services engineers. Meridian answers Australian compliance questions with exact clause citations, performs standard engineering calculations, and manages firm-specific and project-specific knowledge.

The system of record is a **Next.js + FastAPI** stack, authenticated via **Supabase**. A Streamlit app remains in place solely for the Knowledge Hub's write path (upload, index management, card authoring), which hasn't been ported to Next.js yet.

## Capabilities

- **Workspace** — the primary product surface: a project-scoped conversational UI (Perplexity/Claude-style) for asking standards and calculation questions. Every conversation belongs to an engineering **project** carrying jurisdiction, building classification, and location context. Answers stream in with an inspectable clause-level **sources panel** (document · clause · normativity — normative vs. guidance vs. unconfirmed, rendered strictly from what the retrieval actually returned, never asserted without evidence), inline **calculator cards** (prefilled from a real tool call, Edit/Save, always recomputed by the real engine — never client-side), and a **decision-capture** affordance to tag and search non-obvious engineering calls with rationale. Conversation history is project-scoped and persists across reloads.
- **Standards Specialist** — the underlying RAG-powered agent over indexed PDFs (NCC, AS/NZS standards, CIBSE, AIRAH). Cites exact clauses, never fabricates, and distinguishes DTS provisions from Performance Solutions. Also reachable as a standalone chat surface, with staged progress driven by real backend pipeline events.
- **Calculator Library** — structured forms for pipe sizing (AS 3500.1), mechanical ventilation incl. carpark (AS 1668.2), hot water storage and TMV requirements (AS/NZS 3500.4), stormwater (AS 3500.3), refrigerant charge limits (AS 5149), and heat load estimation (AIRAH DA09) — plus multi-step **Calculation Chains** that capture *why* a figure was used, with trust-tiered (normative/precedent) provenance.
- **Knowledge Hub** — a searchable card library. Browsing (`/knowledge`) is Next.js; uploading documents, managing vector indexes, and authoring cards remain Streamlit-only.
- **Firm Precedent Register** (`/precedents`) — demo-tier tenant-scoped historical decisions, surfaced alongside standards answers via clause-ID match, always visibly marked as unverified precedent, never confused with a normative citation.
- **Public marketing/demo page** — a landing page proving the citation capability with a verified worked example; no live backend calls on load. **Not part of the `frontend/` app** — it was extracted into its own standalone Next.js app (`marketing/`) and currently lives only on the unmerged `marketing/scaffold-standalone-app` branch, not on `main`. See "Running the marketing/demo site" below.

## Setup

### 0. Prerequisites

- Python ≥ 3.11
- Node.js ≥ 20
- An [Anthropic API key](https://console.anthropic.com/)
- A [Supabase](https://supabase.com/dashboard) project (the free tier is sufficient for local dev) — Meridian has no offline/dev-mode auth bypass; every API call is gated by a real Supabase JWT + entitlement check, so this step is not optional.

### 1. Create and activate a Python virtual environment

```bash
cd meridian
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
```

### 2. Install Python dependencies

```bash
pip install -r requirements.txt
```

### 3. Create a Supabase project

1. Create a new project at [supabase.com/dashboard](https://supabase.com/dashboard) (any region; free tier works).
2. From **Project Settings → API**, note the **Project URL** and the **anon / publishable** key.
3. From **Project Settings → API**, also note the **service_role / secret** key — this is a powerful admin key; it goes in the backend's `.env` only and must never reach the browser.
4. From **Project Settings → Database**, note (or set) the database password.
5. Under **Authentication → URL Configuration**, add `http://localhost:3000/**` to the allowed redirect URLs — required for the invite-email / password-reset links used in step 6 to work against your local frontend.

### 4. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` and fill in:

```
ANTHROPIC_API_KEY=sk-ant-...
NEXT_PUBLIC_SUPABASE_URL=https://your-project-ref.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=eyJ...     # anon/publishable key from step 3.2
SUPABASE_SECRET_KEY=eyJ...                      # service_role/secret key from step 3.3 — backend only
SUPABASE_DATABASE_PASSWORD=...                  # from step 3.4
MERIDIAN_PG_CONNECTION_MODE=pooler_session      # see db.py — keep this the same value production uses
```

### 5. Apply the database schema

Open your Supabase project's **SQL Editor** and run each file in `supabase/migrations/` **in numeric order** (`0001` through `0008`) — each is idempotent plain SQL, safe to paste and run directly:

```
0001_entitlement_schema.sql    # tenants, app_users, tenant_corpora — auth/entitlement tables
0002_conversations.sql         # tenant-scoped conversation persistence
0003_drawings.sql
0004_decisions.sql             # Firm Precedent Register
0005_knowledge_cards.sql       # Knowledge Hub, Postgres-backed
0006_calc_chains.sql           # Calculation Chains
0007_user_profiles.sql
0008_terms_acceptance.sql
```

Without this step, every request to the backend will fail — there is no fallback schema.

### 6. Provision your own account

Meridian is invite-only — there's no sign-up form. Provision yourself as a tester:

```bash
python seed_tester.py --email you@example.com --corpora bse
```

This sends a real Supabase invite email to that address and creates the matching `tenants`/`app_users`/`tenant_corpora` rows. Open the invite email, follow the link to set a password (it will land on your local frontend once it's running — see below), then log in normally at `/login`.

### 7. Add documents

Place licensed PDFs into the appropriate subfolder under `documents/`:

```
documents/standards/           # NCC, AS/NZS standards
documents/design_guides/       # CIBSE, BSRIA, AIRAH guides
documents/firm_knowledge/      # Firm rules of thumb, past calc packs
```

Without any indexed documents, the Standards Specialist will still respond, but from LLM knowledge only — no clause citations.

### 8. Build vector indexes

```bash
python -c "from rag.indexer import rebuild_all_indexes; rebuild_all_indexes()"
```

(Optional) Convert to FAISS IVF-PQ for near-instant cold start on subsequent runs:

```bash
python scripts/rebuild_indexes.py
```

### 9. Install frontend dependencies

```bash
cd frontend
npm install
```

Create `frontend/.env.local`:

```
NEXT_PUBLIC_API_BASE=http://localhost:8000
NEXT_PUBLIC_SUPABASE_URL=https://your-project-ref.supabase.co          # same project URL as step 4
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=eyJ...                             # same anon key as step 4
NEXT_PUBLIC_APP_URL=http://localhost:3000                               # optional — used to build password-reset links; defaults to this value if unset
```

## Running the app

Two processes, both run with `meridian/` as the working directory:

```bash
# Terminal 1 — FastAPI backend (port 8000)
uvicorn backend.app.main:app --reload --port 8000

# Terminal 2 — Next.js frontend (port 3000)
cd frontend && npm run dev
```

> **Port 3000 is pinned deliberately** — `frontend/package.json`'s `dev`/`start` scripts always pass `-p 3000`, so if something else already holds that port, `npm run dev` fails loudly instead of silently starting on 3001. This is intentional: an unpinned dev server drifting to another port makes every backend request CORS-fail with an opaque `TypeError: Failed to fetch`, indistinguishable from the backend being down. If you genuinely need a different port, free up 3000 first rather than letting Next.js pick one — the backend's CORS config only allows `localhost:3000`/`127.0.0.1:3000`.

Open [http://localhost:3000](http://localhost:3000), log in with the account you provisioned in setup step 6, then:

- `/` — Standards Specialist chat
- `/workspace` — the project-scoped Workspace UI
- `/calculators` — Calculator Library + Calculation Chains
- `/knowledge` — Knowledge Hub (browse)
- `/precedents` — Firm Precedent Register

Everything above is `main`-only, real product surface, behind login. `/demo` used to be part of this same app but no longer is — see the next section.

### Running the marketing/demo site

The public landing page (proving the citation capability with a worked example, no login required) is **not part of `frontend/`** — it was pulled out into its own standalone Next.js app under `marketing/`, deliberately with no imports back into `frontend/`'s code. That extraction happened on its own branch, `marketing/scaffold-standalone-app`, which has never been merged into `main` — so on `main` (what everything else in this README describes), there is no `/demo` route anywhere; it isn't renamed, it just isn't present in this branch's tree at all.

To run it locally, check out that branch into a separate working copy (so you don't lose your `main` changes) and run it as its own app:

```bash
git worktree add ../meridian-marketing marketing/scaffold-standalone-app
cd ../meridian-marketing/marketing
npm install
npm run dev -- -p 3001   # its default port (3000) collides with frontend/ above
```

Open [http://localhost:3001/demo](http://localhost:3001/demo). It talks to the same FastAPI backend from "Running the app" above (`NEXT_PUBLIC_API_BASE`, defaulting to `http://localhost:8000`) purely for the public, unauthenticated `POST /demo-request` form — nothing else on this site calls the backend, and it needs none of the Supabase setup above.

**Knowledge Hub write path only** (upload documents, manage indexes, author cards — still Streamlit; see Windows note below):

```bash
streamlit run streamlit_app/app.py
```

Open [http://localhost:8501](http://localhost:8501).

## Folder Structure

```
meridian/
├── backend/                        # FastAPI — system of record API
│   └── app/
│       ├── main.py                 # App + lifespan (warm_up()); dev-only CORS for localhost:3000
│       ├── context.py              # get_request_context() — JWT verify -> entitlement check -> corpus gate, on every protected route
│       ├── query_logic.py          # process_query() — routing, SSE marker buffering, sources/calculation/stage events
│       ├── pg_store.py             # Tenant-scoped conversation persistence (Supabase Postgres)
│       ├── precedent_store.py / calc_chain_store.py / knowledge_hub_store.py   # Postgres-backed feature stores
│       ├── projects_store.py / decisions_store.py / conversations_store.py     # flat-JSON, project-scoped storage
│       └── routers/                # health, query, feedback, calculators, me, projects, decisions, conversations, precedents, knowledge, calc_chains, demo_request
│
├── frontend/                        # Next.js 16 / React 19 / Tailwind v4 — the logged-in product app
│   ├── app/
│   │   ├── (app)/                  # Chat, Calculators, Workspace, Knowledge, Precedents — shared sidebar shell
│   │   └── (auth)/                 # Login / forgot-password / set-password — invite-only, no sign-up
│   ├── components/
│   │   ├── workspace/              # ProjectRail, WorkspaceConversation, SourcesPanel, CalculatorCard, DecisionCapture*
│   │   └── calcChains/             # Calculation Chain authoring + review UI
│   └── lib/                        # api.ts, types.ts, calculators.ts, normativity.ts, supabase/ (browser + server auth clients)
│
├── marketing/                       # Standalone Next.js public/demo site — separate app, no imports from frontend/.
│   │                                # ONLY on the marketing/scaffold-standalone-app branch, not on main — see
│   │                                # "Running the marketing/demo site" above. Not present in a plain main checkout.
│   ├── app/demo/                   # The landing page itself
│   └── components/marketing/       # Hero, Nav, Footer, DemoRequestForm, etc.
│
├── streamlit_app/                   # Streamlit — Knowledge Hub write path only now
│   └── pages/03_Knowledge_Hub.py
│
├── agent/                           # RAG agent engine — frozen interface, consumed by both frontends
│   ├── orchestrator.py             # run_query(), build_agent(), per-query instrumentation
│   ├── direct_retriever.py         # answer_fast_path() / answer_multi_doc()
│   ├── stage_events.py             # StageEvent — real pipeline-stage progress signal for the SSE stream
│   ├── tools.py                    # Calculator functions wrapped as FunctionTools
│   └── prompts.py                  # SYSTEM_PROMPT — edit to tune agent behaviour
│
├── rag/
│   ├── indexer.py                  # build_or_load_index(), rebuild_index(), get_query_engine(), resolve_clause()
│   ├── router.py                   # classify_query() — fast_path vs agent routing
│   └── parsers/                    # Document-specific parsers (NCC, AS 1668.x, AS 3500.x, AIRAH handbook)
│
├── calculators/
│   ├── ventilation_mechanical.py   # AS 1668.2 (incl. carpark)
│   ├── as3500_pipe_sizing_ht.py    # AS 3500.1
│   ├── hot_water.py                # AS/NZS 3500.4 (storage + TMV)
│   ├── stormwater.py               # AS 3500.3
│   ├── drainage.py                 # AS 3500.2
│   ├── heat_load.py / psychrometrics.py   # AIRAH DA09
│   ├── as5149_refrigerant_charge_calculator.py
│   ├── registry.py                 # Self-describing calculator schema layer (used by Calculation Chains)
│   └── hvac_psych/                 # Standalone Tkinter app — not part of either web frontend
│
├── corpus.py / corpus_gate.py       # Corpus manifest + the production-servability safety gate
├── evals/                           # golden_set.jsonl + baseline.json — regression contract
├── scripts/                         # rebuild_indexes.py, routing_report.py, timing_report.py, run_evals.py, etc.
├── supabase/migrations/             # Postgres schema, applied via the Supabase SQL Editor (see Setup step 5)
├── seed_tester.py                   # Provision an invite-only tester account
├── config.py                        # Central config, loaded from .env
├── documents/                       # Licensed PDFs — excluded from git
└── index_storage/                   # Auto-generated vector indexes — excluded from git
```

See `CLAUDE.md` for the full architecture reference (routing internals, SSE event contracts, auth/entitlement flow, document-parser architecture, hard constraints).

## Requirements

- Python ≥ 3.11
- Node.js ≥ 20
- Anthropic API key (`ANTHROPIC_API_KEY`)
- A Supabase project (auth, entitlements, and Postgres persistence — see Setup)
- See `requirements.txt` / `frontend/package.json` for exact package versions

## Notes

- `.env` and `frontend/.env.local` are excluded from git and must never be committed — they hold real secrets (Anthropic key, Supabase service-role key, database password). `.env.example` is the committed template; it should only ever contain placeholder values.
- `documents/`, `index_storage/`, `usage_logs/`, `training_data/`, `logs/`, and the project-scoped data files (`projects.json`, `decisions.json`, `conversation_messages.json`) are also excluded from git — never commit licensed PDFs, generated indexes, or real project/client/query data.
- There is no dev-mode auth bypass. Every protected API route verifies a real Supabase JWT and checks Postgres entitlement tables before doing anything else — skipping Setup steps 3–6 means every request will fail with a 401 or 403, not a friendly error page.
- The Standards Specialist requires at least one indexed PDF to return cited answers. Without any indexed documents it will respond from LLM knowledge only, without clause citations.
- Calculator outputs always come from the pure-Python `calculators/*.py` engine — the Calculator Library page, Workspace's inline calculator cards, and Calculation Chains all round-trip through the same `/calculators/*` endpoints, never computing client-side.
- The psychrometrics calculator exposes the AIRAH DA09 Carrier Simplified Method as Python functions. For a full interactive worksheet including ADP iteration and case detection, run the standalone Tkinter app: `python calculators/hvac_psych/main.py`.
- **Windows note:** launch Streamlit via `venv\Scripts\python.exe -m streamlit run streamlit_app\app.py` rather than a bare `streamlit` shim, to avoid an `openpyxl`/pandas import path issue seen with some venv installs. Always invoke from the `meridian/` repo root as the working directory.
