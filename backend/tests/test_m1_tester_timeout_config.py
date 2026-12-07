# ruff: noqa: E501
"""Focused tests for the bounded ordinary-M1 tester timeout (task: odd/tasks/m1-driver-timeout.md).

The setting is strategy-independent operational configuration, never execution
authority: it bounds ONE ordinary Model1 tester dispatch, it cannot extend a
frozen job/mission deadline, and it must not touch explicit Model4 work or the
professional producers. Both REAL closed loaders (`rtb.pipeline_config`'s
profile document -- the actual drive/operator-job route -- and
`rtb.orchestrator.bootstrap`'s `--config` route used by doctor/programmatic
callers) must accept it and propagate it to `PipelineConfigs`, where the driver
reads it at the existing per-invocation `TesterDeps.run_backtest_fn` seam.

While the field does not exist yet, every test here is expected to fail on the
missing/unknown key rather than on a missing test helper.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
from datetime import date
from pathlib import Path

import pytest

from rtb.campaign.states import CandidateState
from rtb.flow.run_limits import (
    DEFAULT_TESTER_TIMEOUT_SECONDS,
    MAX_TESTER_TIMEOUT_SECONDS,
)
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.orchestrator.driver import _model_kwargs, _walk_forward_provenance
from rtb.orchestrator.errors import OrchestratorError
from rtb.orchestrator.models import OutcomeKind, PipelineConfigs
from rtb.pipeline_config import load_profile
from rtb.tester.backtest import run_backtest
from tests.test_orchestrator_driver import (  # noqa: F401
    _OPTIMIZATION_GRID_SIZE,
    _PARAMS,
    FakeTester,
    _approved_target,
    _artifacts,
    _configs,
    _make_profitable_report,
    _optimization_probe_report,
    _run,
    _setup,
)
from tests.test_orchestrator_driver import conn as _driver_conn

# pytest registers a fixture under the name it finds in this module's namespace,
# so the driver suite's `conn` fixture is re-exported here under its own name. The
# import itself cannot be called `conn`: that binding would be shadowed by every
# test parameter named `conn` (F811), and pytest only needs the attribute.
conn = _driver_conn

# The smallest profile document the driver suite's own fixtures can drive: its
# sections mirror `test_orchestrator_driver._configs()` exactly, so a config
# loaded from this file drives the SAME deterministic chain.
_DOCUMENT: dict[str, object] = {
    "walk_forward": {},
    "sensitivity": {"perturbations": [{"name": "period", "step": 1, "n_steps": 2}]},
    "monte_carlo": {"n_simulations": 100},
    "optimization": {
        "axes": [{"name": "period", "step": 1, "n_steps": 1}],
        "promotion_shortlist_k": 2,
    },
    "smoke": {"window_days": 30, "min_smoke_trades": 1},
}

_REFUSALS = (ValueError, OrchestratorError)


def _document(**overrides: object) -> dict[str, object]:
    document = json.loads(json.dumps(_DOCUMENT))
    document.update(overrides)
    return document


def _via_pipeline_profile(tmp_path: Path, document: dict[str, object]) -> PipelineConfigs:
    """The REAL drive/operator-job loader: JSON file -> profile -> configs."""
    path = tmp_path / "pipeline.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return load_profile(path).to_pipeline_configs()


def _via_bootstrap(tmp_path: Path, document: dict[str, object]) -> PipelineConfigs:
    """The REAL `--config` loader used by doctor/programmatic callers."""
    del tmp_path
    return load_pipeline_configs(json.loads(json.dumps(document)))


_LOADERS = (
    pytest.param(_via_pipeline_profile, id="pipeline-config-profile"),
    pytest.param(_via_bootstrap, id="orchestrator-bootstrap"),
)

_INVALID_VALUES = (
    pytest.param(None, id="null"),
    pytest.param(True, id="bool-true"),
    pytest.param(False, id="bool-false"),
    pytest.param("900", id="string"),
    pytest.param([900], id="list"),
    pytest.param(0, id="zero"),
    pytest.param(-1, id="negative"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(float("inf"), id="infinity"),
    pytest.param(MAX_TESTER_TIMEOUT_SECONDS + 0.5, id="above-bound"),
    # A huge Python/JSON integer must land in this closed refusal. It used to
    # escape as `OverflowError` from an early `float(value)` conversion, which
    # is not one of `_REFUSALS` and so is not a clean bounded refusal.
    pytest.param(10**1000, id="huge-int"),
    pytest.param(-(10**1000), id="huge-negative-int"),
)

_ORDINARY_SCRIPT = (
    [_make_profitable_report()]  # call 0: the smoke window
    + [_optimization_probe_report()] * (1 + _OPTIMIZATION_GRID_SIZE)  # full IS, then the grid
    + [_make_profitable_report()]
)


class _RecordingTester(FakeTester):
    """The driver suite's fake, plus the dispatch kwargs it normally drops."""

    def __init__(self, script: list[object]) -> None:
        super().__init__(script)
        self.dispatches: list[dict[str, object]] = []

    def run_backtest_fn(
        self, approved, ex5_path, *, symbol, period, from_date, to_date,
        inputs=None, cwd=None, **kwargs,
    ) -> Path:
        self.dispatches.append({"from_date": from_date, "to_date": to_date, **kwargs})
        return super().run_backtest_fn(
            approved, ex5_path, symbol=symbol, period=period, from_date=from_date,
            to_date=to_date, inputs=inputs, cwd=cwd, **kwargs,
        )


