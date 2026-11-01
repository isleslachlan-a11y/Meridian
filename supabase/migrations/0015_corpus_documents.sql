-- Corpus document registry -- descriptive identity and edition ONLY.
-- Idempotent: safe to re-run.
--
-- ── The boundary that matters most (restated from the prompt, because it's
--    the one thing every future reader of this file must not erode) ────────
-- This table answers: which standard is this document, which edition, where
-- does it live. It must NEVER answer: may this bind, is this servable, what
-- trust tier applies. `corpus_gate.bind_corpus()` remains the sole binding
-- authority, whole-corpus-only, unchanged and never called by anything in
-- this migration or the module that reads this table
-- (backend/app/corpus_document_registry.py, Phase 3). There is deliberately
-- NO status column and NO trust-tier column here -- see CLAUDE.md's Hard
-- Constraints (corpus_gate must never gain a row-level check) and
-- tests/test_firm_trust_tier_corpus_gate.py, which is the exact precedent
-- this table is built not to violate a second time in a new location.
--
-- ── Identifier scheme (Phase 0 finding, confirmed before writing this) ─────
-- document_key is the parser's own `document_id` string, VERBATIM -- e.g.
-- "AS/NZS 3500.4:2021" -- already the one identity shared across chunk ids
-- (rag/indexer.py's TextNode id_, "{document_id}::{clause_id}::{page}"),
-- rag/router.py's _KNOWN_CUSTOM_DOCUMENTS, and every persisted citation
-- (messages.payload->sources, calc_steps.document_id,
-- decisions.clause_refs, document_submissions.corpus_document_id). Reusing
-- it, not minting a new id, is what makes every existing citation resolve
-- against this registry without migrating anything else. standard_id
-- (edition-less, e.g. "AS/NZS 3500.4") and edition (free text, NOT a year/
-- int -- AIRAH's is "4th Edition", not a year at all) are separate columns
-- so "same standard, different edition" is a real, queryable relationship
-- -- Phase 0 found three incompatible year/edition embedding conventions
-- already in use (hyphen-year, colon-year, year-as-prefix) plus one
-- document family (NCC) whose filename carries no year at all -- there is
-- no scheme to parse an edition out of a filename or document_key safely,
-- which is exactly why Phase 2's reconciliation supplies edition explicitly
-- rather than deriving it.
--
-- NCC 2022 Volume One/Two/Three are modelled as THREE separate standard_ids
-- (confirmed with the user before writing this), not three editions of one
-- "NCC" standard_id -- they cover disjoint building classes/scope, not
-- successive versions of the same content.
--
-- ── Current-edition mechanism -- exactly what is and isn't DB-enforced ─────
-- is_current + a partial unique index enforces AT MOST ONE current row per
-- (tenant_id, standard_id) -- a hard structural guarantee, cannot be
-- bypassed by any INSERT/UPDATE. It does NOT enforce AT LEAST one -- that
-- half is the reconciliation routine's own invariant (Phase 2, application
-- code: every standard_id it writes gets exactly one is_current=true row).
-- This is an honest, deliberate split, not an oversight -- a lower-bound
-- cardinality constraint across rows needs a trigger or deferred constraint
-- for no benefit this prompt's scope needs; the upper bound is the one that
-- actually prevents corruption (two "current" editions of the same standard
-- being silently ambiguous to a future resolver).
--
-- ── Tenant materialisation -- one row per document per REAL tenant ─────────
-- Literal reading of the prompt's own Phase 1 intent, confirmed with the
-- user at Phase 0's STOP: one row per (tenant_id, document_key), not a
-- single global row -- consistent with corpus.py's own stated future intent
-- ("every tenant binding materializes its own index instance"), even though
-- today's actual materialisation is one shared process-global node cache.
-- Two real tenants are bound to "bse" today (isleslachlan, pw-verify-test),
-- confirmed live via public.tenant_corpora -- Phase 2's reconciliation
-- writes 10 documents x 2 tenants = 20 rows, not 10.
--
-- corpus_id is plain text, not a FK (corpora are corpus.py's in-process
-- CORPUS_REGISTRY, not a Postgres table -- same precedent as
-- calc_chains.corpus_id/document_submissions.corpus_id), CHECK-constrained
-- to the one real value that exists today. Adding a second real corpus
-- requires updating this CHECK explicitly -- deliberate, not an oversight;
-- silently accepting an arbitrary corpus_id here would let a typo create an
-- untethered registry row for a corpus that was never validated to exist.
--
-- DOWN (to undo this migration):
--   DROP TABLE IF EXISTS public.corpus_documents;

CREATE TABLE IF NOT EXISTS public.corpus_documents (
    id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id     uuid        NOT NULL REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    corpus_id     text        NOT NULL CHECK (corpus_id IN ('bse')),
    -- The parser's own document_id, verbatim -- see header note.
    document_key  text        NOT NULL,
    standard_id   text        NOT NULL,
    edition       text        NOT NULL,
    amendment     text        NULL,
    title         text        NOT NULL,
    -- PARSER_REGISTRY class name (e.g. "AS35004Parser"), or 'generic' for a
    -- document that went through the generic fallback pipeline.
    parser        text        NOT NULL,
    is_current    boolean     NOT NULL DEFAULT false,
    indexed_at    timestamptz NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT corpus_documents_tenant_document_key_unique UNIQUE (tenant_id, document_key)
);

CREATE INDEX IF NOT EXISTS corpus_documents_tenant_idx ON public.corpus_documents (tenant_id);
CREATE INDEX IF NOT EXISTS corpus_documents_standard_idx ON public.corpus_documents (tenant_id, standard_id);

-- At most one current edition per (tenant_id, standard_id) -- see header
-- note for the "at most" vs "at least" split.
CREATE UNIQUE INDEX IF NOT EXISTS corpus_documents_one_current_edition
    ON public.corpus_documents (tenant_id, standard_id)
    WHERE is_current;

-- ── RLS ──────────────────────────────────────────────────────────────────
-- Real per-row SELECT policy, same tenant-resolution pattern as
-- projects/clients/document_submissions/knowledge_cards -- depends on
-- app_users_self_select (0012); see CLAUDE.md's "Firm Trust Tier" section
-- for the incident that makes this dependency load-bearing, not optional.
-- No INSERT/UPDATE/DELETE policy -- this table has no user-facing write
-- endpoint in this prompt's scope (Phase 2 is a service-role reconciliation
-- script, Phase 3 is read-only); writes remain the service-role connection
-- path, same precedent as knowledge_cards' own RLS section.
ALTER TABLE public.corpus_documents ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS corpus_documents_tenant_select ON public.corpus_documents;
CREATE POLICY corpus_documents_tenant_select
    ON public.corpus_documents
    FOR SELECT
    USING (
        tenant_id IN (
            SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()
        )
    );
