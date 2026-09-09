-- Knowledge Hub cards, lifted out of the flat knowledge_cards.json file into
-- tenant-scoped Postgres -- so the Hub stops being the lone flat-file
-- holdout beside conversations (0002), drawings (0003), and decisions
-- (0004). Same tenant-axis pattern as all three: tenant_id -> tenants FK,
-- RLS enabled with no policies (FastAPI/utils reads bypass RLS via direct
-- psycopg2 with service-role-equivalent credentials, same as every other
-- table here -- deny-by-default is defense-in-depth only).
--
-- This is NOT the typed-card / status-gate / card_gate / boards / company-
-- brain architecture -- that stays deferred. This table mirrors the CURRENT
-- flat card shape exactly (see utils/knowledge_cards.py), nothing more.
-- Idempotent: safe to re-run.
--
-- DOWN (to undo this migration):
--   DROP TABLE IF EXISTS public.knowledge_cards;

CREATE TABLE IF NOT EXISTS public.knowledge_cards (
    id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id     uuid        NOT NULL
                               REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    title         text        NOT NULL,
    topic         text        NOT NULL DEFAULT '',
    discipline    text        NOT NULL DEFAULT 'general',
    tags          text[]      NOT NULL DEFAULT '{}',
    summary       text        NOT NULL DEFAULT '',
    content       text        NOT NULL DEFAULT '',
    source        text        NOT NULL DEFAULT '',
    source_page   text        NOT NULL DEFAULT '',
    pinned        boolean     NOT NULL DEFAULT false,
    ai_generated  boolean     NOT NULL DEFAULT false,
    -- Both always populated by add_card()'s setdefault() today, but kept
    -- nullable here in case a future caller omits them -- matches how the
    -- Python layer already treats them (defaulted, not required).
    colour        text        NULL,
    icon          text        NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- Read pattern: every query scopes by tenant_id first; tags array-overlap
-- lookups (search_cards()'s tag filter) benefit from the GIN index, same
-- role as decisions_clause_refs_idx in 0004.
CREATE INDEX IF NOT EXISTS knowledge_cards_tenant_idx ON public.knowledge_cards (tenant_id);
CREATE INDEX IF NOT EXISTS knowledge_cards_tags_idx    ON public.knowledge_cards USING GIN (tags);

-- ── RLS: defense-in-depth ─────────────────────────────────────────────────────
-- Same posture as 0001-0004: no user-facing SELECT policies -> authenticated/
-- anon clients cannot read directly. utils/knowledge_cards.py (used by both
-- Streamlit and, later, FastAPI) connects with direct database credentials
-- that bypass RLS entirely, same as every other table's access path.
ALTER TABLE public.knowledge_cards ENABLE ROW LEVEL SECURITY;
