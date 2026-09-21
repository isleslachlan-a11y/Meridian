"""Single Postgres connection factory for the whole project.

## Why this module exists

Before this module, eight files each hand-copied an identical `_connect()`
function: `backend/app/entitlements.py`, `backend/app/pg_store.py`,
`backend/app/profile_store.py`, `backend/app/drawings_store.py`,
`backend/app/precedent_store.py`, `backend/app/knowledge_hub_store.py`,
`backend/app/calc_chain_store.py`, `utils/knowledge_cards.py`. They happened
to agree at any given moment, but "eight copies that happen to agree" is not
a guarantee -- it's a race against the next person who fixes a bug in one of
them and doesn't know the other seven exist.

That race was lost once already. `entitlements.py` discovered that a direct
`db.{ref}.supabase.co` connection is AAAA-only (IPv6) and doesn't resolve in
every environment, and fixed it there -- but the fix never reached
`pg_store.py`, which kept the broken direct-host recipe until it 500'd every
`GET /conversations` call with an unhandled `psycopg2.OperationalError`
(surfacing in the browser as a misleading CORS error, since an unhandled
exception bypasses `CORSMiddleware` on the way out -- see CLAUDE.md's
Postgres Connections section for the full incident). A ninth, disposable
copy (`_prompt32_phase3_check.py`, repo root) was found during that
incident's follow-up STILL carrying the original broken recipe, untouched,
proving the divergence wasn't a one-off.

**The fix is not "pick the right recipe." It's "make a second recipe
structurally impossible."** This module is the only place in the whole
project that is allowed to know a Postgres host, port, or username format.
Every other module imports `get_connection()` from here. Adding a second
`_connect()`/`psycopg2.connect()` call site anywhere else -- `backend/app/`,
`utils/`, or elsewhere -- is an architectural violation, not a style
preference -- see CLAUDE.md's Hard Constraints.

Lives at the repo root, not under `backend/app/`, on purpose: it's imported
by both `backend/app/*.py` (the FastAPI layer) and `utils/knowledge_cards.py`
(shared with the Streamlit Knowledge Hub, which has no dependency on
`backend/` at all) -- the same reason `config.py`/`corpus.py`/`corpus_gate.py`
live here rather than nested under one specific consumer. Imported bare
(`from db import get_connection`), matching how those other root-level
modules are already imported from within `backend/app/`.

## Connection mode (Phase 2)

`MERIDIAN_PG_CONNECTION_MODE` selects one of three Supabase connection
paths -- see `ConnectionMode` below for what each supports. Resolution
rules, all deliberate:

- **Missing entirely** -> `_DEFAULT_MODE` ("pooler_session"), the one named,
  documented default this module permits. Set once, here -- never repeated
  as an inline default in a function signature, which is exactly the kind
  of implicit, driftable default this rule exists to prevent.
- **Set, but not one of the three valid values** -> `RuntimeError` at
  resolution time, not a warning, not a fallback to the default. An
  unrecognised value is a configuration mistake, not a preference to
  interpret charitably.
- **`pooler_transaction`, but code exists that needs session-level
  features** -> `RuntimeError` naming the conflicting feature. See
  `_SESSION_FEATURE_DEPENDENCIES` below.

**There is no fallback between modes, anywhere in this module, ever.** If
the configured mode fails to connect, `get_connection()` lets the real
`psycopg2` exception propagate unchanged. It does not catch it and retry a
different mode. A pooler outage that silently becomes a direct connection
would be an unmonitored capacity change and an invisible behaviour change --
precisely the failure mode this whole prompt exists to make structurally
impossible, not just less likely.

`resolve_mode()` is memoized (resolved once per process) so repeated
`get_connection()` calls don't re-validate on every request; `announce_mode()`
forces resolution (and therefore validation) and logs the outcome once. Call
it explicitly at process startup -- `backend/app/main.py`'s FastAPI
`lifespan()` and `utils/knowledge_cards.py`'s own module-load path both do.
It is deliberately NOT called automatically inside `get_connection()` itself:
"at startup, not at first failure" means tied to the process's own startup
hook, not to whenever the first query happens to run.
"""

