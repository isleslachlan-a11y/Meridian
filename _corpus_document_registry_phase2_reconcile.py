"""Corpus document registry, Phase 2 -- population and reconciliation.

Writes public.corpus_documents rows for the real, currently-indexed corpus
documents, for every real tenant bound to the "bse" corpus. Reconciles
against the LIVE, actually-indexed document set (rag.indexer's
_custom_node_cache, populated by loading the real indexes), not against
rag.router._KNOWN_CUSTOM_DOCUMENTS -- Phase 0 found those are two
independently-maintained lists; reconciling against the real index is what
this table is supposed to describe, and catches drift between the two
rather than reproducing it.

RECONCILIATION_DATA is the explicit, human-confirmed identifier scheme from
Phase 0's report (STOPPED on, then confirmed) -- standard_id/edition are
supplied here, by hand, never parsed from a filename or document_key. A
document_key found in the live index but absent from this dict halts the
whole run before any row is written -- "halt, don't guess" per this
prompt's own explicit rule.

Idempotent: INSERT ... ON CONFLICT (tenant_id, document_key) DO UPDATE --
re-running reconciles existing rows to the current RECONCILIATION_DATA
values rather than duplicating or erroring.

Extended for version-aware decay (prompt-version-aware-decay.md, Phase 0's
Option B): reconcile() now detects a genuine edition change (a document_key
whose standard_id already has a DIFFERENT current document_key for a given
tenant), explicitly retires the old row's is_current flag (required by
corpus_documents_one_current_edition's own partial unique index -- this
script never needed to do this before, since RECONCILIATION_DATA has never
held two editions of the same standard_id until now), and main() calls
backend.app.version_decay_store.run_decay() for each detected change, once
per tenant, strictly after the edition flip commits.

Run from meridian/ as cwd (needs the real indexes on disk -- run after
`python -c "from rag.indexer import rebuild_all_indexes; rebuild_all_indexes()"`
at least once, same precondition every other index-reading script has):
    ./venv/Scripts/python.exe _corpus_document_registry_phase2_reconcile.py
"""
from __future__ import annotations

import sys

import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

from db import get_connection

CORPUS_ID = "bse"

# Explicit, hand-confirmed at Phase 0's STOP -- see that report's own table
# for the reasoning per document (three incompatible year-embedding
# conventions found in the wild; NCC's filename carries no year at all;
# AIRAH has no year anywhere, only an edition ordinal). NCC Volumes One/Two/
# Three are three separate standard_ids (disjoint scope), not three
# editions of one "NCC" standard_id -- confirmed, not assumed.
RECONCILIATION_DATA: dict[str, dict] = {
    "AS 1668.2-2012": {
        "standard_id": "AS 1668.2", "edition": "2012", "amendment": None,
        "title": "Mechanical ventilation in buildings", "parser": "AS16682Parser",
    },
    "AS 1668.4-2012": {
        "standard_id": "AS 1668.4", "edition": "2012", "amendment": None,
        "title": "Natural ventilation of buildings", "parser": "AS16684Parser",
    },
    "AS/NZS 3500.1:2021": {
        "standard_id": "AS/NZS 3500.1", "edition": "2021", "amendment": None,
        "title": "Water services", "parser": "AS35001Parser",
    },
    "AS/NZS 3500.2:2021": {
        "standard_id": "AS/NZS 3500.2", "edition": "2021", "amendment": None,
        "title": "Sanitary plumbing and drainage", "parser": "AS35002Parser",
    },
    "AS/NZS 3500.3:2021": {
        "standard_id": "AS/NZS 3500.3", "edition": "2021", "amendment": None,
        "title": "Stormwater drainage", "parser": "AS35003Parser",
    },
    "AS/NZS 3500.4:2021": {
        "standard_id": "AS/NZS 3500.4", "edition": "2021", "amendment": None,
        "title": "Heated water services", "parser": "AS35004Parser",
    },
    "NCC 2022 Volume One": {
        "standard_id": "NCC Volume One", "edition": "2022", "amendment": None,
        "title": "National Construction Code Volume One — Building Code of Australia",
        "parser": "NCCVol1Parser",
    },
    "NCC 2022 Volume Two": {
        "standard_id": "NCC Volume Two", "edition": "2022", "amendment": None,
        "title": "National Construction Code Volume Two — Building Code of Australia, "
                 "Class 1 and 10 Buildings",
        "parser": "NCCVol2Parser",
    },
    "NCC 2022 Volume Three": {
        "standard_id": "NCC Volume Three", "edition": "2022", "amendment": None,
        "title": "National Construction Code Volume Three — Plumbing Code of Australia",
        "parser": "NCCVol3Parser",
    },
    "AIRAH Technical Handbook 4th Edition": {
        "standard_id": "AIRAH Technical Handbook", "edition": "4th Edition", "amendment": None,
        "title": "AIRAH Technical Handbook", "parser": "AIRAHHandbookParser",
    },
}


