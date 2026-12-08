import hashlib
import json
from argparse import Namespace
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
from backend.tests.test_tester_backtest import FakeBacktestRunner, _research_terminal_under

from rtb.orchestrator import reuse_dispatch_guard
from rtb.orchestrator.__main__ import _build_tester_deps
from rtb.storage.campaigns import ExecutionProfileRepository
from rtb.tester import backtest, process
from rtb.tester.pending_registry import PendingRegistryAuthority


def _deps(monkeypatch, profile):
    monkeypatch.setattr(reuse_dispatch_guard, "candidate_has_linked_reuse", lambda *_: False)
    monkeypatch.setattr(process.PowerShellProcessLister, "list_processes", lambda *_: [])
    monkeypatch.setattr(
        ExecutionProfileRepository, "project_for_campaign",
        lambda self, _: SimpleNamespace(profile_id="profile" if profile else None),
    )
    monkeypatch.setattr(
        ExecutionProfileRepository, "runtime_projection",
        lambda self, _: SimpleNamespace(runtime_profile=profile),
    )
    monkeypatch.setattr(PendingRegistryAuthority, "from_profile", lambda _: None)
    deps = _build_tester_deps(
        Namespace(no_report=True, oos_spend_confirmed=False), object(),
        candidate=SimpleNamespace(campaign_id=1, candidate_id="candidate"),
        professional_boundary=object(),
    )
    if profile is not None:
        from rtb.orchestrator.driver import _bind_m1_profile_account

        return _bind_m1_profile_account(deps, profile)
    return replace(deps, m1_default_account={
        "deposit": 10000.0, "currency": "USD", "leverage": 100,
    })


def _ini(monkeypatch, tmp_path, profile, **account):
    deps = _deps(monkeypatch, profile)
    approved, experts = _research_terminal_under(tmp_path)
    (experts / "candidate.ex5").write_bytes(b"compiled")
    monkeypatch.setattr(backtest.uuid, "uuid4", lambda: SimpleNamespace(hex="a" * 32))
    deps.run_backtest_fn(
        approved, experts / "candidate.ex5", symbol="EURUSD", period="H1",
        from_date=date(2025, 1, 1), to_date=date(2025, 1, 2),
        runner=FakeBacktestRunner(write_report=True), research_prefix=str(tmp_path),
        cwd=tmp_path / "job", **account,
    )
    return (tmp_path / "job" / "tester.ini").read_bytes()


def test_walk_forward_provenance_records_actual_profile_account(tmp_path):
    from backend.tests.test_orchestrator_driver import _artifacts, _configs

    from rtb.orchestrator.driver import _walk_forward_provenance, generate_fold_windows

    approved, _ = _research_terminal_under(tmp_path)
    campaign = SimpleNamespace(
        id=1, campaign_id="campaign", train_start_utc="2022-01-01T00:00:00Z",
        oos_start_utc="2023-01-01T00:00:00Z",
    )
    candidate = SimpleNamespace(id=1, candidate_id="candidate", lineage_strategy_id=None)
    configs = _configs()
    windows = generate_fold_windows(campaign.train_start_utc, campaign.oos_start_utc,
                                    configs.walk_forward)
    account = {"deposit": 5000.0, "currency": "EUR", "leverage": 30}
    common = dict(approved=approved, campaign=campaign, candidate=candidate, params={},
                  artifacts=_artifacts(), configs=configs, windows=windows)
    current, _ = _walk_forward_provenance(**common, m1_profile_account=account)
    historical, _ = _walk_forward_provenance(**common)
    assert json.loads(current)["robustness_backtest_kwargs"] == account
    assert "m1_profile_account" not in json.loads(historical)


def test_no_profile_new_provenance_records_actual_defaults(monkeypatch, tmp_path):
    from backend.tests.test_orchestrator_driver import _artifacts, _configs

    from rtb.orchestrator.driver import _walk_forward_account, _walk_forward_provenance

    deps = _deps(monkeypatch, None)
    artifacts = _artifacts()
    configs = _configs()
    approved, _ = _research_terminal_under(tmp_path)
    account = _walk_forward_account(deps, artifacts, configs)
    provenance, _ = _walk_forward_provenance(
        approved=approved, campaign=SimpleNamespace(id=1, campaign_id="campaign"),
        candidate=SimpleNamespace(id=1, candidate_id="candidate", lineage_strategy_id=None),
        params={}, artifacts=artifacts, configs=configs, windows=(), m1_profile_account=account,
    )
    assert json.loads(provenance)["robustness_backtest_kwargs"] == {
        "deposit": 10000.0, "currency": "USD", "leverage": 100,
    }
    custom = replace(artifacts, backtest_kwargs={"deposit": 7500.0, "currency": "GBP"})
    assert _walk_forward_account(deps, custom, configs) == {
        "deposit": 7500.0, "currency": "GBP", "leverage": 100,
    }


