from __future__ import annotations

import dataclasses
import json
import math
import sqlite3
from datetime import date

import pytest

from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionPolicy,
    evaluate_oos_promotion,
    validate_trial_search,
)
from rtb.storage.db import connect
from rtb.storage.evidence import OptimizationTrialRepository, OptimizationTrialWrite
from rtb.storage.schema import apply_migrations
from rtb.tester import backtest as tester_backtest
from rtb.tester.errors import BacktestError
from rtb.tester.profile import TesterExecutionProfile as ExecutionProfile
from rtb.tester.receipt import (
    DatasetAttestation,
    EffectiveTesterConfiguration,
    InconclusiveTesterReceiptError,
)
from rtb.tester.receipt import (
    TesterExecutionReceipt as ExecutionReceipt,
)
from rtb.tester.tickdata import TickDatasetSnapshot


def _profile() -> ExecutionProfile:
    snapshot = '{"entries":[],"snapshot_version":1,"symbol":"eurusd"}'
    import hashlib

    return ExecutionProfile(
        schema_version=1, model=4, deposit=10_000.0, currency="USD", leverage=100,
        terminal_id="research_01", terminal_build=6000, tester_agent="local",
        broker="Broker", data_server="Broker-Demo", account_mode="hedging",
        symbol="EURUSD", symbol_suffix="", symbol_digits=5, point=0.00001,
        contract_size=100_000.0, volume_min=0.01, volume_max=100.0,
        volume_step=0.01, stops_level_points=0, freeze_level_points=0,
        spread_points=10.0, commission_per_lot=7.0, swap_long=-1.0,
        swap_short=0.5, slippage_points=2.0, sessions=("00:00-23:59",),
        timezone="UTC", dataset_snapshot_json=snapshot,
        dataset_sha256=hashlib.sha256(snapshot.encode()).hexdigest(),
    )


def _receipt(*, digest: str | None = None, model: int = 4) -> ExecutionReceipt:
    profile = _profile()
    actual = digest or profile.dataset_sha256
    return ExecutionReceipt.create(
        requested_profile=profile,
        effective=EffectiveTesterConfiguration.from_profile(profile, model=model),
        dataset=DatasetAttestation(
            pinned_sha256=profile.dataset_sha256,
            pre_run_sha256=actual,
            consumed_sha256=actual,
            post_run_sha256=actual,
        ),
        report_sha256="a" * 64,
        recorded_at_utc="2026-08-14T00:00:00Z",
    )


def test_receipt_fails_closed_for_mutated_ticks_and_effective_model_mismatch() -> None:
    with pytest.raises(InconclusiveTesterReceiptError, match="dataset"):
        _receipt(digest="b" * 64).require_decisive()
    with pytest.raises(InconclusiveTesterReceiptError, match="model"):
        _receipt(model=1).require_decisive()


def test_receipt_fails_closed_when_report_attestation_is_missing() -> None:
    receipt = dataclasses.replace(_receipt(), report_sha256=None)
    with pytest.raises(InconclusiveTesterReceiptError, match="report"):
        receipt.require_decisive()


def test_receipt_refuses_unrelated_dataset_even_when_attestation_is_self_consistent() -> None:
    receipt = _receipt()
    unrelated = "b" * 64
    receipt = dataclasses.replace(
        receipt,
        dataset=DatasetAttestation(unrelated, unrelated, unrelated, unrelated),
    )
    with pytest.raises(InconclusiveTesterReceiptError, match="requested profile dataset"):
        receipt.require_decisive()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("spread_points", 99.0),
        ("commission_per_lot", 99.0),
        ("sessions", ("09:00-17:00",)),
        ("timezone", "America/New_York"),
        ("contract_size", 1_000.0),
    ],
)
def test_receipt_attests_representative_contract_cost_session_and_timezone_drift(
    field: str, value: object
) -> None:
    receipt = _receipt()
    receipt = dataclasses.replace(
        receipt, effective=dataclasses.replace(receipt.effective, **{field: value})
    )
    with pytest.raises(InconclusiveTesterReceiptError, match=field):
        receipt.require_decisive()


