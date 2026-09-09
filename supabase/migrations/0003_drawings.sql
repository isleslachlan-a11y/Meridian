-- Drawing Library (Phase A): tenant-scoped standard details + project precedent.
-- Idempotent: safe to re-run.
--
-- Architectural invariants this schema enforces (see CLAUDE.md prohibitions):
--   - Drawings are tenant-axis only. tenant_id references public.tenants, the
--     same commercial-scope FK used by conversations/messages (0002). This
--     table is NEVER registered as a corpus and NEVER read through
--     corpus_gate -- there is deliberately no corpus_id column here.
--   - A project_precedent row can never be validated (drawings_precedent_not_validated
--     CHECK below) -- the anti-laundering guard, enforced at the DB layer AND
--     independently at the API layer (backend/app/routers/drawings.py).
--   - Metadata search only: search_vec is a plain tsvector column over
--     title-block fields, GIN-indexed. No embedding/vector column, no FAISS
--     node -- drawing text layers are semantically thin, this is deliberate.
--
-- DOWN (to undo this migration):
--   DROP TRIGGER IF EXISTS drawings_search_vec_trigger ON public.drawings;
--   DROP FUNCTION IF EXISTS public.drawings_update_search_vec();
--   DROP TABLE IF EXISTS public.drawings;

-- ── Trigger function: maintain search_vec on insert/update ──────────────────────
-- Defined before the table so the CREATE TRIGGER below works on a first run;
-- CREATE OR REPLACE makes re-runs idempotent. referenced_standards is a jsonb
-- array of strings; flattening it requires jsonb_array_elements_text, a
-- set-returning function, which Postgres forbids inside a GENERATED ALWAYS AS
-- column expression (generation expressions may not contain subqueries). A
-- plain column maintained by a BEFORE INSERT/UPDATE trigger sidesteps that
-- restriction -- same pattern as messages_bump_conversation() in
-- 0002_conversations.sql.
CREATE OR REPLACE FUNCTION public.drawings_update_search_vec()
RETURNS TRIGGER AS $$
BEGIN
    NEW.search_vec := to_tsvector('english',
        coalesce(NEW.drawing_no, '') || ' ' ||
        coalesce(NEW.title, '') || ' ' ||
        coalesce(NEW.project, '') || ' ' ||
        coalesce(NEW.drawn_by, '') || ' ' ||
        coalesce(NEW.checked_by, '') || ' ' ||
        coalesce(NEW.approved_by, '') || ' ' ||
        coalesce(
            (SELECT string_agg(v, ' ') FROM jsonb_array_elements_text(NEW.referenced_standards) AS v),
            ''
        )
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ── drawings ─────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.drawings (
    id                   uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Tenant-axis only -- see header note. Cascade-delete with the tenant,
    -- same as conversations.tenant_id in 0002.
    tenant_id            uuid        NOT NULL
                                      REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    tier                 text        NOT NULL
                                      CHECK (tier IN ('standard_detail', 'project_precedent')),
    validation_status    text        NOT NULL
                                      CHECK (validation_status IN ('unverified', 'validated')),
    -- Extensible on purpose -- hydraulic/mechanical today, more disciplines
    -- expected later (do not widen without updating this CHECK).
    discipline           text        NOT NULL
                                      CHECK (discipline IN ('hydraulic', 'mechanical')),
    drawing_no           text        NOT NULL,
    revision             text        NULL,
    title                text        NOT NULL,
    -- NULL permitted -- standard details are not tied to a project.
    project              text        NULL,
    drawn_by             text        NULL,
    checked_by           text        NULL,
    approved_by          text        NULL,
    -- Free text exactly as captured from the title block (e.g. "2018",
    -- "Mar 2025") -- deliberately not coerced to a date type; source data
    -- (scanned title blocks) is inconsistent and coercion would lose signal.
    drawing_date         text        NOT NULL,
    referenced_standards jsonb       NOT NULL DEFAULT '[]'::jsonb,
    superseded_edition   text        NULL,
    note                 text        NULL,
    -- Path/key to the stored drawing file. Not read by any Phase A-D code --
    -- reserved for the future ingestion/rendering prompt (see "Out of scope").
    source_ref           text        NULL,
    -- Maintained by drawings_search_vec_trigger below -- do not write directly.
    search_vec           tsvector,
    created_at           timestamptz NOT NULL DEFAULT now(),

    -- The anti-laundering guard (architectural invariant #2): a precedent
    -- drawing can never be marked validated. Enforced here at the DB layer
    -- AND independently at the API layer -- fail-loud, not by convention.
    CONSTRAINT drawings_precedent_not_validated
        CHECK (NOT (tier = 'project_precedent' AND validation_status = 'validated'))
);

-- Read pattern: search within a tenant, optionally filtered by tier/discipline.
CREATE INDEX IF NOT EXISTS drawings_tenant_idx      ON public.drawings (tenant_id);
CREATE INDEX IF NOT EXISTS drawings_search_vec_idx  ON public.drawings USING GIN (search_vec);

-- ── Trigger: keep search_vec current on insert/update ────────────────────────
DROP TRIGGER IF EXISTS drawings_search_vec_trigger ON public.drawings;
CREATE TRIGGER drawings_search_vec_trigger
    BEFORE INSERT OR UPDATE ON public.drawings
    FOR EACH ROW EXECUTE FUNCTION public.drawings_update_search_vec();

-- ── RLS: defense-in-depth ─────────────────────────────────────────────────────
-- FastAPI reads with the service role key, which bypasses RLS entirely.
-- No user-facing SELECT policies → authenticated/anon clients cannot read
-- directly. Same pattern as 0001/0002.
ALTER TABLE public.drawings ENABLE ROW LEVEL SECURITY;
