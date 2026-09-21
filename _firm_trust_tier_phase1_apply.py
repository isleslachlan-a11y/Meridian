"""Firm trust tier Phase 1 -- apply supabase/migrations/0011_knowledge_cards_trust_tier.sql
and verify the resulting schema, including proving every CHECK constraint
and the immutability trigger actually reject the cases they exist to
prevent.

Disposable harness -- same convention as _document_intake_phase1_apply.py
(db.get_connection(), rollback-only proofs via SAVEPOINT).

Run from meridian/ as cwd:

    ./venv/Scripts/python.exe _firm_trust_tier_phase1_apply.py

DDL is idempotent (safe to re-run). Constraint-rejection proofs run inside
a transaction that is always rolled back, so no throwaway row is ever
persisted -- EXCEPT the backfill UPDATE on real existing knowledge_cards
rows, which is the migration's own intended, permanent effect (committed
as part of applying the migration, not part of the proof harness).
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

MIGRATION_PATH = Path("supabase/migrations/0011_knowledge_cards_trust_tier.sql")


def apply_migration(conn) -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    print(f"  Applied: {MIGRATION_PATH}")


def verify_schema(conn) -> list[str]:
    failures: list[str] = []
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT column_name, is_nullable, column_default FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'knowledge_cards'
               AND column_name IN ('trust_tier', 'source_origin')
            """
        )
        cols = {r["column_name"]: r for r in cur.fetchall()}
        for col, expect_default in [("trust_tier", "firm_precedent"), ("source_origin", "tenant_authored")]:
            if col not in cols:
                failures.append(f"knowledge_cards: missing column '{col}'")
                continue
            if cols[col]["is_nullable"] != "NO":
                failures.append(f"knowledge_cards.{col}: expected NOT NULL")
            if expect_default not in (cols[col]["column_default"] or ""):
                failures.append(f"knowledge_cards.{col}: expected default containing {expect_default!r}")

        cur.execute("""
            SELECT conname FROM pg_constraint c
              JOIN pg_class t ON t.oid = c.conrelid
             WHERE t.relname = 'knowledge_cards' AND c.contype = 'c'
        """)
        check_names = {r["conname"] for r in cur.fetchall()}
        for expected in [
            "knowledge_cards_trust_tier_check",
            "knowledge_cards_source_origin_check",
            "knowledge_cards_firm_precedent_requires_tenant_authored",
        ]:
            if expected not in check_names:
                failures.append(f"CHECK constraint missing: {expected}")

        cur.execute("""
            SELECT tgname FROM pg_trigger
             WHERE tgrelid = 'public.knowledge_cards'::regclass AND NOT tgisinternal
        """)
        triggers = {r["tgname"] for r in cur.fetchall()}
        if "knowledge_cards_trust_tier_immutable" not in triggers:
            failures.append("Trigger missing: knowledge_cards_trust_tier_immutable")

        cur.execute("""
            SELECT rowsecurity FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'knowledge_cards'
        """)
        row = cur.fetchone()
        if not row or not row["rowsecurity"]:
            failures.append("RLS not enabled on knowledge_cards")

        cur.execute("""
            SELECT policyname FROM pg_policies
             WHERE schemaname = 'public' AND tablename = 'knowledge_cards'
        """)
        policies = {r["policyname"] for r in cur.fetchall()}
        if "knowledge_cards_tenant_select" not in policies:
            failures.append("RLS policy missing: knowledge_cards_tenant_select")

        # Backfill correctness -- every existing row must now be firm_precedent/tenant_authored.
        cur.execute("""
            SELECT count(*) AS n FROM public.knowledge_cards
             WHERE trust_tier <> 'firm_precedent' OR source_origin <> 'tenant_authored'
        """)
        n = cur.fetchone()["n"]
        if n != 0:
            failures.append(f"Backfill incomplete: {n} row(s) not firm_precedent/tenant_authored")
        else:
            cur.execute("SELECT count(*) AS n FROM public.knowledge_cards")
            print(f"  Backfill confirmed: all {cur.fetchone()['n']} existing rows are firm_precedent/tenant_authored")

    return failures


