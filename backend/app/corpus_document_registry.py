"""Corpus document registry -- resolution helper (Phase 3).

Reads public.corpus_documents (0015_corpus_documents.sql). Descriptive
identity and edition ONLY -- see that migration's own header for the full
reasoning. This module answers "which document, which edition, where" and
nothing else:

  - It never reports servability, status, or trust tier -- there are no
    such columns on this table to report.
  - It never calls corpus_gate, and corpus_gate never imports from here --
    proven structurally, not just by convention, in
    tests/test_corpus_document_registry_boundary.py (grep-level, same
    pattern tests/test_firm_trust_tier_corpus_gate.py already established
    for the exact same class of boundary).
  - Clause-level position (page/bbox) is a SEPARATE, unchanged concern --
    rag.indexer.resolve_clause(document_key, clause_id), untouched by this
    module. A caller wanting both document identity AND clause position
    calls resolve_document() here first, then resolve_clause() separately
    with the document_key this function returns -- exactly the same
    two-separate-resolvers shape corpus_gate/resolve_clause already
    established for the corpus-servability/clause-position split; this adds
    a third resolver for a third, independent question, not a merge of the
    other two.
"""

from __future__ import annotations

import psycopg2.extras

from db import get_connection

_SELECT_COLUMNS = """
    id::text, tenant_id::text, corpus_id, document_key, standard_id, edition,
    amendment, title, parser, is_current, indexed_at::text, created_at::text
"""


class UnknownDocumentError(Exception):
    """No public.corpus_documents row matches the given document_key, for
    this tenant. Fail loud (this prompt's own explicit rule) rather than
    returning None -- distinct from rag.indexer.resolve_clause()'s own
    "return None, let the caller persist an unverified reference"
    convention, which exists for a different reason (a clause reference
    that's merely unconfirmed, not a document identity that's structurally
    absent from the registry). A caller wanting resolve_clause()'s softer
    behaviour for clause-level lookups already has it, unchanged, in that
    separate function."""


class UnknownStandardError(Exception):
    """No public.corpus_documents row matches the given standard_id, for
    this tenant."""


class NoCurrentEditionError(Exception):
    """standard_id resolves to at least one row for this tenant, but none
    is marked is_current -- a data-integrity gap (e.g. a transient
    reconciliation state), never silently resolved by guessing the most
    recent edition."""


def _row_or_none(conn, where: str, params: tuple) -> dict | None:
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT {_SELECT_COLUMNS} FROM public.corpus_documents WHERE {where}", params)
        row = cur.fetchone()
        return dict(row) if row else None


def resolve_document(
    tenant_id: str,
    *,
    document_key: str | None = None,
    standard_id: str | None = None,
    _conn=None,
) -> dict:
    """Resolve a public.corpus_documents row -- identity and edition only.

    Exactly one of document_key or standard_id must be given -- raises
    ValueError otherwise (ambiguous or empty request, never guessed).

    document_key: exact match (tenant_id, document_key) -- the parser's own
      document_id string, e.g. "AS/NZS 3500.4:2021". Raises
      UnknownDocumentError if no row matches.

    standard_id: resolves to whichever edition is currently marked
      is_current for this tenant, e.g. standard_id="AS/NZS 3500.4" resolves
      to whatever's currently in force, without the caller needing to know
      the exact document_key/edition string. Raises UnknownStandardError if
      standard_id has no rows at all for this tenant, or
      NoCurrentEditionError if it has rows but none is_current (a data gap,
      never silently resolved by picking the most recent one).

    Returns the full row as a dict (id, tenant_id, corpus_id, document_key,
    standard_id, edition, amendment, title, parser, is_current, indexed_at,
    created_at). No servability/status/tier field exists on this row to
    return, by design.

    _conn is a TESTING SEAM ONLY (version-aware decay's Phase 2 live
    verification, same rule as card_gate.transition()'s own _conn: never
    pass this from a real caller). Without it, this function opens and
    closes its own connection -- meaning it can never see an uncommitted row
    inserted on a caller's own separate, still-open transaction, which is
    exactly why a seam is needed here: a test proving version_decay_store.
    run_decay() end-to-end inside one rollback-only SAVEPOINT needs THIS
    function to read the test's own uncommitted synthetic corpus_documents
    row, on the SAME connection, not a fresh one that would see nothing."""
    if (document_key is None) == (standard_id is None):
        raise ValueError(
            "resolve_document() requires exactly one of document_key or standard_id, "
            f"got document_key={document_key!r}, standard_id={standard_id!r}."
        )

    owns_connection = _conn is None
    conn = _conn if _conn is not None else get_connection()
    try:
        if document_key is not None:
            row = _row_or_none(
                conn, "tenant_id = %s AND document_key = %s", (tenant_id, document_key)
            )
            if row is None:
                raise UnknownDocumentError(
                    f"No corpus_documents row for tenant_id={tenant_id!r}, "
                    f"document_key={document_key!r}."
                )
            return row

        row = _row_or_none(
            conn, "tenant_id = %s AND standard_id = %s AND is_current", (tenant_id, standard_id)
        )
        if row is not None:
            return row

        # Distinguish "standard_id doesn't exist at all" from "it exists but
        # nothing is marked current" -- two different failure modes, never
        # collapsed into one generic "not found".
        any_row = _row_or_none(conn, "tenant_id = %s AND standard_id = %s", (tenant_id, standard_id))
        if any_row is None:
            raise UnknownStandardError(
                f"No corpus_documents row for tenant_id={tenant_id!r}, standard_id={standard_id!r}."
            )
        raise NoCurrentEditionError(
            f"corpus_documents has row(s) for tenant_id={tenant_id!r}, standard_id={standard_id!r}, "
            f"but none is marked is_current."
        )
    finally:
        if owns_connection:
            conn.close()
