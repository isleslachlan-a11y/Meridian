-- Review capture -- reviewer persistence on calc chains as the primary
-- decision capture path. Phase 1: schema. Idempotent: safe to re-run.
--
-- ── "Snapshot" = a specific, finalized calc_chains.id -- confirmed at Phase 0,
--    not a distinct table ────────────────────────────────────────────────────
-- No public.calc_snapshot table exists anywhere in this codebase (confirmed
-- via full read of 0006_calc_chains.sql). "Snapshot" is informal language for
-- "a finalized (immutable, fork-on-write) calc_chains row" -- already
-- load-bearing elsewhere: decision_records.source_kind's existing
-- 'calc_snapshot' value documents source_ref = calc_chains.id directly
-- (0018_decision_records.sql). calc_reviews.snapshot_id therefore FKs
-- straight to calc_chains(id), enforced (via trigger, not a plain CHECK --
-- see below) to only ever reference a FINALIZED chain: reviewing a draft is
-- meaningless, since any further edit to a draft silently forks a new chain
-- id (_fork_if_finalized() only fires on an already-finalized chain, but a
-- draft chain's own steps can still be freely added/edited in place -- a
-- review pinned to a draft's id would have no stable content guarantee at
-- all). The fork-on-write mechanism is what makes a finalized chain id a
-- genuine "snapshot" in the sense this feature needs: CLAUDE.md's
-- "Calculation Chain" section documents this proven live -- a finalized
-- chain's own step ids stay byte-identical forever; further edits always
-- land on a NEW chain id, never mutate the reviewed one.
--
-- ── step_ref is optional, not a second required column ──────────────────────
-- Per the prompt's own spec: a review may be chain-level (step_ref NULL,
-- an overall verdict) or step-level (step_ref set, a per-step comment) --
-- matches the granularity ChainReviewSheet.tsx already renders at (every
-- step individually, plus the chain as a whole). A trigger (not a plain
-- CHECK -- see below) verifies a non-null step_ref actually belongs to
-- snapshot_id's own chain, since calc_steps.chain_id is a separate column a
-- CHECK on calc_reviews alone cannot see.
--
-- ── Why validation is a BEFORE INSERT trigger, not a CHECK ───────────────────
-- Both "snapshot_id's chain is finalized" and "step_ref belongs to
-- snapshot_id" require reading calc_chains/calc_steps -- a cross-table
-- lookup a plain CHECK constraint structurally cannot express (Postgres
-- CHECKs may only reference the row being written). Same reasoning
-- decision_records' own admissibility trigger already established in this
-- codebase, just as a plain (non-deferred) BEFORE INSERT trigger here --
-- there is no order-dependency to defer past, unlike that feature's
-- insert-decision-then-insert-anchors flow.
--
-- ── verdict/comment shape ────────────────────────────────────────────────────
-- verdict IN ('accept', 'request_changes', 'comment'), comment required
-- unless verdict='accept' -- a plain, mundane pair-shape CHECK; both columns
-- live on the same row, so this one genuinely can be a CHECK, unlike the
-- two cross-table rules above.
--
-- ── promoted_decision_id: set once, never changed, never promotable without
--    a real comment ───────────────────────────────────────────────────────────
-- "Trigger rejects changing it after it's set" per the prompt's own spec --
-- folded into the same append-only trigger below (calc_reviews rows are
-- append-only in every other respect too; promoted_decision_id is the ONE
-- column ever permitted to move, and only NULL -> a real value, once). A
-- same-row CHECK additionally forbids promoting a review with no comment
-- (an 'accept' with comment=NULL) -- "this is a firm position" (Phase 3's
-- own UI framing) presupposes there is a position stated in text to promote.
--
-- ── Undeletability and append-only, matching this codebase's established
--    permanent-record pattern (decision_records/decision_record_anchors/
--    card_transitions) ──────────────────────────────────────────────────────
-- A review verdict is exactly the kind of accountable, permanent record
-- this codebase never allows editing or deleting after the fact -- same
-- reasoning, same trigger shape (one combined BEFORE UPDATE OR DELETE
-- function, since the one legitimate UPDATE -- setting promoted_decision_id
-- -- needs its own carve-out inside the function rather than a second,
-- separately-named trigger).
--
-- ── FK actions: RESTRICT into every permanent table, matching
--    decision_record_anchors' own reasoning exactly ──────────────────────────
-- snapshot_id/step_ref/promoted_decision_id are all ON DELETE RESTRICT, not
-- CASCADE or SET NULL: calc_chains/calc_steps rows are never deleted by any
-- code path in this codebase (no DELETE route exists for either), and
-- decision_records rows are structurally undeletable (their own BEFORE
-- DELETE trigger). A CASCADE here would therefore never actually complete in
-- practice; RESTRICT is the correct, honest declaration, same as
-- decision_record_anchors' own FK to decision_records.
--
-- DOWN (to undo this migration):
--   DROP TABLE IF EXISTS public.calc_reviews;
--   DROP FUNCTION IF EXISTS public.validate_calc_review_insert();
--   DROP FUNCTION IF EXISTS public.reject_calc_review_mutation();

