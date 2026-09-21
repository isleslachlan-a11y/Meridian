-- Fix: public.app_users needs a self-read RLS policy for any OTHER table's
-- tenant-scoping policy to actually work under a real authenticated
-- session. Idempotent: safe to re-run.
--
-- ── The bug this closes ──────────────────────────────────────────────────
-- document_submissions_tenant_select (0009) and knowledge_cards_tenant_select
-- (0011) both resolve the caller's tenant by subquerying public.app_users
-- inside their own USING clause:
--     tenant_id IN (SELECT au.tenant_id FROM public.app_users au WHERE au.user_id = auth.uid())
-- That subquery ALSO runs under RLS as the `authenticated` role -- Postgres
-- does not exempt a policy's own subqueries from RLS on the tables they
-- reference. public.app_users has had RLS enabled with ZERO policies since
-- 0001_entitlement_schema.sql (same "service-role bypasses everything"
-- posture every table started with). With no SELECT policy on app_users,
-- that subquery always returns an empty set for ANY authenticated caller --
-- making `tenant_id IN (<empty>)` always false, for every row, for every
-- user, including reads of the caller's OWN tenant's data. Confirmed live
-- (_firm_trust_tier_rls_live_check.py): a real authenticated session for a
-- real tester correctly got zero rows for a different tenant's card, but
-- ALSO got zero rows for its own tenant's card and its own app_users row --
-- the policy wasn't scoping by tenant, it was silently denying everyone.
--
-- This was never caught for document_submissions because that feature's own
-- Phase 1 verification only checked policy DEFINITIONS existed
-- (pg_policies), the same limitation flagged (and this time actually
-- chased down) in this feature's own Phase 1 report.
--
-- ── The fix ───────────────────────────────────────────────────────────────
-- A narrow self-read policy: a user may read their OWN app_users row (their
-- own user_id, auth.uid()), nothing else -- never another user's row, never
-- another tenant's roster. This is sufficient for any downstream policy's
-- tenant-resolution subquery to work, and leaks nothing beyond what the
-- caller already legitimately needs (their own tenant_id/role).
--
-- Does not change this app's actual runtime behaviour today -- FastAPI's
-- service-role connection (db.py) still bypasses RLS entirely, same as
-- every other table. This is required for the tenant-scoping policies on
-- document_submissions/knowledge_cards to mean anything under a real
-- authenticated session (e.g. a future direct-Supabase-client access path),
-- which is the whole point of them being real policies rather than the
-- RLS-enabled-zero-policies default every other table still has.
--
-- DOWN (to undo this migration):
--   DROP POLICY IF EXISTS app_users_self_select ON public.app_users;

DROP POLICY IF EXISTS app_users_self_select ON public.app_users;
CREATE POLICY app_users_self_select
    ON public.app_users
    FOR SELECT
    USING (user_id = auth.uid());
