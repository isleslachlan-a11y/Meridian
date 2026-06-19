# Meridian

A discipline-specialist AI assistant for building services engineers. Meridian answers Australian compliance questions with exact clause citations, performs standard engineering calculations, and manages firm-specific knowledge — all in a single Streamlit app.

## Capabilities

- **Standards Specialist** — RAG-powered agent over indexed PDFs (NCC, AS/NZS standards, CIBSE, AIRAH). Cites clauses. Never fabricates.
- **Calculator Library** — Structured forms for pipe sizing (AS 3500.1), mechanical ventilation (AS 1668.2), hot water (AS 3500.4), stormwater (AS 3500.3), drainage (AS 3500.2), and psychrometrics (AIRAH DA09).
- **Knowledge Hub** — Upload firm-specific documents and rules of thumb into a separate vector index, independent from the standards index.

## Setup

**1. Create and activate a virtual environment**

```bash
cd meridian
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
```

**2. Install dependencies**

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

Alternatively, use the **Knowledge Hub** page to build or rebuild indexes from the UI after the app is running.

## First Run

```bash
streamlit run app.py
```

Open [http://localhost:8501](http://localhost:8501). On first load the Standards Specialist page will take 10–30 seconds to initialise as it loads all three vector indexes into memory. Subsequent page navigations within the same session are instant.

For LAN access (shared on your local network):

```bash
streamlit run app.py --server.port 8501 --server.address 0.0.0.0
```

## Folder Structure

```
meridian/
├── app.py                          # Streamlit entry point — home screen
├── config.py                       # Singleton Config loaded from .env
├── session_state.py                # Shared session state keys and initialisation
├── requirements.txt
├── .env.example                    # Copy to .env — never commit .env itself
│
├── pages/
│   ├── 01_Standards_Specialist.py  # Chat interface with RAG agent
│   ├── 02_Calculators.py           # Calculator forms
│   └── 03_Knowledge_Hub.py         # Document upload and index management
│
├── agent/
│   ├── orchestrator.py             # build_agent() — assembles the ReActAgent
│   ├── prompts.py                  # SYSTEM_PROMPT — edit to tune agent behaviour
│   └── tools.py                    # Calculator functions wrapped as FunctionTools
│
├── rag/
│   ├── indexer.py                  # build_index(), rebuild_index(), load_all_indexes()
│   └── retriever.py
│
├── calculators/
│   ├── ventilation_natural.py      # AS 1668.4—2012
│   ├── ventilation_mechanical.py   # AS 1668.2
│   ├── pipe_sizing.py              # AS 3500.1
│   ├── hot_water.py                # AS 3500.4
│   ├── drainage.py                 # AS 3500.2
│   ├── stormwater.py               # AS 3500.3
│   └── psychrometrics.py           # AIRAH DA09
│
├── documents/                      # Licensed PDFs — excluded from git
└── index_storage/                  # Auto-generated vector indexes — excluded from git
```

## Requirements

- Python ≥ 3.11
- Anthropic API key (`ANTHROPIC_API_KEY` in `.env`)
- See `requirements.txt` for Python package versions

## Notes

- `documents/` and `index_storage/` are excluded from git — never commit licensed PDFs or generated indexes.
- The Standards Specialist requires at least one indexed PDF to return cited answers. Without any indexed documents it will respond from LLM knowledge only, without clause citations.
- The psychrometrics calculator exposes the AIRAH DA09 Carrier Simplified Method as Python functions. For a full interactive worksheet, the `DA09_Psychrometric_Calculator.html` tool provides the complete procedure including ADP iteration and case detection.
- To avoid issues with openpyxl not being accessible to
pandas, always start the app with: cd meridian
venv/Scripts/python -m streamlit run app.py

