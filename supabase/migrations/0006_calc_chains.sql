-- Calculation Chain -> calc_snapshot (authored steps, trust-tiered, reviewable).
-- Idempotent: safe to re-run. NOT YET APPLIED -- see Phase 1 report; this
-- migration is presented for review before being run against the database.
--
-- Architectural invariants this schema enforces (see CLAUDE.md prohibitions
-- once Phase 6 lands):
--   - Tenant-axis + corpus-axis. calc_chains.tenant_id references
--     public.tenants (same cascade-delete pattern as every other tenant
--     table); calc_chains.corpus_id is a plain text corpus identifier
--     (matches corpus.py's CORPUS_REGISTRY keys, e.g. "bse") -- NOT a FK,
--     since corpora are an in-process registry (corpus.py), not a Postgres
--     table. Persisting which corpus a chain's clause resolutions were
--     made against matters for future auditing even though nothing reads
--     it back yet in this prompt's scope.
--   - calc_steps has NO tenant_id/corpus_id of its own -- scoped via
--     chain_id -> calc_chains, same pattern public.messages uses via
--     conversation_id -> public.conversations (0002_conversations.sql).
--   - Anti-laundering CHECK (mirrors drawings_precedent_not_validated in
--     0003_drawings.sql): a step cannot be persisted trust_tier='normative'
--     without a resolved corpus binding -- document_id, clause_id, AND page
--     all non-null. bbox is deliberately NOT required here even for
--     normative rows -- table-derived normative values legitimately have
--     bbox=NULL today (see CLAUDE.md's "Eval Bbox Coverage Guard" B8 case,
--     AS/NZS 3500.2:2021::6.6.1, a Table chunk) and frontend/lib/types.ts's
--     SourceItem mirrors this exact split: page_number is never null,
--     bbox is. Requiring bbox here would reject legitimate normative table
--     citations that the rest of the app already tolerates.
--   - decision steps are structurally precedent-tier -- a second CHECK
--     forbids step_type='decision' AND trust_tier='normative' at the DB
--     layer, not just by convention in the endpoint.
--   - No calc_snapshot table here. Phase 3's finalize step is planned to
--     INSERT into the EXISTING public.knowledge_cards table (0005, via
--     utils/knowledge_cards.py's add_card()) -- that table already IS "the
--     card schema the Knowledge Hub expects" and has no type discriminator
--     to extend; a separate calc_snapshot table would just be a second
--     card store. See the Phase 1 report for the full reasoning.
--
-- DOWN (to undo this migration):
--   DROP TABLE IF EXISTS public.calc_steps;
--   DROP TABLE IF EXISTS public.calc_chains;

CREATE TABLE IF NOT EXISTS public.calc_chains (
    id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id      uuid        NOT NULL
                                REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    -- Plain identifier, not a FK -- corpora live in corpus.py's
    -- CORPUS_REGISTRY (in-process), not a Postgres table.
    corpus_id      text        NOT NULL,
    title          text        NOT NULL,
    status         text        NOT NULL DEFAULT 'draft'
                                CHECK (status IN ('draft', 'finalized')),
    version        int         NOT NULL DEFAULT 1,
    -- Self-reference: editing a finalized chain spawns a new version rather
    -- than mutating -- same versioning shape as public.decisions'
    -- superseded_by (0004_decisions.sql).
    superseded_by  uuid        NULL
                                REFERENCES public.calc_chains(id) ON DELETE SET NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.calc_steps (
    id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    chain_id            uuid        NOT NULL
                                     REFERENCES public.calc_chains(id) ON DELETE CASCADE,
    ordinal             int         NOT NULL,
    step_type           text        NOT NULL
                                     CHECK (step_type IN ('input', 'compute', 'decision')),
    trust_tier          text        NOT NULL
                                     CHECK (trust_tier IN ('normative', 'precedent')),
    -- Input-step typed value + unit. Nullable -- compute/decision steps
    -- don't populate these (a compute step's headline figure lives in
    -- execution_result; a decision step has none).
    value               text        NULL,
    unit                text        NULL,
    -- Decision-step free narrative. Also usable as a human label on other
    -- step types, but only decision steps require it (not enforced at the
    -- DB layer -- narrative content isn't a laundering risk either way).
    narrative           text        NULL,
    -- Corpus binding, captured at resolution time -- see the anti-laundering
    -- CHECK below. page mirrors SourceItem.page_number's naming intent
    -- (never null for a resolved clause); bbox mirrors SourceItem.bbox
    -- (nullable even when resolved, e.g. table chunks).
    document_id         text        NULL,
    clause_id            text        NULL,
    page                int         NULL,
    bbox                jsonb       NULL,
    -- Set true only for input steps whose candidate clause reference could
    -- not be resolved against the corpus -- distinguishes "we tried to
    -- verify this and failed" from a decision step's inherent precedent
    -- tier, even though both land trust_tier='precedent'.
    unverified_reference boolean    NOT NULL DEFAULT false,
    -- Compute-step calculator binding. execution_id is minted by THIS
    -- system when the step is persisted, not returned by the existing
    -- POST /calculators/execute (which has no concept of an execution id
    -- today -- confirmed in the Phase 1 report; that endpoint is not
    -- modified by this migration or by Phase 2).
    calculator_id       text        NULL,
    execution_id         uuid        NULL,
    execution_result     jsonb       NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),

    -- Anti-laundering guard (architectural invariant): a normative step can
    -- never be persisted without a fully resolved corpus binding. Enforced
    -- here AND independently at the API layer -- fail-loud, not by
    -- convention. bbox is intentionally excluded (see header note).
    CONSTRAINT calc_steps_normative_requires_binding
        CHECK (NOT (
            trust_tier = 'normative'
            AND (document_id IS NULL OR clause_id IS NULL OR page IS NULL)
        )),

    -- Decision steps are structurally precedent-tier -- narrative judgment
    -- can never masquerade as a resolved corpus citation.
    CONSTRAINT calc_steps_decision_not_normative
        CHECK (NOT (step_type = 'decision' AND trust_tier = 'normative')),

    -- One ordinal per position per chain -- supports Phase 3's ordinal-
    -- continuity validation at finalize time (continuity itself is
    -- app-level logic; uniqueness is the DB-level guarantee).
    CONSTRAINT calc_steps_chain_ordinal_unique UNIQUE (chain_id, ordinal)
);

CREATE INDEX IF NOT EXISTS calc_chains_tenant_idx ON public.calc_chains (tenant_id);
CREATE INDEX IF NOT EXISTS calc_steps_chain_idx    ON public.calc_steps (chain_id, ordinal);

-- ── RLS: defense-in-depth ─────────────────────────────────────────────────────
-- Same posture as every other table: no user-facing SELECT policies ->
-- authenticated/anon clients cannot read directly; FastAPI connects with
-- direct database credentials that bypass RLS entirely.
ALTER TABLE public.calc_chains ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.calc_steps  ENABLE ROW LEVEL SECURITY;
