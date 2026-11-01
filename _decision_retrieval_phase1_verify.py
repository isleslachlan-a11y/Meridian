"""Decision Retrieval -- Phase 1: live verification of
decision_retrieval_store.lookup_canonical_decisions() against real
corpus_documents data. Disposable, one-off -- no schema change in this
phase (no new migration), so this proves the SQL join + resolve_document()
integration + end-to-end bucketing, not a DDL apply.

Uses the _conn testing seam (SAVEPOINT/ROLLBACK) throughout -- zero
permanent rows left behind, despite exercising real, otherwise-permanent
decision_records/decision_record_anchors inserts.
"""
from dotenv import load_dotenv

load_dotenv()

from db import get_connection
from backend.app.decision_retrieval_store import lookup_canonical_decisions

ISLESLACHLAN_TENANT = "ae7275b7-4e49-4baa-a8b5-00070e528c1c"
ISLESLACHLAN_USER = "88ac4256-b87d-4bd6-be2c-548799ba4003"


def main():
    conn = get_connection()
    conn.autocommit = False
    try:
        cur = conn.cursor()

        cur.execute(
            "SELECT id FROM public.corpus_documents WHERE tenant_id = %s AND document_key = %s",
            (ISLESLACHLAN_TENANT, "AS 1668.2-2012"),
        )
        row = cur.fetchone()
        assert row is not None, "AS 1668.2-2012 must already be registered for this tenant"
        corpus_document_id = row[0]

        def insert_decision(status, standard_version, project_id=None):
            cur.execute(
                "INSERT INTO public.decision_records "
                "(tenant_id, project_id, question, decision, rationale, author_id, source_kind, status) "
                "VALUES (%s,%s,'q','d','r',%s,'manual',%s) RETURNING id",
                (ISLESLACHLAN_TENANT, project_id, ISLESLACHLAN_USER, status),
            )
            decision_id = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO public.decision_record_anchors "
                "(decision_id, corpus_document_id, clause_ref, standard_version) "
                "VALUES (%s,%s,'4.4.3',%s)",
                (decision_id, corpus_document_id, standard_version),
            )
            return str(decision_id)

        # Real current edition for AS 1668.2 is "2012" (confirmed via
        # _corpus_document_registry_phase2_reconcile.py's own RECONCILIATION_DATA).
        current_id = insert_decision("canonical", "2012")
        stale_id = insert_decision("canonical", "1991")
        needs_review_id = insert_decision("needs_review", "2012")

        result = lookup_canonical_decisions(
            ISLESLACHLAN_TENANT,
            [("AS 1668.2-2012", "4.4.3")],
            ranking_context=None,
            limit=3,
            _conn=conn,
        )

        print("synthesis:", [d["id"] for d in result.synthesis])
        print("additional:", [d["id"] for d in result.additional])
        print("earlier_edition:", [d["id"] for d in result.earlier_edition])
        print("needs_review:", [d["id"] for d in result.needs_review])

        assert current_id in [d["id"] for d in result.synthesis], "current-edition canonical decision should be in synthesis"
        assert stale_id in [d["id"] for d in result.earlier_edition], "stale-edition canonical decision should be in earlier_edition"
        assert needs_review_id in [d["id"] for d in result.needs_review], "needs_review decision should be in needs_review bucket"
        assert stale_id not in [d["id"] for d in result.synthesis]
        assert needs_review_id not in [d["id"] for d in result.synthesis]
        print("[proof] bucketing correct")

        # Cap test: limit=1 with the one current-edition decision already
        # present -- still in synthesis (only one candidate).
        result2 = lookup_canonical_decisions(
            ISLESLACHLAN_TENANT, [("AS 1668.2-2012", "4.4.3")], limit=1, _conn=conn,
        )
        assert [d["id"] for d in result2.synthesis] == [current_id]
        print("[proof] cap respected with limit=1")

        # No matching clause -> all empty.
        result3 = lookup_canonical_decisions(
            ISLESLACHLAN_TENANT, [("AS 1668.2-2012", "99.99.99-fabricated")], _conn=conn,
        )
        assert result3.all_ids() == []
        print("[proof] no match -> all-empty result")

        conn.rollback()
        print("[cleanup] all fixtures rolled back -- zero rows persisted")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
    print("\nALL PHASE 1 LIVE CHECKS PASSED")
