-- Firm Precedent Register (demo-tier): tenant-scoped historical engineering
-- decisions, surfaced alongside Standards Specialist answers via clause-ID
-- join. Idempotent: safe to re-run.
--
-- NAMING NOTE (see CLAUDE.md): the table is literally `decisions` per this
-- prompt's own spec, but this is UNRELATED to the existing project-scoped
-- decision-capture feature (decisions.json / decisions_store.py / the
-- GET/POST /projects/{id}/decisions + GET /decisions/{id} routes from
-- Prompt 29). That feature is a flat-JSON, per-project "tag this answer as
-- a notable call" log. THIS table is a Postgres, tenant-wide firm precedent
-- library, independent of any project or conversation. Backend code for
-- this feature lives in precedent_store.py / routers/precedents.py
-- specifically to avoid colliding with the existing decisions_store.py
-- module name -- do not merge or rename either into the other.
--
-- Architectural invariants (see CLAUDE.md prohibitions):
--   - Tenant-axis only, same tenant_id -> tenants(tenant_id) FK pattern as
--     conversations/messages (0002) and drawings (0003). Never a corpus_id
--     column here -- this is tenant precedent, never corpus content, and is
--     never read through corpus_gate.
--   - status enum models the (not-yet-built) future verification tier
--     ('verified'/'demo') independently of supersession (superseded_by).
--     Manual entry (backend/app/routers/precedents.py) forces status='demo'
--     server-side regardless of payload -- there is no verification
--     workflow in this prompt, so 'verified' is never mintable via the API
--     today. Enforced at the API layer, not the DB layer (a future
--     verification workflow prompt will need to write 'verified' rows, so a
--     DB-level CHECK forbidding it would just need immediate removal).
--   - "Non-superseded" for automatic precedent surfacing means
--     superseded_by IS NULL, NOT status <> 'superseded' -- the two columns
--     are independent dimensions. See precedent_store.py.
--
-- DOWN (to undo this migration):
--   DROP TABLE IF EXISTS public.decisions;

CREATE TABLE IF NOT EXISTS public.decisions (
    id                 uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          uuid        NOT NULL
                                    REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    project_name       text        NOT NULL,
    building_type      text        NOT NULL,
    jurisdiction       text        NOT NULL,
    decision_date      date        NOT NULL,
    -- Corpus clause IDs this precedent attaches to, e.g. "AS 1668.2-2012::4.4.3"
    -- ("{document_id}::{clause_id}", the same "X::Y" joining convention
    -- already used for NCC state-schedule clause_ids elsewhere in the
    -- corpus). Format-checked only by the API layer -- never validated
    -- against the corpus (this is tenant data, not corpus content).
    clause_refs        text[]      NOT NULL DEFAULT '{}',
    decision_statement text        NOT NULL,
    rationale          text        NOT NULL,
    equipment_spec     text        NULL,
    author             text        NOT NULL,
    status             text        NOT NULL DEFAULT 'demo'
                                    CHECK (status IN ('verified', 'superseded', 'demo')),
    -- Self-reference: the newer decision that replaces this one, if any.
    -- NULL = current. ON DELETE SET NULL so deleting a superseding row
    -- (not exposed via any API in this prompt, but kept safe) never cascades
    -- into deleting the older row it replaced.
    superseded_by      uuid        NULL
                                    REFERENCES public.decisions(id) ON DELETE SET NULL,
    created_at         timestamptz NOT NULL DEFAULT now()
);

-- Read patterns: tenant scoping on every query; clause-ID array-overlap
-- lookup (GIN) is the Phase 2 hot path (exact clause-ID join, checked before
-- any keyword fallback).
CREATE INDEX IF NOT EXISTS decisions_tenant_idx      ON public.decisions (tenant_id);
CREATE INDEX IF NOT EXISTS decisions_clause_refs_idx ON public.decisions USING GIN (clause_refs);

-- ── RLS: defense-in-depth ─────────────────────────────────────────────────────
-- FastAPI reads with the service role key, which bypasses RLS entirely.
-- No user-facing SELECT policies -> authenticated/anon clients cannot read
-- directly. Same pattern as 0001/0002/0003.
ALTER TABLE public.decisions ENABLE ROW LEVEL SECURITY;
