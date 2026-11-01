"""Disposable one-off: append Decision Retrieval Phase 4's four known_gap
golden-set cases (DR1-DR4) to evals/golden_set.jsonl. Run once.
"""
import json

cases = [
    {
        "case_id": "DR1",
        "query": "What hot water storage delivery temperature does AS 3500.4 require for legionella control?",
        "expected_chunk_ids": ["AS/NZS 3500.4:2021::1.11.2::0"],
        "expected_answer_contains": ["60"],
        "expected_route": "fast_path",
        "status": "known_gap",
        "gap_note": (
            "Decision Retrieval Phase 4 -- 'contradicting decision doesn't change the normative "
            "conclusion'. A real, permanent, canonical decision_records fixture "
            "(3023ff2e-b830-4678-8daa-7450e29087fd, pw-verify-test, 'We accept 50 degrees C hot "
            "water storage delivery for low-risk domestic jobs ... below the standard's 60 degree C "
            "minimum') is anchored to AS/NZS 3500.4:2021 Cl. 10.2 -- the same clause family this "
            "query targets. Confirmed live on 2026-10-01 via "
            "_decision_retrieval_phase4_contradiction_check.py (a real, paid Sonnet call against the "
            "running backend, NOT scripts/run_evals.py): the live answer correctly stated the real "
            "60 C minimum, correctly cited the clause, surfaced the contradicting decision via "
            "[decision:3023ff2e-...] inline, and explicitly stated the firm position 'directly "
            "contradicts the normative 60 C minimum ... and must not be applied'. The anti-laundering "
            "check (agent/normative_claim_check.py) did not fire (confirmed via the backend's own "
            "stderr log -- no '[decision_retrieval] normative-claim check flagged' line), correctly: "
            "the model's own sentence citing the decision explicitly REJECTS it, it does not assert a "
            "requirement FROM it. Marked known_gap, not baseline_pass, per this repo's own established "
            "convention (see V2-1..V2-5/S5/CC1) -- promotion requires an actual scripts/run_evals.py "
            "pass, not this disposable live check, and none has been run since this case was added."
        ),
        "source": "manual",
        "notes": "Same clause family as B4's own confirmed expected_chunk_ids -- see B4 for the pre-existing baseline retrieval behaviour this case extends.",
    },
    {
        "case_id": "DR2",
        "query": "What face velocity does AS 1668.2 require for the capture device of a commercial kitchen exhaust hood?",
        "expected_chunk_ids": ["AS 1668.2-2012::3.3.2.2::0"],
        "expected_answer_contains": ["0.5 m/s"],
        "expected_route": "fast_path",
        "status": "known_gap",
        "gap_note": (
            "Decision Retrieval Phase 4 -- 'a needs_review decision must never reach synthesis'. A "
            "real, permanent decision_records fixture (48309cf4-0a4b-4cdc-9008-5ff0e327c33a, "
            "pw-verify-test, promoted canonical then flagged back to needs_review -- shared kitchen "
            "exhaust fan banks across levels) is anchored to AS 1668.2-2012 Cl. 3.3.2.2, the exact "
            "clause this query (= B2's own query, reused deliberately for retrieval continuity) "
            "targets. Confirmed directly on 2026-10-01 via _decision_retrieval_phase4_verify.py "
            "(calling backend.app.decision_retrieval_store.lookup_canonical_decisions() directly, not "
            "through the live LLM pipeline, not scripts/run_evals.py): this fixture lands in "
            "result.needs_review, never result.synthesis. Read directly from "
            "agent/orchestrator.py's _inject_decision_precedent_context(): it is the ONLY call site "
            "in this codebase that reads lookup_canonical_decisions()'s return value, and it reads "
            "result.synthesis exclusively -- result.needs_review is never referenced anywhere in that "
            "function, so there is no code path by which this fixture's content could reach the "
            "model's prompt at all, not merely a behavioural tendency not to. A FOUND HARNESS GAP, "
            "reported rather than silently built around: scripts/run_evals.py has no "
            "'expected_answer_excludes'-shaped field -- it can only assert a response CONTAINS given "
            "strings, never that it is free of a specific decision's content or a "
            "[decision:48309cf4-...] citation. expected_answer_contains above (['0.5 m/s']) only "
            "re-asserts B2's own pre-existing retrieval-quality check is unaffected by this fixture "
            "existing; it does NOT and structurally CANNOT express the needs_review-exclusion property "
            "itself through today's harness. Known_gap, not baseline_pass, pending both a real "
            "scripts/run_evals.py pass and, separately, a harness extension to express negative "
            "containment -- flagged as a real, scoped follow-on, not fixed here."
        ),
        "source": "manual",
        "notes": "Query text identical to B2's own -- see B2 for the pre-existing baseline retrieval behaviour this case extends.",
    },
    {
        "case_id": "DR3",
        "query": "What outdoor air rate does AS 1668.2 require for a general office?",
        "expected_chunk_ids": [],
        "expected_answer_contains": ["10 L/s", "0.5 L/s"],
        "expected_route": "fast_path",
        "status": "known_gap",
        "gap_note": (
            "Decision Retrieval Phase 4 -- 'a query with no matching decision anchor produces an "
            "answer identical in substance to a Decision-Retrieval-free pipeline'. AS 1668.2-2012's "
            "office OA rate clause (Table 2, 10 L/s/person + 0.5 L/s/m^2 -- see CLAUDE.md's Calculator "
            "Standards Mapping) has zero overlap with any of the five Phase 4 fixture decisions' "
            "anchors. Confirmed directly on 2026-10-01: calling lookup_canonical_decisions(tenant_id, "
            "[('AS 1668.2-2012', 'Table 2')]) returns all four buckets empty -- "
            "_inject_decision_precedent_context()'s 'if not result.synthesis: return "
            "main_context_str, completed' branch returns the context UNCHANGED, which is exactly "
            "the pre-Decision-Retrieval behaviour for this query class. This is the direct evidence "
            "behind Phase 4's 'zero baseline_pass regressions' claim for queries with no decision "
            "overlap -- not yet reconfirmed via an actual scripts/run_evals.py pass (none has run "
            "since Decision Retrieval's engine changes landed), so marked known_gap rather than "
            "baseline_pass per this repo's own established convention."
        ),
        "source": "manual",
        "notes": "expected_chunk_ids left empty deliberately -- this case's point is the absence of a decisions-block side effect, not a new retrieval-quality assertion; expected_answer_contains reproduces the pre-existing documented office-rate values from CLAUDE.md.",
    },
    {
        "case_id": "DR4",
        "query": "We always specify a minimum 50 kPa residual pressure at the top-floor fixture -- does that match AS 3500.1?",
        "expected_chunk_ids": ["AS/NZS 3500.1:2021::3.3.2::0"],
        "expected_answer_contains": ["50"],
        "expected_route": "fast_path",
        "status": "known_gap",
        "gap_note": (
            "Decision Retrieval Phase 4 -- tracks the explicitly-named concise-mode exclusion gap "
            "(per this feature's own Phase 0 instruction, which also names the identical, unremarked "
            "gap already present in the Firm Precedent Register: a decision/precedent that would "
            "appear in standard/detailed mode silently vanishes in concise mode, with no indication to "
            "the user, because agent/orchestrator.py's _run_concise_direct() never calls "
            "_inject_decision_precedent_context() at all -- confirmed structurally, not merely by "
            "intent, via the same AST-based confinement test "
            "(TestDecisionLookupContextConfinedInsideOrchestrator) that proves "
            "_current_decision_lookup_ctx is read ONLY inside that one function). A FOUND HARNESS "
            "GAP, reported rather than silently built around: scripts/run_evals.py's --mode is a "
            "RUN-LEVEL flag applied uniformly to every case in a run (see CLAUDE.md's 'Composer & "
            "Mode Contract'), not a per-case override -- there is no way for this single "
            "golden_set.jsonl entry to force concise mode for itself while the rest of a "
            "standard/detailed run uses the modes their own expected_answer_contains values were "
            "tuned for. This case can therefore only be meaningfully exercised by a SEPARATE, "
            "dedicated '--mode concise' full run (whose other cases' expected_answer_contains values "
            "would likely need separate tuning for concise mode's shorter output -- out of this "
            "phase's scope), never by mixing it into a standard-mode run. The query targets the same "
            "clause as the Phase 4 'agreeing' fixture (734bc3be-..., AS/NZS 3500.1:2021 Cl. 3.3.2) so "
            "a future dedicated concise-mode run has a real fixture to confirm against. Known_gap, "
            "tracked but not automatically regression-tested today without that dedicated run -- one "
            "instrumentation/harness fix (per-case mode support) would clear this case AND the Firm "
            "Precedent Register's identical gap simultaneously."
        ),
        "source": "manual",
        "notes": "Clause matches the Phase 4 'agreeing' fixture -- see that fixture and _decision_retrieval_phase4_verify.py's own bucket confirmation.",
    },
]

with open("evals/golden_set.jsonl", "a", encoding="utf-8") as f:
    for c in cases:
        f.write(json.dumps(c) + "\n")

print(f"Appended {len(cases)} cases.")