@pytest.mark.parametrize("loader", _LOADERS)
def test_loader_defaults_to_the_shared_300_float(loader, tmp_path: Path) -> None:
    configs = loader(tmp_path, _document())

    assert isinstance(configs.m1_tester_timeout_seconds, float)
    assert configs.m1_tester_timeout_seconds == DEFAULT_TESTER_TIMEOUT_SECONDS == 300.0


@pytest.mark.parametrize("loader", _LOADERS)
@pytest.mark.parametrize("value", [900, 900.0])
def test_loader_accepts_and_propagates_a_bounded_override(loader, tmp_path: Path, value) -> None:
    configs = loader(tmp_path, _document(m1_tester_timeout_seconds=value))

    assert configs.m1_tester_timeout_seconds == 900.0


@pytest.mark.parametrize("loader", _LOADERS)
def test_loader_accepts_the_authoring_maximum_boundary(loader, tmp_path: Path) -> None:
    """The local bound must agree with `rtb.flow.run_limits`'s existing ceiling."""
    configs = loader(tmp_path, _document(m1_tester_timeout_seconds=MAX_TESTER_TIMEOUT_SECONDS))

    assert configs.m1_tester_timeout_seconds == MAX_TESTER_TIMEOUT_SECONDS


@pytest.mark.parametrize("loader", _LOADERS)
@pytest.mark.parametrize("value", _INVALID_VALUES)
def test_loader_refuses_invalid_values(loader, tmp_path: Path, value) -> None:
    # The valid control is what keeps this from passing for the WRONG reason:
    # while the field is unknown, the loader refuses every value, the valid
    # ones included, and a bare `pytest.raises` would look like a passing guard.
    assert loader(tmp_path, _document(m1_tester_timeout_seconds=900)).m1_tester_timeout_seconds == 900.0

    with pytest.raises(_REFUSALS):
        loader(tmp_path, _document(m1_tester_timeout_seconds=value))


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="null"),
        pytest.param(True, id="bool-true"),
        pytest.param("900", id="string"),
        pytest.param(0, id="zero"),
        pytest.param(-1, id="negative"),
        pytest.param(float("nan"), id="nan"),
        pytest.param(float("inf"), id="infinity"),
        pytest.param(3601, id="above-bound"),
        # Same closed refusal at construction, not `OverflowError`.
        pytest.param(10**1000, id="huge-int"),
        pytest.param(-(10**1000), id="huge-negative-int"),
    ],
)
def test_pipeline_configs_refuses_invalid_values_at_construction(value) -> None:
    """Validation must live on the config, so a programmatic caller cannot bypass it."""
    assert _configs().m1_tester_timeout_seconds == DEFAULT_TESTER_TIMEOUT_SECONDS

    with pytest.raises(_REFUSALS):
        dataclasses.replace(_configs(), m1_tester_timeout_seconds=value)


