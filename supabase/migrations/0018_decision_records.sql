-- Decision records — clause-anchored firm decisions. Phase 1: schema.
-- Idempotent: safe to re-run.
--
-- ── Naming, and why it is NOT `decisions`/`decision_anchors` ────────────────
-- `public.decisions` already exists (Firm Precedent Register, 0004_decisions.sql)
-- with a completely different column set, and its own POST /decisions route is
-- already live. That migration's own header already documents ONE prior
-- collision on this exact word ("the table is literally `decisions` per THIS
-- prompt's own spec, but this is UNRELATED to the existing project-scoped
-- decision-capture feature... to avoid colliding with the existing
-- decisions_store.py module name"). This feature would have collided with
-- THAT collision's own resolution — same table name, same bare route, same
-- reserved module names — on three axes at once. Confirmed with the user at
-- Phase 0: this feature is named `decision_records`/`decision_record_anchors`
-- throughout (tables, and later `decision_record_store.py`/
-- `routers/decision_records.py`/`/decision-records`), fully additive,
-- touching neither `public.decisions` nor `decisions.json`/`decisions_store.py`.
--
-- ── Anchor admissibility bar: page required, bbox optional ──────────────────
-- Confirmed with the user at Phase 0, deliberately diverging from this
-- prompt's own literal wording ("no-position and unresolved citations cannot
-- be anchors"): a resolved-but-no-bbox clause (rag.indexer.resolve_clause()
-- returns a dict with bbox=NULL — e.g. a table-only clause, the Eval Bbox
-- Coverage Guard's own B8 case, AS/NZS 3500.2:2021 Cl. 6.6.1) IS an admissible
-- anchor. This matches the calc_steps_normative_requires_binding precedent
-- already established in this codebase (0006_calc_chains.sql), which
-- deliberately excludes bbox from its own anti-laundering requirement for the
-- identical reason: a real, verified clause can legitimately have no bbox, and
-- a grease-arrestor sizing table is exactly the kind of clause a real firm
-- decision anchors to. Excluding table-only clauses would have been a quiet,
-- serious defect, not a safety margin. With bbox optional, "resolved" reduces
-- to "resolve_clause() found a match at all" — this is enforced in Phase 2's
-- anchor-resolution function, not here; this migration's own FK/CHECK shape
-- is unaffected by which of the two resolution states counts as admissible.
--
-- ── trust_tier here is a CONSTANT, not a derived value — and that is
--    deliberately different from the intake prompt's own rule, not an
--    inconsistency with it ───────────────────────────────────────────────────
-- prompt-document-intake-source-type.md's own rule is "never store a value
-- that could drift from source_type" — there, trust_tier is a FUNCTION of
-- another column (source_type) that genuinely varies row to row, so storing
-- it would risk drift. Here there is nothing for trust_tier to drift FROM —
-- every decision_records row is, by this table's own definition, always
-- firm-authored — so the column is a fixed CHECK-pinned constant, not a
-- cached derivation of anything else. It is kept (not omitted the way
-- document_submissions.trust_tier was) because it makes this table
-- self-describing for any future query that unions across firm-knowledge
-- tables (knowledge_cards, decision_records, ...) by trust_tier/source_origin
-- without needing to know which of those two axes is derived per-table and
-- which is constant. Do not "fix" this by removing the column.
--
-- ── Single-value CHECKs, not knowledge_cards' two-value enums ───────────────
-- knowledge_cards.trust_tier/source_origin (0011_knowledge_cards_trust_tier.sql)
-- are CHECK (... IN ('precedent','firm_precedent')) / CHECK (... IN
-- ('licensed_corpus','tenant_authored')) — two-value enums, because that
-- table's real value space includes a bare 'precedent' tier and
-- 'licensed_corpus' origin for future use. decision_records has no such need
-- (every row is always firm_precedent/tenant_authored by this table's own
-- definition), so both CHECKs here are single fixed values — the reportable
-- "divergence" from the reused pattern, confirmed with the user at Phase 0.
-- The anti-laundering CHECK shape and the tier-immutability trigger PATTERN
-- are reused verbatim in spirit; the trigger FUNCTION itself is new and
-- analogously named (the existing one is hardcoded to knowledge_cards in its
-- own RAISE message, not attachable generically to a second table).
--
-- ── status: single value now, named so the promotion-gate prompt can widen
--    it by name ────────────────────────────────────────────────────────────
-- CHECK (status = 'candidate'), named decision_records_status_candidate_only
-- explicitly (not a generated name) so prompt-promotion-gate.md can
-- `DROP CONSTRAINT decision_records_status_candidate_only` and add a wider
-- CHECK by name, without first having to look one up. The content-
-- immutability trigger below is built now, ahead of that prompt, exactly as
-- instructed — genuinely unreachable today (status can only ever be
-- 'candidate' under this migration's own CHECK), inert until that CHECK
-- widens.
--
-- ── superseded_by lives on the OLD row, forward-facing — matches this
--    codebase's two existing precedents exactly, not the prompt's own
--    original backward-pointing supersedes_id ─────────────────────────────
-- decisions.superseded_by (0004) and calc_chains.superseded_by (0006) both
-- point FROM the old row TO the row that replaces it. Confirmed with the
-- user at Phase 0 to match this exactly, reversing the prompt's own
-- supersedes_id (which would have pointed the other way): the promotion gate
-- already updates the old row's status on transition to superseded, so
-- writing superseded_by in that same transition costs nothing extra, and
-- content immutability (the real reason a backward pointer was originally
-- proposed) is already independently guarded by the trigger above, not by
-- this column's direction.
--
-- ── source_ref is conditionally required, not always-nullable ───────────────
-- CHECK (source_kind = 'manual' OR source_ref IS NOT NULL): provenance is
-- most of why source_kind exists at all — a chat_answer/review_comment/
-- calc_snapshot decision with no source_ref would silently lose the link
-- back to what it came from. source_ref has no FK (it is polymorphic:
-- messages.id for chat_answer, a future review-comment id, or
-- calc_chains.id for calc_snapshot — three different target tables depending
-- on source_kind, which cannot be expressed as a single FK).
--
-- ── Undeletability is explicit, not an emergent side-effect of a CASCADE
--    that can never fire ───────────────────────────────────────────────────
-- decision_records gets its OWN BEFORE DELETE trigger, raising a message that
-- names the actual rule ("decision records are permanent — supersede,
-- never delete"). decision_record_anchors' FK is ON DELETE RESTRICT, not
-- CASCADE — a CASCADE here would never actually complete once a decision has
-- any anchor (the anchors' own append-only trigger rejects the cascaded
-- DELETE), so declaring CASCADE would be a misleading schema comment written
-- in DDL: it implies a working cascade path that in practice always aborts
-- the transaction with the WRONG trigger's error message attached. With
-- decision_records' own BEFORE DELETE trigger in place, THAT trigger fires
-- first (before Postgres would ever consider the FK action) and raises the
-- correct, directly-attributed error — RESTRICT on the anchors' FK is then
-- correct-by-declaration defense-in-depth, not the live enforcement path.
--
-- ── Admissibility is a DEFERRED constraint trigger, not a plain CHECK ───────
-- "At least one anchor or a non-null project_id" is cross-table (a plain
-- CHECK on decision_records cannot see decision_record_anchors) and
-- order-dependent (Phase 2's POST creates the decision row, then its anchor
-- rows, in the same request/transaction — the decision row has zero anchors
-- at the instant it is inserted). A DEFERRABLE INITIALLY DEFERRED CONSTRAINT
-- TRIGGER, checked once at COMMIT time rather than per-statement, is the
-- correct mechanism for exactly this shape of invariant: both insert orders
-- work, and a decision whose SOLE admissibility basis is later erased (e.g.
-- project_id nulled by projects' own ON DELETE SET NULL, in the purely
-- theoretical case of a project row being deleted directly in Postgres —
-- there is no DELETE /projects/{id} route anywhere in this codebase and
-- never should be, per "Workspace Project Reconciliation") is also caught,
-- since the trigger re-fires on that UPDATE too. A plain CHECK could do
-- neither.
--
-- ── Tenant isolation for anchors depends on Phase 2 calling
--    resolve_document() BEFORE rag.indexer.resolve_clause() — restated here
--    because the schema alone cannot enforce it ─────────────────────────────
-- corpus_document_id is a real per-tenant FK (public.corpus_documents has one
-- row per (tenant_id, document_key)), but rag.indexer.resolve_clause()'s own
-- _custom_node_cache is process-global, not tenant-scoped (Phase 0 finding,
-- restated in CLAUDE.md's "Calculation Chain" section). Tenant isolation for
-- an anchor is real ONLY because Phase 2's anchor-resolution function must
-- call resolve_document(tenant_id, document_key=...) FIRST (which raises
-- UnknownDocumentError for a document the tenant's registry doesn't know
-- about) before ever calling resolve_clause() with the confirmed
-- document_key. This is an application-layer ordering requirement, not
-- something this migration's FK/CHECK shape can express — Phase 2 states it
-- as an explicit precondition in the function itself, and Phase 4 tests it
-- directly (a corpus_document_id belonging to a different tenant must be
-- rejected before resolve_clause() is ever reached).
--
-- DOWN (to undo this migration):
--   DROP TABLE IF EXISTS public.decision_record_anchors;
--   DROP TABLE IF EXISTS public.decision_records;
--   DROP FUNCTION IF EXISTS public.reject_decision_record_anchor_mutation();
--   DROP FUNCTION IF EXISTS public.enforce_decision_record_admissibility();
--   DROP FUNCTION IF EXISTS public.reject_decision_record_content_change_after_candidate();
--   DROP FUNCTION IF EXISTS public.reject_decision_record_trust_tier_change();
--   DROP FUNCTION IF EXISTS public.reject_decision_record_delete();

-- ── public.decision_records ──────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.decision_records (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id        uuid        NOT NULL REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    project_id       uuid        NULL REFERENCES public.projects(id) ON DELETE SET NULL,
    question         text        NOT NULL,
    decision         text        NOT NULL,
    rationale        text        NOT NULL,
    -- Always populated by the API at insert (never client-overridable) --
    -- nullable at the schema level only so a later account deletion can't
    -- cascade-delete a real firm decision, same reasoning as
    -- document_submissions.uploader_user_id.
    author_id        uuid        NULL REFERENCES auth.users(id) ON DELETE SET NULL,
    trust_tier       text        NOT NULL DEFAULT 'firm_precedent',
    source_origin    text        NOT NULL DEFAULT 'tenant_authored',
    status           text        NOT NULL DEFAULT 'candidate',
    source_kind      text        NOT NULL,
    -- Polymorphic -- messages.id (chat_answer) / a future review-comment id
    -- (review_comment) / calc_chains.id (calc_snapshot). No FK: the target
    -- table depends on source_kind, which a single FK cannot express.
    source_ref       uuid        NULL,
    drafted_by_model boolean     NOT NULL DEFAULT false,
    -- Forward-facing, matching decisions.superseded_by / calc_chains.superseded_by.
    superseded_by    uuid        NULL REFERENCES public.decision_records(id) ON DELETE SET NULL,
    created_at       timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_trust_tier_check;
ALTER TABLE public.decision_records
    ADD CONSTRAINT decision_records_trust_tier_check
    CHECK (trust_tier = 'firm_precedent');

ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_source_origin_check;
ALTER TABLE public.decision_records
    ADD CONSTRAINT decision_records_source_origin_check
    CHECK (source_origin = 'tenant_authored');

-- Anti-laundering, reusing the knowledge_cards CHECK shape verbatim -- already
-- true by construction given the two single-value CHECKs above (source_origin
-- can never be anything but 'tenant_authored'), kept explicit as
-- defense-in-depth against a future widening of either CHECK in isolation,
-- same reasoning knowledge_cards' own migration gives for its identical
-- redundancy.
ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_firm_precedent_requires_tenant_authored;
ALTER TABLE public.decision_records
    ADD CONSTRAINT decision_records_firm_precedent_requires_tenant_authored
    CHECK (NOT (trust_tier = 'firm_precedent' AND source_origin <> 'tenant_authored'));

-- Named explicitly so prompt-promotion-gate.md can DROP/ADD it by name.
ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_status_candidate_only;
ALTER TABLE public.decision_records
    ADD CONSTRAINT decision_records_status_candidate_only
    CHECK (status = 'candidate');

ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_source_kind_check;
ALTER TABLE public.decision_records
    ADD CONSTRAINT decision_records_source_kind_check
    CHECK (source_kind IN ('manual', 'chat_answer', 'review_comment', 'calc_snapshot'));

-- Provenance is most of why source_kind exists -- a non-manual decision with
-- no source_ref would silently lose the link back to what it came from.
ALTER TABLE public.decision_records
    DROP CONSTRAINT IF EXISTS decision_records_source_ref_required_unless_manual;
ALTER TABLE public.decision_records
    ADD CONSTRAINT decision_records_source_ref_required_unless_manual
    CHECK (source_kind = 'manual' OR source_ref IS NOT NULL);

CREATE INDEX IF NOT EXISTS decision_records_tenant_idx ON public.decision_records (tenant_id);
CREATE INDEX IF NOT EXISTS decision_records_project_idx ON public.decision_records (project_id);

-- ── public.decision_record_anchors ───────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.decision_record_anchors (
    id                  uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    decision_id         uuid        NOT NULL REFERENCES public.decision_records(id) ON DELETE RESTRICT,
    corpus_document_id  uuid        NOT NULL REFERENCES public.corpus_documents(id),
    clause_ref          text        NOT NULL,
    -- Snapshot of corpus_documents.edition AT ANCHORING TIME, not a live
    -- join-through -- this is what makes future version-aware decay possible:
    -- an anchor keeps showing which edition it was made against even after a
    -- newer edition later becomes is_current.
    standard_version    text        NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS decision_record_anchors_decision_idx
    ON public.decision_record_anchors (decision_id);
CREATE INDEX IF NOT EXISTS decision_record_anchors_document_idx
    ON public.decision_record_anchors (corpus_document_id);
-- Supports GET /decision-records?clause=&document= (Phase 2).
CREATE INDEX IF NOT EXISTS decision_record_anchors_clause_idx
    ON public.decision_record_anchors (corpus_document_id, clause_ref);

-- ── Trigger: decision_records content immutable once status != 'candidate' ──
-- Genuinely unreachable today (status can only ever be 'candidate' under the
-- CHECK above) -- built now, ahead of the promotion gate, per the prompt's
-- own explicit instruction.

CREATE OR REPLACE FUNCTION public.reject_decision_record_content_change_after_candidate()
RETURNS trigger AS $$
BEGIN
    IF OLD.status <> 'candidate' AND (
        NEW.question IS DISTINCT FROM OLD.question OR
        NEW.decision IS DISTINCT FROM OLD.decision OR
        NEW.rationale IS DISTINCT FROM OLD.rationale
    ) THEN
        RAISE EXCEPTION
            'decision_records.question/decision/rationale are immutable once status is no '
            'longer candidate (id=%). Create a new decision_record with superseded_by set '
            'on this row instead of editing it in place.', OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decision_records_content_immutable_after_candidate ON public.decision_records;
CREATE TRIGGER decision_records_content_immutable_after_candidate
    BEFORE UPDATE ON public.decision_records
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_decision_record_content_change_after_candidate();

-- ── Trigger: trust_tier/source_origin immutable after insert ────────────────
-- New, analogously-named function -- knowledge_cards_trust_tier_immutable's
-- own function is hardcoded to that table in its RAISE message, not
-- attachable generically to a second table.

CREATE OR REPLACE FUNCTION public.reject_decision_record_trust_tier_change()
RETURNS trigger AS $$
BEGIN
    IF NEW.trust_tier IS DISTINCT FROM OLD.trust_tier
       OR NEW.source_origin IS DISTINCT FROM OLD.source_origin THEN
        RAISE EXCEPTION
            'decision_records.trust_tier/source_origin are immutable after insert (id=%).', OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decision_records_trust_tier_immutable ON public.decision_records;
CREATE TRIGGER decision_records_trust_tier_immutable
    BEFORE UPDATE ON public.decision_records
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_decision_record_trust_tier_change();

-- ── Trigger: decision_records are permanent -- explicit, not emergent ───────

CREATE OR REPLACE FUNCTION public.reject_decision_record_delete()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'decision_records are permanent and can never be deleted (id=%). Supersede it '
        'instead: create a new decision_record and set THIS row''s superseded_by to point '
        'to it (see public.decisions.superseded_by / public.calc_chains.superseded_by for '
        'the same pattern elsewhere in this codebase).', OLD.id;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decision_records_undeletable ON public.decision_records;
CREATE TRIGGER decision_records_undeletable
    BEFORE DELETE ON public.decision_records
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_decision_record_delete();

-- ── Trigger: decision_record_anchors is append-only ──────────────────────────

CREATE OR REPLACE FUNCTION public.reject_decision_record_anchor_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'decision_record_anchors is append-only -- UPDATE and DELETE are never permitted '
        '(id=%). A correction is a new decision_record (with superseded_by set on the row '
        'it replaces) carrying its own new anchors, never an edit to an existing anchor.',
        OLD.id;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decision_record_anchors_append_only ON public.decision_record_anchors;
CREATE TRIGGER decision_record_anchors_append_only
    BEFORE UPDATE OR DELETE ON public.decision_record_anchors
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_decision_record_anchor_mutation();

-- ── Constraint trigger: admissibility (at least one anchor OR a project_id),
--    deferred to commit so insert-then-anchor (Phase 2's real insert order)
--    works, and so a later erosion of the sole basis is also caught ─────────

CREATE OR REPLACE FUNCTION public.enforce_decision_record_admissibility()
RETURNS trigger AS $$
BEGIN
    IF NEW.project_id IS NULL AND NOT EXISTS (
        SELECT 1 FROM public.decision_record_anchors WHERE decision_id = NEW.id
    ) THEN
        RAISE EXCEPTION
            'decision_records.id=% has neither a project_id nor any clause anchor -- a '
            'decision record must be admissible via at least one of the two.', NEW.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS decision_records_admissibility ON public.decision_records;
CREATE CONSTRAINT TRIGGER decision_records_admissibility
    AFTER INSERT OR UPDATE ON public.decision_records
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_decision_record_admissibility();

-- ── RLS ──────────────────────────────────────────────────────────────────
-- Same defense-in-depth posture as every other real-policy table added this
-- session -- FastAPI's service-role connection bypasses RLS entirely; the
-- live enforcement is backend/app/decision_record_store.py's own SQL (Phase
-- 2) plus the triggers above, which apply regardless of RLS/connection role.

ALTER TABLE public.decision_records ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS decision_records_tenant_select ON public.decision_records;
CREATE POLICY decision_records_tenant_select
    ON public.decision_records
    FOR SELECT
    USING (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
    );

DROP POLICY IF EXISTS decision_records_author_insert ON public.decision_records;
CREATE POLICY decision_records_author_insert
    ON public.decision_records
    FOR INSERT
    WITH CHECK (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND author_id = auth.uid()
    );

-- "Candidate edits allowed only by the author while candidate" -- a
-- non-candidate row gets no UPDATE policy match at all (status = 'candidate'
-- in USING), same "no separate read-only flag, just no matching policy"
-- pattern conversations_owner_update already established.
DROP POLICY IF EXISTS decision_records_author_update_while_candidate ON public.decision_records;
CREATE POLICY decision_records_author_update_while_candidate
    ON public.decision_records
    FOR UPDATE
    USING (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND author_id = auth.uid()
        AND status = 'candidate'
    )
    WITH CHECK (
        tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        AND author_id = auth.uid()
    );

ALTER TABLE public.decision_record_anchors ENABLE ROW LEVEL SECURITY;

-- Anchors are visible to anyone who can see their parent decision -- there is
-- no separate owner/visibility axis on anchors themselves.
DROP POLICY IF EXISTS decision_record_anchors_tenant_select ON public.decision_record_anchors;
CREATE POLICY decision_record_anchors_tenant_select
    ON public.decision_record_anchors
    FOR SELECT
    USING (
        EXISTS (
            SELECT 1 FROM public.decision_records d
             WHERE d.id = decision_record_anchors.decision_id
               AND d.tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
        )
    );

-- INSERT keyed off the parent decision's own author/candidate gate, same
-- EXISTS-subquery-to-parent shape messages_owner_insert already established.
-- No UPDATE/DELETE policy on this table at all -- the append-only trigger
-- above blocks both unconditionally, for every connection role including
-- service-role, so a policy for either would be unreachable dead weight.
DROP POLICY IF EXISTS decision_record_anchors_author_insert ON public.decision_record_anchors;
CREATE POLICY decision_record_anchors_author_insert
    ON public.decision_record_anchors
    FOR INSERT
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.decision_records d
             WHERE d.id = decision_record_anchors.decision_id
               AND d.tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
               AND d.author_id = auth.uid()
               AND d.status = 'candidate'
        )
    );
