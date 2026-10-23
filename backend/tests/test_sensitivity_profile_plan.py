"""Pure percentage OAT and native-admission probes; all execution boundaries are fake."""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import types
from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from rtb.optimization.profile_config import EligibleParameter, PercentAxis
from rtb.sensitivity.errors import GridSpecError, SensitivityError
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.profile_config import PercentageOatConfig, parse_sensitivity_config
from rtb.sensitivity.profile_plan import OatBudgetInsufficiency, build_percentage_oat_plan


@pytest.fixture(autouse=True)
def no_external_execution(monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("external/provider execution forbidden in percentage OAT tests")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    for name in ("openai", "anthropic", "MetaTrader5"):
        module = types.ModuleType(name)
        module.__getattr__ = forbidden
        monkeypatch.setitem(sys.modules, name, module)
    yield calls
    assert calls == []


def configuration(count=2):
    names = tuple(f"p{i:02}" for i in range(count))
    return PercentageOatConfig(
        tuple(PercentAxis(name) for name in names),
        tuple(EligibleParameter(name, "int", 10, 0, 100) for name in names),
        "strategy", "revision-1",
    )


def test_selected_anchor_is_separate_from_unchanged_declared_baseline():
    config = configuration()
    before = asdict(config)
    native = {"p00": 20, "p01": 30, "fixed": True}
    plan = build_percentage_oat_plan(native, config)
    raw = plan.envelope()
    assert raw["declared_config"] == json.loads(json.dumps(before))
    assert raw["effective_anchor"]["p00"] == {"type": "int", "value": 20}
    assert raw["effective_anchor"]["p01"]["value"] == 30
    assert raw["anchor_provenance"]["source"] == "supplied-map;native-authentication-required"
    assert asdict(config) == before
    grid = plan.grid()
    assert grid == generate_perturbation_grid(native, config)
    assert raw["P"] == 9 and raw["A"] == raw["C"] == 0
    assert grid[0].params == native and grid[0].param_name is None
    assert sum(point.params == native for point in grid) == 1
    assert all(sum(point.params[key] != native[key] for key in native) == 1 for point in grid[1:])
    assert len({point["point_id"] for point in raw["points"]}) == 9
    assert build_percentage_oat_plan(native, config).envelope_json == plan.envelope_json
    raw["effective_anchor"]["p00"]["value"] = 99
    assert plan.envelope()["effective_anchor"]["p00"]["value"] == 20


def test_constant_axes_retained_and_baseline_not_duplicated():
    config = configuration(2)
    native = {"p00": 0, "p01": 20}
    raw = build_percentage_oat_plan(native, config).envelope()
    assert len(raw["domains"]) == 2 and raw["domains"][0]["effective_levels"] == 1
    assert raw["domains"][0]["reason"] == "zero_anchor_no_scale"
    assert raw["P"] == 5
    assert len(generate_perturbation_grid(native, config)) == 5


@pytest.mark.parametrize("last_max,total", [(10, 49), (11, 50), (12, 51)])
def test_exact_native_cap_and_plus_one_insufficiency_retains_all_axes(last_max, total):
    config = configuration(13)
    last = replace(config.perturbations[-1], min_value=10, max_value=last_max)
    config = replace(config, perturbations=(*config.perturbations[:-1], last))
    base = dict.fromkeys((item.name for item in config.eligible_parameters), 10)
    if total <= 50:
        assert len(generate_perturbation_grid(base, config)) == total
    else:
        with pytest.raises(OatBudgetInsufficiency) as failure:
            generate_perturbation_grid(base, config)
        raw = failure.value.metadata()
        assert raw["N"] == "51" and raw["P"] == raw["A"] == raw["C"] == 0
        assert raw["points"] == [] and raw["status"] == "budget_insufficient"
        assert len(raw["domains"]) == len(raw["unexecuted_coverage"]) == 13
        assert raw["declared_axis_order"] == [axis.name for axis in config.perturbations]


@pytest.mark.parametrize("base", [{"p00": True}, {"p00": 20.0}, {"p00": 101}, {}])
def test_invalid_native_stage_type_or_bounds_refuse(base):
    with pytest.raises(GridSpecError):
        generate_perturbation_grid(base, configuration(1))


@pytest.mark.parametrize("change", [
    {"mode": None}, {"mode": "unknown"}, {"max_grid_points": True},
    {"max_grid_points": 51}, {"eligible_parameters": []}, {"strategy_revision": ""},
    {"effective_anchor": {"p00": 20}}, {"anchor_provenance": {"source": "spoofed-native"}},
])
def test_closed_oat_controls_and_cap_refuse(change):
    raw = asdict(configuration(1)) | change
    with pytest.raises(SensitivityError):
        parse_sensitivity_config(raw)


def test_driver_rejects_stale_foreign_type_and_unbound_config_before_dispatch(monkeypatch):
    import rtb.orchestrator.driver as driver
    from rtb.serialization import canonical_config_json

    config = configuration(1)
    native = SimpleNamespace(id=1, candidate_id="candidate", campaign_id=2,
                             lineage_strategy_id="strategy", params_json='{"p00":20}')
    campaign = SimpleNamespace(id=2, campaign_id="campaign")
    repository = Mock()
    repository.get.return_value = native
    monkeypatch.setattr(driver, "CandidateRepository", lambda _: repository)
    monkeypatch.setattr(driver, "_resolve_effective_params", lambda *_: {"p00": 20})
    pinned = SimpleNamespace(sensitivity_json=canonical_config_json(config))
    monkeypatch.setattr(driver, "CampaignRobustnessConfigRepository",
                        lambda _: SimpleNamespace(get=lambda _: pinned))
    arguments = dict(
        approved=object(), campaign=campaign, candidate=native,
        binding=SimpleNamespace(strategy_id="strategy"), artifacts=object(),
        configs=SimpleNamespace(sensitivity=config), now_fn=lambda: "now", deps=object(),
    )
    for stale in ({"p00": 10}, {"p00": 20.0}, {"p00": 20, "foreign": 1}):
        with pytest.raises(GridSpecError, match="binding"):
            driver._measure_sensitivity(object(), params=stale, **arguments)
    native.lineage_strategy_id = "foreign"
    with pytest.raises(GridSpecError, match="binding"):
        driver._measure_sensitivity(object(), params={"p00": 20}, **arguments)
    native.lineage_strategy_id = "strategy"
    pinned.sensitivity_json = "{}"
    with pytest.raises(GridSpecError, match="binding"):
        driver._measure_sensitivity(object(), params={"p00": 20}, **arguments)


def test_preflight_derives_every_reachable_selected_anchor_without_dispatch(monkeypatch):
    import rtb.orchestrator.preflight as preflight
    from rtb.optimization.profile_config import AutomaticProfileConfig
    from rtb.storage import db
    from rtb.walkforward.config import WalkForwardConfig

    config = configuration(1)
    eligible = (EligibleParameter("p00", "int", 100, 0, 200),)
    oat = replace(config, eligible_parameters=eligible)
    joint = AutomaticProfileConfig(
        (PercentAxis("p00"),), eligible, "strategy", "revision-1", 5,
    )
    native = SimpleNamespace(id=1, candidate_id="candidate", campaign_id=2,
                             lineage_strategy_id="strategy", state="BACKTESTED")
    campaign = SimpleNamespace(train_start_utc="2020-01-01T00:00:00Z",
                               oos_start_utc="2021-01-01T00:00:00Z")
    monkeypatch.setattr(preflight, "_resolve_effective_params", lambda *_: {"p00": 100})
    monkeypatch.setattr(preflight, "CampaignRepository",
                        lambda _: SimpleNamespace(get_by_row_id=lambda _: campaign))
    monkeypatch.setattr(preflight, "StagedOptimizationRepository",
                        lambda _: SimpleNamespace(get_plan=lambda _: None))
    configs = SimpleNamespace(
        optimization=joint, sensitivity=oat,
        walk_forward=WalkForwardConfig(n_folds=2, min_fold_days=1),
    )
    observed = []
    original = generate_perturbation_grid

    def record(base, current):
        observed.append(dict(base))
        return original(base, current)

    monkeypatch.setattr(preflight, "generate_perturbation_grid", record)
    with db.connect(":memory:") as conn:
        preflight.verify_robustness_config_usable(conn, candidate=native, configs=configs)
    assert {base["p00"] for base in observed} == {80, 90, 100, 110, 120}
    from rtb.orchestrator.errors import UnusableRobustnessConfigError
    configs.sensitivity = replace(oat, eligible_parameters=(
        EligibleParameter("p00", "int", 100, 0, 110),
    ))
    with db.connect(":memory:") as conn:
        with pytest.raises(UnusableRobustnessConfigError, match="legal bounds"):
            preflight.verify_robustness_config_usable(conn, candidate=native, configs=configs)


def test_driver_freezes_native_anchor_metadata_and_authenticates_point_resume(monkeypatch):
    from backend.tests.test_sensitivity_runner import _FakeTester, _metrics

    import rtb.orchestrator.driver as driver
    from rtb.serialization import canonical_config_json

    config = configuration(1)
    native = SimpleNamespace(id=1, candidate_id="candidate", campaign_id=2,
                             lineage_strategy_id="strategy", params_json='{"p00":20}')
    campaign = SimpleNamespace(id=2, campaign_id="campaign",
                               train_start_utc="2020-01-01T00:00:00Z",
                               train_end_utc="2020-06-30T00:00:00Z",
                               oos_start_utc="2020-06-30T00:00:00Z")
    monkeypatch.setattr(driver, "CandidateRepository",
                        lambda _: SimpleNamespace(get=lambda _: native))
    monkeypatch.setattr(driver, "_resolve_effective_params", lambda *_: {"p00": 20})
    monkeypatch.setattr(driver, "CampaignRobustnessConfigRepository",
                        lambda _: SimpleNamespace(get=lambda _: SimpleNamespace(
                            sensitivity_json=canonical_config_json(config),
                        )))
    stored_campaign = SimpleNamespace(**vars(campaign))
    monkeypatch.setattr(driver, "CampaignRepository",
                        lambda _: SimpleNamespace(get_by_row_id=lambda _: stored_campaign))
    evidence, stored = {}, {}
    monkeypatch.setattr(driver, "CandidateBacktestRepository",
                        lambda _: SimpleNamespace(
                            get_evidence=lambda _, stage: evidence.get(stage),
                        ))
    monkeypatch.setattr(driver, "BacktestRepository",
                        lambda _: SimpleNamespace(get=lambda key: stored[key]))

    def ingest(_, report, binding, *, ingested_at_utc, candidate_stage):
        key = len(stored) + 1
        stored[key] = SimpleNamespace(id=key, **asdict(report.metrics))
        evidence[candidate_stage.stage] = SimpleNamespace(
            backtest_id=key, inputs_json=candidate_stage.inputs_json,
            evaluation_from_utc=candidate_stage.evaluation_from_utc,
            evaluation_to_utc=candidate_stage.evaluation_to_utc,
        )
        return SimpleNamespace(backtest_id=key)

    monkeypatch.setattr(driver, "ingest_report", ingest)
    fake = _FakeTester([_metrics(net_profit=100.0)] * 5)
    reservations = []
    kwargs = dict(
        approved=object(), campaign=campaign, candidate=native,
        binding=SimpleNamespace(strategy_id="strategy"), params={"p00": 20},
        artifacts=SimpleNamespace(jobs_cwd=None, ex5_path="fake.ex5", symbol="EURUSD",
                                  period="H1", backtest_kwargs={}),
        configs=SimpleNamespace(sensitivity=config, execution_fidelity=None),
        now_fn=lambda: "2020-01-01T00:00:00Z",
        deps=SimpleNamespace(run_backtest_fn=fake.run_backtest_fn,
                             parse_report_fn=fake.parse_report_fn,
                             reserve_execution_fn=lambda *args: reservations.append(args)),
    )
    result = driver._measure_sensitivity(object(), **kwargs)
    assert len(fake.run_backtest_calls) == len(reservations) == 5
    metadata = json.loads(reservations[0][1].split(";oat_plan=", 1)[1].rsplit(";sha256=", 1)[0])
    assert metadata["effective_anchor"]["p00"]["value"] == 20
    assert metadata["declared_config"]["eligible_parameters"][0]["baseline"] == 10
    assert metadata["anchor_provenance"]["candidate_id"] == "candidate"
    assert metadata["anchor_provenance"]["evaluation_to_utc"] == "2020-06-29"
    assert metadata["P"] == 5 and metadata["A"] == metadata["C"] == 0
    assert driver._measure_sensitivity(object(), **kwargs) == result
    assert len(fake.run_backtest_calls) == len(reservations) == 5
    evidence["sensitivity:0"].inputs_json = '{"p00":10}'
    with pytest.raises(GridSpecError, match="different inputs"):
        driver._measure_sensitivity(object(), **kwargs)
    assert len(fake.run_backtest_calls) == 5
    campaign.campaign_id = "foreign-campaign"
    with pytest.raises(GridSpecError, match="window binding"):
        driver._measure_sensitivity(object(), **kwargs)
    assert len(fake.run_backtest_calls) == 5


def test_joint_oat_planning_populations_and_counts_are_not_pooled():
    from rtb.optimization.profile_config import AutomaticProfileConfig
    from rtb.optimization.profile_plan import build_profile_plan

    oat_config = configuration(7)
    joint = AutomaticProfileConfig(
        oat_config.perturbations, oat_config.eligible_parameters,
        oat_config.strategy_id, oat_config.strategy_revision, 500,
    )
    base = dict.fromkeys((item.name for item in oat_config.eligible_parameters), 10)
    joint_raw = build_profile_plan(base, joint).envelope()
    oat_raw = build_percentage_oat_plan(base, oat_config).envelope()
    assert joint_raw["N"] == "78125" and joint_raw["P"] == 500
    assert oat_raw["N"] == "29" and oat_raw["P"] == 29
    assert oat_raw["A"] == oat_raw["C"] == 0
    assert all(sum(hits) == 29 for hits in oat_raw["planned_hits"].values())


def test_native_oat_over_budget_refuses_every_fake_dispatch_with_coverage(monkeypatch):
    import rtb.orchestrator.driver as driver
    from rtb.serialization import canonical_config_json

    config = configuration(13)
    config = replace(config, perturbations=(
        *config.perturbations[:-1],
        replace(config.perturbations[-1], min_value=10, max_value=12),
    ))
    base = dict.fromkeys((item.name for item in config.eligible_parameters), 10)
    native = SimpleNamespace(id=1, candidate_id="candidate", campaign_id=2,
                             lineage_strategy_id="strategy", params_json=json.dumps(base))
    campaign = SimpleNamespace(id=2, campaign_id="campaign",
                               train_start_utc="2020-01-01T00:00:00Z",
                               train_end_utc="2020-06-30T00:00:00Z",
                               oos_start_utc="2020-06-30T00:00:00Z")
    monkeypatch.setattr(driver, "CandidateRepository",
                        lambda _: SimpleNamespace(get=lambda _: native))
    monkeypatch.setattr(driver, "_resolve_effective_params", lambda *_: dict(base))
    monkeypatch.setattr(driver, "CampaignRobustnessConfigRepository",
                        lambda _: SimpleNamespace(get=lambda _: SimpleNamespace(
                            sensitivity_json=canonical_config_json(config),
                        )))
    monkeypatch.setattr(driver, "CampaignRepository",
                        lambda _: SimpleNamespace(get_by_row_id=lambda _: campaign))
    dispatch = Mock(side_effect=AssertionError("no execution admitted over OAT budget"))
    monkeypatch.setattr(driver, "run_sensitivity", dispatch)
    with pytest.raises(OatBudgetInsufficiency) as failure:
        driver._measure_sensitivity(
            object(), approved=object(), campaign=campaign, candidate=native,
            binding=SimpleNamespace(strategy_id="strategy"), params=base, artifacts=object(),
            configs=SimpleNamespace(sensitivity=config), now_fn=lambda: "now", deps=object(),
        )
    raw = failure.value.metadata()
    assert raw["N"] == "51" and raw["P"] == raw["A"] == raw["C"] == 0
    assert len(raw["domains"]) == len(raw["unexecuted_coverage"]) == 13
    assert "p12" in str(failure.value) and "unexecuted_coverage" in str(failure.value)
    assert all(not any(hits) for hits in raw["planned_hits"].values())
    dispatch.assert_not_called()