def test_real_profile_900_reaches_every_ordinary_m1_dispatch(conn, tmp_path: Path) -> None:
    """A real 900 profile must bound the ordinary smoke/IS/robustness dispatches."""
    loaded = _via_pipeline_profile(tmp_path, _document(m1_tester_timeout_seconds=900))
    assert loaded.m1_tester_timeout_seconds == 900.0
    # `execution_fidelity` selects the campaign's production fidelity axis and is
    # unrelated to this operational bound; the legacy branch is the one the
    # driver suite's own fixtures drive, so this observes the timeout alone.
    configs = dataclasses.replace(loaded, execution_fidelity=None)
    campaign, candidate, strategy, _ = _setup(
        conn, name="m1_timeout_900", entry_state=CandidateState.COMPILED
    )
    tester = _RecordingTester(_ORDINARY_SCRIPT)
    deps = tester.deps()
    original = deps.run_backtest_fn

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=deps, configs=configs,
    )

    assert outcome.kind is OutcomeKind.APPROVED
    # The caller's own dependency object is carried through, never rewritten.
    assert deps.run_backtest_fn is original
    assert deps.revalidation_producer_fn is None
    assert deps.true_walk_forward_fn is None

    dispatches = tester.dispatches
    assert len(dispatches) > _OPTIMIZATION_GRID_SIZE + 2
    assert all(dispatch.get("timeout") == 900.0 for dispatch in dispatches)
    assert all("model" not in dispatch for dispatch in dispatches)
    # call 0 is the smoke window; call 1 the full in-sample measurement; later
    # calls are the optimization grid, sensitivity points and walk-forward folds,
    # all of which dispatch through the same Model1 seam.
    assert dispatches[0]["from_date"] == date(2020, 1, 1)
    assert dispatches[0]["to_date"] == date(2020, 1, 31)
    assert dispatches[1]["from_date"] == date(2020, 1, 1)
    assert dispatches[1]["to_date"] == date(2021, 1, 1)
    assert len({(d["from_date"], d["to_date"]) for d in dispatches}) >= 3
    # The limit is transient dispatch configuration, never persisted evidence.
    assert "timeout" not in _model_kwargs(_artifacts(), configs)
    provenance, _sha256 = _walk_forward_provenance(
        approved=_approved_target(), campaign=campaign, candidate=candidate,
        params=_PARAMS, artifacts=_artifacts(), configs=configs, windows=(),
    )
    # Identifiers may contain "timeout"; only persisted field names matter.
    def persisted_keys(value: object) -> set[str]:
        if isinstance(value, dict):
            return set(value).union(*(persisted_keys(v) for v in value.values()))
        if isinstance(value, list):
            return set().union(*(persisted_keys(v) for v in value))
        return set()

    assert not {"timeout", "m1_tester_timeout_seconds"}.intersection(
        persisted_keys(json.loads(provenance))
    )


