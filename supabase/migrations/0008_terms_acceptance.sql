-- Answer surface chrome, Phase 2: terms acceptance record.
--
-- Extends public.user_profiles (0007_user_profiles.sql) rather than
-- creating a new table -- same reasoning that table's own migration
-- comment already established: this is per-user data with zero bearing on
-- entitlement/binding resolution (public.app_users/public.tenant_corpora),
-- so it belongs alongside the existing "cosmetic-but-not-entitlement"
-- profile data, structurally isolated from anything corpus_gate touches.
--
-- Versioned deliberately (terms_accepted_version, not just a boolean or a
-- single timestamp) -- per this prompt's own explicit requirement, a future
-- terms change must be able to re-prompt every user regardless of whether
-- they accepted a prior version. The backend's TERMS_VERSION constant
-- (backend/app/profile_store.py) is the single source of truth for what
-- "current" means; this column stores only what the user actually accepted
-- and when.
--
-- terms_accepted_version is nullable -- a user with no row here, or a row
-- with a null value, has never accepted any version. This is a normal,
-- expected state (every existing user before this migration lands), not an
-- error -- mirrors discipline's own "missing means unset, not broken" reading
-- established by 0007.
alter table public.user_profiles
    add column if not exists terms_accepted_version text,
    add column if not exists terms_accepted_at timestamptz;

-- No CHECK constraint on terms_accepted_version -- it is compared against
-- the backend's TERMS_VERSION constant at read time (profile_store.py),
-- not enforced in the schema. A schema-level enum would need a migration
-- every time the terms text changes, which defeats the point of versioning
-- this in application code in the first place.
