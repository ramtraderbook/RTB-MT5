"""Production optimization lifecycle with isolated simulated MT5 and historical failures."""
from __future__ import annotations

import dataclasses
import gzip
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from backend.tests.test_flow_minting import _design
from backend.tests.test_professional_evidence import _receipt
from backend.tests.test_staged_optimization_resume import _db

from rtb.orchestrator.producers import ProfessionalBoundaryExecution, _execute_attempt
from rtb.storage.campaigns import CandidateRepository
from rtb.storage.evidence import ProfessionalAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.attestation import TickAttestationError, reconstruct_owned_attestation

FIXTURES = Path(__file__).parent / "fixtures/optimization_offline_replay"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())


def _historical(index):
    metadata = MANIFEST[index]
    raw = gzip.decompress((FIXTURES / metadata["file"]).read_bytes())
    assert len(raw) == metadata["bytes"]
    assert hashlib.sha256(raw).hexdigest() == metadata["sha256"]
    return raw, metadata


@pytest.fixture
def bank(monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.delenv("RTB_OPERATOR_JOB_ID", raising=False)
    monkeypatch.delenv("RTB_OPERATOR_JOB_OWNER", raising=False)
    conn = _db()  # Full native migrations, disposable in-memory database.
    designs = StrategyDesignRepository(conn)
    design = _design()
    designs.draft(campaign_id=1, design_id=design.strategy_id,
                  design_json=design.model_dump_json(), created_at_utc="2026-09-01T00:00:00Z")
    conn.execute("UPDATE candidates SET state='GENERATED' WHERE id=1")
    designs.finalize_generated(design_id=design.strategy_id, candidate_id=1,
                               code_sha256="b" * 64, finalized_at_utc="2026-09-01T00:00:01Z")
    receipt = _receipt()
    # This is a native test receipt, NOT a re-signed or modified historical receipt.
    state = SimpleNamespace(conn=conn, attempts=ProfessionalAttemptRepository(conn),
                            candidate=CandidateRepository(conn).get("cand-1"),
                            receipt=receipt, calls=[])
    def execute(boundary=None, now_fn=None):
        if now_fn is None:
            clock = iter(f"2026-08-14T00:00:0{second}Z" for second in (0, 1, 2, 3, 4))
            def now_fn():
                return next(clock)
        def external(**kwargs):
            state.calls.append(kwargs["attempt_id"])
            attempt = state.attempts.get(kwargs["attempt_id"])
            assert attempt.state == "DISPATCHED" and attempt.execution_claim_token
            assert not conn.in_transaction
            if boundary:
                return boundary(**kwargs)
            return ProfessionalBoundaryExecution(receipt, 12.0, 30)
        return _execute_attempt(
            conn=conn, attempts=state.attempts, boundary=external, approved=None, artifacts=None,
            candidate=state.candidate, reservation=receipt.reservation_identity,
            stage="optimization", ordinal=1, professional_profile=None, now_fn=now_fn)
    state.execute = execute
    yield state
    conn.close()


def test_optimization_replay_commits_and_reuses_without_second_spawn(bank):
    attempt_id, receipt, metrics = bank.execute()
    stored = bank.attempts.require_passing_attempt(
        attempt_id=attempt_id, candidate_id=1, stage="optimization")
    assert stored.state == "COMMITTED" and stored.evidence_valid
    assert json.loads(stored.outcome_json)["status"] == "completed"
    assert metrics.total_trades == 30 and receipt == bank.receipt
    assert bank.execute() == (attempt_id, receipt, metrics)
    assert bank.calls == [attempt_id]


@pytest.mark.parametrize("failure", (
    "exception", "partial-journal", "partial-receipt", "absent-receipt",
))
def test_optimization_replay_failure_keeps_exact_claim_without_second_spawn(bank, failure):
    def fail(**_kwargs):
        if failure == "exception":
            raise RuntimeError("offline external boundary failed before commit")
        if failure == "partial-journal":
            raw, metadata = _historical(1)  # Real Sep06 START, END is on Sep07.
            reconstruct_owned_attestation(raw, attempt_id=metadata["attempt_id"],
                                          reservation_sha256=metadata["reservation_sha256"])
        if failure == "partial-receipt":
            receipt = dataclasses.replace(bank.receipt, dataset=dataclasses.replace(
                bank.receipt.dataset, consumed_sha256=None))
            return ProfessionalBoundaryExecution(receipt, 12.0, 30)
        return ProfessionalBoundaryExecution(None, 12.0, 30)
    expected = {"exception": RuntimeError, "partial-journal": TickAttestationError,
                "partial-receipt": ValueError, "absent-receipt": ValueError}[failure]
    with pytest.raises(expected) as raised:
        bank.execute(fail)
    assert str(raised.value)
    if failure == "partial-journal":
        assert str(raised.value) == "owned attestation requires exactly one START and END"
    if failure == "partial-receipt":
        assert str(raised.value) == (
            "dataset pre-run, consumed, post-run, and pinned digests must all match")
    if failure == "absent-receipt":
        assert str(raised.value) == "professional boundary receipt is absent"
    (attempt_id,) = bank.calls
    stored = bank.attempts.get(attempt_id)
    assert stored.state == "DISPATCHED" and stored.execution_claim_token
    assert stored.outcome_json is None and stored.receipt_json is None
    with pytest.raises(ValueError, match=(
        "claimed-uncommitted professional execution requires recovery"
    )):
        bank.execute()
    assert bank.calls == [attempt_id]


def test_optimization_replay_rejects_timestamp_at_exact_claim_check(bank):
    times = iter(("2026-09-07T00:00:01Z", "2026-09-07T00:00:02+00:00"))
    with pytest.raises(ValueError, match=(
        "professional execution claim timestamp must be canonical UTC"
    )):
        bank.execute(now_fn=lambda: next(times))
    assert bank.calls == []
    row = bank.conn.execute(
        "SELECT state,execution_claim_token FROM professional_stage_attempts").fetchone()
    assert row == ("DISPATCHED", None)


def test_recorded_september_journal_rotation_failure_and_complete_pair():
    fifth, first = _historical(0)
    frames = reconstruct_owned_attestation(fifth, attempt_id=first["attempt_id"],
                                          reservation_sha256=first["reservation_sha256"])
    assert '\"count\":355477990' in frames[1]
    sixth, scope = _historical(1)
    seventh, later = _historical(2)
    assert scope["attempt_id"] == later["attempt_id"]
    for shard in (sixth, seventh):
        with pytest.raises(TickAttestationError, match="START|END|incomplete|sequence"):
            reconstruct_owned_attestation(shard, attempt_id=scope["attempt_id"],
                                          reservation_sha256=scope["reservation_sha256"])
    complete = reconstruct_owned_attestation(sixth + seventh, attempt_id=scope["attempt_id"],
                                             reservation_sha256=scope["reservation_sha256"])
    assert '\"count\":355477990' in complete[1]



@pytest.mark.parametrize("exposed", (False, True))
def test_optimization_replay_divergence_commits_before_exposure_checkpoint(bank, exposed):
    from rtb.orchestrator.models import OperatorDecisionRequiredError
    from rtb.orchestrator.producers import _analyze_closed_bar_divergence
    from rtb.storage.divergence_decisions import DivergenceDecisionRepository
    from rtb.tester.attestation import MarketDivergenceEvidence, TickStreamEvidence
    from rtb.tester.report import BacktestMetrics, BacktestReport, TesterOrder
    from rtb.tester.tick_divergence import DailyReachability

    day = "2025-01-01"
    evidence = MarketDivergenceEvidence(
        TickStreamEvidence(None, 3, "a" * 64), TickStreamEvidence(None, 3, "b" * 64),
        (DailyReachability(day, 1.0, 2.0, 1.0, 2.0, 1.1, 2.1, 1.1, 2.1),))
    orders = (TesterOrder(datetime(2025, 1, 1, tzinfo=UTC), 1, "EURUSD", "buy", "filled",
                          1.5, 1.0, 2.0),) if exposed else ()
    report = BacktestReport(BacktestMetrics(12.0, 20.0, -8.0, 2.5, 0.4, 30, 4.0, 0.04), (),
                            orders=orders, orders_evidence_complete=True)
    divergence = _analyze_closed_bar_divergence(report, evidence)
    def external(**_kwargs):
        return ProfessionalBoundaryExecution(bank.receipt, 12.0, 30, report=report,
                                             market_divergence=divergence)
    if exposed:
        with pytest.raises(OperatorDecisionRequiredError):
            bank.execute(external)
    else:
        bank.execute(external)
    (attempt_id,) = bank.calls
    assert bank.attempts.get(attempt_id).state == "COMMITTED"
    repository = DivergenceDecisionRepository(bank.conn)
    incident = repository.get_incident(attempt_id)
    assert incident.status == ("pending" if exposed else "continued")
    decision = repository.decision_for(incident.id)
    assert (decision is None) == exposed
    if decision is not None:
        assert decision.actor == "system"  # Never impersonate an operator in a test.


def test_optimization_replay_orphan_requires_audited_exact_owner_release(bank, monkeypatch):
    from rtb.operator_jobs.professional_claim_recovery import (
        release_execution_claim_for_proven_dead_operator_job,
    )
    from rtb.storage.operator_jobs import OperatorJobRepository, TreeEndAuthoritySource

    jobs = OperatorJobRepository(bank.conn)
    monkeypatch.setattr("rtb.storage.operator_jobs._now", lambda: "2026-08-13T23:59:00Z")
    job = jobs.create(kind="drive", action="drive", candidate_public_id="cand-1",
                      campaign_public_id="c-1", terminal_id="research_01",
                      deadline_at_utc="2026-08-14T01:00:00Z",
                      arguments=("python", "-m", "rtb.orchestrator", "--candidate-id", "cand-1"))
    jobs.mark_running(job.id, pid=424242, process_started_at_utc="2026-08-13T23:59:01Z",
                      executable="python", fingerprint="f" * 64)
    monkeypatch.setenv("RTB_OPERATOR_JOB_ID", job.id)
    monkeypatch.setenv("RTB_OPERATOR_JOB_OWNER", job.owner_name)
    def interrupted(**_kwargs):
        raise RuntimeError("simulated owner exited before commit")
    with pytest.raises(RuntimeError, match="owner exited"):
        bank.execute(interrupted)
    (attempt_id,) = bank.calls
    with pytest.raises(ValueError, match="requires recovery"):
        bank.execute()
    monkeypatch.setattr("rtb.storage.operator_jobs._now", lambda: "2026-08-14T00:00:04Z")
    jobs.mark_lost_with_tree_end_authority(job.id, source=TreeEndAuthoritySource.RECONCILE)
    args = dict(attempt_id=attempt_id, operator_job_id=job.id, actor="offline-test-operator",
                idempotency_key="offline-replay-release", now_fn=lambda: "2026-08-14T00:00:05Z")
    with pytest.raises(ValueError, match="owner"):
        release_execution_claim_for_proven_dead_operator_job(
            bank.conn, **args, owner_exists=lambda _owner: True)
    released = release_execution_claim_for_proven_dead_operator_job(
        bank.conn, **args, owner_exists=lambda owner: False)
    assert released.attempt_id == attempt_id
    stored = bank.attempts.get(attempt_id)
    assert stored.state == "DISPATCHED" and stored.execution_claim_token is None
    assert stored.receipt_json is None and stored.outcome_json is None
    assert bank.conn.execute("SELECT count(*) FROM professional_claim_releases").fetchone()[0] == 1
    assert bank.calls == [attempt_id]


@pytest.mark.parametrize("elapsed", (0.999, 1.0, 1.001))
def test_optimization_replay_tick_probe_budget_commits_only_before_deadline(
    bank, monkeypatch, elapsed,
):
    from rtb.tester import process
    from rtb.tester.attestation import (
        DailyBidExtrema,
        TickStreamEvidence,
        canonical_attestation_frame,
    )
    from rtb.tester.independent_tick_probe import _result, parse_request

    raw, scope = _historical(0)
    frames = reconstruct_owned_attestation(raw, attempt_id=scope["attempt_id"],
                                          reservation_sha256=scope["reservation_sha256"])
    end = canonical_attestation_frame(frames[1]).payload
    # Recorded source-side summary tests IPC scheduling, NOT independent tick comparison.
    stream = TickStreamEvidence(None, end["count"], end["digest"], daily_bid_extrema=tuple(
        DailyBidExtrema(**item) for item in end["daily_bid_extrema"]))
    timers, events = [], []
    class Timer:
        def __init__(self, interval, callback):
            self.interval, self.callback = interval, callback
            timers.append(self)
        def start(self):
            events.append("timer-start")
        def cancel(self):
            events.append("timer-cancel")
    class Owned:
        ownership_verified = True
        def __init__(self, request):
            self.request = request
        def resume(self):
            events.append("resume")
        def request_termination(self):
            events.append("terminate-exact-owner")
        def communicate_tree(self, **_kwargs):
            if elapsed >= timers[0].interval:
                timers[0].callback()  # Deterministic deadline-first tie scheduling.
            return 0, _result(self.request, stream), ""
        def close(self):
            events.append("close")
    class Launcher:
        def start(self, _owner, argv, **_kwargs):
            return Owned(parse_request(argv[-1]))
    monkeypatch.setattr(process.threading, "Timer", Timer)
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    def external(**_kwargs):
        observed = process.read_owned_tick_stream(
            "C:/offline-replay/terminal64.exe", "GBPJPY",
            datetime(2020, 2, 6, tzinfo=UTC), datetime(2024, 12, 31, tzinfo=UTC),
            -1, timeout=1.0)
        assert observed.count == 355_477_990
        return ProfessionalBoundaryExecution(bank.receipt, 12.0, 30)
    if elapsed < 1.0:
        bank.execute(external)
        expected_state = "COMMITTED"
        assert "terminate-exact-owner" not in events
    else:
        with pytest.raises(TickAttestationError, match="phase=timeout"):
            bank.execute(external)
        expected_state = "DISPATCHED"
        assert "terminate-exact-owner" in events
    assert bank.attempts.get(bank.calls[0]).state == expected_state
    assert events[-2:] == ["timer-cancel", "close"]