@pytest.mark.parametrize(("value", "limit_pin"), ((300, None), (900, None), (900, "b" * 64)))
def test_exploratory_boundary_uses_loaded_m1_timeout(
    tmp_path, monkeypatch, value, limit_pin,
) -> None:
    from types import SimpleNamespace

    from rtb.orchestrator.__main__ import _make_professional_boundary

    configs = _via_pipeline_profile(tmp_path, _document(m1_tester_timeout_seconds=value))
    args = SimpleNamespace(tick_pin_terminal_dir=tmp_path)
    boundary = _make_professional_boundary(args, configs.m1_tester_timeout_seconds, None)
    captured = {}

    def runner(**kwargs):
        captured.update(kwargs)
        return object()

    from rtb.tester.process import ProcessTimeoutError

    def timed_out_backtest(*_args, timeout=300.0, **kwargs):
        assert ("expected_limit_ex5_sha256" in kwargs) is (limit_pin is not None)
        assert ("require_limit_completion" in kwargs) is (limit_pin is not None)
        if limit_pin is not None:
            assert kwargs["expected_limit_ex5_sha256"] == limit_pin
            assert kwargs["require_limit_completion"] is True
        captured["reported_timeout"] = timeout
        raise ProcessTimeoutError(f"terminal timed out after {timeout}s")

    monkeypatch.setattr("rtb.tester.backtest.run_backtest", timed_out_backtest)
    monkeypatch.setattr(
        "rtb.orchestrator.producers.execute_exploratory_backtest",
        lambda _reservation, *, tester_runner, **_kwargs: tester_runner(),
    )
    pinned = SimpleNamespace(
        window_from_utc="2022-01-01T00:00:00Z", window_to_utc="2022-02-01T00:00:00Z",
        canonical_sha256=lambda: "d" * 64,
    )
    monkeypatch.setattr("rtb.tester.read_owned_m1_identity", lambda *_args: pinned)
    monkeypatch.setattr("rtb.orchestrator.producers.make_owned_process_runner", runner)
    profile = SimpleNamespace(
        symbol="EURUSD", deposit=5000.0, currency="EUR", leverage=30,
        canonical_sha256=lambda: "c" * 64,
    )
    if limit_pin is not None:
        monkeypatch.setattr(
            "rtb.tester.backtest._bind_profile_pending_authority",
            lambda _profile, kwargs: kwargs.update(pending_registry_authority=object()),
        )
    with pytest.raises(ProcessTimeoutError) as failure:
        boundary.execute_exploratory(
            approved=object(), artifacts=SimpleNamespace(
                code_sha256="b" * 64, jobs_cwd=str(tmp_path),
                ex5_path=tmp_path / "x.ex5", period="H1",
                verified_limit_ex5_sha256=limit_pin,
            ), candidate=SimpleNamespace(candidate_id="candidate"), parameters={},
            dispatch=SimpleNamespace(dispatch_id="e" * 64, plan_sha256="f" * 64),
            generation=SimpleNamespace(attempt_id="a" * 64), professional_profile=profile,
            from_date=date(2022, 1, 1), to_date=date(2022, 1, 31),
            recorded_at_utc="2026-11-10T00:00:00Z",
        )
    assert captured["runtime_timeout_seconds"] == value
    assert captured["reported_timeout"] == value
    assert str(failure.value) == f"terminal timed out after {float(value)}s"


