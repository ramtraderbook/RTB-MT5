import dataclasses
import hashlib
import json
import sqlite3
from types import SimpleNamespace

import pytest
from backend.tests.test_staged_optimization_resume import (
    _claimed_decisive,
    _db,
    _policy,
    _receipt,
    _reserve_ranking_attempt,
)
from backend.tests.test_staged_recovery_command import _failed_staged_job, _recover

from rtb.orchestrator.driver import _run_with_retry
from rtb.orchestrator.models import RetryPolicy
from rtb.orchestrator.producers import _execute_attempt
from rtb.orchestrator.staged_optimization import StagedOptimizationBlocked, run_staged_optimization
from rtb.orchestrator.staged_recovery import _oos_counts
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
from rtb.tester.errors import BacktestError


def test_legacy_schema_same_owner_claim_cannot_resume(monkeypatch):
    from backend.tests import test_staged_optimization_resume as fixtures

    from rtb.operator_jobs.claim_context import remember_claim, retry_claim_scope
    from rtb.storage.schema import apply_migrations

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = sqlite3.connect(":memory:", isolation_level=None)
    apply_migrations(conn, target_version=103)
    monkeypatch.setattr(fixtures, "connect", lambda: conn)
    fixtures._db()
    attempts = ProfessionalAttemptRepository(conn)
    reservation = _receipt().reservation_identity
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    claim = "a" * 64
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token=claim, claimed_at_utc="2026-08-14T00:00:01Z",
    )
    calls = []
    with retry_claim_scope():
        remember_claim(conn, attempt.attempt_id, claim)
        with pytest.raises(
            ValueError, match="claimed-uncommitted professional execution requires recovery",
        ):
            _execute_attempt(
                conn=conn, attempts=attempts, boundary=lambda **kw: calls.append(kw),
                approved=None, artifacts=None, candidate=SimpleNamespace(id=1),
                reservation=reservation, stage="optimization", ordinal=1,
                professional_profile=None, now_fn=lambda: "2026-08-14T00:00:02Z",
            )
    assert calls == []
    assert attempts.get(attempt.attempt_id).execution_claim_token == claim


