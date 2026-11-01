-- Document intake source-type tagging and admissibility. Idempotent: safe
-- to re-run.
--
-- ── The tier is derived, never stored (Resolved decision B) ───────────────
-- There is no trust_tier or origin_marker column here. A single Python
-- mapping constant (backend/app/document_intake_store.py's
-- SOURCE_TYPE_TIER_MAP, Phase 2) resolves source_type -> (trust_tier,
-- origin_marker, requires_project) at READ time. A stored column whose only
-- correct value is a function of source_type would be a denormalisation
-- with a drift risk and no benefit -- source_type immutability below
-- removes the one thing that could actually drift, rather than adding a
-- second column to guard against its own redundancy.
--
-- ── source_type immutability replaces the original Phase 1.4 ──────────────
-- The original spec asked for a CHECK/trigger asserting a stored tier
-- matches the mapping -- void, since no such column exists (see above).
-- What actually needs enforcing is that source_type itself never changes
-- post-insert, since it is now the SOLE determinant of the tier a caller
-- sees. Same structural pattern as knowledge_cards_trust_tier_immutable
-- (0011), applied at the one place that can actually drift on this table.
--
-- ── declared_standard becomes conditional, not unconditional NOT NULL ─────
-- 0009 made declared_standard NOT NULL for every submission, written before
-- source_type existed. Now that a closed source_type set exists,
-- declared_standard is meaningful for licensed_standard only -- required
-- there, NULL everywhere else, so the column can never carry a value that
-- implies a standard citation for a design guide or an RFI response.
--
-- ── project_id requirement (Resolved decision A) ───────────────────────────
-- References public.projects (Workspace project reconciliation,
-- 0013_projects_clients.sql), not a new project entity -- confirmed to
-- exist before writing this migration. ON DELETE SET NULL, matching
-- conversations.project_id/calc_chains.project_id's own reasoning: a
-- project being archived or deleted must never delete a real submission
-- record.
--
-- Table is confirmed empty (0 rows) -- no backfill, no reconciliation code,
-- source_type/the conditional declared_standard CHECK apply directly.
--
-- DOWN (to undo this migration):
--   DROP TRIGGER IF EXISTS document_submissions_source_type_immutable ON public.document_submissions;
--   DROP FUNCTION IF EXISTS public.reject_document_submission_source_type_change();
--   ALTER TABLE public.document_submissions
--       DROP CONSTRAINT IF EXISTS document_submissions_project_id_required_by_type,
--       DROP CONSTRAINT IF EXISTS document_submissions_declared_standard_conditional,
--       DROP CONSTRAINT IF EXISTS document_submissions_source_type_check,
--       DROP COLUMN IF EXISTS project_id,
--       DROP COLUMN IF EXISTS source_type;
--   ALTER TABLE public.document_submissions
--       ALTER COLUMN declared_standard SET NOT NULL;

-- ── Columns ──────────────────────────────────────────────────────────────
ALTER TABLE public.document_submissions
    ADD COLUMN IF NOT EXISTS source_type text,
    ADD COLUMN IF NOT EXISTS project_id uuid NULL
        REFERENCES public.projects(id) ON DELETE SET NULL;

-- Table is empty -- safe to set NOT NULL directly, no backfill step.
ALTER TABLE public.document_submissions
    ALTER COLUMN source_type SET NOT NULL;

-- declared_standard was unconditionally NOT NULL (0009); now conditional on
-- source_type via the CHECK below.
ALTER TABLE public.document_submissions
    ALTER COLUMN declared_standard DROP NOT NULL;

CREATE INDEX IF NOT EXISTS document_submissions_project_idx
    ON public.document_submissions (project_id);

-- ── CHECK constraints ────────────────────────────────────────────────────

-- The closed seven-value source-type set. client_guideline is a legal
-- stored value (rejected at the API layer, Phase 2, before a row is ever
-- created) -- it is listed here for completeness of the domain, not as an
-- invitation to insert one; the API is the actual gate.
ALTER TABLE public.document_submissions
    DROP CONSTRAINT IF EXISTS document_submissions_source_type_check;
ALTER TABLE public.document_submissions
    ADD CONSTRAINT document_submissions_source_type_check
    CHECK (source_type IN (
        'licensed_standard', 'client_guideline', 'design_guide',
        'standard_detail', 'project_report', 'rfi_response', 'correspondence'
    ));

-- declared_standard required for licensed_standard, NULL for every other
-- type -- symmetric, not just "required when licensed_standard".
ALTER TABLE public.document_submissions
    DROP CONSTRAINT IF EXISTS document_submissions_declared_standard_conditional;
ALTER TABLE public.document_submissions
    ADD CONSTRAINT document_submissions_declared_standard_conditional
    CHECK ((source_type = 'licensed_standard') = (declared_standard IS NOT NULL));

-- project_id required for the three project-anchored tenant-axis types,
-- and only those -- the CHECK is symmetric in the same style as the
-- declared_standard one above, not "at least this many require it".
ALTER TABLE public.document_submissions
    DROP CONSTRAINT IF EXISTS document_submissions_project_id_required_by_type;
ALTER TABLE public.document_submissions
    ADD CONSTRAINT document_submissions_project_id_required_by_type
    CHECK (
        (source_type IN ('project_report', 'rfi_response', 'correspondence'))
        = (project_id IS NOT NULL)
    );

-- ── source_type immutability trigger ────────────────────────────────────
CREATE OR REPLACE FUNCTION public.reject_document_submission_source_type_change()
RETURNS trigger AS $$
BEGIN
    IF NEW.source_type IS DISTINCT FROM OLD.source_type THEN
        RAISE EXCEPTION
            'document_submissions.source_type is immutable after insert (id=%). '
            'The trust tier is derived solely from source_type at read time -- '
            'changing it after intake would silently reclassify the document.', OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS document_submissions_source_type_immutable ON public.document_submissions;
CREATE TRIGGER document_submissions_source_type_immutable
    BEFORE UPDATE ON public.document_submissions
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_document_submission_source_type_change();