from __future__ import annotations

import os
import sys
from typing import Literal
from urllib.parse import urlparse

import psycopg2

# The three connection paths Supabase actually offers -- see Phase 0's
# reconnaissance report for the full comparison. Not interchangeable:
# pooler_transaction has no session-level features (no LISTEN/NOTIFY, no
# session-scoped SET, no advisory locks, no cursors spanning transactions);
# direct is IPv6-only and does not resolve in every environment.
ConnectionMode = Literal["pooler_session", "pooler_transaction", "direct"]
_VALID_MODES: frozenset[str] = frozenset({"pooler_session", "pooler_transaction", "direct"})

ENV_VAR_NAME = "MERIDIAN_PG_CONNECTION_MODE"

_POOLER_SESSION_PORT = 5432
_POOLER_TRANSACTION_PORT = 6543
_DEFAULT_POOLER_HOST = "aws-1-ap-northeast-1.pooler.supabase.com"

# The one named default this module permits -- see this module's own
# docstring ("Connection mode") for the resolution rules around it.
_DEFAULT_MODE: ConnectionMode = "pooler_session"

# Phase 0's reconnaissance searched the whole backend for LISTEN/NOTIFY,
# advisory locks, session-scoped SET, and named cursors held across
# transactions, and found none -- this tuple is empty by design, not an
# oversight, and pooler_transaction is therefore fully usable today. If
# future code adds a session-level dependency, add a short description here
# (e.g. "pg_advisory_lock in scripts/some_migration_runner.py") so
# pooler_transaction fails fast at startup and names the actual conflict --
# never as a confusing runtime error the first time that code path is
# actually exercised under transaction-mode pooling.
_SESSION_FEATURE_DEPENDENCIES: tuple[str, ...] = ()

_resolved_mode: ConnectionMode | None = None
_mode_announced = False


def _project_ref() -> str:
    """The Supabase project ref (e.g. "abcdefgh") parsed out of
    NEXT_PUBLIC_SUPABASE_URL -- the same derivation all eight prior
    _connect() copies performed independently.
    """
    supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
    hostname = urlparse(supabase_url).hostname
    if not hostname:
        raise RuntimeError(
            f"NEXT_PUBLIC_SUPABASE_URL does not look like a URL: {supabase_url!r}"
        )
    return hostname.split(".")[0]


def resolve_mode() -> ConnectionMode:
    """Return the configured connection mode, validating and memoizing it
    on first call. See this module's own docstring ("Connection mode") for
    the exact resolution rules -- this function is their sole
    implementation; nothing else in this codebase may re-derive a mode.
    """
    global _resolved_mode
    if _resolved_mode is not None:
        return _resolved_mode

    raw = os.environ.get(ENV_VAR_NAME)
    if raw is None:
        mode: ConnectionMode = _DEFAULT_MODE
    elif raw in _VALID_MODES:
        mode = raw  # type: ignore[assignment]
    else:
        raise RuntimeError(
            f"{ENV_VAR_NAME}={raw!r} is not a recognised Postgres connection mode. "
            f"Valid values: {sorted(_VALID_MODES)}. Halting rather than guessing or "
            f"falling back -- see DEPLOY.md for the three modes and how to set this."
        )

    if mode == "pooler_transaction" and _SESSION_FEATURE_DEPENDENCIES:
        raise RuntimeError(
            f"{ENV_VAR_NAME}=pooler_transaction, but this codebase has code that "
            f"requires session-level Postgres features, which transaction-mode "
            f"pooling does not support: {', '.join(_SESSION_FEATURE_DEPENDENCIES)}. "
            f"Use 'pooler_session' or 'direct' instead, or remove the dependency."
        )

    _resolved_mode = mode
    return mode


