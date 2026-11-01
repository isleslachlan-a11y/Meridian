-- Promotion gate -- card_gate as sole authority for firm knowledge status.
-- Phase 1: schema. Idempotent: safe to re-run.
--
-- ── "decisions.status" means decision_records.status -- confirmed at Phase 0,
--    not public.decisions (Firm Precedent Register) ────────────────────────
-- public.decisions (0004_decisions.sql) has its own, unrelated status domain
-- ('verified'/'superseded'/'demo') and an explicit standing prohibition
-- against building a verification workflow for it (CLAUDE.md: "Manual
-- precedent entry mints status='demo' only... there is no verification
-- workflow"). Widening that CHECK would violate that prohibition. This
-- migration only ever touches public.decision_records (the clause-anchored
-- decision entity, a separate, newer table) and the new public.card_transitions
-- table below.
--
-- ── calc_chains is NOT touched, deliberately -────────────────────────────
-- public.calc_chains.status (draft/finalized) is a complete, already-built,
-- already-tested fork-on-write immutability lifecycle -- wholly incompatible
-- with the 6-value card_gate machine as a direct replacement. calc_snapshot
-- is registered as a recognised card_kind VALUE only (see the CHECK below and
-- card_gate.py's own kind registry, Phase 2) -- there is no real calc_snapshot
-- card row anywhere in this schema yet (that materialisation -- finalize
-- producing a separate card row -- was always deferred to a later, separate
-- Knowledge-Hub-fold prompt, per calc_chain_store.py's own Phase 3 comment).
-- card_gate.transition("calc_snapshot", ...) is therefore structurally
-- unreachable today, by design, not an oversight.
--
-- ── The 8-edge status machine, the single source of truth referenced by
--    both this migration's CHECK constraints and card_gate.py's own Python
--    dict (kept in sync by convention -- same "two places, documented,
--    manually kept in step" pattern already used for
--    document_intake_store.py's SOURCE_TYPE_TIER_MAP vs. its own DB CHECKs)
--    ───────────────────────────────────────────────────────────────────────
--   candidate     -> reviewed       (requires can_review)
--   candidate     -> rejected       (can_review OR can_approve, note required)
--   reviewed      -> canonical      (requires can_approve, same-card separation)
--   reviewed      -> rejected       (can_review OR can_approve, note required)
--   canonical     -> needs_review   (system actor, OR can_approve, note required)
--   needs_review  -> canonical      (requires can_approve, note required)
--   needs_review  -> superseded     (only as a side effect of a successor card
--   canonical     -> superseded      reaching canonical -- see card_gate.py Phase 2)
--
-- ── DB backstop mechanism -- SET LOCAL + current_setting(), not a bare EXISTS ──
-- A bare `EXISTS (SELECT 1 FROM card_transitions WHERE card_id=... AND
-- from_status=... AND to_status=...)` has a real gap: needs_review->canonical
-- can legitimately recur over a card's lifetime (decay, re-review, decay
-- again), so a stale, already-used, genuinely-real transition row from a
-- PRIOR occurrence would satisfy that same EXISTS check for a LATER,
-- unlogged transition. Confirmed with the user at Phase 0: card_gate.py
-- issues `SET LOCAL app.pending_transition_id = '<uuid>'` immediately before
-- BOTH the card_transitions INSERT and the card table's status UPDATE, in the
-- same transaction; the trigger below requires that EXACT row (by id), not
-- just any matching one -- "prove this exact statement did the paperwork,"
-- not "a paperwork trail exists somewhere."
--
-- DOWN (to undo this migration):
--   DROP TRIGGER IF EXISTS decision_records_status_transition_guard ON public.decision_records;
--   DROP FUNCTION IF EXISTS public.enforce_decision_record_status_transition();
--   DROP TRIGGER IF EXISTS card_transitions_append_only ON public.card_transitions;
--   DROP FUNCTION IF EXISTS public.reject_card_transitions_mutation();
--   DROP TABLE IF EXISTS public.card_transitions;
--   ALTER TABLE public.app_users DROP COLUMN IF EXISTS can_review, DROP COLUMN IF EXISTS can_approve;
--   ALTER TABLE public.decision_records DROP CONSTRAINT IF EXISTS decision_records_status_check;
--   ALTER TABLE public.decision_records
--       ADD CONSTRAINT decision_records_status_candidate_only CHECK (status = 'candidate');

-- ── 1. Widen decision_records.status ────────────────────────────────────

ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_status_candidate_only;
ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_status_check;
ALTER TABLE public.decision_records
    ADD CONSTRAINT decision_records_status_check
    CHECK (status IN ('candidate', 'reviewed', 'canonical', 'needs_review', 'superseded', 'rejected'));

-- ── 2. public.card_transitions -- append-only audit trail ────────────────

CREATE TABLE IF NOT EXISTS public.card_transitions (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id   uuid        NOT NULL REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    card_kind   text        NOT NULL,
    -- Polymorphic -- decision_records.id for 'decision'; no real target
    -- exists yet for 'calc_snapshot' (see header note). No FK: the target
    -- table depends on card_kind, same reasoning as decision_records.source_ref.
    card_id     uuid        NOT NULL,
    from_status text        NOT NULL,
    to_status   text        NOT NULL,
    actor_kind  text        NOT NULL DEFAULT 'user',
    actor_id    uuid        NULL REFERENCES auth.users(id) ON DELETE SET NULL,
    note        text        NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.card_transitions
    DROP CONSTRAINT IF EXISTS card_transitions_actor_kind_check;
ALTER TABLE public.card_transitions
    ADD CONSTRAINT card_transitions_actor_kind_check
    CHECK (actor_kind IN ('user', 'system'));

-- actor_id is required for a user actor, and MUST be null for a system actor
-- (there is no real user behind an automated transition, e.g. the future
-- decay prompt's canonical -> needs_review) -- never a placeholder id.
ALTER TABLE public.card_transitions
    DROP CONSTRAINT IF EXISTS card_transitions_actor_id_matches_kind;
ALTER TABLE public.card_transitions
    ADD CONSTRAINT card_transitions_actor_id_matches_kind
    CHECK (
        (actor_kind = 'user' AND actor_id IS NOT NULL)
        OR (actor_kind = 'system' AND actor_id IS NULL)
    );

-- The 8-edge machine, both kinds (see header note on calc_snapshot's
-- reachability). This is what "the (from, to) pair is in the allowed set"
-- actually enforces -- any card_transitions row that exists at all is
-- pair-valid by construction, which is what lets the decision_records
-- trigger below trust a matching row without re-validating the pair itself.
ALTER TABLE public.card_transitions
    DROP CONSTRAINT IF EXISTS card_transitions_pair_check;
ALTER TABLE public.card_transitions
    ADD CONSTRAINT card_transitions_pair_check
    CHECK (
        (card_kind, from_status, to_status) IN (
            ('decision', 'candidate', 'reviewed'),
            ('decision', 'candidate', 'rejected'),
            ('decision', 'reviewed', 'canonical'),
            ('decision', 'reviewed', 'rejected'),
            ('decision', 'canonical', 'needs_review'),
            ('decision', 'needs_review', 'canonical'),
            ('decision', 'needs_review', 'superseded'),
            ('decision', 'canonical', 'superseded'),
            ('calc_snapshot', 'candidate', 'reviewed'),
            ('calc_snapshot', 'candidate', 'rejected'),
            ('calc_snapshot', 'reviewed', 'canonical'),
            ('calc_snapshot', 'reviewed', 'rejected'),
            ('calc_snapshot', 'canonical', 'needs_review'),
            ('calc_snapshot', 'needs_review', 'canonical'),
            ('calc_snapshot', 'needs_review', 'superseded'),
            ('calc_snapshot', 'canonical', 'superseded')
        )
    );

-- Belt-and-braces DB enforcement of the note-required subset of the machine
-- (rejected from either state; both directions of needs_review<->canonical
-- -- wait, only needs_review->canonical requires one per the spec, not
-- canonical->needs_review's own "reason required" wording, which this
-- treats as the same field). card_gate.py (Phase 2) is the real authority;
-- this is the same "app-layer courtesy, DB CHECK is what actually can't be
-- bypassed" convention already established throughout this codebase.
ALTER TABLE public.card_transitions
    DROP CONSTRAINT IF EXISTS card_transitions_note_required_check;
ALTER TABLE public.card_transitions
    ADD CONSTRAINT card_transitions_note_required_check
    CHECK (
        (note IS NOT NULL AND btrim(note) <> '')
        OR NOT (
            to_status = 'rejected'
            OR (from_status = 'needs_review' AND to_status = 'canonical')
            OR (from_status = 'canonical' AND to_status = 'needs_review')
        )
    );

CREATE INDEX IF NOT EXISTS card_transitions_tenant_idx ON public.card_transitions (tenant_id);
CREATE INDEX IF NOT EXISTS card_transitions_card_idx ON public.card_transitions (card_kind, card_id);

-- Append-only -- same structural pattern as decision_record_anchors_append_only.
CREATE OR REPLACE FUNCTION public.reject_card_transitions_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'card_transitions is append-only -- UPDATE and DELETE are never permitted (id=%). '
        'The transition history is a permanent audit trail.', OLD.id;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS card_transitions_append_only ON public.card_transitions;
CREATE TRIGGER card_transitions_append_only
    BEFORE UPDATE OR DELETE ON public.card_transitions
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_card_transitions_mutation();

-- ── 3. DB backstop: decision_records.status cannot change without a
--       matching card_transitions row inserted in the SAME statement's
--       transaction (proven via the SET LOCAL session variable, not a bare
--       EXISTS -- see header note) ─────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.enforce_decision_record_status_transition()
RETURNS trigger AS $$
DECLARE
    pending_id uuid;
    matched boolean;
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        pending_id := NULLIF(current_setting('app.pending_transition_id', true), '')::uuid;
        IF pending_id IS NULL THEN
            RAISE EXCEPTION
                'decision_records.status cannot change from % to % (id=%) without an '
                'accompanying card_transitions row -- use card_gate.transition(), never a '
                'direct UPDATE.', OLD.status, NEW.status, NEW.id;
        END IF;

        SELECT EXISTS (
            SELECT 1 FROM public.card_transitions
             WHERE id = pending_id
               AND card_kind = 'decision'
               AND card_id = NEW.id
               AND from_status = OLD.status
               AND to_status = NEW.status
        ) INTO matched;

        IF NOT matched THEN
            RAISE EXCEPTION
                'decision_records.status change from % to % (id=%) has no matching '
                'card_transitions row for app.pending_transition_id=%.',
                OLD.status, NEW.status, NEW.id, pending_id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decision_records_status_transition_guard ON public.decision_records;
CREATE TRIGGER decision_records_status_transition_guard
    BEFORE UPDATE ON public.decision_records
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_decision_record_status_transition();

-- ── 4. Capabilities on tenant membership ──────────────────────────────────
-- Additive booleans on app_users, confirmed at Phase 0 as the recommended
-- model -- assignable by tenant admins (role='admin'), no admin portal to
-- hang this off yet (Phase 4 builds a minimal, first-of-its-kind settings
-- panel).

ALTER TABLE public.app_users
    ADD COLUMN IF NOT EXISTS can_review boolean NOT NULL DEFAULT false;
ALTER TABLE public.app_users
    ADD COLUMN IF NOT EXISTS can_approve boolean NOT NULL DEFAULT false;

-- ── RLS ──────────────────────────────────────────────────────────────────
-- Same defense-in-depth posture as every other real-policy table this
-- session -- FastAPI's service-role connection bypasses RLS entirely; the
-- live enforcement is card_gate.py's own logic plus the DB triggers above,
-- which apply regardless of RLS/connection role.

ALTER TABLE public.card_transitions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS card_transitions_tenant_select ON public.card_transitions;
CREATE POLICY card_transitions_tenant_select
    ON public.card_transitions
    FOR SELECT
    USING (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
    );

-- INSERT: tenant match, and either a real actor inserting their own row, or
-- a system-actor row (no real session ever produces one of those in
-- practice -- system transitions come from a service-role-driven process,
-- not an authenticated browser session -- but the policy is written to be
-- correct regardless).
DROP POLICY IF EXISTS card_transitions_tenant_insert ON public.card_transitions;
CREATE POLICY card_transitions_tenant_insert
    ON public.card_transitions
    FOR INSERT
    WITH CHECK (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND (actor_id = auth.uid() OR actor_kind = 'system')
    );
