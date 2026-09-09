# Meridian

A discipline-specialist AI assistant for building services engineers. Meridian answers Australian compliance questions with exact clause citations, performs standard engineering calculations, and manages firm-specific and project-specific knowledge.

The system of record is a **Next.js + FastAPI** stack. A Streamlit app remains in place solely for the Knowledge Hub, which hasn't been ported yet.

## Capabilities

- **Workspace** — the primary product surface: a project-scoped conversational UI (Perplexity/Claude-style) for asking standards and calculation questions. Every conversation belongs to an engineering **project** carrying jurisdiction, building classification, and location context. Answers stream in with an inspectable clause-level **sources panel** (document · clause · normativity — normative vs. guidance vs. unconfirmed, rendered strictly from what the retrieval actually returned, never asserted without evidence), inline **calculator cards** (prefilled from a real tool call, Edit/Save, always recomputed by the real engine — never client-side), and a **decision-capture** affordance to tag and search non-obvious engineering calls with rationale. Conversation history is project-scoped and persists across reloads.
- **Standards Specialist** — the underlying RAG-powered agent over indexed PDFs (NCC, AS/NZS standards, CIBSE, AIRAH). Cites exact clauses, never fabricates, and distinguishes DTS provisions from Performance Solutions. Also reachable as a standalone chat surface.
- **Calculator Library** — structured forms for pipe sizing (AS 3500.1), mechanical ventilation incl. carpark (AS 1668.2), hot water storage and TMV requirements (AS/NZS 3500.4), stormwater (AS 3500.3), refrigerant charge limits (AS 5149), and heat load estimation (AIRAH DA09).
- **Knowledge Hub** *(Streamlit only)* — browse a searchable card library, upload firm-specific documents, and manage vector indexes, independent from the standards index.
- **Public demo page** (`/demo`) — a marketing/landing page proving the citation capability with a verified worked example; no live backend calls on load.

## Setup

**1. Create and activate a Python virtual environment**

```bash
cd meridian
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
```

**2. Install Python dependencies**

```bash
pip install -r requirements.txt
```

**3. Configure your API key**

```bash
cp .env.example .env
# Open .env and set ANTHROPIC_API_KEY=sk-ant-...
```

**4. Add documents**

Place licensed PDFs into the appropriate subfolder under `documents/`:

```
documents/standards/           # NCC, AS/NZS standards
documents/design_guides/       # CIBSE, BSRIA, AIRAH guides
documents/firm_knowledge/      # Firm rules of thumb, past calc packs
```

**5. Build vector indexes**

```bash
python -c "from rag.indexer import rebuild_all_indexes; rebuild_all_indexes()"
```

(Optional) Convert to FAISS IVF-PQ for near-instant cold start on subsequent runs:

```bash
python scripts/rebuild_indexes.py
```

**6. Install frontend dependencies**

```bash
cd frontend
npm install
# .env.local sets NEXT_PUBLIC_API_BASE (defaults to http://localhost:8000 if unset)
```

## Running the app

Two processes, both with `meridian/` as the working directory for the backend:

```bash
# Terminal 1 — FastAPI backend (port 8000)
uvicorn backend.app.main:app --reload --port 8000

# Terminal 2 — Next.js frontend (port 3000)
cd frontend && npm run dev
```

Open [http://localhost:3000](http://localhost:3000) for the Standards Specialist chat, `/workspace` for the project-scoped Workspace UI, `/calculators` for the Calculator Library, and `/demo` for the public landing page.

**Knowledge Hub only** (still Streamlit — see Windows note below):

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
│       ├── query_logic.py          # process_query() — routing, SSE marker buffering, sources/calculation events
│       ├── projects_store.py / decisions_store.py / conversations_store.py   # flat-JSON project-scoped storage
│       └── routers/                # health, query, feedback, calculators, projects, decisions, conversations, demo_request
│
├── frontend/                        # Next.js 16 / React 19 / Tailwind v4
│   ├── app/
│   │   ├── (app)/                  # Chat, Calculators, Workspace — shared header
│   │   └── (marketing)/demo/       # Public landing page — own nav, no shared chrome
│   ├── components/
│   │   ├── workspace/              # ProjectRail, WorkspaceConversation, SourcesPanel, CalculatorCard, DecisionCapture*
│   │   └── marketing/              # Demo page sections
│   └── lib/                        # api.ts, types.ts, calculators.ts, normativity.ts, followups.ts
│
├── streamlit_app/                   # Streamlit — Knowledge Hub only now
│   └── pages/03_Knowledge_Hub.py
│
├── agent/                           # RAG agent engine — frozen interface, consumed by both frontends
│   ├── orchestrator.py             # run_query(), build_agent(), per-query instrumentation
│   ├── direct_retriever.py         # answer_fast_path() / answer_multi_doc()
│   ├── tools.py                    # Calculator functions wrapped as FunctionTools
│   └── prompts.py                  # SYSTEM_PROMPT — edit to tune agent behaviour
│
├── rag/
│   ├── indexer.py                  # build_or_load_index(), rebuild_index(), get_query_engine()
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
│   └── hvac_psych/                 # Standalone Tkinter app — not part of either web frontend
│
├── evals/                           # golden_set.jsonl + baseline.json — regression contract
├── scripts/                         # rebuild_indexes.py, routing_report.py, run_evals.py, etc.
├── config.py                        # Central config, loaded from .env
├── documents/                       # Licensed PDFs — excluded from git
└── index_storage/                   # Auto-generated vector indexes — excluded from git
```

See `CLAUDE.md` for the full architecture reference (routing internals, SSE event contracts, document-parser architecture, hard constraints).

## Requirements

- Python ≥ 3.11
- Node.js ≥ 20
- Anthropic API key (`ANTHROPIC_API_KEY` in `.env`)
- See `requirements.txt` / `frontend/package.json` for exact package versions

## Notes

- `documents/`, `index_storage/`, `usage_logs/`, `training_data/`, and the project-scoped data files (`projects.json`, `decisions.json`, `conversation_messages.json`) are excluded from git — never commit licensed PDFs, generated indexes, or real project/client data.
- The Standards Specialist requires at least one indexed PDF to return cited answers. Without any indexed documents it will respond from LLM knowledge only, without clause citations.
- Calculator outputs always come from the pure-Python `calculators/*.py` engine — both the Calculator Library page and Workspace's inline calculator cards round-trip through the same `/calculators/*` endpoints, never computing client-side.
- The psychrometrics calculator exposes the AIRAH DA09 Carrier Simplified Method as Python functions. For a full interactive worksheet including ADP iteration and case detection, run the standalone Tkinter app: `python calculators/hvac_psych/main.py`.
- **Windows note:** launch Streamlit via `venv\Scripts\python.exe -m streamlit run streamlit_app\app.py` rather than a bare `streamlit` shim, to avoid an `openpyxl`/pandas import path issue seen with some venv installs. Always invoke from the `meridian/` repo root as the working directory.