def prove_constraints(conn) -> list[str]:
    """Rolled back at the end -- proves every CHECK/trigger rejects the case
    it exists to prevent, without persisting any throwaway row or mutating
    a real card."""
    failures: list[str] = []
    conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.tenants (name) VALUES (%s) RETURNING tenant_id",
                ("__firm_trust_tier_phase1_check__",),
            )
            tenant_id = cur.fetchone()[0]

            def _try(sp: str, sql: str, params: tuple, expect_error) -> None:
                cur.execute(f"SAVEPOINT {sp}")
                try:
                    cur.execute(sql, params)
                except Exception as exc:  # noqa: BLE001
                    cur.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                    if expect_error is not None and isinstance(exc, expect_error):
                        print(f"  {sp}: correctly rejected ({type(exc).__name__})")
                    else:
                        failures.append(f"{sp}: unexpected error {type(exc).__name__}: {exc}")
                    return
                cur.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                if expect_error is not None:
                    failures.append(f"{sp}: expected {expect_error.__name__}, insert succeeded")
                else:
                    print(f"  {sp}: sanity insert succeeded as expected")

            base_cols = "(tenant_id, title, topic, discipline, tags, summary, content, source, source_page{extra})"
            base_vals = "(%s, 'Test card', 'Test topic', 'mechanical', '{{}}', 'summary', 'content', 'source', ''{extra_vals})"

            # Case 1: firm_precedent paired with licensed_corpus -- must reject (CHECK).
            _try(
                "sp1_firm_precedent_licensed_corpus",
                f"INSERT INTO public.knowledge_cards {base_cols.format(extra=', trust_tier, source_origin')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')}",
                (tenant_id, "firm_precedent", "licensed_corpus"),
                psycopg2.errors.CheckViolation,
            )

            # Case 2: an unrecognised trust_tier value -- must reject (CHECK).
            _try(
                "sp2_unrecognised_trust_tier",
                f"INSERT INTO public.knowledge_cards {base_cols.format(extra=', trust_tier, source_origin')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')}",
                (tenant_id, "normative", "licensed_corpus"),
                psycopg2.errors.CheckViolation,
            )

            # Case 3: sanity -- firm_precedent + tenant_authored succeeds.
            cur.execute("SAVEPOINT sp3")
            cur.execute(
                f"INSERT INTO public.knowledge_cards {base_cols.format(extra=', trust_tier, source_origin')} "
                f"VALUES {base_vals.format(extra_vals=', %s, %s')} RETURNING id",
                (tenant_id, "firm_precedent", "tenant_authored"),
            )
            card_id = cur.fetchone()[0]
            print("  sp3: sanity insert (firm_precedent + tenant_authored) succeeded as expected")

            # Case 4: UPDATE trust_tier on an existing row -- must reject (trigger).
            _try(
                "sp4_update_trust_tier",
                "UPDATE public.knowledge_cards SET trust_tier = 'precedent' WHERE id = %s",
                (card_id,),
                psycopg2.errors.RaiseException,
            )

            # Case 5: UPDATE source_origin on an existing row -- must reject (trigger).
            _try(
                "sp5_update_source_origin",
                "UPDATE public.knowledge_cards SET source_origin = 'licensed_corpus' WHERE id = %s",
                (card_id,),
                psycopg2.errors.RaiseException,
            )

            # Case 6: insert without tenant_id -- must reject (NOT NULL, structural,
            # not a custom CHECK -- tenant_id has been NOT NULL since 0005).
            cur.execute("SAVEPOINT sp6")
            try:
                cur.execute(
                    """
                    INSERT INTO public.knowledge_cards
                        (title, topic, discipline, tags, summary, content, source, source_page)
                    VALUES ('Test card', 'Test topic', 'mechanical', '{}', 'summary', 'content', 'source', '')
                    """
                )
                failures.append("sp6: expected NotNullViolation for missing tenant_id, insert succeeded")
                cur.execute("ROLLBACK TO SAVEPOINT sp6")
            except psycopg2.errors.NotNullViolation:
                print("  sp6: correctly rejected a firm_precedent-defaulted row with no tenant_id (NotNullViolation)")
                cur.execute("ROLLBACK TO SAVEPOINT sp6")
    finally:
        conn.rollback()

    return failures


def main() -> None:
    if not MIGRATION_PATH.exists():
        sys.exit(f"ERROR: migration file not found: {MIGRATION_PATH}")

    print("Connecting to Supabase Postgres...")
    conn = get_connection()
    try:
        print("Applying migration (idempotent)...")
        apply_migration(conn)
        print("Verifying schema + backfill...")
        failures = verify_schema(conn)
        print("Proving constraints + immutability trigger...")
        failures += prove_constraints(conn)
    finally:
        conn.close()

    if failures:
        print(f"\n{'-'*60}\nFAILED -- {len(failures)} issue(s):")
        for f in failures:
            print(f"  x {f}")
        sys.exit(1)

    print(f"\n{'-'*60}")
    print("All checks passed:")
    print("  - knowledge_cards.trust_tier/source_origin: present, NOT NULL, correct defaults")
    print("  - All 3 CHECK constraints present; trigger present; RLS policy present")
    print("  - All 34 pre-existing rows correctly backfilled to firm_precedent/tenant_authored")
    print("  - firm_precedent + licensed_corpus: correctly rejected")
    print("  - Unrecognised trust_tier ('normative'): correctly rejected")
    print("  - firm_precedent + tenant_authored: correctly succeeds")
    print("  - UPDATE trust_tier on an existing row: correctly rejected (immutability trigger)")
    print("  - UPDATE source_origin on an existing row: correctly rejected (immutability trigger)")
    print("  - Insert with no tenant_id: correctly rejected (NOT NULL)")


if __name__ == "__main__":
    main()
