"""Calculation Chain -- Postgres store for calc_chains/calc_steps
(Calculation Chain Phases 2-3).

Connection construction lives in backend/app/db.py (the single Postgres
connection factory).

Input-step clause resolution flows through rag.indexer.resolve_clause() --
the ONE exact-match clause resolver in this codebase (no parallel resolver).
corpus_gate.bind_corpus() is NOT called here -- it answers a different
question (is this corpus servable to this tenant/mode at all), already
answered once per request by backend/app/context.py's get_request_context()
before any router handler runs. This module only asks "does this clause
exist, and where".

Compute steps call the EXACT SAME functions backend/app/routers/
calculators.py's POST /calculators/execute uses
(calculators.registry.get_spec(), services.calc_extraction.
normalise_confirmed_inputs()) -- in-process, not a second HTTP round-trip to
itself. No model arithmetic anywhere in this module; every compute-step
result comes from a registered, deterministic calculator function.

calc_steps has no tenant_id of its own -- scoped via chain_id ->
calc_chains.tenant_id, same pattern public.messages uses via conversation_id
(see 0002_conversations.sql). Every write here verifies chain ownership
first (_require_chain_owner), matching the shape of
pg_store.assert_conversation_owner().

Phase 3 -- finalize + versioning. Finalize freezes calc_chains/calc_steps
ONLY. It does NOT materialise anything into public.knowledge_cards -- that
was the original prompt's stated plan, deliberately deferred to a separate
Knowledge-Hub-fold follow-on where it lands alongside card_gate and
retrieval-exclusion, verified as one unit (see CLAUDE.md's "Calculation
Chain" section for the full reasoning). "Edits to a finalized chain create a
new version" is implemented as fork-on-write: add_input_step()/
add_compute_step()/add_decision_step() each call _fork_if_finalized() before
inserting -- if the target chain is already finalized, a new draft chain
(version+1) is created with the prior chain's steps copied verbatim, the
prior chain's OWN rows are never touched except setting superseded_by, and
the new step lands on the NEW chain instead. This is the whole immutability
guarantee: a finalized chain's calc_steps rows are never UPDATEd or
DELETEd by anything in this module, ever.

Workspace project reconciliation, Phase 3: calc_chains.project_id (nullable,
set at insert only -- see supabase/migrations/0013_projects_clients.sql's
own comment on why no new trigger was added). _fork_if_finalized() copies it
forward onto the new draft version alongside tenant_id/corpus_id/title --
without this, a finalized chain's project association would silently vanish
the first time a step is added to it after finalization, exactly the kind
of quiet data loss this whole module's fork-on-write design otherwise
takes care to avoid.
"""
from __future__ import annotations

import uuid as _uuid

import psycopg2.extras

from db import get_connection
from rag.indexer import resolve_clause


class ChainNotFoundError(Exception):
    """chain_id has no row, or belongs to a different tenant."""


class UnknownCalculatorError(Exception):
    """calculator_id does not match any registered calculator."""


class ChainAlreadyFinalizedError(Exception):
    """finalize() called on a chain that is already status='finalized'."""


class OrdinalContinuityError(Exception):
    """Step ordinals for a chain are not a continuous 1..N sequence, or the
    chain has no steps at all -- raised by finalize(), never silently
    tolerated."""


_CHAIN_COLUMNS = "id::text, tenant_id::text, project_id::text, corpus_id, title, status, version, superseded_by::text, created_at::text, updated_at::text"
_STEP_COLUMNS = """
    id::text, chain_id::text, ordinal, step_type, trust_tier, value, unit,
    narrative, document_id, clause_id, page, bbox, unverified_reference,
    calculator_id, execution_id::text, execution_result, created_at::text
"""


def _require_chain_owner(cur, chain_id: str, tenant_id: str) -> dict:
    cur.execute(
        f"SELECT {_CHAIN_COLUMNS} FROM public.calc_chains WHERE id = %s",
        (chain_id,),
    )
    row = cur.fetchone()
    if row is None or row["tenant_id"] != tenant_id:
        raise ChainNotFoundError(f"chain_id {chain_id!r} not found")
    return dict(row)


