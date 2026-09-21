"""Silent failure audit, Phase 4 -- deliberate verification that Phases 1-3
actually behave as designed, not just that they compile and that a happy-path
run passed once.

Disposable harness, same convention as _prompt31_phase2_gate_integrity_check.py
and friends -- run once, not imported by anything else, safe to delete once
this phase is signed off.

Three checks, each printed PASS/FAIL, none of which touch real Postgres data
or spend real Anthropic API budget:

1. Force pg_store.persist_query() AND usage_logger.log_query_response() to
   raise (via monkeypatch) during a synthetic dual_logging.log_completed_query()
   call. Confirms: the call still returns normally (never raises -- a
   persistence failure must not fail the user's already-completed query),
   returns (None, None), and persistence_failures' per-operation counters
   both increment. utils.query_logger.log_query() is also monkeypatched to a
   no-op for this check only, so no synthetic test row lands in the real
   logs/query_log.jsonl and skews check 2 below.

2. Re-run the Phase 2 reconciliation script's own dry-run logic and confirm
   0 records remain reconcilable -- idempotency, re-verified after Phase 3's
   own live testing added nothing new to reconcile.

3. Monkeypatch pg_store.get_connection() to return a fake connection whose
   cursor raises on the INSERT step, and confirm check_persistence_path()
   propagates that exception uncaught (never swallowed) while still calling
   rollback()/close() (no leaked connection). Also confirms the "zero
   tenant rows" branch returns cleanly without attempting a write.
"""
from __future__ import annotations

import sys

from dotenv import load_dotenv

load_dotenv()

import backend.app.dual_logging as dual_logging  # noqa: E402
import backend.app.pg_store as pg_store  # noqa: E402
from backend.app.query_logic import QueryOutcome  # noqa: E402
from persistence_failures import get_persistence_failure_counts  # noqa: E402

_results: list[tuple[str, bool, str]] = []


def _check(name: str, condition: bool, detail: str = "") -> None:
    _results.append((name, condition, detail))
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f" -- {detail}" if detail and not condition else ""))


def check_1_forced_persistence_failure() -> None:
    print("\n--- Check 1: forced persist_query() + log_query_response() failure ---")

    def _raise_pg(*_a, **_k):
        raise RuntimeError("simulated pg_store.persist_query failure (Phase 4 verify)")

    def _raise_usage(*_a, **_k):
        raise RuntimeError("simulated usage_logger.log_query_response failure (Phase 4 verify)")

    def _noop_log_query(_record):
        return None  # keeps this synthetic call out of the real query_log.jsonl

    orig_persist_query = pg_store.persist_query
    orig_log_query_response = dual_logging.log_query_response
    orig_log_query = dual_logging.log_query

    pg_store.persist_query = _raise_pg
    dual_logging.log_query_response = _raise_usage
    dual_logging.log_query = _noop_log_query

    before = get_persistence_failure_counts()
    outcome = QueryOutcome(
        query_id="phase4-verify-query-id",
        route="fast_path",
        display_response="phase 4 verify -- synthetic response",
        full_query="phase 4 verify -- synthetic query",
        elapsed_ms=123.0,
    )

    raised = False
    log_id = conv_id = "unset"
    try:
        log_id, conv_id = dual_logging.log_completed_query(
            outcome=outcome,
            clean_query="phase 4 verify -- synthetic query",
            mode="concise",
            user_id="phase4-verify-user",
            session_id="phase4-verify-session",
            project_info=None,
            tenant_id="phase4-verify-tenant",
        )
    except Exception as exc:  # noqa: BLE001 -- exactly what we're checking did NOT happen
        raised = True
        _detail_exc = exc
    finally:
        after = get_persistence_failure_counts()
        pg_store.persist_query = orig_persist_query
        dual_logging.log_query_response = orig_log_query_response
        dual_logging.log_query = orig_log_query

    _check(
        "log_completed_query() does not raise on a persistence failure",
        not raised,
        "" if not raised else f"raised {_detail_exc!r}",
    )
    _check("log_id is None (log_query_response failure surfaced honestly)", log_id is None, f"got {log_id!r}")
    _check("conversation_id is None (persist_query failure surfaced honestly)", conv_id is None, f"got {conv_id!r}")

    pg_delta = after.get("pg_store.persist_query", 0) - before.get("pg_store.persist_query", 0)
    usage_delta = after.get("usage_logger.log_query_response", 0) - before.get("usage_logger.log_query_response", 0)
    _check("persistence_failures counted pg_store.persist_query", pg_delta == 1, f"delta={pg_delta}")
    _check("persistence_failures counted usage_logger.log_query_response", usage_delta == 1, f"delta={usage_delta}")


