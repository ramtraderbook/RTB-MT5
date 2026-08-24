from threading import Event
from types import SimpleNamespace

import pytest

from rtb.orchestrator import staged_execution
from rtb.orchestrator.staged_execution import (
    StagedExecutionRefusal,
    _parser,
    _run_owned,
    execute_exact_dispatch,
)
from rtb.storage.evidence import StagedAttemptAdmissionKind


def _args(symbol: str = "EURUSD"):
    return SimpleNamespace(
        candidate_id="candidate", dispatch_id="d" * 64, terminal_id="research_01",
        symbol=symbol,
    )


def _objects():
    candidate = SimpleNamespace(
        id=7, candidate_id="candidate", state="BACKTESTED", params_json='{"n":6}',
    )
    campaign = SimpleNamespace(id=3, campaign_id="campaign")
    dispatch = SimpleNamespace(
        dispatch_id="d" * 64, candidate_id=7, stage="DECISIVE_MODEL4",
        point_ordinal=0, attempt_ordinal=2,
        identity_json='{"professional_ordinal":9,"parameters":{"n":6}}',
    )
    return candidate, campaign, dispatch


def _admit(monkeypatch: pytest.MonkeyPatch, dispatch, *, claimed=False, outcome=None):
    repository = SimpleNamespace(get_dispatch=lambda _dispatch_id: dispatch)
    monkeypatch.setattr(staged_execution, "current_version", lambda _conn: 47)
    monkeypatch.setattr(staged_execution, "latest_version", lambda: 47)
    monkeypatch.setattr(staged_execution, "verify_migration_attestation", lambda _conn: None)
    monkeypatch.setattr(
        staged_execution, "OperatorJobRepository",
        lambda _conn: SimpleNamespace(active_drive=lambda **_kwargs: None),
    )
    monkeypatch.setattr(staged_execution, "StagedOptimizationRepository", lambda _conn: repository)
    monkeypatch.setattr(
        staged_execution, "resolve_staged_attempt",
        lambda *_args, **_kwargs: SimpleNamespace(
            dispatch=dispatch, outcome=outcome, claimed_uncommitted=claimed,
            admission=StagedAttemptAdmissionKind.CURRENT_LIVE,
        ),
    )
    monkeypatch.setattr(
        staged_execution, "_oos_counts",
        lambda *_args: {"global_results": 3, "target_results": 0,
                       "target_dispatch_owners": 0, "target_final_owners": 0,
                       "target_final_bindings": 0},
    )
    monkeypatch.setattr(staged_execution, "_report_guard", lambda *_args: None)


@pytest.mark.parametrize("symbol", ["EURUSD", "USDJPY"])
def test_exact_execution_uses_bound_dispatch_without_search_or_oos(
    monkeypatch: pytest.MonkeyPatch, symbol: str,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch)
    calls = []

    def builder(boundary, *, dispatch_id):
        calls.append((boundary, dispatch_id))
        return lambda **kwargs: {"dispatch_id": dispatch_id, "params": kwargs["parameters"]}

    monkeypatch.setattr(staged_execution, "build_optimization_producer", builder)
    result = execute_exact_dispatch(
        object(), args=_args(symbol), approved="approved", campaign=campaign,
        candidate=candidate, artifacts="artifacts",
        configs=SimpleNamespace(optimization="optimization"), boundary="boundary",
    )

    assert calls == [("boundary", dispatch.dispatch_id)]
    assert result["outcome"]["params"] == {"n": 6}
    assert result["oos_before"] == result["oos_after"]


@pytest.mark.parametrize("claimed,outcome", [(True, None), (False, ("PASS", "{}", None))])
def test_exact_execution_refuses_claimed_or_completed_dispatch(
    monkeypatch: pytest.MonkeyPatch, claimed: bool, outcome,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch, claimed=claimed, outcome=outcome)

    with pytest.raises(StagedExecutionRefusal, match="latest eligible"):
        execute_exact_dispatch(
            object(), args=_args(), approved=None, campaign=campaign,
            candidate=candidate, artifacts=None,
            configs=SimpleNamespace(optimization=None), boundary=None,
        )


