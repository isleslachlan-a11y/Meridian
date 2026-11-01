-- Version-aware decay -- flag firm decisions when the standard changes.
-- Phase 1: schema. Idempotent: safe to re-run.
--
-- ── Naming correction from the originating prompt ───────────────────────────
-- The prompt's own Phase 1 spec says "decision_anchors.carried_forward" --
-- the real table (0018_decision_records.sql) is public.decision_record_anchors,
-- never decision_anchors (that name doesn't exist anywhere in this schema).
-- Used the real name throughout; flagged here rather than silently
-- substituted without comment.
--
-- ── Why old/new are real FKs to corpus_documents, not free-text document_key
--    strings ─────────────────────────────────────────────────────────────────
-- decision_record_anchors already established corpus_document_id as a real
-- per-tenant FK (0018's own header: "a deliberate improvement over
-- document_submissions.corpus_document_id's pre-registry, no-FK convention,
-- made possible because the registry now exists"). This migration follows
-- that same improvement, not document_submissions' older free-text
-- convention -- there is no reason to regress to a weaker guarantee now that
-- both tables being joined already have a real registry row each.
--
-- ── Idempotency is a PARTIAL unique index, not a per-run uniqueness
--    constraint -- reusing the exact technique corpus_documents_one_current_
--    edition already established ─────────────────────────────────────────────
-- "Re-running for the same (old, new) pair produces no duplicate anchors,
-- transitions or findings" (Phase 2's own requirement) does NOT mean only one
-- decay_runs row may ever exist for a given (tenant, old, new) triple -- a
-- FAILED run must be retryable (the prompt's own "failed run applies
-- nothing" presupposes a next attempt), so a blunt UNIQUE constraint across
-- every status would block exactly the retry this feature needs. What must
-- never happen twice is a SUCCEEDED run for the same triple -- expressed here
-- as a partial unique index, WHERE status = 'succeeded', the identical
-- pattern corpus_documents_one_current_edition (0015_corpus_documents.sql)
-- already uses for "at most one, not globally unique". Phase 2's own
-- application logic is still what checks "has this pair already succeeded"
-- before doing any work; this index is the structural backstop underneath
-- that check, not a replacement for it.
--
-- ── decay_findings is append-only, decay_runs is not -- and decay_runs
--    becomes permanent anyway, once it has any findings, made EXPLICIT
--    rather than left emergent ───────────────────────────────────────────────
-- decay_findings.decay_run_id is ON DELETE RESTRICT, not CASCADE, for the
-- exact reason decision_record_anchors' own FK to decision_records is
-- RESTRICT not CASCADE (0018's header): a CASCADE here would never actually
-- complete once a run has any findings, because the findings' own append-only
-- trigger rejects the cascaded DELETE -- declaring CASCADE would be a
-- misleading schema comment describing a path that always aborts. Given that,
-- a decay_runs row with findings is ALREADY permanent as an emergent property
-- of the RESTRICT FK + the child's append-only trigger -- 0018's own header
-- explicitly warns against leaving a real permanence property emergent-only
-- ("Undeletability is explicit, not an emergent side-effect of a CASCADE that
-- can never fire"). Following that precedent exactly: decay_runs gets its own
-- explicit BEFORE DELETE trigger stating the real rule plainly (a permanent
-- audit trail of what was checked and why), rather than relying on callers to
-- infer permanence from the RESTRICT FK alone. A decay_runs row with ZERO
-- findings (e.g. a run that checked decisions and found everything
-- unchanged, or a run that failed before producing any finding) is NOT
-- specially exempted by this trigger -- see the trigger's own comment for why
-- that's a deliberate, not accidental, choice.
--
-- ── decay_runs.status is plain job-state, NOT a card_gate-governed status
--    machine -- do not confuse the two ───────────────────────────────────────
-- decision_records.status (candidate/reviewed/canonical/needs_review/
-- superseded/rejected) is governed exclusively by card_gate.transition() --
-- see CLAUDE.md's "Promotion Gate" section and its own Hard Constraint
-- ("card_gate.py is the sole authority for status transitions on any
-- tenant-knowledge card table"). decay_runs.status (running/succeeded/failed)
-- is ordinary internal job bookkeeping for THIS table only, updated directly
-- by the decay job itself (Phase 2) via a plain UPDATE -- it has nothing to do
-- with card_gate, is not a card_kind, and must never be added to
-- card_gate.py's _CARD_KIND_TABLE_MAP. The only card_gate-governed transition
-- this feature ever performs is decision_records' own canonical -> needs_review
-- edge, via a normal transition() call with actor_kind='system' -- the exact
-- edge card_gate.py's own _STATUS_MACHINE entry was pre-built for (see that
-- rule's own allow_system_actor=True / note_required=True and its docstring).
--
-- ── old_anchor_id: one field beyond the prompt's own literal decay_findings
--    field list, added deliberately ────────────────────────────────────────
-- The prompt lists decay_findings as {id, decay_run_id, decision_id,
-- clause_ref, old_text, new_text, outcome}. A decision could in principle
-- carry more than one anchor whose clause_ref happens to collide under the
-- same old document (not prevented structurally, just unlikely) -- without a
-- direct pointer to the specific OLD anchor row a finding is about, Phase 2's
-- "carry forward" step (insert a new anchor row FOR THE SAME anchor
-- position) would have to re-derive which anchor a finding came from by
-- re-matching decision_id + clause_ref, which is exactly the kind of
-- re-derivation this codebase avoids elsewhere (see decision_record_anchors'
-- own standard_version being a snapshot rather than a live join-through).
-- old_anchor_id makes that link exact and unambiguous. Flagged here as an
-- addition, not silently introduced as if the prompt asked for it verbatim.
--
-- DOWN (to undo this migration):
--   ALTER TABLE public.decision_record_anchors DROP COLUMN IF EXISTS carried_forward;
--   DROP TABLE IF EXISTS public.decay_findings;
--   DROP TABLE IF EXISTS public.decay_runs;
--   DROP FUNCTION IF EXISTS public.reject_decay_finding_mutation();
--   DROP FUNCTION IF EXISTS public.reject_decay_run_delete();

-- ── decision_record_anchors.carried_forward ──────────────────────────────

ALTER TABLE public.decision_record_anchors
    ADD COLUMN IF NOT EXISTS carried_forward boolean NOT NULL DEFAULT false;
-- Additive, constant-default ADD COLUMN -- a metadata-only change, not a
-- per-row UPDATE, so decision_record_anchors_append_only (0018) is not
-- touched by adding this column to existing rows. Set to true only on a
-- brand-new anchor row INSERTed by the decay job to represent "this decision
-- also holds against the new edition, unchanged" -- never set via UPDATE on
-- an existing anchor, which the append-only trigger would reject regardless.

-- ── public.decay_runs ─────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.decay_runs (
    id                      uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               uuid        NOT NULL REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    old_corpus_document_id  uuid        NOT NULL REFERENCES public.corpus_documents(id),
    new_corpus_document_id  uuid        NOT NULL REFERENCES public.corpus_documents(id),
    started_at              timestamptz NOT NULL DEFAULT now(),
    finished_at             timestamptz NULL,
    decisions_checked       integer     NOT NULL DEFAULT 0,
    unchanged               integer     NOT NULL DEFAULT 0,
    flagged                 integer     NOT NULL DEFAULT 0,
    status                  text        NOT NULL DEFAULT 'running',
    error                   text        NULL
);

ALTER TABLE public.decay_runs
    DROP CONSTRAINT IF EXISTS decay_runs_status_check;
ALTER TABLE public.decay_runs
    ADD CONSTRAINT decay_runs_status_check
    CHECK (status IN ('running', 'succeeded', 'failed'));

-- error present iff status = 'failed' -- same "constrain the impossible
-- combination" pattern as document_submissions_rejection_reason_required.
ALTER TABLE public.decay_runs
    DROP CONSTRAINT IF EXISTS decay_runs_error_requires_failed;
ALTER TABLE public.decay_runs
    ADD CONSTRAINT decay_runs_error_requires_failed
    CHECK ((status = 'failed') = (error IS NOT NULL));

CREATE INDEX IF NOT EXISTS decay_runs_tenant_idx ON public.decay_runs (tenant_id);

-- At most one SUCCEEDED run per (tenant, old edition, new edition) triple,
-- ever -- see this migration's own header for why this is a partial index,
-- not a plain UNIQUE constraint (a failed run must remain retryable).
CREATE UNIQUE INDEX IF NOT EXISTS decay_runs_one_succeeded_per_pair
    ON public.decay_runs (tenant_id, old_corpus_document_id, new_corpus_document_id)
    WHERE status = 'succeeded';

-- ── public.decay_findings ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.decay_findings (
    id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    decay_run_id   uuid        NOT NULL REFERENCES public.decay_runs(id) ON DELETE RESTRICT,
    decision_id    uuid        NOT NULL REFERENCES public.decision_records(id) ON DELETE RESTRICT,
    -- The specific OLD anchor row this finding is about -- see this
    -- migration's own header for why this is included beyond the prompt's
    -- literal field list.
    old_anchor_id  uuid        NOT NULL REFERENCES public.decision_record_anchors(id) ON DELETE RESTRICT,
    clause_ref     text        NOT NULL,
    old_text       text        NOT NULL,
    -- NULL exactly when outcome = 'missing' (the clause no longer exists in
    -- the new edition) -- enforced below, not left to convention.
    new_text       text        NULL,
    outcome        text        NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.decay_findings
    DROP CONSTRAINT IF EXISTS decay_findings_outcome_check;
ALTER TABLE public.decay_findings
    ADD CONSTRAINT decay_findings_outcome_check
    CHECK (outcome IN ('unchanged', 'changed', 'missing'));

ALTER TABLE public.decay_findings
    DROP CONSTRAINT IF EXISTS decay_findings_new_text_null_iff_missing;
ALTER TABLE public.decay_findings
    ADD CONSTRAINT decay_findings_new_text_null_iff_missing
    CHECK ((outcome = 'missing') = (new_text IS NULL));

CREATE INDEX IF NOT EXISTS decay_findings_run_idx ON public.decay_findings (decay_run_id);
CREATE INDEX IF NOT EXISTS decay_findings_decision_idx ON public.decay_findings (decision_id);

-- ── Trigger: decay_findings is append-only ───────────────────────────────
-- Same structural pattern as decision_record_anchors_append_only (0018) --
-- a finding is a historical record of what a specific run observed; a
-- correction is a new run (and hence new findings), never an edit to an
-- existing one.

CREATE OR REPLACE FUNCTION public.reject_decay_finding_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'decay_findings is append-only -- UPDATE and DELETE are never permitted (id=%). '
        'A correction is a new decay_run (and its own new findings), never an edit to an '
        'existing finding.', OLD.id;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decay_findings_append_only ON public.decay_findings;
CREATE TRIGGER decay_findings_append_only
    BEFORE UPDATE OR DELETE ON public.decay_findings
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_decay_finding_mutation();

-- ── Trigger: decay_runs are permanent -- explicit, not emergent ─────────────
-- See this migration's own header for why: RESTRICT + the findings' own
-- append-only trigger already make a run-with-findings undeletable in
-- practice; this makes that rule explicit and applies it uniformly
-- (including a zero-finding run) rather than leaving it to be discovered via
-- a FK-cascade failure with the wrong trigger's error message attached.

CREATE OR REPLACE FUNCTION public.reject_decay_run_delete()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'decay_runs are permanent -- they are the audit trail of what was checked and why '
        '(id=%). Nothing in this codebase deletes them.', OLD.id;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decay_runs_undeletable ON public.decay_runs;
CREATE TRIGGER decay_runs_undeletable
    BEFORE DELETE ON public.decay_runs
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_decay_run_delete();

-- ── RLS ───────────────────────────────────────────────────────────────────
-- Same caveat as every other table in this codebase: FastAPI's service-role
-- connection (db.py) bypasses RLS entirely -- these are real, DB-enforced
-- policies, but defense-in-depth against a future direct-Postgres-as-
-- authenticated-user path, not what actually gates today's requests.
--
-- SELECT-only, deliberately -- neither table has a legitimate user-initiated
-- write path (decay runs/findings are server-generated only, written by the
-- decay job via the service-role connection). RLS enabled with no INSERT/
-- UPDATE/DELETE policy denies those operations by default for any
-- authenticated-session connection -- correct here, not an omission.

ALTER TABLE public.decay_runs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS decay_runs_tenant_select ON public.decay_runs;
CREATE POLICY decay_runs_tenant_select
    ON public.decay_runs
    FOR SELECT
    USING (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
    );

ALTER TABLE public.decay_findings ENABLE ROW LEVEL SECURITY;

-- decay_findings has no tenant_id of its own -- scoped via decay_run_id, the
-- same pattern calc_steps/messages already use via their own parent row
-- (see CLAUDE.md's "Calculation Chain" / "Conversation Persistence"
-- sections for the precedent).
DROP POLICY IF EXISTS decay_findings_tenant_select ON public.decay_findings;
CREATE POLICY decay_findings_tenant_select
    ON public.decay_findings
    FOR SELECT
    USING (
        decay_run_id IN (
            SELECT dr.id FROM public.decay_runs dr
            WHERE dr.tenant_id IN (
                SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()
            )
        )
    );