@pytest.mark.parametrize("probe", [None, object()])
def test_attested_backtest_refuses_missing_effective_probe_before_launch(
    monkeypatch: pytest.MonkeyPatch, probe
) -> None:
    launched: list[bool] = []
    monkeypatch.setattr(
        tester_backtest,
        "run_backtest",
        lambda *args, **kwargs: launched.append(True),
    )
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    with pytest.raises(BacktestError, match="effective tester configuration"):
        tester_backtest.run_attested_backtest(
            object(),
            "candidate.ex5",
            profile=_profile(),
            period="H1",
            from_date=date(2026, 1, 1),
            to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=probe,
        )
    assert launched == []


def test_attested_backtest_samples_effective_configuration_after_tester(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    order: list[str] = []
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    monkeypatch.setattr(
        tester_backtest,
        "run_backtest",
        lambda *args, **kwargs: order.append("tester") or report,
    )
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    tester_backtest.run_attested_backtest(
        object(),
        "candidate.ex5",
        profile=_profile(),
        period="H1",
        from_date=date(2026, 1, 1),
        to_date=date(2026, 1, 2),
        dataset_probe=lambda stage: order.append(stage) or snapshot,
        effective_probe=lambda: order.append("effective")
        or EffectiveTesterConfiguration.from_profile(_profile()),
    )
    assert order == ["pre", "tester", "effective", "consumed", "post"]


def test_attested_backtest_refuses_post_run_effective_drift(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    launched: list[bool] = []
    monkeypatch.setattr(
        tester_backtest,
        "run_backtest",
        lambda *args, **kwargs: launched.append(True) or report,
    )
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    drifted = dataclasses.replace(
        EffectiveTesterConfiguration.from_profile(_profile()), model=1
    )
    with pytest.raises(InconclusiveTesterReceiptError, match="effective tester model"):
        tester_backtest.run_attested_backtest(
            object(),
            "candidate.ex5",
            profile=_profile(),
            period="H1",
            from_date=date(2026, 1, 1),
            to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: drifted,
        )
    assert launched == [True]


def test_trial_repository_is_append_only_and_search_validation_rejects_bad_rows() -> None:
    conn = connect(":memory:")
    apply_migrations(conn)
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "VALUES (1,'c-1','{}','{\"max_candidates\":10,\"max_generations\":10,"
        "\"max_optimization_passes\":10,\"max_campaign_runtime_seconds\":1000,"
        "\"max_parameter_count\":10,\"max_strategy_complexity_score\":100}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01',"
        "'2024-03-01','2024-04-01','ACTIVE','2026-08-14T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{}',1,0,1,1.0,'2026-08-14T00:00:00Z')"
    )
    receipt = _receipt()
    repo = OptimizationTrialRepository(conn)
    row = OptimizationTrialWrite(
        candidate_id=1, pass_number=1, ordinal=1,
        parameters_json='{"period":10}', window_from_utc="2025-01-01T00:00:00Z",
        window_to_utc="2025-02-01T00:00:00Z", metrics_json='{"score":1.5}',
        tester_receipt_json=receipt.canonical_json(),
        tester_receipt_sha256=receipt.canonical_sha256(), verdict="PASS",
        recorded_at_utc="2026-08-14T00:00:00Z",
    )
    saved = repo.append(row)
    assert saved.ordinal == 1
    with pytest.raises(sqlite3.IntegrityError):
        repo.append(row)
    validation = validate_trial_search(repo.list_for_pass(1, 1), dispatched_count=1)
    assert validation.total_search_cost == 1
    invalid = dataclasses.replace(saved, metrics_json=json.dumps({"score": math.nan}))
    with pytest.raises(ValueError, match="non-finite"):
        validate_trial_search((invalid,), dispatched_count=1)
    with pytest.raises(ValueError, match="incomplete"):
        validate_trial_search((saved,), dispatched_count=2)


def test_oos_promotion_distinguishes_economic_failure_from_inconclusive() -> None:
    policy = OOSPromotionPolicy.conservative_defaults()
    incomplete = evaluate_oos_promotion({"net_profit": 1.0}, policy=policy, search_cost=None)
    assert incomplete.verdict is EvidenceVerdict.INCONCLUSIVE
    marginal = evaluate_oos_promotion(
        {"trades": 2, "net_profit": 1.0, "stressed_net_expectancy": -0.1,
         "max_drawdown_pct": 2.0, "max_profit_concentration": 0.2,
         "profitable_subperiod_fraction": 0.8, "is_degradation": 0.1,
         "deflated_sharpe": 0.5}, policy=policy, search_cost=10,
    )
    assert marginal.verdict is EvidenceVerdict.FAIL
