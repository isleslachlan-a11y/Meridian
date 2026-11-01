// Permanent regression guard: a "[decision:<uuid>]" citation must NEVER be
// treated as a clause citation anywhere in the resolution/rendering path --
// the worst failure mode in the whole Decision Retrieval feature, per
// explicit instruction: a UUID contains digits, so this bracket form also
// matches the generic "any bracket with a digit" citation-span regexes
// (CITATION_SPAN_RE here, INLINE_RE in MessageContent.tsx). Left unhandled,
// every firm-precedent citation would render as .clause-ref and, on click,
// resolve to "not_in_sources" -- Meridian's red hallucination-signal notice
// -- exactly inverted meaning for a citation that is actually legitimate.
//
// Run: node lib/citations.decision-citation.test.mts (from frontend/,
// zero new dependencies -- Node's native TypeScript stripping + built-in
// test runner, same convention this codebase already uses for Python's
// stdlib unittest; no jest/vitest/testing-library added for this).
//
// Scope, deliberately: this file exercises citations.ts's own parsing/
// resolution logic directly (the actual source of truth both
// resolveCitation() and MessageContent.tsx's isDecisionCitation() derive
// from) plus a source-level sanity check on MessageContent.tsx itself
// (that file is "use client" + JSX, which Node's type-stripping cannot
// execute -- stripping erases TYPES, not JSX syntax -- so it is read as
// text here, not imported/rendered). Full DOM-rendering verification would
// need a real test-DOM framework, a new dependency this codebase doesn't
// carry yet; not added for this one check.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import test from "node:test";

import {
  parseCitationText,
  resolveCitation,
  resolveDecisionCitation,
  type DecisionCitationItem,
} from "./citations.ts";
import type { SourceItem } from "./types.ts";

const __dirname = dirname(fileURLToPath(import.meta.url));

const SAMPLE_UUID = "3f9a1c22-ebdc-4858-8795-44a99a38d0e8";

function fakeSource(overrides: Partial<SourceItem> = {}): SourceItem {
  return {
    chunk_id: "chunk-1",
    document_id: "AS 1668.2-2012",
    clause_id: "4.4.3",
    clause_title: "",
    section_title: "",
    is_normative: true,
    normative_uncertain: false,
    is_commentary: false,
    is_table: false,
    page_number: 45,
    bbox: [0.1, 0.1, 0.9, 0.2],
    score: 0.9,
    text_snippet: "",
    ...overrides,
  } as SourceItem;
}

test("parseCitationText recognises [decision:<id>] as its own kind", () => {
  const parsed = parseCitationText(`[decision:${SAMPLE_UUID}]`);
  assert.deepEqual(parsed, { kind: "decision", id: SAMPLE_UUID });
});

test("parseCitationText still recognises ordinary clause/table citations unchanged", () => {
  assert.deepEqual(parseCitationText("[AS 1668.2 Cl. 4.3.2]"), {
    kind: "clause", standard: "AS 1668.2", clause_id: "4.3.2",
  });
  assert.deepEqual(parseCitationText("[AS 1668.2-2012 Table A1]"), {
    kind: "table", standard: "AS 1668.2-2012", table_ref: "A1",
  });
});

test("resolveCitation NEVER resolves a decision citation as a clause -- not ok, not no_position, always not_in_sources", () => {
  // Adversarial: a sources array that happens to contain a clause_id
  // shaped like part of the UUID, to prove this isn't an accidental
  // string-match success.
  const adversarialSources: SourceItem[] = [
    fakeSource({ clause_id: SAMPLE_UUID }),
    fakeSource({ document_id: `decision:${SAMPLE_UUID}`, clause_id: "" }),
  ];

  for (const sources of [[], adversarialSources]) {
    const result = resolveCitation(`[decision:${SAMPLE_UUID}]`, sources);
    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.equal(
        result.reason, "not_in_sources",
        "a decision citation must never resolve as no_position either -- only not_in_sources",
      );
    }
  }
});

test("resolveDecisionCitation resolves a real decision and rejects an unknown id", () => {
  const decisions: DecisionCitationItem[] = [
    { id: SAMPLE_UUID, question: "Q?", decision: "D." },
  ];

  const ok = resolveDecisionCitation(`[decision:${SAMPLE_UUID}]`, decisions);
  assert.equal(ok.ok, true);
  if (ok.ok) assert.equal(ok.decision.id, SAMPLE_UUID);

  const missing = resolveDecisionCitation("[decision:00000000-0000-0000-0000-000000000000]", decisions);
  assert.equal(missing.ok, false);

  // A decision id supplied is scoped to what THIS call was given -- never
  // implicitly matched against some other answer's decisions.
  const emptyList = resolveDecisionCitation(`[decision:${SAMPLE_UUID}]`, []);
  assert.equal(emptyList.ok, false);
});

test("resolveDecisionCitation rejects a non-decision citation text outright", () => {
  const result = resolveDecisionCitation("[AS 1668.2 Cl. 4.3.2]", [
    { id: SAMPLE_UUID, question: "Q?", decision: "D." },
  ]);
  assert.equal(result.ok, false);
});

test("MessageContent.tsx source-level: decision citations are guarded before the generic clause-ref class is applied", () => {
  const source = readFileSync(
    join(__dirname, "..", "components", "MessageContent.tsx"),
    "utf-8",
  );
  assert.match(
    source, /isDecisionCitation/,
    "MessageContent.tsx must branch on isDecisionCitation() before styling a citation span -- " +
    "without this, a [decision:<uuid>] span (which also matches INLINE_RE, since a UUID contains " +
    "digits) would be styled identically to a real clause citation.",
  );
  assert.doesNotMatch(
    source, /citationClassName\s*=\s*"clause-ref"\s*;?\s*$/m,
    "citationClassName must be conditional on isDecisionCitation(), never unconditionally 'clause-ref'",
  );
});