def test_execution_failure_leaves_claimed_pair_for_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch)
    monkeypatch.setattr(
        staged_execution, "build_optimization_producer",
        lambda *_args, **_kwargs: lambda **_call: (_ for _ in ()).throw(RuntimeError("tester")),
    )

    with pytest.raises(RuntimeError, match="tester"):
        execute_exact_dispatch(
            object(), args=_args(), approved=None, campaign=campaign,
            candidate=candidate, artifacts=None,
            configs=SimpleNamespace(optimization=None), boundary=None,
        )


def test_command_requires_explicit_authorization_and_json() -> None:
    base = [
        "--candidate-id", "c", "--dispatch-id", "d", "--db", "db",
        "--registry", "registry", "--terminal-id", "t", "--config", "config",
        "--symbol", "EURUSD", "--period", "H1", "--tick-pin-terminal-dir", "terminal",
        "--wall-clock-seconds", "60",
    ]
    with pytest.raises(SystemExit):
        _parser().parse_args([*base, "--json"])
    parsed = _parser().parse_args([*base, "--authorize-execution", "--json"])
    assert parsed.authorize_execution is parsed.json is True


def _owned_args(symbol: str, *, budget: float = 1.0) -> SimpleNamespace:
    return SimpleNamespace(
        candidate_id="candidate", dispatch_id="d" * 64, db="research.db",
        registry="terminals.yaml", terminal_id="research_01", config="pipeline.json",
        symbol=symbol, period="H1", tick_pin_terminal_dir="terminal",
        strategy_version=1, wall_clock_seconds=budget, workspace_root=None,
    )


@pytest.mark.parametrize("symbol", ["EURUSD", "USDJPY"])
def test_owned_execution_timeout_terminates_blocked_native_reader_tree(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], symbol: str,
) -> None:
    termination = Event()
    closed: list[bool] = []
    foreign_process = {"alive": True}

    class Owned:
        def resume(self):
            return None

        def request_termination(self):
            termination.set()

        def communicate_tree(self, *, tree_timeout):
            assert tree_timeout == 30.0
            assert termination.wait(1), "deadline did not terminate blocked worker"
            return 0x525442, "", "provider login=123456 secret=value C:/private/path"

        def close(self):
            closed.append(True)

    class Launcher:
        def start(self, owner, arguments, *, environment):
            assert owner.startswith("Global\\rtb-staged-execution-")
            assert arguments[-1] == "--owned-worker"
            assert environment
            return Owned()

    monkeypatch.setattr(staged_execution, "OwnedProcessLauncher", Launcher)
    monkeypatch.setattr(
        staged_execution, "_timeout_context",
        lambda _args: ("DECISIVE_MODEL4", symbol, "2020-01-01Z..2025-01-01Z"),
    )

    assert _run_owned(_owned_args(symbol, budget=0.01)) == 5
    payload = capsys.readouterr().out
    assert '"reason": "owned_execution_timeout"' in payload
    assert symbol in payload and "DECISIVE_MODEL4" in payload
    assert "123456" not in payload and "C:/private/path" not in payload
    assert closed == [True]
    assert foreign_process == {"alive": True}


def test_owned_execution_near_deadline_success_preserves_worker_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    requested: list[bool] = []

    class Owned:
        def resume(self):
            return None

        def request_termination(self):
            requested.append(True)

        def communicate_tree(self, *, tree_timeout):
            return 0, '{"status":"executed"}', ""

        def close(self):
            return None

    monkeypatch.setattr(
        staged_execution, "OwnedProcessLauncher",
        lambda: SimpleNamespace(start=lambda *_args, **_kwargs: Owned()),
    )

    assert _run_owned(_owned_args("EURUSD", budget=0.2)) == 0
    assert capsys.readouterr().out.strip() == '{"status":"executed"}'
    assert requested == []