-- ── public.calc_reviews ───────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.calc_reviews (
    id                    uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             uuid        NOT NULL
                                       REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    -- "Snapshot" = a specific, finalized calc_chains.id -- see header note.
    -- Enforced-finalized by trigger below, not expressible as a plain CHECK.
    snapshot_id           uuid        NOT NULL
                                       REFERENCES public.calc_chains(id) ON DELETE RESTRICT,
    -- Optional: NULL = a chain-level (overall) review; set = a per-step
    -- comment. Must belong to snapshot_id's own chain -- trigger-enforced.
    step_ref              uuid        NULL
                                       REFERENCES public.calc_steps(id) ON DELETE RESTRICT,
    -- Always populated by the API at insert -- nullable at the schema level
    -- only so a later account deletion can't cascade-delete a real,
    -- permanent review record, same reasoning as decision_records.author_id.
    reviewer_id           uuid        NULL REFERENCES auth.users(id) ON DELETE SET NULL,
    verdict               text        NOT NULL,
    comment                text        NULL,
    -- Set once, by POST /calc-reviews/{id}/promote -- never changed again.
    -- No FK cycle risk: decision_records has no column referencing back to
    -- calc_reviews.
    promoted_decision_id  uuid        NULL
                                       REFERENCES public.decision_records(id) ON DELETE RESTRICT,
    created_at            timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.calc_reviews
    DROP CONSTRAINT IF EXISTS calc_reviews_verdict_check;
ALTER TABLE public.calc_reviews
    ADD CONSTRAINT calc_reviews_verdict_check
    CHECK (verdict IN ('accept', 'request_changes', 'comment'));

ALTER TABLE public.calc_reviews
    DROP CONSTRAINT IF EXISTS calc_reviews_comment_required_unless_accept;
ALTER TABLE public.calc_reviews
    ADD CONSTRAINT calc_reviews_comment_required_unless_accept
    CHECK (verdict = 'accept' OR (comment IS NOT NULL AND btrim(comment) <> ''));

-- "This is a firm position" presupposes a real position stated in text --
-- an accept (which may carry no comment at all) can never be promoted.
ALTER TABLE public.calc_reviews
    DROP CONSTRAINT IF EXISTS calc_reviews_promotion_requires_comment;
ALTER TABLE public.calc_reviews
    ADD CONSTRAINT calc_reviews_promotion_requires_comment
    CHECK (promoted_decision_id IS NULL OR comment IS NOT NULL);

CREATE INDEX IF NOT EXISTS calc_reviews_tenant_idx   ON public.calc_reviews (tenant_id);
CREATE INDEX IF NOT EXISTS calc_reviews_snapshot_idx ON public.calc_reviews (snapshot_id);

-- ── Trigger: snapshot must be finalized; step_ref must belong to it ─────────

CREATE OR REPLACE FUNCTION public.validate_calc_review_insert()
RETURNS trigger AS $$
DECLARE
    chain_status   text;
    step_chain_id  uuid;
BEGIN
    SELECT status INTO chain_status FROM public.calc_chains WHERE id = NEW.snapshot_id;
    IF chain_status IS NULL THEN
        RAISE EXCEPTION
            'calc_reviews.snapshot_id=% does not reference an existing calc_chains row.',
            NEW.snapshot_id;
    END IF;
    IF chain_status <> 'finalized' THEN
        RAISE EXCEPTION
            'calc_reviews can only be created against a FINALIZED calc_chains row '
            '(snapshot_id=%, status=%). Reviewing a draft chain is meaningless -- its '
            'content can still change in place.', NEW.snapshot_id, chain_status;
    END IF;

    IF NEW.step_ref IS NOT NULL THEN
        SELECT chain_id INTO step_chain_id FROM public.calc_steps WHERE id = NEW.step_ref;
        IF step_chain_id IS NULL THEN
            RAISE EXCEPTION
                'calc_reviews.step_ref=% does not reference an existing calc_steps row.',
                NEW.step_ref;
        END IF;
        IF step_chain_id <> NEW.snapshot_id THEN
            RAISE EXCEPTION
                'calc_reviews.step_ref=% belongs to chain %, not snapshot_id=%.',
                NEW.step_ref, step_chain_id, NEW.snapshot_id;
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS calc_reviews_validate_insert ON public.calc_reviews;
CREATE TRIGGER calc_reviews_validate_insert
    BEFORE INSERT ON public.calc_reviews
    FOR EACH ROW
    EXECUTE FUNCTION public.validate_calc_review_insert();

-- ── Trigger: append-only, except promoted_decision_id may be set exactly once ──

CREATE OR REPLACE FUNCTION public.reject_calc_review_mutation()
RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION
            'calc_reviews rows are permanent and can never be deleted (id=%).', OLD.id;
    END IF;

    -- TG_OP = 'UPDATE' from here.
    IF OLD.promoted_decision_id IS NOT NULL
       AND NEW.promoted_decision_id IS DISTINCT FROM OLD.promoted_decision_id THEN
        RAISE EXCEPTION
            'calc_reviews.promoted_decision_id cannot be changed once set (id=%).', OLD.id;
    END IF;

    IF NEW.tenant_id            IS DISTINCT FROM OLD.tenant_id
       OR NEW.snapshot_id       IS DISTINCT FROM OLD.snapshot_id
       OR NEW.step_ref          IS DISTINCT FROM OLD.step_ref
       OR NEW.reviewer_id       IS DISTINCT FROM OLD.reviewer_id
       OR NEW.verdict           IS DISTINCT FROM OLD.verdict
       OR NEW.comment           IS DISTINCT FROM OLD.comment
       OR NEW.created_at        IS DISTINCT FROM OLD.created_at
    THEN
        RAISE EXCEPTION
            'calc_reviews rows are append-only (id=%) -- only promoted_decision_id may ever '
            'be set, once. A correction is a new review row, never an edit to this one.',
            OLD.id;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS calc_reviews_append_only ON public.calc_reviews;
CREATE TRIGGER calc_reviews_append_only
    BEFORE UPDATE OR DELETE ON public.calc_reviews
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_calc_review_mutation();

-- ── RLS ──────────────────────────────────────────────────────────────────
-- Same defense-in-depth posture as every other real-policy table this
-- session -- FastAPI's service-role connection bypasses RLS entirely; the
-- live enforcement is backend/app/calc_review_store.py's own SQL (Phase 2,
-- including the can_review capability check, which RLS does not encode --
-- same "business capability stays app-layer, RLS is tenant-scoping only"
-- convention card_transitions_tenant_insert already established) plus the
-- triggers above, which apply regardless of RLS/connection role.

ALTER TABLE public.calc_reviews ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS calc_reviews_tenant_select ON public.calc_reviews;
CREATE POLICY calc_reviews_tenant_select
    ON public.calc_reviews
    FOR SELECT
    USING (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
    );

DROP POLICY IF EXISTS calc_reviews_reviewer_insert ON public.calc_reviews;
CREATE POLICY calc_reviews_reviewer_insert
    ON public.calc_reviews
    FOR INSERT
    WITH CHECK (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND reviewer_id = auth.uid()
    );

-- No UPDATE/DELETE policy on this table at all -- the append-only trigger
-- above blocks DELETE unconditionally and constrains UPDATE to the single
-- promoted_decision_id carve-out, for every connection role including
-- service-role, so a policy for either would be unreachable dead weight --
-- same reasoning decision_record_anchors' own migration already gives for
-- its identical omission.
