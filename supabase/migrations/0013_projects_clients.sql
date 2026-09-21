-- Workspace project reconciliation, Phase 1: target schema. Idempotent:
-- safe to re-run. Data migration (Phase 2) is a SEPARATE script, run once,
-- after this schema exists -- this migration alone does not touch
-- projects.json or migrate anything.
--
-- ── Replaces, not extends, the Workspace flat-JSON project entity ────────
-- public.projects/public.clients are the ONE project entity going forward.
-- Workspace's projects.json (backend/app/projects_store.py) is retired by
-- Phase 3 of this same prompt -- reintroducing a second project store after
-- this lands is an architectural violation, not a style choice (see
-- CLAUDE.md's "Workspace Project Reconciliation" section).
--
-- ── Field-by-field decisions confirmed with the user in Phase 0 ──────────
-- (all four were genuinely open questions, not defaults):
--   - client (free text, e.g. "JDA") -> a real clients row + client_id FK,
--     not dropped -- the one existing value is name-shaped, not prose, so
--     this is a lossless transform, not a guess.
--   - location (free text, e.g. "BNE") -> projects.location text NULL, a
--     column your own Phase 1 spec omitted despite naming discipline/notes
--     as "carried over so nothing is lost" -- same reasoning applied here.
--   - created_by has no source data in projects.json at all (Workspace
--     never recorded who created a project) -- nullable, not backfilled by
--     guessing an identity, documented as "predates per-user attribution."
--   - updated_at was missing from your own Phase 1 column list, unlike
--     every comparable table in this codebase (knowledge_cards, calc_chains)
--     -- added for consistency.
--
-- ── Enum sources -- imported, not redeclared ──────────────────────────────
-- discipline: DISCIPLINES from backend/app/projects_store.py
--   ("hydraulic", "mechanical", "both").
-- jurisdiction: JURISDICTIONS from the same module
--   ("QLD","NSW","VIC","SA","WA","TAS","NT","ACT").
-- ncc_building_classes: BUILDING_CLASSIFICATIONS from the same module --
--   the full NCC-suffix list ("1a".."10c"), already the productionised
--   representation (Phase 0 found no competing representation worth
--   reconciling against -- ventilation_natural.py's bare-number style is
--   unimplemented dead code).
-- climate_zone: GENUINELY NEW -- Phase 0 confirmed no structured
--   climate-zone representation exists anywhere in this codebase (every
--   prior reference is free text embedded in a location string). NCC's
--   eight zones, declared here for the first time: '1'..'8'.
--
-- DOWN (to undo this migration -- schema only, does not touch projects.json,
-- which Phase 3 archives separately):
--   ALTER TABLE public.conversations DROP COLUMN IF EXISTS project_id;
--   ALTER TABLE public.calc_chains DROP COLUMN IF EXISTS project_id;
--   DROP TABLE IF EXISTS public.projects;
--   DROP TABLE IF EXISTS public.clients;

-- ── clients ──────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.clients (
    id         uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid        NOT NULL REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    name       text        NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS clients_tenant_idx ON public.clients (tenant_id);

-- ── projects ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.projects (
    id                   uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id            uuid        NOT NULL REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    name                 text        NOT NULL,
    job_number           text        NULL,
    client_id            uuid        NULL REFERENCES public.clients(id) ON DELETE SET NULL,
    discipline           text        NOT NULL DEFAULT 'both'
                                      CHECK (discipline IN ('hydraulic', 'mechanical', 'both')),
    notes                text        NOT NULL DEFAULT '',
    -- Carried over from Workspace (Phase 0 finding -- not in the original
    -- spec, added by confirmed decision). Never inferred INTO climate_zone
    -- below, even though e.g. "BNE" obviously implies Zone 2 -- that would
    -- be exactly the kind of guessing the client_id decision above was
    -- already careful to avoid.
    location             text        NULL,
    ncc_building_classes text[]      NOT NULL DEFAULT '{}'
                                      CHECK (ncc_building_classes <@ ARRAY[
                                          '1a','1b','2','3','4','5','6','7a','7b','8',
                                          '9a','9b','9c','10a','10b','10c'
                                      ]::text[]),
    -- NCC's eight climate zones -- new, see header note. NULL = not yet set,
    -- same permissiveness Workspace's own jurisdiction/building_classification
    -- fields already had (empty string there, NULL here).
    climate_zone         text        NULL
                                      CHECK (climate_zone IS NULL OR climate_zone IN ('1','2','3','4','5','6','7','8')),
    jurisdiction         text        NULL
                                      CHECK (jurisdiction IS NULL OR jurisdiction IN
                                          ('QLD','NSW','VIC','SA','WA','TAS','NT','ACT')),
    status               text        NOT NULL DEFAULT 'active'
                                      CHECK (status IN ('active', 'archived')),
    -- Nullable -- Workspace's projects.json never recorded a creator, only
    -- tenant_id (see header note). A future real creation always has one
    -- (set at insert by the API from the caller's own user_id); this column
    -- being nullable is for the migrated legacy row only.
    created_by           uuid        NULL REFERENCES auth.users(id) ON DELETE SET NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),

    -- NULL job_number is never constrained by this (standard Postgres
    -- UNIQUE semantics: multiple NULLs are not considered duplicates) --
    -- "unique per tenant when present" falls out of this directly, no
    -- partial index needed.
    CONSTRAINT projects_job_number_unique_per_tenant UNIQUE (tenant_id, job_number)
);

CREATE INDEX IF NOT EXISTS projects_tenant_idx ON public.projects (tenant_id);
CREATE INDEX IF NOT EXISTS projects_client_idx ON public.projects (client_id);

-- ── project_id on conversations (additive, nullable) ────────────────────
-- ON DELETE SET NULL, not CASCADE -- archiving/deleting a project must
-- never delete real conversation history; an orphaned conversation falls
-- into the "Unassigned" group (Phase 3's frontend requirement), it never
-- disappears.
ALTER TABLE public.conversations
    ADD COLUMN IF NOT EXISTS project_id uuid NULL REFERENCES public.projects(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS conversations_project_idx ON public.conversations (project_id);

-- ── project_id on calc_chains (additive, nullable, set at insert only) ──
-- No new trigger here -- per explicit instruction, the fork-on-write
-- immutability mechanism (calc_chain_store.py's _fork_if_finalized(), see
-- CLAUDE.md's "Calculation Chain" section) is not redesigned. "Set at
-- insert" is enforced the same way tenant_id/corpus_id already effectively
-- are on this table: no application code path ever issues an UPDATE to a
-- chain's own project_id after creation -- the store only ever INSERTs new
-- chains/steps or performs the one specific `superseded_by` UPDATE during a
-- fork. Phase 3 (application code) adds project_id to
-- _fork_if_finalized()'s existing copy-forward list (tenant_id, corpus_id,
-- title today) so a finalized chain's project association survives being
-- forked, rather than silently vanishing on the new draft version.
ALTER TABLE public.calc_chains
    ADD COLUMN IF NOT EXISTS project_id uuid NULL REFERENCES public.projects(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS calc_chains_project_idx ON public.calc_chains (project_id);

-- ── RLS ──────────────────────────────────────────────────────────────────
-- Real per-row policies, matching the convention established by
-- document_submissions (0009) and knowledge_cards (0011) -- NOT
-- RLS-enabled-with-zero-policies. Depends on app_users_self_select (0012):
-- without it, the tenant-resolution subquery below silently returns empty
-- for every caller, denying everyone rather than scoping by tenant -- see
-- CLAUDE.md's "Firm Trust Tier" section for the incident this caused
-- twice before being fixed. This policy set is verified under a REAL
-- authenticated session (not just pg_policies presence) as part of Phase 5,
-- from the start, specifically because of that prior incident.
ALTER TABLE public.clients ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.projects ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS clients_tenant_select ON public.clients;
CREATE POLICY clients_tenant_select
    ON public.clients FOR SELECT
    USING (tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()));

DROP POLICY IF EXISTS clients_tenant_insert ON public.clients;
CREATE POLICY clients_tenant_insert
    ON public.clients FOR INSERT
    WITH CHECK (tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()));

DROP POLICY IF EXISTS projects_tenant_select ON public.projects;
CREATE POLICY projects_tenant_select
    ON public.projects FOR SELECT
    USING (tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()));

DROP POLICY IF EXISTS projects_tenant_insert ON public.projects;
CREATE POLICY projects_tenant_insert
    ON public.projects FOR INSERT
    WITH CHECK (tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()));

DROP POLICY IF EXISTS projects_tenant_update ON public.projects;
CREATE POLICY projects_tenant_update
    ON public.projects FOR UPDATE
    USING (tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()))
    WITH CHECK (tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()));
