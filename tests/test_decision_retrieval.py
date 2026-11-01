"""Decision Retrieval -- DB-free tests for the pure ranking/classification
functions in backend/app/decision_retrieval_store.py. Per this feature's own
Phase 1 requirement ("Pure and deterministic; unit-tested with fixtures"),
these are plain dict fixtures, zero DB connection, zero I/O.

Live DB-touching behaviour (the SQL join, resolve_document() integration)
is proven separately by _decision_retrieval_phase1_verify.py (disposable,
rollback-only).
"""

from __future__ import annotations

import unittest

from backend.app.decision_retrieval_store import (
    DecisionLookupResult,
    _classify_and_rank,
    _group_candidate_rows,
    _rank_key,
)


def _decision(
    id_="d1",
    status="canonical",
    created_at="2026-01-01T00:00:00+00:00",
    project_client_id=None,
    project_ncc_building_classes=None,
    project_climate_zone=None,
    project_jurisdiction=None,
    anchors=None,
):
    return {
        "id": id_,
        "tenant_id": "t1",
        "project_id": "p1" if project_client_id else None,
        "question": "q",
        "decision": "d",
        "rationale": "r",
        "author_id": "u1",
        "status": status,
        "created_at": created_at,
        "project_client_id": project_client_id,
        "project_ncc_building_classes": project_ncc_building_classes or [],
        "project_climate_zone": project_climate_zone,
        "project_jurisdiction": project_jurisdiction,
        "anchors": anchors or [{"anchor_id": "a1", "document_id": "AS 1668.2-2012",
                                 "clause_ref": "4.4.3", "standard_version": "2012",
                                 "standard_id": "AS 1668.2"}],
    }


class RankKeyOrderingTests(unittest.TestCase):
    """Same client > overlapping NCC class > same climate zone > same
    jurisdiction > recency -- proven as a single lexicographic tuple sort."""

    def test_same_client_beats_everything_else(self):
        ctx = {"client_id": "clientA", "ncc_building_classes": ["2"], "climate_zone": "5", "jurisdiction": "QLD"}
        client_match = _decision("client", project_client_id="clientA")
        full_other_match = _decision(
            "other", project_ncc_building_classes=["2"], project_climate_zone="5", project_jurisdiction="QLD",
        )
        ranked = sorted([full_other_match, client_match], key=lambda d: _rank_key(d, ctx), reverse=True)
        self.assertEqual([d["id"] for d in ranked], ["client", "other"])

    def test_ncc_overlap_beats_climate_and_jurisdiction(self):
        ctx = {"ncc_building_classes": ["2", "3"], "climate_zone": "5", "jurisdiction": "QLD"}
        ncc_match = _decision("ncc", project_ncc_building_classes=["3"])
        climate_jurisdiction_match = _decision("cj", project_climate_zone="5", project_jurisdiction="QLD")
        ranked = sorted(
            [climate_jurisdiction_match, ncc_match], key=lambda d: _rank_key(d, ctx), reverse=True,
        )
        self.assertEqual([d["id"] for d in ranked], ["ncc", "cj"])

    def test_climate_beats_jurisdiction(self):
        ctx = {"climate_zone": "5", "jurisdiction": "QLD"}
        climate_match = _decision("climate", project_climate_zone="5")
        jurisdiction_match = _decision("jurisdiction", project_jurisdiction="QLD")
        ranked = sorted(
            [jurisdiction_match, climate_match], key=lambda d: _rank_key(d, ctx), reverse=True,
        )
        self.assertEqual([d["id"] for d in ranked], ["climate", "jurisdiction"])

    def test_jurisdiction_beats_plain_recency(self):
        ctx = {"jurisdiction": "QLD"}
        older_jurisdiction_match = _decision("j", project_jurisdiction="QLD", created_at="2020-01-01")
        newer_no_match = _decision("recent", created_at="2026-01-01")
        ranked = sorted(
            [newer_no_match, older_jurisdiction_match], key=lambda d: _rank_key(d, ctx), reverse=True,
        )
        self.assertEqual([d["id"] for d in ranked], ["j", "recent"])

    def test_no_project_and_no_ranking_context_falls_back_to_recency_only(self):
        older = _decision("older", created_at="2020-01-01")
        newer = _decision("newer", created_at="2026-01-01")
        ranked = sorted([older, newer], key=lambda d: _rank_key(d, None), reverse=True)
        self.assertEqual([d["id"] for d in ranked], ["newer", "older"])

    def test_decision_with_no_project_never_beats_a_project_match(self):
        ctx = {"jurisdiction": "QLD"}
        no_project = _decision("noproj", created_at="2026-06-01")
        project_match = _decision("match", project_jurisdiction="QLD", created_at="2020-01-01")
        ranked = sorted([no_project, project_match], key=lambda d: _rank_key(d, ctx), reverse=True)
        self.assertEqual([d["id"] for d in ranked], ["match", "noproj"])


