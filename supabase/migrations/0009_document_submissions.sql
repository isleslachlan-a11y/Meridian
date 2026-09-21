-- Tenant Document Intake Queue, Phase 1: submission table, RLS, and the
-- minimal platform-staff marker this feature's platform-staff half needs.
-- Idempotent: safe to re-run.
--
-- ── Two pre-existing gaps this migration fills, explicitly approved before
--    being built (see the Phase 0 report) ─────────────────────────────────
--
-- 1. No platform-staff (cross-tenant) role existed anywhere in this codebase
--    before this migration -- public.app_users.role was ('tester', 'admin')
--    only, and every row is bound to exactly one tenant_id (NOT NULL).
--    Approved fix: a minimal, orthogonal boolean marker, NOT a third `role`
--    value -- `role` already has a specific runtime meaning (binding-mode
--    selection, see backend/app/context.py) unrelated to cross-tenant
--    platform access, and conflating the two axes would make `role` mean two
--    unrelated things depending on which code path reads it. A platform-staff
--    user still needs an app_users row with SOME tenant_id (that NOT NULL
--    constraint is unchanged, and untouched by this migration) -- assign
--    them to any real tenant or a dedicated internal one; is_platform_staff
--    is what actually gates their cross-tenant access, not which tenant_id
--    their own row happens to carry.
-- 2. No corpus-document DB row/table existed anywhere in this codebase --
--    document_id is either Python-side parser metadata (rag/parsers/base.py)
--    or, where it appears in Postgres at all, an unconstrained free-text
--    column used purely as a citation label (calc_steps.document_id, this
--    same "X::Y" convention public.decisions.clause_refs already uses).
--    corpus_document_id below follows that exact precedent: free text, no
--    FK, because there is no table to reference. Never validated against the
--    corpus at the DB layer -- see the invariant note below.
--
-- ── No parallel status authority (this feature's own core invariant) ──────
-- The `state` CHECK below enumerates PRE-CORPUS states only (submitted,
-- received, rejected). There is no fourth "linked"/"indexed" enum value --
-- linkage is represented by corpus_document_id being non-null, not by a
-- state transition. Once corpus_document_id is set, the submission's
-- DISPLAYED state must be resolved live through corpus_gate (per-request, at
-- the API layer -- see Phase 2), never copied, cached, or mirrored back onto
-- this row's `state` column. `state` itself keeps whatever pre-corpus value
-- it last held (almost always 'received') purely as the historical record of
-- how the submission got here -- it is deliberately never the source of
-- truth once a corpus link exists.
--
-- Known, accepted limitation (see the Phase 0 report): corpus_gate.py has no
-- per-document status concept -- only per-corpus (corpus.py's
-- CorpusManifest.status covers an entire corpus, e.g. all of "bse"). Reading
-- "through the gate" for a linked submission therefore reports the whole
-- corpus's status, not a status specific to that one document. This
-- satisfies the letter of the invariant (still no locally-cached status, still
-- always live) but is a coarser signal than "this document" might imply.
--
-- document_submissions_no_link_if_rejected: a rejected submission can never
-- carry a corpus_document_id -- structurally prevents the nonsensical
-- combination of "we rejected this" and "and also it became corpus content."
--
-- document_submissions_tenant_hash_unique: makes "reject a duplicate content
-- hash within the same tenant" (Phase 2's own requirement) a real, race-safe
-- DB constraint rather than an app-layer pre-check-then-insert (which a
-- concurrent double-submit could still slip past). Phase 2's API catches the
-- resulting UniqueViolation and returns a clear 409, it does not re-derive
-- the uniqueness check itself.
--
-- DOWN (to undo this migration):
--   DROP TABLE IF EXISTS public.document_submissions;
--   ALTER TABLE public.app_users DROP COLUMN IF EXISTS is_platform_staff;

-- ── Minimal platform-staff marker (fills gap 1 above) ──────────────────────
ALTER TABLE public.app_users
    ADD COLUMN IF NOT EXISTS is_platform_staff boolean NOT NULL DEFAULT false;

-- ── Submission table ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.document_submissions (
    id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           uuid        NOT NULL
                                     REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    -- Nullable + SET NULL (not app_users' own CASCADE): a submission is a
    -- tenant business record, not entitlement state -- it must survive the
    -- uploader's account later being deactivated/deleted, unlike app_users'
    -- own rows, which are deliberately transient entitlement data.
    uploader_user_id    uuid        NULL
                                     REFERENCES auth.users(id) ON DELETE SET NULL,
    original_filename   text        NOT NULL,
    -- Supabase Storage object key within the submissions bucket (bucket name
    -- is app config, not stored here) -- e.g.
    -- "submissions/{tenant_id}/{id}/{original_filename}". This column is the
    -- only place the file's location is recorded; nothing else derives it.
    storage_key         text        NOT NULL,
    -- sha256 hex digest of the file content -- the duplicate-detection key,
    -- see document_submissions_tenant_hash_unique below.
    content_hash        text        NOT NULL,
    declared_standard   text        NOT NULL,
    submitted_at        timestamptz NOT NULL DEFAULT now(),
    state               text        NOT NULL DEFAULT 'submitted'
                                     CHECK (state IN ('submitted', 'received', 'rejected')),
    -- Free text, not a FK -- see gap 2 above. Format is a plain document_id
    -- string (e.g. "AS 1668.2-2012"), matching the identity parsers already
    -- use in rag/parsers/*.py; never validated against the corpus at the DB
    -- layer, same posture public.decisions.clause_refs already takes.
    corpus_document_id  text        NULL,
    rejection_reason    text        NULL,

    -- Present when and only when state = 'rejected'.
    CONSTRAINT document_submissions_rejection_reason_iff_rejected
        CHECK ((state = 'rejected') = (rejection_reason IS NOT NULL)),

    -- A rejected submission can never be linked to a corpus document.
    CONSTRAINT document_submissions_no_link_if_rejected
        CHECK (NOT (corpus_document_id IS NOT NULL AND state = 'rejected')),

    -- Race-safe duplicate-content rejection within one tenant (Phase 2).
    CONSTRAINT document_submissions_tenant_hash_unique
        UNIQUE (tenant_id, content_hash)
);

CREATE INDEX IF NOT EXISTS document_submissions_tenant_submitted_idx
    ON public.document_submissions (tenant_id, submitted_at DESC);

-- ── RLS ──────────────────────────────────────────────────────────────────────
-- The FIRST real per-row RLS policies in this codebase -- every existing
-- tenant table (0001-0008) relies solely on RLS-enabled-with-zero-policies
-- plus FastAPI's service-role connection bypassing RLS entirely, with
-- authorization enforced purely at the application layer
-- (get_request_context()/RequestContext). These policies are real and do
-- enforce tenant scoping at the database layer, structurally -- but see the
-- caveat in the Phase 1 report: FastAPI's own connection (db.py,
-- service-role) still bypasses them today, same as every other table, so
-- they are currently inert against this app's actual request path and only
-- protect against a future direct-Postgres-as-authenticated-user access
-- path (e.g. a Supabase client using the user's own session). Application-
-- layer authorization in the new router remains the mechanism that actually
-- gates today's requests -- this is defense-in-depth, a second layer, not a
-- replacement for the first.
ALTER TABLE public.document_submissions ENABLE ROW LEVEL SECURITY;

-- CREATE POLICY has no IF NOT EXISTS in Postgres -- DROP POLICY IF EXISTS
-- immediately before each CREATE is this migration's idempotency mechanism
-- for policies specifically (CREATE TABLE IF NOT EXISTS / ADD COLUMN IF NOT
-- EXISTS above cover everything else natively).

-- Members (any role) read their own tenant's submissions.
DROP POLICY IF EXISTS document_submissions_tenant_select ON public.document_submissions;
CREATE POLICY document_submissions_tenant_select
    ON public.document_submissions
    FOR SELECT
    USING (
        tenant_id IN (
            SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()
        )
    );

-- Tenant admins (role = 'admin') insert for their own tenant only.
DROP POLICY IF EXISTS document_submissions_tenant_admin_insert ON public.document_submissions;
CREATE POLICY document_submissions_tenant_admin_insert
    ON public.document_submissions
    FOR INSERT
    WITH CHECK (
        tenant_id IN (
            SELECT au.tenant_id FROM public.app_users au
             WHERE au.user_id = auth.uid() AND au.role = 'admin'
        )
    );

-- Platform staff read across every tenant.
DROP POLICY IF EXISTS document_submissions_platform_staff_select ON public.document_submissions;
CREATE POLICY document_submissions_platform_staff_select
    ON public.document_submissions
    FOR SELECT
    USING (
        EXISTS (
            SELECT 1 FROM public.app_users au
             WHERE au.user_id = auth.uid() AND au.is_platform_staff = true
        )
    );

-- Platform staff advance state / attach a corpus document / set a rejection
-- reason, across every tenant. No tenant-admin UPDATE policy exists --
-- Phase 2 does not expose a tenant-facing mutation endpoint for these
-- columns, only the platform-staff transition endpoints.
DROP POLICY IF EXISTS document_submissions_platform_staff_update ON public.document_submissions;
CREATE POLICY document_submissions_platform_staff_update
    ON public.document_submissions
    FOR UPDATE
    USING (
        EXISTS (
            SELECT 1 FROM public.app_users au
             WHERE au.user_id = auth.uid() AND au.is_platform_staff = true
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.app_users au
             WHERE au.user_id = auth.uid() AND au.is_platform_staff = true
        )
    );
