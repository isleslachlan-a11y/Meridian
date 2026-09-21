-- Tenant Document Intake Queue, Phase 2 amendment: add corpus_id alongside
-- corpus_document_id. Idempotent: safe to re-run.
--
-- Found while implementing Phase 2's status-resolution logic, not part of
-- the original Phase 1 report -- flagged explicitly here rather than folded
-- silently into 0009. Without a stored corpus_id, resolving a linked
-- submission's status "through the gate" would have to guess WHICH corpus
-- corpus_document_id belongs to from the READING caller's own request-scoped
-- corpus_id (the X-Meridian-Corpus-Id header) -- correct only by coincidence
-- today (exactly one corpus, "bse", exists, and every tenant is bound only
-- to it), and wrong in general: the corpus a document was actually linked
-- against by platform staff must never depend on which corpus a later
-- reader happens to be querying under. corpus_id is set together with
-- corpus_document_id by the platform-staff linking endpoint
-- (backend/app/document_intake_store.py's link_corpus_document()) and is
-- read from THERE at resolution time, never re-derived from the caller's
-- own RequestContext.
--
-- Plain text, not a FK -- same reasoning as calc_chains.corpus_id
-- (0006_calc_chains.sql): corpora are corpus.py's in-process
-- CORPUS_REGISTRY, not a Postgres table.
--
-- DOWN (to undo this migration):
--   ALTER TABLE public.document_submissions
--       DROP CONSTRAINT IF EXISTS document_submissions_corpus_link_paired,
--       DROP CONSTRAINT IF EXISTS document_submissions_no_corpus_id_if_rejected,
--       DROP COLUMN IF EXISTS corpus_id;

ALTER TABLE public.document_submissions
    ADD COLUMN IF NOT EXISTS corpus_id text NULL;

-- Mirrors document_submissions_no_link_if_rejected's own reasoning: a
-- rejected submission can never carry a corpus binding either.
ALTER TABLE public.document_submissions
    DROP CONSTRAINT IF EXISTS document_submissions_no_corpus_id_if_rejected;
ALTER TABLE public.document_submissions
    ADD CONSTRAINT document_submissions_no_corpus_id_if_rejected
    CHECK (NOT (corpus_id IS NOT NULL AND state = 'rejected'));

-- corpus_id and corpus_document_id must be set together, or not at all --
-- a linkage with only one of the two is meaningless and could never be
-- resolved (which corpus? which document?).
ALTER TABLE public.document_submissions
    DROP CONSTRAINT IF EXISTS document_submissions_corpus_link_paired;
ALTER TABLE public.document_submissions
    ADD CONSTRAINT document_submissions_corpus_link_paired
    CHECK ((corpus_id IS NULL) = (corpus_document_id IS NULL));