def test_composed_m1_dispatch_uses_campaign_account(monkeypatch, tmp_path):
    profile = SimpleNamespace(deposit=5000.0, currency="EUR", leverage=30)
    ini = _ini(monkeypatch, tmp_path, profile).decode("utf-16-le")
    assert "Deposit=5000.0\r\n" in ini
    assert "Currency=EUR\r\n" in ini
    assert "Leverage=30\r\n" in ini


def test_default_profile_and_historical_ini_are_identical(monkeypatch, tmp_path):
    historical = _ini(monkeypatch, tmp_path / "historical", None)
    defaults = _ini(
        monkeypatch, tmp_path / "defaults",
        SimpleNamespace(deposit=10000.0, currency="USD", leverage=100),
    )
    assert defaults == historical
    assert "Deposit=10000.0\r\nCurrency=USD\r\nLeverage=100\r\n" in historical.decode(
        "utf-16-le"
    )


def test_service_driver_uses_profile_account_and_provenance(monkeypatch, tmp_path):
    from backend.tests import test_orchestrator_driver as fixtures

    from rtb.campaign.states import CandidateState
    from rtb.fidelity import ExecutionFidelityPolicy
    from rtb.orchestrator import driver, service
    from rtb.orchestrator.models import CandidateDriveInput, RetryPolicy, TesterDeps
    from rtb.storage import db
    from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode

    conn = db.connect(":memory:")
    configs = replace(
        fixtures._configs(), execution_fidelity=ExecutionFidelityPolicy(),
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0,
        ),
    )
    campaign, candidate, strategy, _ = fixtures._setup(
        conn, name="service_account", entry_state=CandidateState.COMPILED, configs=configs,
    )
    fixtures._bind_professional_profile(
        conn, campaign, configs=configs,
        profile_changes={"deposit": 5000.0, "currency": "EUR", "leverage": 30},
    )
    approved, experts = _research_terminal_under(tmp_path)
    ex5 = experts / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    artifacts = replace(fixtures._artifacts(), ex5_path=ex5)
    monkeypatch.setattr(process.PowerShellProcessLister, "list_processes", lambda *_: [])

    class StopAfterDispatch(Exception):
        pass

    def capture(_conn, **kwargs):
        deps = kwargs["deps"]
        deps.run_backtest_fn(
            approved, ex5, symbol="EURUSD", period="M15",
            from_date=date(2020, 1, 1), to_date=date(2020, 1, 2),
            runner=FakeBacktestRunner(write_report=True), research_prefix=str(tmp_path),
            cwd=tmp_path / "job",
        )
        recorded = {}
        monkeypatch.setattr(driver, "_refuse_if_campaign_closed", lambda *_a, **_k: None)
        monkeypatch.setattr(driver, "run_walk_forward", lambda *_a, **_k: object())
        monkeypatch.setattr(driver, "_emit_robustness_page", lambda *_a, **_k: None)
        monkeypatch.setattr(
            driver, "evaluate_walk_forward_gate", lambda *_a, **kw: recorded.update(kw),
        )
        driver._measure_walk_forward(
            conn, approved=approved, campaign=campaign, candidate=candidate, params={},
            artifacts=artifacts, configs=configs, usage=fixtures._SAFE_USAGE,
            now_fn=fixtures._now_fn_factory(), deps=deps,
        )
        ini = (tmp_path / "job" / "tester.ini").read_bytes().decode("utf-16-le")
        assert "Deposit=5000.0\r\nCurrency=EUR\r\nLeverage=30\r\n" in ini
        assert json.loads(recorded["provenance_json"])["robustness_backtest_kwargs"] == {
            "model": 1, "deposit": 5000.0, "currency": "EUR", "leverage": 30,
        }
        raise StopAfterDispatch

    monkeypatch.setattr(driver, "_step_compiled", capture)
    drive = CandidateDriveInput(
        approved=approved, campaign=campaign, candidate=candidate, design_id="design",
        strategy_id=strategy.strategy_id, workspace_root=tmp_path, symbol="EURUSD", period="M15",
        configs=configs, deps=TesterDeps(), now_fn=fixtures._now_fn_factory(),
        tick_pin_terminal_dir=tmp_path, retry_policy=RetryPolicy(), oos_spend_confirmed=False,
    )
    with pytest.raises(StopAfterDispatch):
        service.drive_candidate(
            conn, drive, compose_artifacts_fn=lambda _: artifacts,
            compose_usage_fn=lambda _: fixtures._SAFE_USAGE,
            stage_fn=lambda _stack, _drive, item: item,
            resolve_identity_fn=lambda _: strategy,
        )


