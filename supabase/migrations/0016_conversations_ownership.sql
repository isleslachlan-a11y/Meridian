-- Conversation ownership and visibility, Phase 1: the created_by column and
-- its structural guarantee for new rows. Idempotent: safe to re-run.
--
-- ── Correction to this prompt's own proposed mechanism, verified before
--    writing this file, not assumed ────────────────────────────────────────
-- The prompt's own Phase 1.2 asked for:
--     ALTER TABLE conversations ADD CONSTRAINT conversations_created_by_required
--         CHECK (created_by IS NOT NULL) NOT VALID;
-- on the theory that NOT VALID exempts the 56 existing null rows while
-- enforcing on every subsequent insert AND update. This is wrong, and was
-- proven wrong empirically (a throwaway temp-table test), not assumed:
-- Postgres re-validates a CHECK constraint against the NEW row image on
-- EVERY UPDATE, not just ones that touch the constrained column, and NOT
-- VALID only skips the one-time validation scan at ADD time -- it does not
-- grandfather existing violating rows for their own future updates. Given
-- this, a plain NOT VALID CHECK would make `messages_bump_conversation`'s
-- own `UPDATE conversations SET updated_at = now()` trigger -- which fires
-- on every new message -- FAIL for all 56 existing created_by IS NULL
-- conversations the moment anyone continues one of those chats. That is
-- exactly the behaviour Phase 5's own test list explicitly requires NOT to
-- happen ("still permits updates to the pre-existing null rows").
--
-- A bare CHECK constraint cannot express the actually-intended rule at all
-- -- CHECK constraints see only the NEW row, never OLD, so there is no way
-- for a CHECK alone to distinguish "this row was already null" from
-- "someone is nulling it out right now". A trigger can see both. The
-- trigger below implements the literal intent the prompt describes
-- ("structural guarantee for new rows... [not] relying on application
-- convention") via the one mechanism that can actually express it:
--   - INSERT with created_by IS NULL -> rejected, always.
--   - UPDATE that changes a non-null created_by to NULL -> rejected (an
--     existing owner can never be un-set).
--   - UPDATE that leaves an already-null created_by untouched -> allowed
--     (the grandfather case -- e.g. the messages trigger bumping
--     updated_at on a legacy conversation).
-- Verified live, all four cases, before this file was written: unrelated-
-- column update on a legacy null row succeeds; insert with null created_by
-- fails; nulling an existing owner fails; insert with a real created_by
-- succeeds.
--
-- ── Attribution (Phase 1.3) ─────────────────────────────────────────────────
-- Checked, not assumed: neither usage_logs/sessions.jsonl, feedback.jsonl,
-- nor logs/query_log.jsonl's QueryRecord carries a conversation_id field
-- anywhere (confirmed via source read of utils/query_logger.py's QueryRecord
-- dataclass and a grep across utils/ for "conversation_id" -- zero matches).
-- No join from any log file to public.conversations is possible on any key.
-- All 56 existing conversations are left created_by = NULL -- the
-- grandfather/tenant-owned case this migration's own trigger is built to
-- permit, never guessed at with a placeholder user.
--
-- DOWN (to undo this migration):
--   DROP TRIGGER IF EXISTS conversations_created_by_guard ON public.conversations;
--   DROP FUNCTION IF EXISTS public.reject_conversation_created_by_violation();
--   ALTER TABLE public.conversations DROP COLUMN IF EXISTS created_by;

ALTER TABLE public.conversations
    ADD COLUMN IF NOT EXISTS created_by uuid NULL REFERENCES auth.users(id) ON DELETE SET NULL;

CREATE OR REPLACE FUNCTION public.reject_conversation_created_by_violation()
RETURNS trigger AS $$
BEGIN
    IF NEW.created_by IS NULL AND (TG_OP = 'INSERT' OR OLD.created_by IS NOT NULL) THEN
        RAISE EXCEPTION
            'conversations.created_by is required for a new conversation and can never be '
            'unset from an existing owner (%, id=%). A conversation with no recorded owner '
            '(created_by IS NULL) is a grandfathered, pre-attribution state -- it is never a '
            'valid target state for a write, only a legacy value that may itself continue to '
            'be updated on unrelated columns.', TG_OP, COALESCE(NEW.id, OLD.id);
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS conversations_created_by_guard ON public.conversations;
CREATE TRIGGER conversations_created_by_guard
    BEFORE INSERT OR UPDATE ON public.conversations
    FOR EACH ROW
    EXECUTE FUNCTION public.reject_conversation_created_by_violation();
