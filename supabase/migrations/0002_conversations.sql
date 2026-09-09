-- Prompt 33 Phase 1: durable conversation + message storage.
-- Idempotent: safe to re-run.
--
-- DOWN (to undo this migration):
--   DROP TRIGGER IF EXISTS messages_bump_conversation_updated_at ON public.messages;
--   DROP TABLE IF EXISTS public.messages;
--   DROP TABLE IF EXISTS public.conversations;
--   DROP FUNCTION IF EXISTS public.messages_bump_conversation();

-- ── Trigger function: bump conversations.updated_at on new message ─────────────
-- AFTER INSERT on messages → UPDATE parent conversation's updated_at.
-- Defined before the tables that reference it so the trigger CREATE below works
-- on a first run; CREATE OR REPLACE makes re-runs idempotent.
CREATE OR REPLACE FUNCTION public.messages_bump_conversation()
RETURNS TRIGGER AS $$
BEGIN
    UPDATE public.conversations
       SET updated_at = now()
     WHERE id = NEW.conversation_id;
    RETURN NULL;  -- return value ignored for AFTER ROW triggers
END;
$$ LANGUAGE plpgsql;

-- ── conversations ──────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.conversations (
    id               uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Commercial scope: every conversation belongs to exactly one tenant.
    -- References public.tenants so a deleted tenant cascades to its conversations.
    tenant_id        uuid        NOT NULL
                                 REFERENCES public.tenants(tenant_id) ON DELETE CASCADE,
    -- Populated from the first user message (truncated). Empty until then.
    title            text        NOT NULL DEFAULT '',
    -- Best-effort: the standard code most cited in the first answer (e.g. "AS 1668.2").
    -- NULL until the first assistant message is persisted.
    primary_standard text        NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    -- Bumped by the trigger below on every new message. Used for recency ordering.
    updated_at       timestamptz NOT NULL DEFAULT now()
);

-- Read pattern: list conversations for a tenant ordered by most-recently-updated.
CREATE INDEX IF NOT EXISTS conversations_tenant_updated
    ON public.conversations (tenant_id, updated_at DESC);

-- ── messages ───────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.messages (
    id              uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    -- FK to parent conversation; cascade-delete messages when conversation is removed.
    conversation_id uuid        NOT NULL
                                REFERENCES public.conversations(id) ON DELETE CASCADE,
    role            text        NOT NULL CHECK (role IN ('user', 'assistant')),
    -- Plain text content: the user's query or the assistant's display response.
    content         text        NOT NULL DEFAULT '',
    -- Full structured payload — never flatten to plain text.
    -- For assistant messages this carries:
    --   sources       list[dict]  clause citations from context_nodes
    --   calculations  list[dict]  {tool_name, inputs, result} dicts
    --   route         str         "fast_path" | "agent" | "concise" | …
    --   route_confidence float | null
    --   detected_standards list[str]
    --   binding_mode  str         "production" | "validation"
    --   corpus_watermark bool     integrity flag for unverified answers
    --   query_id      str         UUID linking to logs/query_log.jsonl
    -- For user messages payload is '{}'.
    payload         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- Read pattern: fetch all messages for a conversation in chronological order.
CREATE INDEX IF NOT EXISTS messages_conversation_created
    ON public.messages (conversation_id, created_at ASC);

-- ── Trigger: wire up the updated_at bump ───────────────────────────────────────
-- DROP first so the migration is idempotent (CREATE TRIGGER has no IF NOT EXISTS
-- / OR REPLACE in Postgres < 14; using DROP+CREATE is the safe portable form).
DROP TRIGGER IF EXISTS messages_bump_conversation_updated_at ON public.messages;
CREATE TRIGGER messages_bump_conversation_updated_at
    AFTER INSERT ON public.messages
    FOR EACH ROW EXECUTE FUNCTION public.messages_bump_conversation();

-- ── RLS: defense-in-depth ──────────────────────────────────────────────────────
-- FastAPI reads with the service role key, which bypasses RLS entirely.
-- No user-facing SELECT policies → authenticated/anon clients cannot read directly.
ALTER TABLE public.conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.messages      ENABLE ROW LEVEL SECURITY;