@pytest.mark.parametrize("account", [
    {"deposit": 9000.0}, {"currency": "GBP"}, {"leverage": 100},
    {"deposit": 9000.0, "currency": "GBP", "leverage": 100},
])
def test_conflicting_account_is_refused_before_writing_ini(monkeypatch, tmp_path, account):
    from rtb.orchestrator.errors import InputBindingError

    profile = SimpleNamespace(deposit=5000.0, currency="EUR", leverage=30)
    with pytest.raises(InputBindingError):
        _ini(monkeypatch, tmp_path, profile, **account)
    assert not (tmp_path / "job" / "tester.ini").exists()


def test_equal_account_keywords_are_accepted(monkeypatch, tmp_path):
    profile = SimpleNamespace(deposit=5000.0, currency="EUR", leverage=30)
    ini = _ini(monkeypatch, tmp_path, profile, deposit=5000, currency="EUR", leverage=30)
    assert "Deposit=5000.0\r\nCurrency=EUR\r\nLeverage=30\r\n" in ini.decode("utf-16-le")


def test_null_walk_forward_provenance_keeps_historical_mismatch_error(monkeypatch, tmp_path):
    from backend.tests.test_orchestrator_driver import _artifacts, _configs

    from rtb.orchestrator import driver
    from rtb.orchestrator.errors import InputBindingError
    from rtb.orchestrator.models import TesterDeps

    stored = SimpleNamespace(
        fold_windows_json="[]", fold_metrics_json="[]", provenance_json="null",
        provenance_sha256=hashlib.sha256(b"null").hexdigest(),
    )
    monkeypatch.setattr(driver, "WalkForwardResultRepository", lambda _: SimpleNamespace(
        get=lambda _: stored,
    ))
    monkeypatch.setattr(driver, "build_walk_forward_result", lambda *_: object())
    monkeypatch.setattr(driver, "generate_fold_windows", lambda *_: ())
    approved, _ = _research_terminal_under(tmp_path)
    campaign = SimpleNamespace(id=1, campaign_id="campaign", train_start_utc="2022-01-01",
                               oos_start_utc="2023-01-01")
    candidate = SimpleNamespace(id=1, campaign_id=1, candidate_id="candidate",
                                lineage_strategy_id=None)
    with pytest.raises(InputBindingError, match="^persisted walk-forward evidence provenance "
                       "does not match its inputs$"):
        driver._load_persisted_walk_forward_result(
            object(), approved=approved, campaign=campaign, candidate=candidate, params={},
            artifacts=_artifacts(), configs=_configs(), deps=TesterDeps(),
        )


def test_profile_wrapper_preserves_bound_method_introspection():
    from rtb.orchestrator.driver import _bind_m1_profile_account
    from rtb.orchestrator.errors import InputBindingError
    from rtb.orchestrator.models import TesterDeps

    class Recorder:
        def __init__(self):
            self.calls = []

        def run(self, *args, **kwargs):
            self.calls.append(kwargs)

    recorder = Recorder()
    original = recorder.run
    deps = _bind_m1_profile_account(
        TesterDeps(run_backtest_fn=original),
        SimpleNamespace(deposit=5000.0, currency="EUR", leverage=30),
    )
    assert deps.run_backtest_fn.__self__ is recorder
    assert deps.run_backtest_fn.__wrapped__ is original
    deps.run_backtest_fn(None, None)
    assert recorder.calls == [{"deposit": 5000.0, "currency": "EUR", "leverage": 30}]
    with pytest.raises(InputBindingError):
        deps.run_backtest_fn(None, None, deposit=9000.0)
    assert len(recorder.calls) == 1


