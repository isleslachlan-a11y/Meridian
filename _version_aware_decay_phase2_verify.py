"""Version-aware decay -- Phase 2: live end-to-end verification of
run_decay(), using its _conn testing seam so nothing here is ever committed
-- not the synthetic "new edition" corpus_documents row, not the synthetic
decision, and critically not the REAL card_gate.transition() call this
proves actually fires (which would otherwise permanently flip a real
Decision Retrieval Phase 4 fixture to needs_review and write a permanent
card_transitions row).

Reuses TWO real, permanent Phase 4 fixtures under AS/NZS 3500.1:2021 as
"changed"/"unchanged" candidates (no synthetic decision needed for those),
and creates ONE throwaway synthetic decision (inside the same rollback) for
the third outcome, "missing", since only two real canonical decisions exist
under that document today.

Synthetic "new edition" node injection uses plain SimpleNamespace objects
with .metadata/.text -- resolve_clause_text()/_find_clause_node() only ever
read those two attributes via getattr(), confirmed by reading both
directly before relying on this.
"""
import sys
import types
import uuid

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

load_dotenv()

import card_gate
import rag.indexer as indexer
from backend.app.decision_record_store import resolve_anchor
from backend.app.version_decay_store import run_decay
from db import get_connection

PW_VERIFY_TENANT = "9c96ce5b-1712-43c3-9005-166121a2ed83"
OLD_DOCUMENT_KEY = "AS/NZS 3500.1:2021"
# v2: the first attempt at this script (before _carry_forward()/_record_finding()
# were fixed to respect owns_connection) used a differently-named synthetic
# document and, due to that bug, committed for real -- see CLAUDE.md's
# "Version-Aware Decay" incident note. A fresh document_key here avoids
# colliding with that now-permanent (and now itself the subject of a
# corrective card_gate transition) decay_runs row, so this re-run genuinely
# exercises the fix rather than hitting the no-op short-circuit.
NEW_DOCUMENT_KEY = "AS/NZS 3500.1:2021 -- TEST SYNTHETIC NEW EDITION v2 (rollback-only)"

# Real Phase 4 fixtures, both canonical, both anchored to OLD_DOCUMENT_KEY.
AGREEING_DECISION_ID = "734bc3be-df35-42d6-88ea-fe94ae50764c"   # clause 3.3.2
EARLIER_EDITION_DECISION_ID = "8f2cbbff-050f-4bba-8106-c083e07b04f9"  # clause 4.5