@pytest.mark.parametrize("mode", ["resume", "entered", "restart", "exhausted"])
def test_owned_retry_of_recovered_professional_claim(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = _db()
    original = _claimed_decisive(conn)
    _reserve_ranking_attempt(conn, original, claim=True)
    database = tmp_path / "isolated.db"
    job = _failed_staged_job(conn, database, original.dispatch_id)
    # Recovery and the retried owner share one monotonic test clock.  The
    # replacement reservation is now created at recovery, not at first retry.
    recovery = _recover(
        conn, database, original.dispatch_id, job.id, now="2090-01-01T00:00:00Z",
    )
    repo = StagedOptimizationRepository(conn)
    assert job.finished_at_utc < "2090-01-01T00:00:00Z"
    assert conn.execute(
        "SELECT dispatched_at_utc FROM professional_stage_attempts "
        "WHERE candidate_id=1 AND stage='optimization' AND ordinal=?",
        (recovery["replacement_professional_ordinal"],),
    ).fetchone() == ("2090-01-01T00:00:00Z",)
    calls = []
    preparations = []

    def prepare(*_):
        preparations.append(1)
        if mode == "exhausted" or (mode != "entered" and len(preparations) == 1):
            raise BacktestError("injected pre-dispatch failure")
        return "tick"

    monkeypatch.setattr("rtb.orchestrator.producers._persisted_evaluation_mode", prepare)

    def boundary(**kwargs):
        calls.append(kwargs["attempt_id"])
        assert conn.execute(
            "SELECT s.entered FROM professional_claim_dispatch_state s "
            "JOIN professional_execution_claim_epochs e ON e.epoch_id=s.epoch_id "
            "WHERE e.attempt_id=?", (kwargs["attempt_id"],),
        ).fetchone()[0] == 1
        if mode == "entered":
            raise BacktestError("injected boundary failure")
        reservation = kwargs["reservation"]
        receipt = _receipt()
        receipt = dataclasses.replace(
            receipt, reservation_identity=reservation, recorded_at_utc="2090-01-01T00:00:00Z",
            post_run_evidence=dataclasses.replace(
                receipt.post_run_evidence,
                reservation_sha256=reservation.canonical_sha256(),
                effective_parameters_json=reservation.requested_parameters_json,
                actual_window_from_utc=reservation.requested_window_from_utc,
                actual_window_to_utc=reservation.requested_window_to_utc,
            ),
        )
        return SimpleNamespace(receipt=receipt, market_divergence=None,
                               report=SimpleNamespace(metrics=SimpleNamespace(max_drawdown=1)),
                               net_profit=5, total_trades=10)

    def execute(stage, point, dispatch):
        ordinal = json.loads(dispatch.identity_json)["professional_ordinal"]
        reservation = dataclasses.replace(
            _receipt().reservation_identity, candidate_id="cand-1", campaign_id="c-1",
            requested_parameters_json=json.dumps(point, sort_keys=True, separators=(",", ":")),
            requested_window_from_utc="2025-01-01T00:00:00Z",
            requested_window_to_utc="2025-02-01T00:00:00Z",
            attempt_nonce=hashlib.sha256(f"cand-1:optimization:{ordinal}".encode()).hexdigest()[:32],
        )
        attempts = ProfessionalAttemptRepository(conn)
        attempt_id, receipt, metrics = _execute_attempt(
            conn=conn, attempts=attempts, boundary=boundary,
            approved=None, artifacts=None, candidate=SimpleNamespace(id=1),
            reservation=reservation, stage="optimization", ordinal=ordinal,
            professional_profile=None, now_fn=lambda: "2090-01-01T00:00:00Z",
        )
        saved = attempts.require_passing_attempt(
            attempt_id=attempt_id, candidate_id=1, stage="optimization"
        )
        return ({"attempt_id": attempt_id,
                 "attempt_outcome_sha256": hashlib.sha256(saved.outcome_json.encode()).hexdigest(),
                 "metrics": {"max_drawdown": 1, "net_profit": metrics.net_profit,
                             "total_trades": metrics.total_trades},
                 "objective": 5, "selectable": True,
                 "receipt_sha256": receipt.canonical_sha256(),
                 "reservation_sha256": reservation.canonical_sha256()},
                json.loads(receipt.canonical_json()))

    def step():
        return run_staged_optimization(
            repo, candidate_id=1, points=({"p": 0}, {"p": 1}, {"p": 2}),
            policy=_policy(), execute=execute, now_fn=lambda: "2090-01-01T00:00:00.000000Z",
            decisive_context={"profile_sha256": _receipt().requested_profile_sha256,
                              "window_from_utc": "2025-01-01T00:00:00Z",
                              "window_to_utc": "2025-02-01T00:00:00Z"},
        )

    if mode == "resume":
        assert _recover(conn, database, original.dispatch_id, job.id) == recovery
        _run_with_retry(step, RetryPolicy(max_attempts=2))
        completed_calls = tuple(calls)
        assert _recover(conn, database, original.dispatch_id, job.id) == recovery
        _run_with_retry(step, RetryPolicy(max_attempts=2))
        assert tuple(calls) == completed_calls
        assert len(preparations) >= 2
        assert len(calls) == len(set(calls))
        assert calls
    elif mode == "entered":
        with pytest.raises(StagedOptimizationBlocked, match="requires audited recovery"):
            _run_with_retry(step, RetryPolicy(max_attempts=2))
        assert len(calls) == 1
    elif mode == "restart":
        from rtb.orchestrator.driver import _InconclusiveStop

        with pytest.raises(_InconclusiveStop):
            _run_with_retry(step, RetryPolicy(max_attempts=1))
        with pytest.raises(StagedOptimizationBlocked, match="requires audited recovery"):
            _run_with_retry(step, RetryPolicy(max_attempts=2))
        assert not calls
    else:
        with pytest.raises(StagedOptimizationBlocked, match="requires audited recovery"):
            _run_with_retry(step, RetryPolicy(max_attempts=3))
        assert len(preparations) == 2
        assert not calls
    dispatches = [d for d in repo.list_dispatches(1)
                  if d.stage == original.stage and d.point_ordinal == original.point_ordinal]
    assert len(dispatches) == 2
    assert dispatches[-1].dispatch_id == recovery["replacement_dispatch_id"]
    assert repo.replacement_for(dispatches[-1].dispatch_id) is None
    assert conn.execute(
        "SELECT COUNT(*) FROM staged_attempt_recoveries WHERE dispatch_id=? AND kind='ABANDONED'",
        (original.dispatch_id,),
    ).fetchone()[0] == 1
    ordinal = json.loads(dispatches[-1].identity_json)["professional_ordinal"]
    replacement = next(a for a in ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="optimization").attempts if a.ordinal == ordinal)
    assert calls.count(replacement.attempt_id) == (1 if mode in {"resume", "entered"} else 0)
    if mode == "resume":
        assert replacement.state == "COMMITTED"
        assert repo.outcome(dispatches[-1].dispatch_id)[0] == "PASS"
    if mode == "entered":
        epoch = conn.execute(
            "SELECT epoch_id FROM professional_execution_claim_epochs WHERE attempt_id=?",
            (replacement.attempt_id,),
        ).fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE professional_claim_dispatch_state SET entered=0 WHERE epoch_id=?",
                         (epoch,))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM professional_claim_dispatch_state WHERE epoch_id=?", (epoch,))
    assert recovery["oos_before"] == recovery["oos_after"] == _oos_counts(conn, 1, 1)
