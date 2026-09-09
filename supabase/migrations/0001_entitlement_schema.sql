-- Prompt 32 Phase 1: invite-only entitlement schema.
-- Run once in the Supabase SQL editor (or via `supabase db push`).
-- Idempotent: safe to re-run.

create table if not exists public.tenants (
    tenant_id  uuid        primary key default gen_random_uuid(),
    name       text        not null,
    created_at timestamptz not null default now()
);

-- One row per invited user. user_id references auth.users so a deactivated
-- Supabase auth user automatically loses entitlement rows on cascade delete.
create table if not exists public.app_users (
    user_id    uuid        primary key references auth.users on delete cascade,
    tenant_id  uuid        not null references public.tenants on delete cascade,
    role       text        not null check (role in ('tester', 'admin')),
    created_at timestamptz not null default now()
);

-- Corpus entitlements: each row means tenant is authorised to access corpus_id.
-- corpus_id values must match keys in CORPUS_REGISTRY (corpus.py) -- the seed
-- script enforces this before writing here.
create table if not exists public.tenant_corpora (
    tenant_id  uuid not null references public.tenants on delete cascade,
    corpus_id  text not null,
    primary key (tenant_id, corpus_id)
);

-- RLS on all three tables (defense-in-depth). FastAPI reads with the service
-- role key, which bypasses RLS entirely -- no explicit service-role policies
-- needed. With no user-facing SELECT policies, authenticated/anon clients
-- cannot read these tables directly.
alter table public.tenants       enable row level security;
alter table public.app_users     enable row level security;
alter table public.tenant_corpora enable row level security;
