"""card_gate -- the sole authority for tenant knowledge status transitions.

Same relationship to firm knowledge that corpus_gate.py has to the standards
corpus: card_gate is the ONE place a card's status is ever allowed to
change. It is deliberately NOT consulted by corpus_gate, does not modify
corpus_gate, and never influences normative binding -- corpus_gate answers
"is this corpus servable"; card_gate answers "has a tenant knowledge card
been reviewed/approved enough to be canonical." Two independent authorities,
never merged, same discipline this codebase already applies to
corpus_gate/resolve_clause/resolve_document (three separate resolvers for
three separate questions, never calling each other).

Public surface: transition() -- the one function that WRITES a card's
status, plus get_transition_history() -- a plain read against
card_transitions, added in Phase 3 because it naturally belongs with the
table this module already owns (same "the module that writes a table also
serves its own reads" shape pg_store.py already has for
conversations/messages). The review queue is a different, decision_records-
specific query (list decisions by status) and lives in
decision_record_store.py instead, not here.

── The 8-edge status machine (also mirrored, independently, in
   0019_card_gate.sql's card_transitions_pair_check CHECK constraint -- kept
   in sync by convention, same "two places, documented" duality already
   used elsewhere in this codebase, e.g. document_intake_store.py's
   SOURCE_TYPE_TIER_MAP vs. its own DB CHECKs) ──────────────────────────────

    candidate    -> reviewed      requires can_review
    candidate    -> rejected      can_review OR can_approve, note required
    reviewed     -> canonical     requires can_approve, same-card separation
    reviewed     -> rejected      can_review OR can_approve, note required
    canonical    -> needs_review  system actor, OR can_approve, note required
    needs_review -> canonical     requires can_approve, note required
    needs_review -> superseded    only via a successor card already at canonical
    canonical    -> superseded    only via a successor card already at canonical

── card_kind: 'decision' is real; 'calc_snapshot' is registered, not
   reachable ────────────────────────────────────────────────────────────────
'decision' maps to public.decision_records, a real table with real rows.
'calc_snapshot' is accepted by every VALUE-level check in this module (it
will never raise UnknownCardKindError) but has no backing table -- there is
no real calc_snapshot card anywhere in this schema yet. That materialisation
(a finalized calc_chain producing a separate card row) was always deferred
to a later, separate Knowledge-Hub-fold prompt (see calc_chain_store.py's
own Phase 3 comment and CLAUDE.md's "Calculation Chain" section) --
public.calc_chains.status (draft/finalized) is its own complete,
already-built lifecycle and is never touched by this module. Calling
transition("calc_snapshot", ...) today raises CardKindNotYetImplementedError
-- a distinct, honest signal from "unknown kind," by design, not an
oversight.

── Same-card separation ────────────────────────────────────────────────────
Checked ONLY on the reviewed -> canonical edge (the one edge the prompt's
own rule names): if the acting user is found to have authored THIS card's
own prior candidate -> reviewed transition (queried directly against
card_transitions, not cached or assumed), the reviewed -> canonical attempt
is rejected with SameCardSeparationError. No override exists -- confirmed at
Phase 0, no tenant-level bypass setting was wanted.

── Capabilities are always re-resolved from the database, never trusted from
   the caller ────────────────────────────────────────────────────────────
transition() takes tenant_id/actor_user_id (raw ids), not a pre-resolved
capability object -- it queries public.app_users itself for the current
can_review/can_approve values on every call. A caller passing stale or
spoofed capability booleans is structurally impossible, not just
discouraged.

── The DB backstop (0019_card_gate.sql) ────────────────────────────────────
Every real status UPDATE this module performs is preceded, in the SAME
transaction, by SET LOCAL app.pending_transition_id = <the transition row's
own id>, then the card_transitions INSERT, then the status UPDATE -- in that
exact order. decision_records_status_transition_guard (the trigger) requires
that EXACT row to exist with matching card_id/from_status/to_status before
allowing the status UPDATE through. This is a genuine backstop, not
redundant with this module's own Python-level checks: a bug in this module,
or a future direct SQL script bypassing it entirely, cannot silently move a
card's status without leaving the matching audit row behind.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Literal

import psycopg2.extras

from db import get_connection

# ── Closed sets -- fail loud on anything outside them ───────────────────────

_KNOWN_CARD_KINDS = frozenset({"decision", "calc_snapshot"})
_KNOWN_STATUSES = frozenset(
    {"candidate", "reviewed", "canonical", "needs_review", "superseded", "rejected"}
)
_KNOWN_ACTOR_KINDS = frozenset({"user", "system"})

# card_kind -> real backing table. 'calc_snapshot' is deliberately absent --
# see module docstring.
_CARD_KIND_TABLE_MAP: dict[str, str] = {
    "decision": "decision_records",
}


# ── Exceptions ───────────────────────────────────────────────────────────────


class CardGateError(Exception):
    """Base class for every error this module raises."""


class UnknownCardKindError(CardGateError):
    """card_kind is not in _KNOWN_CARD_KINDS."""


class UnknownStatusError(CardGateError):
    """to_status is not in _KNOWN_STATUSES."""


class UnknownActorKindError(CardGateError):
    """actor_kind is not 'user' or 'system'."""


class CardKindNotYetImplementedError(CardGateError):
    """card_kind is recognised (won't raise UnknownCardKindError) but has no
    real backing table yet -- today, only 'calc_snapshot'. See module
    docstring for why this is a distinct, honest signal, not a bug."""


class CardNotFoundError(CardGateError):
    """No row for card_id in this card_kind's table, for this tenant."""


class IllegalTransitionError(CardGateError):
    """(from_status, to_status) is not one of the 8 machine edges."""


class InsufficientCapabilityError(CardGateError):
    """The actor lacks the capability this edge requires, is not a member of
    the tenant, or (for canonical -> needs_review) is a user actor attempting
    an edge that requires can_approve and does not hold it -- note this edge
    ALSO permits a system actor, checked separately."""


class SameCardSeparationError(CardGateError):
    """The acting user authored this SAME card's candidate -> reviewed
    transition and may not also author its reviewed -> canonical transition."""


class NoteRequiredError(CardGateError):
    """This edge requires a non-empty note and none (or a whitespace-only
    one) was given."""


class InvalidSuccessorError(CardGateError):
    """successor_card_id is missing for a transition to 'superseded', present
    for a transition to anything else, or does not resolve to a real,
    same-tenant, same-kind card already at 'canonical'."""


# ── The status machine ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class _TransitionRule:
    requires_any_of: frozenset[str] = field(default_factory=frozenset)
    note_required: bool = False
    allow_system_actor: bool = False
    same_card_separation: bool = False


_STATUS_MACHINE: dict[tuple[str, str], _TransitionRule] = {
    ("candidate", "reviewed"): _TransitionRule(requires_any_of=frozenset({"can_review"})),
    ("candidate", "rejected"): _TransitionRule(
        requires_any_of=frozenset({"can_review", "can_approve"}), note_required=True
    ),
    ("reviewed", "canonical"): _TransitionRule(
        requires_any_of=frozenset({"can_approve"}), same_card_separation=True
    ),
    ("reviewed", "rejected"): _TransitionRule(
        requires_any_of=frozenset({"can_review", "can_approve"}), note_required=True
    ),
    ("canonical", "needs_review"): _TransitionRule(
        requires_any_of=frozenset({"can_approve"}), note_required=True, allow_system_actor=True
    ),
    ("needs_review", "canonical"): _TransitionRule(
        requires_any_of=frozenset({"can_approve"}), note_required=True
    ),
    ("needs_review", "superseded"): _TransitionRule(),
    ("canonical", "superseded"): _TransitionRule(),
}


def transition(
    card_kind: str,
    card_id: str,
    to_status: str,
    *,
    tenant_id: str,
    actor_kind: Literal["user", "system"] = "user",
    actor_user_id: str | None = None,
    note: str | None = None,
    successor_card_id: str | None = None,
    _conn=None,
) -> dict:
    """The one place a card's status is ever allowed to change.

    actor_kind='system' is for automated transitions (the future decay
    prompt's own canonical -> needs_review) -- actor_user_id MUST be None in
    that case. actor_kind='user' requires a real actor_user_id; capabilities
    are looked up live from public.app_users, never trusted from the caller.

    successor_card_id is required for, and only for, to_status='superseded'
    -- the successor must already be a real, same-tenant row of the SAME
    card_kind, already at 'canonical'. Raises InvalidSuccessorError
    otherwise.

    _conn is a TESTING SEAM ONLY -- never pass this from a real caller (no
    API route ever should). decision_records rows are permanent
    (decision_records_undeletable) and this function commits its own
    connection by default, so a normal test run of this real function would
    otherwise leave permanent rows behind on every run, exactly the problem
    tests/test_decision_records_live.py's own header comment describes for
    decision_record_store.py. When _conn is given, this function uses that
    connection instead of opening its own, and does NOT commit or close it
    -- transaction control (including SET LOCAL's own transaction-scoped
    lifetime) stays entirely with the caller, so a test can wrap a real call
    to this real function in its own SAVEPOINT/ROLLBACK and prove the actual
    Python capability/same-card-separation logic, not just the underlying
    SQL, without ever committing test data. See tests/test_card_gate_live.py.

    Raises (see each class's own docstring): UnknownCardKindError,
    UnknownStatusError, UnknownActorKindError, CardKindNotYetImplementedError,
    CardNotFoundError, IllegalTransitionError, InsufficientCapabilityError,
    SameCardSeparationError, NoteRequiredError, InvalidSuccessorError.

    Returns {"card": <the updated row, dict>, "transition_id": str,
    "from_status": str, "to_status": str}.
    """
    if card_kind not in _KNOWN_CARD_KINDS:
        raise UnknownCardKindError(
            f"Unrecognised card_kind {card_kind!r}. Known kinds: {sorted(_KNOWN_CARD_KINDS)}."
        )
    if to_status not in _KNOWN_STATUSES:
        raise UnknownStatusError(
            f"Unrecognised status {to_status!r}. Known statuses: {sorted(_KNOWN_STATUSES)}."
        )
    if actor_kind not in _KNOWN_ACTOR_KINDS:
        raise UnknownActorKindError(
            f"Unrecognised actor_kind {actor_kind!r}. Known kinds: {sorted(_KNOWN_ACTOR_KINDS)}."
        )
    if actor_kind == "user" and not actor_user_id:
        raise CardGateError("actor_user_id is required when actor_kind='user'.")
    if actor_kind == "system" and actor_user_id is not None:
        raise CardGateError("actor_user_id must be None when actor_kind='system'.")
    if (to_status == "superseded") != (successor_card_id is not None):
        raise InvalidSuccessorError(
            "successor_card_id is required for, and only for, a transition to 'superseded'."
        )

    if card_kind not in _CARD_KIND_TABLE_MAP:
        raise CardKindNotYetImplementedError(
            f"card_kind={card_kind!r} is a recognised kind but has no real backing table yet."
        )
    table = _CARD_KIND_TABLE_MAP[card_kind]

    owns_connection = _conn is None
    conn = _conn if _conn is not None else get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"SELECT id, tenant_id, status FROM public.{table} WHERE id = %s AND tenant_id = %s "
                f"FOR UPDATE",
                (card_id, tenant_id),
            )
            row = cur.fetchone()
            if row is None:
                raise CardNotFoundError(
                    f"{card_kind} {card_id!r} not found for tenant {tenant_id!r}."
                )
            from_status = row["status"]

            edge = (from_status, to_status)
            rule = _STATUS_MACHINE.get(edge)
            if rule is None:
                raise IllegalTransitionError(
                    f"{card_kind}: {from_status!r} -> {to_status!r} is not a legal transition."
                )

            if actor_kind == "system":
                if not rule.allow_system_actor:
                    raise InsufficientCapabilityError(
                        f"{from_status!r} -> {to_status!r} does not permit a system actor."
                    )
            else:
                cur.execute(
                    "SELECT can_review, can_approve FROM public.app_users "
                    "WHERE user_id = %s AND tenant_id = %s",
                    (actor_user_id, tenant_id),
                )
                cap_row = cur.fetchone()
                if cap_row is None:
                    raise InsufficientCapabilityError(
                        f"actor {actor_user_id!r} is not a member of tenant {tenant_id!r}."
                    )
                actor_caps = {
                    cap for cap, held in
                    (("can_review", cap_row["can_review"]), ("can_approve", cap_row["can_approve"]))
                    if held
                }
                if rule.requires_any_of and not (actor_caps & rule.requires_any_of):
                    raise InsufficientCapabilityError(
                        f"{from_status!r} -> {to_status!r} requires one of "
                        f"{sorted(rule.requires_any_of)}; actor has {sorted(actor_caps)}."
                    )

                if rule.same_card_separation:
                    cur.execute(
                        "SELECT 1 FROM public.card_transitions "
                        "WHERE card_kind = %s AND card_id = %s AND to_status = 'reviewed' "
                        "AND actor_id = %s LIMIT 1",
                        (card_kind, card_id, actor_user_id),
                    )
                    if cur.fetchone() is not None:
                        raise SameCardSeparationError(
                            f"actor {actor_user_id!r} reviewed this card and may not also approve it."
                        )

            if rule.note_required and not (note and note.strip()):
                raise NoteRequiredError(
                    f"{from_status!r} -> {to_status!r} requires a non-empty note."
                )

            if to_status == "superseded":
                cur.execute(
                    f"SELECT status, tenant_id FROM public.{table} WHERE id = %s",
                    (successor_card_id,),
                )
                succ = cur.fetchone()
                if succ is None or str(succ["tenant_id"]) != str(tenant_id):
                    raise InvalidSuccessorError(
                        f"successor_card_id {successor_card_id!r} not found for this tenant."
                    )
                if succ["status"] != "canonical":
                    raise InvalidSuccessorError(
                        f"successor_card_id {successor_card_id!r} must already be 'canonical' "
                        f"(is {succ['status']!r})."
                    )

            transition_id = str(uuid.uuid4())
            cur.execute("SET LOCAL app.pending_transition_id = %s", (transition_id,))
            cur.execute(
                """
                INSERT INTO public.card_transitions
                    (id, tenant_id, card_kind, card_id, from_status, to_status,
                     actor_kind, actor_id, note)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    transition_id, tenant_id, card_kind, card_id, from_status, to_status,
                    actor_kind, actor_user_id, note,
                ),
            )

            if to_status == "superseded":
                # Only decision_records has a superseded_by column today --
                # a second real card_kind would need this generalised.
                cur.execute(
                    f"UPDATE public.{table} SET status = %s, superseded_by = %s "
                    f"WHERE id = %s RETURNING *",
                    (to_status, successor_card_id, card_id),
                )
            else:
                cur.execute(
                    f"UPDATE public.{table} SET status = %s WHERE id = %s RETURNING *",
                    (to_status, card_id),
                )
            updated = dict(cur.fetchone())
        if owns_connection:
            conn.commit()
    finally:
        if owns_connection:
            conn.close()

    return {
        "card": updated,
        "transition_id": transition_id,
        "from_status": from_status,
        "to_status": to_status,
    }


def get_transition_history(card_kind: str, card_id: str, tenant_id: str) -> list[dict]:
    """Every card_transitions row for this card, oldest first, tenant-scoped.
    card_transitions is append-only, so this is the complete, permanent
    audit trail -- nothing is ever missing or overwritten.

    Raises UnknownCardKindError for a card_kind outside _KNOWN_CARD_KINDS --
    same fail-loud posture as transition() itself, even though this is a
    read; an unrecognised kind is a caller bug either way. Does not raise
    CardKindNotYetImplementedError for 'calc_snapshot' -- a read is harmless
    even for a kind with no real rows yet (it correctly returns an empty
    list), unlike transition() itself, which would attempt a real write to
    a table that doesn't exist for that kind.
    """
    if card_kind not in _KNOWN_CARD_KINDS:
        raise UnknownCardKindError(
            f"Unrecognised card_kind {card_kind!r}. Known kinds: {sorted(_KNOWN_CARD_KINDS)}."
        )

    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id::text, tenant_id::text, card_kind, card_id::text, from_status,
                       to_status, actor_kind, actor_id::text, note, created_at
                  FROM public.card_transitions
                 WHERE card_kind = %s AND card_id = %s AND tenant_id = %s
                 ORDER BY created_at ASC
                """,
                (card_kind, card_id, tenant_id),
            )
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
