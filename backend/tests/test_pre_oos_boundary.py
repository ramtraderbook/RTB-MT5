"""Bounded drives cannot consume OOS evidence or dispatch OOS/causality.

Existence and identity reads used by OOS lock and provenance guards are allowed;
those checks are not reads of OOS market data or measurement content.
"""

import dataclasses
import sqlite3
from datetime import date

import pytest
from backend.tests.test_orchestrator_driver import (
    FakeTester,
    _artifacts,
    _make_profitable_report,
    _run,
    _setup,
)

from rtb.campaign.states import CandidateState
from rtb.orchestrator.models import OutcomeKind
from rtb.storage import db
from rtb.storage.repositories import StrategyRepository


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


@pytest.mark.parametrize("symbol,period", [("EURUSD", "M15"), ("USDJPY", "H1")])
def test_unconfirmed_drive_pauses_before_causality(conn, monkeypatch, tmp_path, symbol, period):
    from backend.tests import test_orchestrator_driver as fixtures

    from rtb.orchestrator import driver

    monkeypatch.setattr(
        fixtures, "_register_strategy",
        lambda connection, *, strategy_id, magic: StrategyRepository(connection).register(
            strategy_id=strategy_id, version=1, magic_number=magic, symbol=symbol,
            timeframe=period, created_at_utc="2020-01-01T00:00:00Z",
        ),
    )
    campaign, candidate, strategy, _ = _setup(
        conn, name=f"boundary_{symbol}", entry_state=CandidateState.OPTIMIZED,
    )
    calls = []

    cache = tmp_path / "bases" / "test-broker" / symbol
    cache.mkdir(parents=True)
    (cache / "fixture.hcc").write_bytes(b"synthetic price cache")
    monkeypatch.setattr(fixtures, "_DECLARED_TICK_SOURCE", tmp_path)
    monkeypatch.setattr(
        "rtb.orchestrator.driver.require_oos_causality_precondition",
        lambda *args, **kwargs: calls.append("causality"),
    )
    def no_final(*args, **kwargs):
        pytest.fail("unconfirmed drive accessed final OOS or causality ownership")

    monkeypatch.setattr(driver.FinalOosRepository, "reserve_campaign_attempt", no_final)
    monkeypatch.setattr(driver.FinalOosRepository, "active_attempt", no_final)
    original_evidence = driver.CandidateBacktestRepository.get_evidence

    def no_oos_evidence(repository, candidate_id, stage):
        if stage == "out-of-sample":
            pytest.fail("unconfirmed drive read OOS measurement content")
        return original_evidence(repository, candidate_id, stage)

    monkeypatch.setattr(driver.CandidateBacktestRepository, "get_evidence", no_oos_evidence)
    protected = {"candidate_causal_authorities", "causal_validation_results", "final_oos_owners",
                 "final_oos_bindings", "oos_dispatch_owners", "oos_results"}
    def authorize(action, table, _column, _database, _trigger):
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE) and table in protected:
            pytest.fail(f"unconfirmed drive wrote {table}")
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorize)
    statements = []
    conn.set_trace_callback(statements.append)
    tester = FakeTester([_make_profitable_report()])
    deps = dataclasses.replace(
        tester.deps(), causal_producer_fn=no_final, final_oos_fn=no_final,
    )
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=deps, oos_spend_confirmed=False,
        artifacts=dataclasses.replace(_artifacts(), symbol=symbol, period=period),
    )
    assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert outcome.retry_hint == "confirm-oos-spend"
    assert calls == []
    assert tester.calls
    assert all(call.to_date < date.fromisoformat(campaign.oos_start_utc[:10])
               for call in tester.calls)
    conn.set_authorizer(None)
    conn.set_trace_callback(None)
    oos_reads = [" ".join(sql.lower().split()) for sql in statements
                 if "from oos_results" in sql.lower() and sql.lstrip().lower().startswith("select")]
    assert all("metrics_json" not in sql for sql in oos_reads), oos_reads


def test_unconfirmed_resume_after_oos_cannot_read_measurement(conn, monkeypatch):
    from rtb.orchestrator import driver

    campaign, candidate, strategy, _ = _setup(
        conn, name="post_oos_boundary", entry_state=CandidateState.OUT_OF_SAMPLE_PASSED,
    )
    statements = []
    conn.set_trace_callback(statements.append)
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=FakeTester([_make_profitable_report()]).deps(), oos_spend_confirmed=False,
    )
    conn.set_trace_callback(None)
    assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert outcome.retry_hint == "confirm-oos-spend"
    assert not any("metrics_json" in sql.lower() and "from oos_results" in sql.lower()
                   for sql in statements)
    assert driver.CandidateState(candidate.state) is CandidateState.OUT_OF_SAMPLE_PASSED