def check_2_reconciliation_idempotent() -> None:
    print("\n--- Check 2: reconciliation script idempotency ---")
    import importlib

    reconcile = importlib.import_module("_silent_failure_audit_phase2_reconcile")
    eligible = reconcile._load_eligible_records()

    conn = pg_store.get_connection()
    try:
        already = reconcile._already_persisted_query_ids(conn)
    finally:
        conn.close()

    missing = [r for r in eligible if r["query_id"] not in already]
    _check(
        "0 records remain reconcilable (re-run finds nothing new)",
        len(missing) == 0,
        f"{len(missing)} still missing: {[r['query_id'] for r in missing[:5]]}",
    )


def check_3_boot_check_catches_broken_path() -> None:
    print("\n--- Check 3: boot check catches a genuinely broken persistence path ---")

    class _FakeCursor:
        def __init__(self, tenant_row, fail_on_insert):
            self._tenant_row = tenant_row
            self._fail_on_insert = fail_on_insert
            self._fetch_result = None

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def execute(self, sql, params=None):
            if "SELECT tenant_id FROM public.tenants" in sql:
                self._fetch_result = self._tenant_row
            elif "INSERT INTO public.conversations" in sql:
                if self._fail_on_insert:
                    raise RuntimeError("simulated broken persistence path (Phase 4 verify)")
                self._fetch_result = ("fake-conversation-id",)
            else:
                self._fetch_result = None

        def fetchone(self):
            return self._fetch_result

    class _FakeConn:
        def __init__(self, tenant_row, fail_on_insert):
            self._tenant_row = tenant_row
            self._fail_on_insert = fail_on_insert
            self.rolled_back = False
            self.closed = False

        def cursor(self):
            return _FakeCursor(self._tenant_row, self._fail_on_insert)

        def rollback(self):
            self.rolled_back = True

        def close(self):
            self.closed = True

    orig_get_connection = pg_store.get_connection

    # 3a: a broken write path (simulated missing table / broken trigger / no
    # grant) must raise uncaught, and the connection must still be cleaned up.
    fake_conn_broken = _FakeConn(tenant_row=("fake-tenant-id",), fail_on_insert=True)
    pg_store.get_connection = lambda: fake_conn_broken
    raised = False
    try:
        pg_store.check_persistence_path()
    except Exception:
        raised = True
    finally:
        pg_store.get_connection = orig_get_connection

    _check("a broken write path raises uncaught (never swallowed)", raised)
    _check("connection was rolled back even on failure", fake_conn_broken.rolled_back)
    _check("connection was closed even on failure", fake_conn_broken.closed)

    # 3b: zero tenant rows (fresh install) must return cleanly, not raise,
    # and must never attempt the INSERT at all.
    fake_conn_empty = _FakeConn(tenant_row=None, fail_on_insert=True)  # fail_on_insert=True proves INSERT never runs
    pg_store.get_connection = lambda: fake_conn_empty
    raised_empty = False
    try:
        pg_store.check_persistence_path()
    except Exception:
        raised_empty = True
    finally:
        pg_store.get_connection = orig_get_connection

    _check("zero-tenant-rows case returns cleanly (not a broken path)", not raised_empty)
    _check("zero-tenant-rows case still closes the connection", fake_conn_empty.closed)


def main() -> None:
    check_1_forced_persistence_failure()
    check_2_reconciliation_idempotent()
    check_3_boot_check_catches_broken_path()

    print("\n--- Summary ---")
    failed = [r for r in _results if not r[1]]
    for name, ok, detail in _results:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if failed:
        print(f"\n{len(failed)}/{len(_results)} check(s) FAILED.")
        sys.exit(1)
    print(f"\nAll {len(_results)} checks passed.")


if __name__ == "__main__":
    main()
