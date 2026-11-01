-- Version-aware decay, Phase 2 -- a real schema gap found while implementing
-- the "no duplicate anchors" idempotency requirement, not part of 0021's own
-- original design. Same convention as 0010 adding document_submissions.corpus_id
-- as a follow-on migration once its own absence became a real problem while
-- implementing a LATER phase -- flagged explicitly, not folded into 0021
-- silently and not rewriting that migration's own history.
--
-- Without this, a retried decay run (after a prior run failed partway
-- through) could insert a SECOND decision_record_anchors row for the same
-- (decision_id, corpus_document_id, clause_ref) -- i.e. the same decision
-- "carried forward" twice onto the same new edition. The Phase 2 job also
-- checks this explicitly via decay_findings before ever attempting the
-- insert (the real idempotency mechanism -- see version_decay_store.py), but
-- a DB-level UNIQUE constraint is the structural backstop underneath that
-- check, the same "application check + DB constraint, never just one"
-- posture this codebase uses everywhere else (e.g.
-- document_submissions_tenant_content_hash_unique backing its own
-- check-then-insert duplicate-submission rule).
--
-- Confirmed empirically before writing this: zero existing
-- decision_record_anchors rows currently violate this constraint (checked
-- live against the real table before applying).
--
-- DOWN (to undo this migration):
--   ALTER TABLE public.decision_record_anchors
--       DROP CONSTRAINT IF EXISTS decision_record_anchors_unique_per_clause;

ALTER TABLE public.decision_record_anchors
    DROP CONSTRAINT IF EXISTS decision_record_anchors_unique_per_clause;
ALTER TABLE public.decision_record_anchors
    ADD CONSTRAINT decision_record_anchors_unique_per_clause
    UNIQUE (decision_id, corpus_document_id, clause_ref);