class ReconciliationHalted(Exception):
    """A document_key exists in the live index but has no
    RECONCILIATION_DATA entry -- halt, never guess an edition."""


def _load_indexed_document_keys() -> set[str]:
    """Populate rag.indexer._custom_node_cache by loading the real indexes
    (build-if-missing, load-if-present -- same as every other script that
    reads this cache), then return the set of document_key values actually
    indexed right now. This is deliberately the LIVE index, not
    rag.router._KNOWN_CUSTOM_DOCUMENTS -- see this module's own docstring."""
    import rag.indexer as indexer

    indexer.load_all_indexes()
    return set(indexer._custom_node_cache.keys())


def _real_tenant_ids_for_corpus(conn, corpus_id: str) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT tenant_id::text FROM public.tenant_corpora WHERE corpus_id = %s ORDER BY tenant_id",
            (corpus_id,),
        )
        return [r[0] for r in cur.fetchall()]


def reconcile(conn, document_keys: set[str], tenant_ids: list[str]) -> dict:
    unknown = sorted(document_keys - set(RECONCILIATION_DATA))
    if unknown:
        raise ReconciliationHalted(
            f"{len(unknown)} document_key(s) found in the live index with no "
            f"RECONCILIATION_DATA entry -- halting before writing anything: {unknown}. "
            f"Add an explicit standard_id/edition/title/parser entry for each and re-run; "
            f"never guess an edition from a filename or document_key."
        )

    upserted = 0
    # Version-aware decay, Phase 2 -- a real, independent gap found while
    # wiring that feature's trigger mechanism (Option B, confirmed at its own
    # Phase 0), not something decay itself needed to invent: this script had
    # NO path to retire an old edition's is_current flag at all before this.
    # "Exactly one edition per standard_id exists in RECONCILIATION_DATA
    # today" (the comment this replaces) stops being true the day a second
    # edition of an existing standard_id is added -- without explicitly
    # flipping the old row's is_current to false first, the new row's own
    # INSERT would violate corpus_documents_one_current_edition (0015's own
    # partial unique index), so this was never optional scope, just
    # previously unexercised code. edition_changes collects one
    # (tenant_id, old_document_key, new_document_key) tuple per genuine
    # edition change detected, for main() to hand to version_decay_store.
    # run_decay() AFTER this function's own transaction commits.
    edition_changes: list[tuple[str, str, str]] = []
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        for tenant_id in tenant_ids:
            for document_key in sorted(document_keys):
                data = RECONCILIATION_DATA[document_key]
                standard_id = data["standard_id"]

                cur.execute(
                    "SELECT document_key FROM public.corpus_documents "
                    "WHERE tenant_id=%s AND standard_id=%s AND is_current AND document_key <> %s",
                    (tenant_id, standard_id, document_key),
                )
                existing_current = cur.fetchone()
                if existing_current:
                    old_document_key = existing_current["document_key"]
                    cur.execute(
                        "UPDATE public.corpus_documents SET is_current = false "
                        "WHERE tenant_id = %s AND document_key = %s",
                        (tenant_id, old_document_key),
                    )
                    edition_changes.append((tenant_id, old_document_key, document_key))

                cur.execute(
                    """
                    INSERT INTO public.corpus_documents
                        (tenant_id, corpus_id, document_key, standard_id, edition,
                         amendment, title, parser, is_current, indexed_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, true, now())
                    ON CONFLICT (tenant_id, document_key) DO UPDATE SET
                        standard_id = EXCLUDED.standard_id,
                        edition = EXCLUDED.edition,
                        amendment = EXCLUDED.amendment,
                        title = EXCLUDED.title,
                        parser = EXCLUDED.parser,
                        is_current = EXCLUDED.is_current
                    """,
                    (
                        tenant_id, CORPUS_ID, document_key, data["standard_id"], data["edition"],
                        data["amendment"], data["title"], data["parser"],
                    ),
                )
                upserted += 1
    return {
        "upserted": upserted, "tenants": len(tenant_ids), "documents": len(document_keys),
        "edition_changes": edition_changes,
    }