class GroupCandidateRowsTests(unittest.TestCase):
    def test_two_matching_anchors_for_the_same_decision_collapse_into_one_group(self):
        rows = [
            {
                "id": "d1", "tenant_id": "t1", "project_id": None, "question": "q", "decision": "d",
                "rationale": "r", "author_id": "u1", "status": "canonical", "created_at": "2026-01-01",
                "project_client_id": None, "project_ncc_building_classes": None,
                "project_climate_zone": None, "project_jurisdiction": None,
                "anchor_id": "a1", "clause_ref": "4.4.3", "standard_version": "2012",
                "document_key": "AS 1668.2-2012", "standard_id": "AS 1668.2",
            },
            {
                "id": "d1", "tenant_id": "t1", "project_id": None, "question": "q", "decision": "d",
                "rationale": "r", "author_id": "u1", "status": "canonical", "created_at": "2026-01-01",
                "project_client_id": None, "project_ncc_building_classes": None,
                "project_climate_zone": None, "project_jurisdiction": None,
                "anchor_id": "a2", "clause_ref": "3.3.2", "standard_version": "2021",
                "document_key": "AS/NZS 3500.1:2021", "standard_id": "AS/NZS 3500.1",
            },
        ]
        grouped = _group_candidate_rows(rows)
        self.assertEqual(list(grouped.keys()), ["d1"])
        self.assertEqual(len(grouped["d1"]["anchors"]), 2)
        self.assertEqual(
            {a["anchor_id"] for a in grouped["d1"]["anchors"]}, {"a1", "a2"},
        )


class ClassifyAndRankTests(unittest.TestCase):
    def test_needs_review_never_enters_synthesis_or_additional_regardless_of_edition(self):
        d = _decision("nr", status="needs_review")
        result = _classify_and_rank(
            {"nr": d}, current_editions={"AS 1668.2": "2012"}, ranking_context=None, limit=3,
        )
        self.assertEqual([x["id"] for x in result.needs_review], ["nr"])
        self.assertEqual(result.synthesis, [])
        self.assertEqual(result.additional, [])
        self.assertEqual(result.earlier_edition, [])

    def test_canonical_current_edition_enters_synthesis(self):
        d = _decision("cur")
        result = _classify_and_rank(
            {"cur": d}, current_editions={"AS 1668.2": "2012"}, ranking_context=None, limit=3,
        )
        self.assertEqual([x["id"] for x in result.synthesis], ["cur"])

    def test_canonical_stale_edition_lands_in_earlier_edition_not_synthesis(self):
        d = _decision("stale")
        result = _classify_and_rank(
            {"stale": d}, current_editions={"AS 1668.2": "2021"}, ranking_context=None, limit=3,
        )
        self.assertEqual(result.synthesis, [])
        self.assertEqual(result.additional, [])
        self.assertEqual([x["id"] for x in result.earlier_edition], ["stale"])

    def test_at_least_one_current_anchor_among_several_counts_the_whole_decision_as_current(self):
        d = _decision(
            "mixed",
            anchors=[
                {"anchor_id": "a1", "document_id": "AS 1668.2-2012", "clause_ref": "4.4.3",
                 "standard_version": "2021", "standard_id": "AS 1668.2"},  # stale
                {"anchor_id": "a2", "document_id": "AS/NZS 3500.1:2021", "clause_ref": "3.3.2",
                 "standard_version": "2021", "standard_id": "AS/NZS 3500.1"},  # current
            ],
        )
        result = _classify_and_rank(
            {"mixed": d},
            current_editions={"AS 1668.2": "2012", "AS/NZS 3500.1": "2021"},
            ranking_context=None, limit=3,
        )
        self.assertEqual([x["id"] for x in result.synthesis], ["mixed"])
        self.assertEqual(result.earlier_edition, [])

    def test_unresolvable_standard_is_treated_as_not_current(self):
        # standard_id absent from current_editions entirely (as
        # _fetch_current_editions() leaves it when unresolvable).
        d = _decision("unresolved")
        result = _classify_and_rank(
            {"unresolved": d}, current_editions={}, ranking_context=None, limit=3,
        )
        self.assertEqual(result.synthesis, [])
        self.assertEqual([x["id"] for x in result.earlier_edition], ["unresolved"])

    def test_cap_splits_ranked_set_into_synthesis_and_additional(self):
        decisions = {
            f"d{i}": _decision(f"d{i}", created_at=f"2026-01-{i:02d}T00:00:00+00:00")
            for i in range(1, 6)
        }
        result = _classify_and_rank(
            decisions, current_editions={"AS 1668.2": "2012"}, ranking_context=None, limit=3,
        )
        self.assertEqual(len(result.synthesis), 3)
        self.assertEqual(len(result.additional), 2)
        # Most recent first (recency is the only active ranking tier here).
        self.assertEqual([d["id"] for d in result.synthesis], ["d5", "d4", "d3"])
        self.assertEqual([d["id"] for d in result.additional], ["d2", "d1"])

    def test_empty_grouped_input_returns_all_empty_buckets(self):
        result = _classify_and_rank({}, current_editions={}, ranking_context=None, limit=3)
        self.assertEqual(result, DecisionLookupResult())


class AllIdsTests(unittest.TestCase):
    def test_all_ids_enumerates_every_bucket(self):
        result = DecisionLookupResult(
            synthesis=[{"id": "s1"}],
            additional=[{"id": "a1"}],
            earlier_edition=[{"id": "e1"}],
            needs_review=[{"id": "n1"}],
        )
        self.assertEqual(set(result.all_ids()), {"s1", "a1", "e1", "n1"})


if __name__ == "__main__":
    unittest.main()