def _connection_params(mode: ConnectionMode) -> tuple[str, int, str]:
    """(host, port, user) for the given mode -- the one place that maps a
    mode to where it actually points, shared by get_connection() (which
    uses it to connect) and announce_mode() (which uses it to log without
    connecting), so the two can never drift apart from each other.
    """
    ref = _project_ref()
    if mode == "pooler_session":
        host = os.environ.get("SUPABASE_POOLER_HOST", _DEFAULT_POOLER_HOST)
        return host, _POOLER_SESSION_PORT, f"postgres.{ref}"
    elif mode == "pooler_transaction":
        host = os.environ.get("SUPABASE_POOLER_HOST", _DEFAULT_POOLER_HOST)
        return host, _POOLER_TRANSACTION_PORT, f"postgres.{ref}"
    elif mode == "direct":
        supabase_url = os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")
        db_host = "db." + urlparse(supabase_url).hostname
        return db_host, 5432, "postgres"
    else:
        # Unreachable via resolve_mode() (already validated), but
        # get_connection() also accepts an explicit mode= argument directly
        # from a caller -- this is that path's own fail-loud guard, not a
        # second copy of resolve_mode()'s validation.
        raise ValueError(
            f"Unrecognised connection mode {mode!r}. Valid: {sorted(_VALID_MODES)}."
        )


def announce_mode() -> ConnectionMode:
    """Resolve (and therefore validate) the connection mode, log it once at
    a level that appears in production logs, and return it. Call this
    explicitly at process startup -- see this module's own docstring for
    why it is not called automatically inside get_connection().

    Idempotent: safe to call more than once (e.g. if both a startup hook
    and a health check call it), but only logs on the first call per
    process.
    """
    global _mode_announced
    mode = resolve_mode()
    if not _mode_announced:
        host, port, user = _connection_params(mode)
        print(
            f"[db] Postgres connection mode: {mode} (host={host}, port={port}, user={user})",
            file=sys.stderr,
        )
        _mode_announced = True
    return mode


def check_connection() -> None:
    """Open a real connection through the factory and run one trivial query
    (`SELECT 1`), then close it. Raises the real `psycopg2` exception
    unchanged on any failure -- never caught, never softened into a log
    line, since the entire point is to fail loudly.

    `announce_mode()` alone only validates and logs the CONFIGURED mode --
    it never actually tries to reach Postgres, so a genuinely unreachable
    database (wrong password, network egress blocked, a paused Supabase
    project) would previously go unnoticed until the first real request
    that happened to touch one of the eight Postgres-backed modules. Call
    this explicitly at process startup, right alongside `announce_mode()`
    (`backend/app/main.py`'s `lifespan()` does both), so that class of
    failure is caught at boot instead.
    """
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
    finally:
        conn.close()


def get_connection(mode: ConnectionMode | None = None, *, connect_timeout: int = 5):
    """Open a short-lived Postgres connection to Supabase in the given mode.

    One connection per call, same lifecycle every prior module already had
    -- the caller is responsible for its own cursor(s), commit/rollback, and
    close(), exactly as before. This function only ever changes WHERE the
    connection points and WHO it authenticates as; it never sets a
    connection-level cursor_factory or autocommit, since no existing caller
    needed either (confirmed: every cursor_factory in this codebase is
    applied per-cursor, via conn.cursor(cursor_factory=...), never at
    connect() time).

    mode: one of "pooler_session" / "pooler_transaction" / "direct" (see
    ConnectionMode above). Omitted (None) uses resolve_mode() -- the
    configured, validated mode for this process, memoized after the first
    call. An explicit mode= argument bypasses configuration entirely (used
    by scripts that deliberately want a specific mode regardless of
    MERIDIAN_PG_CONNECTION_MODE, e.g. a one-off `direct`-mode comparison
    during a pooler incident) -- it still fails loud on an unrecognised
    value, it just skips the session-feature guard resolve_mode() applies,
    since an explicit caller-supplied mode is a deliberate choice, not
    ambient configuration that might conflict with code it doesn't know
    about.

    Never falls back to a different mode on failure -- see this module's
    own docstring ("Connection mode"). A psycopg2 exception here propagates
    to the caller unchanged.
    """
    resolved_mode = mode if mode is not None else resolve_mode()
    host, port, user = _connection_params(resolved_mode)
    password = os.environ["SUPABASE_DATABASE_PASSWORD"]
    return psycopg2.connect(
        host=host,
        port=port,
        dbname="postgres",
        user=user,
        password=password,
        connect_timeout=connect_timeout,
        sslmode="require",
    )