def verify(conn, tenant_ids: list[str], document_keys: set[str]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM public.corpus_documents WHERE tenant_id = ANY(%s::uuid[])",
            (tenant_ids,),
        )
        n = cur.fetchone()[0]
        expected = len(tenant_ids) * len(document_keys)
        if n != expected:
            raise ReconciliationHalted(f"post-reconcile count mismatch: expected {expected}, found {n}")
        print(f"  Verified: {n} row(s) across {len(tenant_ids)} tenant(s) x {len(document_keys)} document(s).")

        cur.execute(
            """
            SELECT tenant_id::text, standard_id, count(*) FILTER (WHERE is_current) AS current_count
              FROM public.corpus_documents
             WHERE tenant_id = ANY(%s::uuid[])
             GROUP BY tenant_id, standard_id
            """,
            (tenant_ids,),
        )
        for tenant_id, standard_id, current_count in cur.fetchall():
            if current_count != 1:
                raise ReconciliationHalted(
                    f"tenant {tenant_id}, standard_id {standard_id!r} has {current_count} "
                    f"current edition(s), expected exactly 1."
                )
        print("  Verified: exactly one current edition per (tenant, standard_id).")


def main() -> None:
    print("Loading real indexes to discover the live document_key set...")
    document_keys = _load_indexed_document_keys()
    print(f"  Found {len(document_keys)} indexed document(s): {sorted(document_keys)}")

    conn = get_connection()
    try:
        tenant_ids = _real_tenant_ids_for_corpus(conn, CORPUS_ID)
        if not tenant_ids:
            sys.exit(f"ERROR: no tenants are bound to corpus_id={CORPUS_ID!r} -- nothing to reconcile.")
        print(f"  Reconciling for {len(tenant_ids)} tenant(s): {tenant_ids}")

        print("Reconciling (idempotent upsert)...")
        result = reconcile(conn, document_keys, tenant_ids)
        print(f"  Upserted {result['upserted']} row(s) "
              f"({result['tenants']} tenant(s) x {result['documents']} document(s)).")

        print("Verifying...")
        verify(conn, tenant_ids, document_keys)

        conn.commit()
        print("Transaction committed.")
    except ReconciliationHalted as exc:
        conn.rollback()
        sys.exit(f"HALTED -- reconciliation rolled back, nothing written. Reason: {exc}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    # Version-aware decay (Option B, Phase 0) -- run strictly AFTER the edition
    # flip above has committed; run_decay() opens its own connection and reads
    # corpus_documents via resolve_document(), which must see the new rows.
    # Each run is independent -- one tenant's decay failure must not prevent
    # another tenant's from being attempted or recorded.
    if result["edition_changes"]:
        print(f"\n{len(result['edition_changes'])} edition change(s) detected -- running version-aware decay...")
        import backend.app.version_decay_store as version_decay_store

        for tenant_id, old_document_key, new_document_key in result["edition_changes"]:
            print(f"  decay: tenant={tenant_id} {old_document_key!r} -> {new_document_key!r}")
            try:
                run = version_decay_store.run_decay(tenant_id, old_document_key, new_document_key)
                print(f"    {run}")
            except Exception as exc:
                print(f"    FAILED (recorded on the decay_runs row itself): {exc}")

    print(f"\n{'-'*60}")
    print("Reconciliation complete.")


if __name__ == "__main__":
    main()