def test_authenticated_exploratory_uses_remaining_absolute_deadline(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from rtb.orchestrator.producers import OwnedMt5ProfessionalBoundary

    clock = [100.0]
    monkeypatch.setattr('rtb.orchestrator.producers.time.monotonic', lambda: clock[0])
    calls = []
    progress = SimpleNamespace(remaining_deadline_seconds=lambda: calls.append('remaining') or 3600)
    boundary = OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path, progress=progress,
                                           copy_ticks_range=object(), m1_tester_timeout_seconds=900)
    pinned = SimpleNamespace(window_from_utc='2022-01-01T00:00:00Z',
        window_to_utc='2022-02-01T00:00:00Z', canonical_sha256=lambda: 'd' * 64)

    def identity(*_args):
        clock[0] += 500
        return pinned

    monkeypatch.setattr('rtb.tester.read_owned_m1_identity', identity)
    captured = {}
    monkeypatch.setattr('rtb.orchestrator.producers.make_owned_process_runner',
                        lambda **kwargs: captured.update(kwargs) or object())
    monkeypatch.setattr('rtb.orchestrator.producers.execute_exploratory_backtest',
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError('stop')))
    profile = SimpleNamespace(symbol='EURUSD', canonical_sha256=lambda: 'c' * 64)
    with pytest.raises(RuntimeError, match='stop'):
        boundary.execute_exploratory(approved=object(), artifacts=SimpleNamespace(
            code_sha256='b' * 64, jobs_cwd=str(tmp_path), ex5_path=tmp_path / 'x.ex5',
            period='H1'), candidate=SimpleNamespace(candidate_id='candidate'), parameters={},
            dispatch=SimpleNamespace(dispatch_id='e' * 64, plan_sha256='f' * 64),
            generation=SimpleNamespace(attempt_id='a' * 64), professional_profile=profile,
            from_date=date(2022, 1, 1), to_date=date(2022, 1, 31), recorded_at_utc='now')
    assert calls == ['remaining']
    assert captured['runtime_deadline'] == 3700
    assert captured['inactivity_timeout_seconds'] == 900
    assert captured['progress_supervision'] is True
    assert captured.get('runtime_timeout_seconds') is None


def test_default_profile_keeps_the_legacy_call_shape(conn, tmp_path: Path) -> None:
    """An omitted setting must pass through exactly as it did before the field."""
    configs = dataclasses.replace(
        _via_pipeline_profile(tmp_path, _document()), execution_fidelity=None
    )
    assert configs.m1_tester_timeout_seconds == DEFAULT_TESTER_TIMEOUT_SECONDS
    # The underlying default this preserves, read from the real seam's signature.
    assert inspect.signature(run_backtest).parameters["timeout"].default == (
        DEFAULT_TESTER_TIMEOUT_SECONDS
    )
    campaign, candidate, strategy, _ = _setup(
        conn, name="m1_timeout_default", entry_state=CandidateState.COMPILED
    )
    tester = _RecordingTester(_ORDINARY_SCRIPT)

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=tester.deps(), configs=configs,
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert tester.dispatches
    assert all("timeout" not in dispatch for dispatch in tester.dispatches)


def test_explicit_backtest_timeout_wins_over_the_configured_limit(conn, tmp_path: Path) -> None:
    configs = dataclasses.replace(
        _via_pipeline_profile(tmp_path, _document(m1_tester_timeout_seconds=900)),
        execution_fidelity=None,
    )
    artifacts = dataclasses.replace(_artifacts(), backtest_kwargs={"timeout": 42})
    campaign, candidate, strategy, _ = _setup(
        conn, name="m1_timeout_explicit", entry_state=CandidateState.COMPILED
    )
    tester = _RecordingTester(_ORDINARY_SCRIPT)

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=tester.deps(), configs=configs, artifacts=artifacts,
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert tester.dispatches
    assert all(dispatch.get("timeout") == 42 for dispatch in tester.dispatches)
    assert artifacts.backtest_kwargs == {"timeout": 42}


def test_explicit_model4_backtest_kwargs_never_receive_the_m1_limit(conn, tmp_path: Path) -> None:
    configs = dataclasses.replace(
        _via_pipeline_profile(tmp_path, _document(m1_tester_timeout_seconds=900)),
        execution_fidelity=None,
    )
    artifacts = dataclasses.replace(_artifacts(), backtest_kwargs={"model": 4})
    campaign, candidate, strategy, _ = _setup(
        conn, name="m1_timeout_model4", entry_state=CandidateState.COMPILED
    )
    tester = _RecordingTester(_ORDINARY_SCRIPT)

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=tester.deps(), configs=configs, artifacts=artifacts,
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert tester.dispatches
    assert all(dispatch.get("model") == 4 for dispatch in tester.dispatches)
    assert all("timeout" not in dispatch for dispatch in tester.dispatches)