def test_integer_default_profile_preserves_ini_bytes(monkeypatch, tmp_path):
    historical = _ini(monkeypatch, tmp_path / "historical", None)
    profiled = _ini(monkeypatch, tmp_path / "profiled", SimpleNamespace(
        deposit=10000, currency="USD", leverage=100,
    ))
    assert profiled == historical


def test_tester_deps_positional_parser_compatibility():
    from rtb.orchestrator.models import TesterDeps

    def parse(_path):
        pass

    assert TesterDeps(backtest.run_backtest, parse).parse_report_fn is parse


def test_account_projection_cannot_change_composed_dispatch(monkeypatch, tmp_path):
    profile = SimpleNamespace(deposit=5000.0, currency="EUR", leverage=30)
    deps = _deps(monkeypatch, profile)
    try:
        deps.m1_profile_account["deposit"] = 9999.0
    except TypeError:
        pass
    approved, experts = _research_terminal_under(tmp_path)
    (experts / "candidate.ex5").write_bytes(b"compiled")
    deps.run_backtest_fn(
        approved, experts / "candidate.ex5", symbol="EURUSD", period="H1",
        from_date=date(2025, 1, 1), to_date=date(2025, 1, 2),
        runner=FakeBacktestRunner(write_report=True), research_prefix=str(tmp_path),
        cwd=tmp_path / "job",
    )
    ini = (tmp_path / "job" / "tester.ini").read_bytes().decode("utf-16-le")
    assert "Deposit=5000.0\r\nCurrency=EUR\r\nLeverage=30\r\n" in ini


def test_exploratory_boundary_uses_profile_account(monkeypatch, tmp_path):
    from rtb.orchestrator import producers
    from rtb.tester import config_gen

    pinned = SimpleNamespace(
        window_from_utc="2022-01-01T00:00:00Z", window_to_utc="2022-02-01T00:00:00Z",
        canonical_sha256=lambda: "d" * 64,
    )
    monkeypatch.setattr("rtb.tester.read_owned_m1_identity", lambda *_: pinned)
    monkeypatch.setattr(producers, "make_owned_process_runner", lambda **_: object())
    monkeypatch.setattr(backtest, "_bind_profile_pending_authority", lambda *_: None)
    observed = {}

    def run(_approved, _ex5, **kwargs):
        config = config_gen.BacktestConfig(
            expert="candidate.ex5", symbol=kwargs["symbol"], period=kwargs["period"],
            from_date=kwargs["from_date"], to_date=kwargs["to_date"], report="report",
            deposit=kwargs.get("deposit", 10000.0), currency=kwargs.get("currency", "USD"),
            leverage=kwargs.get("leverage", 100), model=kwargs["model"],
        )
        path = tmp_path / "exploration.ini"
        config_gen.write_tester_ini(config, path)
        observed["ini"] = path.read_bytes().decode("utf-16-le")
        raise RuntimeError("captured tester config")

    monkeypatch.setattr(backtest, "run_backtest", run)
    monkeypatch.setattr(
        producers, "execute_exploratory_backtest",
        lambda _reservation, **kwargs: kwargs["tester_runner"](),
    )
    profile = SimpleNamespace(
        symbol="EURUSD", deposit=5000.0, currency="EUR", leverage=30,
        canonical_sha256=lambda: "c" * 64,
    )
    with pytest.raises(RuntimeError, match="captured tester config"):
        producers.OwnedMt5ProfessionalBoundary(
            terminal_data_dir=tmp_path, copy_ticks_range=lambda *_: None,
        ).execute_exploratory(
            approved=object(),
            artifacts=SimpleNamespace(code_sha256="b" * 64, jobs_cwd=tmp_path,
                                      ex5_path=tmp_path / "x.ex5", period="H1",
                                      verified_limit_ex5_sha256=None),
            candidate=SimpleNamespace(candidate_id="candidate-1"), parameters={},
            dispatch=SimpleNamespace(dispatch_id="e" * 64, plan_sha256="f" * 64),
            generation=SimpleNamespace(attempt_id="a" * 64), professional_profile=profile,
            from_date=date(2022, 1, 1), to_date=date(2022, 1, 31),
            recorded_at_utc="2026-11-10T00:00:00Z",
        )
    assert "Deposit=5000.0\r\nCurrency=EUR\r\nLeverage=30\r\n" in observed["ini"]
