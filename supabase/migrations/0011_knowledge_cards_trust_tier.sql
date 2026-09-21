-- Firm trust tier — schema foundation. Idempotent: safe to re-run.
--
-- ── Premise correction, confirmed before writing this migration (see the
--    Phase 0 report) ─────────────────────────────────────────────────────
-- There is no pre-existing unified "corpus trust" column/domain anywhere in
-- this codebase. Three independent, feature-local mechanisms already exist
-- (calc_steps.trust_tier, drawings.tier, decisions.status) and are NOT
-- touched by this migration -- each is scoped to its own feature and none
-- is a general "is this content corpus-derived" signal. This migration
-- establishes that signal for the first time, on public.knowledge_cards --
-- the table CLAUDE.md's own "Knowledge Hub" section already names as the
-- anticipated future home for firm-authored "company brain" content
-- ("a possible later, additive schema evolution on top of
-- public.knowledge_cards"). Confirmed with the user before building,
-- against an explicit alternative (a brand-new empty table).
--
-- ── trust_tier does NOT include 'normative' on this table, by design, not
--    oversight ─────────────────────────────────────────────────────────
-- Nothing populates public.knowledge_cards from the corpus pipeline --
-- cards are always either manually authored or AI-extracted (from ANY
-- uploaded document, including a licensed standard) into the firm's own
-- distilled summary, never a verbatim corpus citation. Excluding
-- 'normative' from this column's legal value set is a STRONGER guarantee
-- than a CHECK requiring `trust_tier = 'normative' => source_origin =
-- 'licensed_corpus'` would be (the prompt's own stated constraint) --
-- 'normative' simply cannot occur in this column at all, so that
-- constraint and "no row can be both tenant_authored and normative" are
-- both true by construction, not by an additional CHECK clause enforcing
-- them. 'precedent' (bare, no firm_ prefix) is kept alongside
-- 'firm_precedent' as a legal value for future use -- confirmed with the
-- user via an explicit preview before building, not decided unilaterally.
--
-- ── Backfill direction is the OPPOSITE of the prompt's own suggested
--    default, because of which table this is ──────────────────────────
-- The prompt's own Phase 1 instructions say "Backfill existing rows to
-- licensed_corpus only if every existing row is provably corpus-derived;
-- if not, stop and report." On knowledge_cards, the correct backfill is
-- the reverse: every one of the 34 existing rows (live-checked before this
-- migration was written) is firm-authored by construction (see the
-- 'normative' note above) -- backfilling to 'licensed_corpus' would be
-- false. All existing rows backfill to trust_tier='firm_precedent',
-- source_origin='tenant_authored', which is the provably-true direction
-- for this specific table. This is not a "stop and report" case for THIS
-- table (though it would be for calc_steps/drawings, which this migration
-- does not touch).
--
-- ── Anti-laundering CHECK ────────────────────────────────────────────────
-- The one live, checkable constraint given this table's actual value
-- space: firm_precedent implies tenant_authored (the reverse direction --
-- source_origin='tenant_authored' implying trust_tier='firm_precedent' --
-- is NOT required, since a future 'precedent' row could also legitimately
-- be tenant_authored). tenant_id being NOT NULL for every firm_precedent
-- row is already structurally guaranteed -- knowledge_cards.tenant_id has
-- been NOT NULL since 0005_knowledge_cards.sql; no additional CHECK is
-- needed for that half of the prompt's stated constraint.
--
-- ── Tier immutability ────────────────────────────────────────────────────
-- A BEFORE UPDATE trigger rejects any UPDATE that changes trust_tier OR
-- source_origin after insert -- promotion of knowledge is a status change
-- (e.g. a future card-verification workflow), never a tier change. Both
-- columns are covered, not just trust_tier alone, since changing
-- source_origin post-insert while trust_tier stays fixed would be the same
-- laundering vector through the other half of the pairing.
--
-- DOWN (to undo this migration):
--   DROP TRIGGER IF EXISTS knowledge_cards_trust_tier_immutable ON public.knowledge_cards;
--   DROP FUNCTION IF EXISTS public.reject_knowledge_card_trust_tier_change();
--   DROP POLICY IF EXISTS knowledge_cards_tenant_select ON public.knowledge_cards;
--   ALTER TABLE public.knowledge_cards
--       DROP CONSTRAINT IF EXISTS knowledge_cards_firm_precedent_requires_tenant_authored,
--       DROP CONSTRAINT IF EXISTS knowledge_cards_trust_tier_check,
--       DROP CONSTRAINT IF EXISTS knowledge_cards_source_origin_check,
--       DROP COLUMN IF EXISTS trust_tier,
--       DROP COLUMN IF EXISTS source_origin;

-- ── Columns ──────────────────────────────────────────────────────────────
ALTER TABLE public.knowledge_cards
    ADD COLUMN IF NOT EXISTS trust_tier text,
    ADD COLUMN IF NOT EXISTS source_origin text;

-- Backfill BEFORE adding NOT NULL -- every existing row is firm-authored
-- (see the note above for why this direction, not 'licensed_corpus', is
-- the provably-true one for this table).
UPDATE public.knowledge_cards
   SET trust_tier = 'firm_precedent', source_origin = 'tenant_authored'
 WHERE trust_tier IS NULL OR source_origin IS NULL;

ALTER TABLE public.knowledge_cards
    ALTER COLUMN trust_tier SET NOT NULL,
    ALTER COLUMN trust_tier SET DEFAULT 'firm_precedent',
    ALTER COLUMN source_origin SET NOT NULL,
    ALTER COLUMN source_origin SET DEFAULT 'tenant_authored';

-- ── CHECK constraints ────────────────────────────────────────────────────
ALTER TABLE public.knowledge_cards
    DROP CONSTRAINT IF EXISTS knowledge_cards_trust_tier_check;
ALTER TABLE public.knowledge_cards
    ADD CONSTRAINT knowledge_cards_trust_tier_check
    CHECK (trust_tier IN ('precedent', 'firm_precedent'));

ALTER TABLE public.knowledge_cards
    DROP CONSTRAINT IF EXISTS knowledge_cards_source_origin_check;
ALTER TABLE public.knowledge_cards
    ADD CONSTRAINT knowledge_cards_source_origin_check
    CHECK (source_origin IN ('licensed_corpus', 'tenant_authored'));

-- Anti-laundering: firm_precedent => tenant_authored. (normative is not a
-- legal trust_tier value on this table at all -- see the header note for
-- why the prompt's "normative => licensed_corpus" and "no row can be both
-- tenant_authored and normative" constraints are true by construction here,
-- not via an additional CHECK clause.)
ALTER TABLE public.knowledge_cards
    DROP CONSTRAINT IF EXISTS knowledge_cards_firm_precedent_requires_tenant_authored;
ALTER TABLE public.knowledge_cards
    ADD CONSTRAINT knowledge_cards_firm_precedent_requires_tenant_authored
    CHECK (NOT (trust_tier = 'firm_precedent' AND source_origin <> 'tenant_authored'));

-- ── Tier immutability trigger ────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.reject_knowledge_card_trust_tier_change()
RETURNS trigger AS $$
BEGIN
    IF NEW.trust_tier IS DISTINCT FROM OLD.trust_tier
       OR NEW.source_origin IS DISTINCT FROM OLD.source_origin THEN
        RAISE EXCEPTION
            'knowledge_cards.trust_tier/source_origin are immutable after insert (id=%). '
            'Promotion of knowledge is a status change, never a tier change.', OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS knowledge_cards_trust_tier_immutable ON public.knowledge_cards;
CREATE TRIGGER knowledge_cards_trust_tier_immutable
    BEFORE UPDATE ON public.knowledge_cards
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_knowledge_card_trust_tier_change();

-- ── RLS ──────────────────────────────────────────────────────────────────
-- knowledge_cards was RLS-enabled-with-zero-policies since 0005 (app-layer/
-- service-role enforcement only, same as every pre-0009 table). This adds
-- one real per-row SELECT policy -- the second table in this codebase to
-- have one, after document_submissions (0009). Every row on this table is
-- tenant-scoped content regardless of trust_tier, so one policy covers all
-- of it, not a firm_precedent-specific carve-out. Same caveat as 0009's:
-- FastAPI's service-role connection still bypasses this; it is real,
-- DB-enforced, defense-in-depth, not what actually gates today's requests
-- (backend/app/knowledge_hub_store.py's own tenant_id scoping is that).
-- No INSERT/UPDATE/DELETE policy -- out of this migration's stated scope
-- ("readable only within their tenant"); writes remain Streamlit's
-- service-role path, unchanged.
ALTER TABLE public.knowledge_cards ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS knowledge_cards_tenant_select ON public.knowledge_cards;
CREATE POLICY knowledge_cards_tenant_select
    ON public.knowledge_cards
    FOR SELECT
    USING (
        tenant_id IN (
            SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid()
        )
    );