def main():
    print("Loading real indexes...")
    indexer.load_all_indexes()

    old_text_332 = indexer.resolve_clause_text(OLD_DOCUMENT_KEY, "3.3.2")
    old_text_45 = indexer.resolve_clause_text(OLD_DOCUMENT_KEY, "4.5")
    print(f"[setup] real old text for 3.3.2: {old_text_332[:80]!r}...")
    print(f"[setup] real old text for 4.5:   {old_text_45[:80]!r}...")
    assert old_text_332 and old_text_45

    # Synthetic new-edition cache: 3.3.2 genuinely different ("changed"),
    # 4.5 identical modulo whitespace reformatting ("unchanged"), 3.4
    # deliberately absent ("missing" -- the synthetic decision's own clause).
    indexer._custom_node_cache[NEW_DOCUMENT_KEY] = [
        types.SimpleNamespace(
            metadata={"clause_id": "3.3.2", "is_table": False, "page_number": 1},
            text=old_text_332 + " THIS SENTENCE WAS ADDED IN THE TEST SYNTHETIC EDITION.",
        ),
        types.SimpleNamespace(
            metadata={"clause_id": "4.5", "is_table": False, "page_number": 1},
            text="  " + old_text_45.replace(" ", "   ") + "\n\n",  # same content, reformatted
        ),
        # clause "3.4" intentionally has NO node here -- tests "missing".
    ]

    conn = get_connection()
    conn.autocommit = False
    try:
        cur = conn.cursor()
        cur.execute("SAVEPOINT decay_phase2")

        # Synthetic "new edition" corpus_documents row -- same standard_id
        # as the real AS/NZS 3500.1:2021 row.
        cur.execute(
            "SELECT standard_id FROM public.corpus_documents WHERE tenant_id=%s AND document_key=%s",
            (PW_VERIFY_TENANT, OLD_DOCUMENT_KEY),
        )
        standard_id = cur.fetchone()[0]
        # Mirror the real reconciliation flow exactly: retire the old row's
        # is_current BEFORE inserting the new current row -- required by
        # corpus_documents_one_current_edition (at most one true per
        # tenant+standard_id). Rolled back along with everything else.
        cur.execute(
            "UPDATE public.corpus_documents SET is_current=false WHERE tenant_id=%s AND document_key=%s",
            (PW_VERIFY_TENANT, OLD_DOCUMENT_KEY),
        )
        cur.execute(
            "INSERT INTO public.corpus_documents "
            "(tenant_id, corpus_id, document_key, standard_id, edition, title, parser, "
            "is_current, indexed_at) "
            "VALUES (%s, 'bse', %s, %s, 'TEST-EDITION', 'Test synthetic edition', 'AS35001Parser', "
            "true, now())",
            (PW_VERIFY_TENANT, NEW_DOCUMENT_KEY, standard_id),
        )

        # One throwaway synthetic decision, anchored to clause 3.4 (the
        # "missing" case) under the real old document.
        resolved = resolve_anchor(PW_VERIFY_TENANT, OLD_DOCUMENT_KEY, "3.4")
        cur.execute(
            "SELECT user_id FROM public.app_users WHERE tenant_id=%s LIMIT 1",
            (PW_VERIFY_TENANT,),
        )
        author_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO public.decision_records (tenant_id, question, decision, rationale, "
            "author_id, source_kind, status) VALUES (%s, "
            "'[Phase 2 synthetic -- never committed] test decision for the missing-clause case', "
            "'n/a', 'n/a', %s, 'manual', 'canonical') RETURNING id",
            (PW_VERIFY_TENANT, author_id),
        )
        synthetic_decision_id = str(cur.fetchone()[0])
        cur.execute(
            "INSERT INTO public.decision_record_anchors "
            "(decision_id, corpus_document_id, clause_ref, standard_version) VALUES (%s, %s, %s, %s)",
            (synthetic_decision_id, resolved["corpus_document_id"], "3.4", resolved["standard_version"]),
        )
        print(f"[setup] synthetic decision for 'missing' case: {synthetic_decision_id}")

        # The real run, against the real _conn seam.
        run = run_decay(PW_VERIFY_TENANT, OLD_DOCUMENT_KEY, NEW_DOCUMENT_KEY, _conn=conn)
        print(f"\n[result] first run: {run}")
        assert run["status"] == "succeeded"
        # Not asserting exact totals here -- a real, permanent leftover
        # synthetic decision (id dde844ae-753c-4790-82e6-bf7a8d885e95) from
        # this script's OWN first run -- before version_decay_store.py's
        # _carry_forward()/_record_finding() were fixed to respect
        # owns_connection, that run's SAVEPOINT-protected rollback never
        # happened, committing real card_gate transitions and a real
        # is_current flip for real -- is itself anchored to clause 3.4
        # under this same real document, so it is a genuine, additional
        # candidate every future run against this old document will also
        # pick up (needs_review decisions are included deliberately -- see
        # _fetch_candidates()'s own docstring). The per-decision checks
        # below are what actually matter.
        assert run["unchanged"] == 1, run
        assert run["decisions_checked"] == run["unchanged"] + run["flagged"], run

        cur.execute(
            "SELECT status FROM public.decision_records WHERE id=%s", (AGREEING_DECISION_ID,),
        )
        agreeing_status = cur.fetchone()[0]
        print(f"[check] 'agreeing' (clause 3.3.2, 'changed') status is now: {agreeing_status}")
        assert agreeing_status == "needs_review", agreeing_status

        cur.execute(
            "SELECT status FROM public.decision_records WHERE id=%s", (EARLIER_EDITION_DECISION_ID,),
        )
        earlier_status = cur.fetchone()[0]
        print(f"[check] 'earlier_edition' (clause 4.5, 'unchanged') status is still: {earlier_status}")
        assert earlier_status == "canonical", earlier_status

        cur.execute(
            "SELECT status FROM public.decision_records WHERE id=%s", (synthetic_decision_id,),
        )
        synthetic_status = cur.fetchone()[0]
        print(f"[check] synthetic decision (clause 3.4, 'missing') status is now: {synthetic_status}")
        assert synthetic_status == "needs_review", synthetic_status

        cur.execute(
            "SELECT corpus_document_id, carried_forward FROM public.decision_record_anchors "
            "WHERE decision_id=%s AND clause_ref='4.5' ORDER BY created_at DESC LIMIT 1",
            (EARLIER_EDITION_DECISION_ID,),
        )
        new_anchor_doc_id, carried_forward = cur.fetchone()
        print(f"[check] 'earlier_edition' gained a carried-forward anchor onto the new edition: "
              f"carried_forward={carried_forward}")
        assert carried_forward is True

        cur.execute(
            "SELECT outcome FROM public.decay_findings WHERE decay_run_id=%s ORDER BY outcome",
            (run["id"],),
        )
        outcomes = sorted(r[0] for r in cur.fetchall())
        print(f"[check] decay_findings outcomes recorded: {outcomes}")
        # At least the three real outcomes this test deliberately engineers
        # -- see the leftover-candidate note above for why the exact count
        # of 'missing' entries isn't pinned.
        assert outcomes.count("changed") == 1, outcomes
        assert outcomes.count("unchanged") == 1, outcomes
        assert outcomes.count("missing") >= 1, outcomes

        # Idempotency: re-running the SAME pair must be a clean no-op.
        rerun = run_decay(PW_VERIFY_TENANT, OLD_DOCUMENT_KEY, NEW_DOCUMENT_KEY, _conn=conn)
        print(f"\n[result] second run (same pair): {rerun}")
        assert rerun.get("no_op") is True, rerun

        print("\nALL PHASE 2 LIVE PROOFS PASSED.")
    finally:
        cur.execute("ROLLBACK TO SAVEPOINT decay_phase2")
        conn.rollback()
        conn.close()
        del indexer._custom_node_cache[NEW_DOCUMENT_KEY]
        print("Rolled back -- zero permanent rows, zero real card_gate transitions committed.")


if __name__ == "__main__":
    main()