def _fork_if_finalized(cur, chain: dict) -> dict:
    """If `chain` is already finalized, spawn a new draft version: copy its
    steps verbatim into a fresh chain (version+1), point the prior chain's
    superseded_by at it, and return the NEW chain. If `chain` is still
    draft, returns it unchanged -- no fork, normal Phase 2 append behaviour.

    The prior chain's own calc_chains row is touched ONLY to set
    superseded_by; its calc_steps rows are never touched at all. That's the
    immutability guarantee this function exists to provide.
    """
    if chain["status"] != "finalized":
        return chain

    new_version = chain["version"] + 1
    cur.execute(
        f"""
        INSERT INTO public.calc_chains (tenant_id, project_id, corpus_id, title, status, version)
        VALUES (%s, %s, %s, %s, 'draft', %s)
        RETURNING {_CHAIN_COLUMNS}
        """,
        (chain["tenant_id"], chain["project_id"], chain["corpus_id"], chain["title"], new_version),
    )
    new_chain = dict(cur.fetchone())

    cur.execute(
        f"SELECT {_STEP_COLUMNS} FROM public.calc_steps WHERE chain_id = %s ORDER BY ordinal ASC",
        (chain["id"],),
    )
    for step in cur.fetchall():
        cur.execute(
            """
            INSERT INTO public.calc_steps
                (chain_id, ordinal, step_type, trust_tier, value, unit, narrative,
                 document_id, clause_id, page, bbox, unverified_reference,
                 calculator_id, execution_id, execution_result)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                new_chain["id"], step["ordinal"], step["step_type"], step["trust_tier"],
                step["value"], step["unit"], step["narrative"], step["document_id"],
                step["clause_id"], step["page"],
                psycopg2.extras.Json(step["bbox"]) if step["bbox"] is not None else None,
                step["unverified_reference"], step["calculator_id"], step["execution_id"],
                psycopg2.extras.Json(step["execution_result"]) if step["execution_result"] is not None else None,
            ),
        )

    cur.execute(
        "UPDATE public.calc_chains SET superseded_by = %s WHERE id = %s",
        (new_chain["id"], chain["id"]),
    )

    return new_chain


def create_chain(tenant_id: str, corpus_id: str, title: str, project_id: str | None = None) -> dict:
    """project_id is set only here, at insert -- see _fork_if_finalized()'s
    own docstring note for why no code path ever UPDATEs it afterwards."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                INSERT INTO public.calc_chains (tenant_id, project_id, corpus_id, title)
                VALUES (%s, %s, %s, %s)
                RETURNING {_CHAIN_COLUMNS}
                """,
                (tenant_id, project_id, corpus_id, title),
            )
            row = dict(cur.fetchone())
        conn.commit()
        return row
    finally:
        conn.close()


def list_chains_by_project(tenant_id: str, project_id: str) -> list[dict]:
    """Summaries only (no steps) -- for the project page's calc-snapshot
    list. Newest first. Scoped by BOTH tenant_id and project_id, not
    project_id alone -- project_id is a plain nullable FK, not itself a
    tenant boundary."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT {_CHAIN_COLUMNS} FROM public.calc_chains
                 WHERE tenant_id = %s AND project_id = %s
                 ORDER BY updated_at DESC
                """,
                (tenant_id, project_id),
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_chain_with_steps(chain_id: str, tenant_id: str) -> dict:
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            chain = _require_chain_owner(cur, chain_id, tenant_id)
            cur.execute(
                f"SELECT {_STEP_COLUMNS} FROM public.calc_steps WHERE chain_id = %s ORDER BY ordinal ASC",
                (chain_id,),
            )
            chain["steps"] = [dict(r) for r in cur.fetchall()]
        return chain
    finally:
        conn.close()


def add_input_step(
    chain_id: str,
    tenant_id: str,
    ordinal: int,
    value: str | None,
    unit: str | None,
    document_id: str | None,
    clause_id: str | None,
) -> dict:
    """Resolve (document_id, clause_id) via rag.indexer.resolve_clause().

    On a match: persist trust_tier='normative' with the resolved page/bbox.
    On no match (or no candidate reference supplied at all): persist
    trust_tier='precedent', unverified_reference=True. NEVER rejects the
    step either way -- an unresolved reference is still a valid, honestly-
    labelled precedent-tier step, not an error.

    If the target chain is already finalized, forks to a new draft version
    first (_fork_if_finalized) and the step lands on the new chain instead
    -- the returned dict's chain_id reflects that.
    """
    resolved = None
    if document_id and clause_id:
        resolved = resolve_clause(document_id, clause_id)

    if resolved is not None:
        trust_tier = "normative"
        unverified_reference = False
        page = resolved["page"]
        bbox = resolved["bbox"]
    else:
        trust_tier = "precedent"
        unverified_reference = True
        page = None
        bbox = None

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            chain = _require_chain_owner(cur, chain_id, tenant_id)
            chain = _fork_if_finalized(cur, chain)
            cur.execute(
                f"""
                INSERT INTO public.calc_steps
                    (chain_id, ordinal, step_type, trust_tier, value, unit,
                     document_id, clause_id, page, bbox, unverified_reference)
                VALUES (%s, %s, 'input', %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {_STEP_COLUMNS}
                """,
                (
                    chain["id"], ordinal, trust_tier, value, unit,
                    document_id, clause_id, page,
                    psycopg2.extras.Json(bbox) if bbox is not None else None,
                    unverified_reference,
                ),
            )
            row = dict(cur.fetchone())
        conn.commit()
        return row
    finally:
        conn.close()


def add_compute_step(
    chain_id: str,
    tenant_id: str,
    ordinal: int,
    calculator_id: str,
    inputs: dict,
) -> dict:
    """Calls the exact same functions POST /calculators/execute uses.
    Persists {calculator_id, inputs, result} on the step -- inputs are
    required for the step to be auditable (a reviewer needs to see what was
    fed to the calculator, not just what came out). execution_id is minted
    here as the step's own internal identity; the execute path has no such
    concept to borrow (confirmed in the Phase 1 report).

    Compute steps are always trust_tier='precedent' by construction -- a
    deterministic calculation is not a corpus citation, and this module
    never fabricates a resolved binding for one.

    Raises UnknownCalculatorError if calculator_id is not registered (fail
    loud, per the prompt's constraint) -- never silently swallowed.

    If the target chain is already finalized, forks first -- see
    add_input_step()'s docstring.
    """
    from calculators.registry import get_spec
    from services.calc_extraction import normalise_confirmed_inputs

    try:
        spec = get_spec(calculator_id)
    except KeyError as exc:
        raise UnknownCalculatorError(f"Unknown calculator: {calculator_id!r}") from exc

    normalised = normalise_confirmed_inputs(spec, inputs)
    result = spec.fn(**normalised)
    execution_id = str(_uuid.uuid4())

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            chain = _require_chain_owner(cur, chain_id, tenant_id)
            chain = _fork_if_finalized(cur, chain)
            cur.execute(
                f"""
                INSERT INTO public.calc_steps
                    (chain_id, ordinal, step_type, trust_tier, calculator_id,
                     execution_id, execution_result)
                VALUES (%s, %s, 'compute', 'precedent', %s, %s, %s)
                RETURNING {_STEP_COLUMNS}
                """,
                (
                    chain["id"], ordinal, calculator_id, execution_id,
                    psycopg2.extras.Json({"inputs": inputs, "result": result}),
                ),
            )
            row = dict(cur.fetchone())
        conn.commit()
        return row
    finally:
        conn.close()


def add_decision_step(chain_id: str, tenant_id: str, ordinal: int, narrative: str) -> dict:
    """Narrative-only, always trust_tier='precedent' (also enforced at the
    DB layer by calc_steps_decision_not_normative -- this is belt-and-braces,
    not the sole guard). Forks first if the target chain is finalized -- see
    add_input_step()'s docstring."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            chain = _require_chain_owner(cur, chain_id, tenant_id)
            chain = _fork_if_finalized(cur, chain)
            cur.execute(
                f"""
                INSERT INTO public.calc_steps (chain_id, ordinal, step_type, trust_tier, narrative)
                VALUES (%s, %s, 'decision', 'precedent', %s)
                RETURNING {_STEP_COLUMNS}
                """,
                (chain["id"], ordinal, narrative),
            )
            row = dict(cur.fetchone())
        conn.commit()
        return row
    finally:
        conn.close()


def _validate_ordinal_continuity(ordinals: list[int]) -> None:
    if not ordinals:
        raise OrdinalContinuityError("chain has no steps -- cannot finalize an empty chain")
    expected = list(range(1, len(ordinals) + 1))
    if sorted(ordinals) != expected:
        raise OrdinalContinuityError(
            f"step ordinals are not a continuous 1..N sequence: got {sorted(ordinals)}, expected {expected}"
        )


def finalize_chain(chain_id: str, tenant_id: str) -> dict:
    """Validates ordinal continuity, then freezes the chain (status =
    'finalized'). Does NOT write into public.knowledge_cards -- see this
    module's own docstring and CLAUDE.md's "Calculation Chain" section for
    why that's deferred to a later, separate prompt.

    Raises ChainAlreadyFinalizedError if the chain is already finalized
    (finalize is not idempotent -- calling it twice on the same chain is a
    caller error, not a no-op) and OrdinalContinuityError if the steps
    aren't a clean 1..N sequence (e.g. a gap left by a failed step insert
    that never persisted).
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            chain = _require_chain_owner(cur, chain_id, tenant_id)
            if chain["status"] == "finalized":
                raise ChainAlreadyFinalizedError(f"chain {chain_id!r} is already finalized")

            cur.execute(
                "SELECT ordinal FROM public.calc_steps WHERE chain_id = %s",
                (chain_id,),
            )
            ordinals = [r["ordinal"] for r in cur.fetchall()]
            _validate_ordinal_continuity(ordinals)

            cur.execute(
                f"""
                UPDATE public.calc_chains SET status = 'finalized', updated_at = now()
                 WHERE id = %s
                RETURNING {_CHAIN_COLUMNS}
                """,
                (chain_id,),
            )
            updated = dict(cur.fetchone())

            cur.execute(
                f"SELECT {_STEP_COLUMNS} FROM public.calc_steps WHERE chain_id = %s ORDER BY ordinal ASC",
                (chain_id,),
            )
            updated["steps"] = [dict(r) for r in cur.fetchall()]
        conn.commit()
        return updated
    finally:
        conn.close()
