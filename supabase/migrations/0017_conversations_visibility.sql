-- Conversation ownership and visibility, Phase 2: the visibility column and
-- the first real RLS policies on conversations/messages. Idempotent: safe
-- to re-run.
--
-- ── Existing rows migrate to 'tenant', not 'private' -- the load-bearing
--    detail, restated here because getting it backwards would be a real
--    regression, not a cosmetic default choice ─────────────────────────────
-- All 56 pre-existing conversations are already visible to every member of
-- their tenant today (list_conversations()/list_conversations_by_project()
-- filter on tenant_id only, no owner concept existed before Phase 1 of this
-- prompt). Backfilling to 'private' here would be a retroactive
-- RESTRICTION on live behaviour -- and since every one of those 56 rows
-- also has created_by IS NULL (confirmed live, Phase 1), 'private' would
-- make them private to literally nobody (there is no owner to be the
-- "private" audience for). Backfilling to 'tenant' is what preserves
-- current behaviour exactly, per this prompt's own corrected rule set.
--
-- ── No DB-level DEFAULT on visibility, deliberately ─────────────────────────
-- visibility is NOT NULL with no DEFAULT clause -- every INSERT must supply
-- it explicitly, computed server-side by whoever creates the row (the
-- project-attachment rule: tenant if a project is set, private otherwise).
-- A DB DEFAULT here would be exactly the kind of silent fallback this
-- codebase's "fail loud, no defaults" convention prohibits -- the value
-- must be a deliberate, visible choice at every insert site, not an
-- incidental column default nobody has to think about.
--
-- ── RLS -- real policies, defense-in-depth (same posture 0002 already
--    documented, restated because it still applies) ────────────────────────
-- FastAPI's service-role connection bypasses RLS entirely, and no live
-- request path is gated by it -- these policies exist for the day a direct
-- authenticated-client read/write path appears (a Supabase client using the
-- user's own session), same as every other real-policy table added this
-- session (projects, clients, document_submissions, knowledge_cards,
-- corpus_documents). backend/app/pg_store.py's own SQL WHERE clauses (and,
-- as of Phase 3 of this prompt, assert_conversation_owner()'s tightened
-- check) are what actually gate today's requests.
--
-- Four cases, one rule per table, each mirroring the prompt's own corrected
-- rule set exactly:
--   - Owner (created_by = auth.uid()) always reads/writes their own rows,
--     regardless of visibility -- a private thread is still readable by
--     its own owner.
--   - A row with created_by IS NULL (the 56 grandfathered rows, and only
--     ever those -- Phase 1's trigger makes a NEW null-owner row
--     structurally impossible) is tenant-owned: any member of its tenant
--     reads AND writes it, exactly as today, decaying naturally since every
--     new conversation carries a real owner.
--   - Any other member of the same tenant reads a row (not their own, not
--     tenant-owned) only when visibility = 'tenant'. They never get a
--     write/UPDATE policy for someone else's row -- "tenant-visible threads
--     are read-only to non-owners" is enforced by simply never granting a
--     non-owner an UPDATE policy on a row they don't own and isn't
--     tenant-owned, not by a separate read-only flag.
--   - Nobody outside the tenant is ever readable, in any case -- every USING
--     clause below starts with the tenant membership subquery.
--
-- messages' policies key off their PARENT conversation's owner/visibility
-- via a subquery (there is no owner/visibility column on messages itself --
-- adding one would duplicate data that can drift; the parent conversation
-- remains the single source of truth for both).
--
-- DOWN (to undo this migration):
--   DROP POLICY IF EXISTS conversations_visibility_select ON public.conversations;
--   DROP POLICY IF EXISTS conversations_owner_insert ON public.conversations;
--   DROP POLICY IF EXISTS conversations_owner_update ON public.conversations;
--   DROP POLICY IF EXISTS messages_visibility_select ON public.messages;
--   DROP POLICY IF EXISTS messages_owner_insert ON public.messages;
--   ALTER TABLE public.conversations DROP COLUMN IF EXISTS visibility;

-- ── Column ───────────────────────────────────────────────────────────────
ALTER TABLE public.conversations
    ADD COLUMN IF NOT EXISTS visibility text;

UPDATE public.conversations SET visibility = 'tenant' WHERE visibility IS NULL;

ALTER TABLE public.conversations
    ALTER COLUMN visibility SET NOT NULL;

ALTER TABLE public.conversations
    DROP CONSTRAINT IF EXISTS conversations_visibility_check;
ALTER TABLE public.conversations
    ADD CONSTRAINT conversations_visibility_check
    CHECK (visibility IN ('private', 'tenant'));

-- ── RLS: conversations ──────────────────────────────────────────────────────

DROP POLICY IF EXISTS conversations_visibility_select ON public.conversations;
CREATE POLICY conversations_visibility_select
    ON public.conversations
    FOR SELECT
    USING (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND (
            created_by = auth.uid()
            OR created_by IS NULL
            OR visibility = 'tenant'
        )
    );

DROP POLICY IF EXISTS conversations_owner_insert ON public.conversations;
CREATE POLICY conversations_owner_insert
    ON public.conversations
    FOR INSERT
    WITH CHECK (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND created_by = auth.uid()
    );

-- UPDATE (message-triggered updated_at bumps, and Phase 4's visibility-change
-- endpoint) -- owner, or a tenant-owned (null created_by) row, on their own
-- tenant's rows only. A non-owner, non-tenant-owned row gets no UPDATE
-- policy at all, which is precisely "tenant-visible threads are read-only
-- to non-owners" -- there is no separate read-only flag to check.
DROP POLICY IF EXISTS conversations_owner_update ON public.conversations;
CREATE POLICY conversations_owner_update
    ON public.conversations
    FOR UPDATE
    USING (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND (created_by = auth.uid() OR created_by IS NULL)
    )
    WITH CHECK (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND (created_by = auth.uid() OR created_by IS NULL)
    );

-- ── RLS: messages (keyed off the parent conversation, no owner/visibility
--    duplicated onto this table) ────────────────────────────────────────────

DROP POLICY IF EXISTS messages_visibility_select ON public.messages;
CREATE POLICY messages_visibility_select
    ON public.messages
    FOR SELECT
    USING (
        EXISTS (
            SELECT 1 FROM public.conversations c
             WHERE c.id = messages.conversation_id
               AND c.tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
               AND (c.created_by = auth.uid() OR c.created_by IS NULL OR c.visibility = 'tenant')
        )
    );

-- INSERT (posting a message) -- owner or tenant-owned parent conversation
-- only. This is the "no posting into someone else's thread" rule, expressed
-- as an RLS policy for the day a direct client write path exists -- the
-- LIVE enforcement of this rule is assert_conversation_owner() (Phase 3 of
-- this prompt), not this policy, per this migration's own header.
DROP POLICY IF EXISTS messages_owner_insert ON public.messages;
CREATE POLICY messages_owner_insert
    ON public.messages
    FOR INSERT
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.conversations c
             WHERE c.id = messages.conversation_id
               AND c.tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
               AND (c.created_by = auth.uid() OR c.created_by IS NULL)
        )
    );
