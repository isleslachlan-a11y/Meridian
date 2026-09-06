-- Account & Settings Chrome Rework, Phase 1: minimal profile storage for
-- the one field that needs to persist somewhere -- the user's selected
-- discipline.
--
-- Deliberately its OWN table, not a new column on public.app_users.
-- app_users is the entitlement/binding-critical table (tenant_id, role)
-- that corpus_gate/get_request_context() depend on for every authenticated
-- request; this is cosmetic profile data with zero bearing on any of that.
-- Keeping it structurally separate means a profile-chrome change can never
-- accidentally touch the entitlement path -- same reasoning already applied
-- to precedent_store.py vs entitlements.py and knowledge_hub_store.py vs
-- utils/knowledge_cards.py.
--
-- discipline has NO CHECK constraint on its value set. Phase 0's
-- reconnaissance found three separate, mutually-inconsistent "discipline"
-- enumerations already in the codebase (rag/metadata_map.py's per-document
-- set, corpus.py's per-corpus single value, and the Workspace project
-- discipline set) and no canonical list for a per-user profile field has
-- been agreed. Constraining the column now would silently invent that
-- decision. Enforcement, if wanted, is a deliberate follow-up once a real
-- value set is chosen -- not assumed here.
--
-- No row is created for a user until a future write endpoint inserts one --
-- this phase is read-only. A user with no row here simply has
-- discipline = NULL, a normal and expected state, not an error -- distinct
-- from an unprovisioned user, which is already caught earlier in the
-- request lifecycle by list_authorized_corpora() raising UnknownTenantError
-- against public.app_users, unrelated to this table.
create table if not exists public.user_profiles (
    user_id    uuid        primary key references auth.users on delete cascade,
    discipline text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- RLS on, no policies -- same defense-in-depth posture as every other
-- tenant/user table in this project. FastAPI reads with the service role
-- key, which bypasses RLS.
alter table public.user_profiles enable row level security;
