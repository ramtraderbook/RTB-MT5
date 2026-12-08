"""Search-cost sidecar, fail-soft reader, snapshot, and API parity."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.reporting import ReportWriter, RunIdentity
from rtb.reporting.approval import ApprovalView, OptimizationSection, StageWindow
from rtb.reporting.sink import scan_reports
from rtb.reports_root import (
    METRIC_FIELDS,
    SEARCH_COST_FIELDS,
    SEARCH_COST_KEY,
    metrics_path_for,
    read_report_search_cost,
)
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as Deal

SERIES = [1.0, -0.5, 2.0, 0.5, -1.0]
CLOCK = datetime(2026, 8, 11, 12, 0, 0)
OOS_WINDOW = {
    "window_from": "2024-01-01",
    "window_to": "2025-01-01",
    "out_of_sample_from": "2024-01-01T00:00:00Z",
    "out_of_sample_to": "2025-01-01T00:00:00Z",
}


def _report() -> BacktestReport:
    deals: list[Deal] = []
    balance = 10_000.0
    start = datetime(2024, 1, 1)
    for number, profit in enumerate(SERIES, 1):
        common = {
            "symbol": "EURUSD",
            "order": number,
            "commission": 0.0,
            "swap": 0.0,
            "comment": "",
            "volume": 0.1,
        }
        deals.append(
            Deal(
                time=start + timedelta(days=number * 2 - 2),
                deal=number * 2,
                type="buy",
                direction="in",
                price=1.1,
                profit=0.0,
                balance=balance,
                **common,
            )
        )
        balance += profit
        deals.append(
            Deal(
                time=start + timedelta(days=number * 2 - 1),
                deal=number * 2 + 1,
                type="sell",
                direction="out",
                price=1.2,
                profit=profit,
                balance=balance,
                **common,
            )
        )
    return BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=2.0,
            gross_profit=3.5,
            gross_loss=-1.5,
            profit_factor=3.5 / 1.5,
            expected_payoff=0.4,
            total_trades=5,
            max_drawdown=1.0,
            max_drawdown_percent=0.01,
            total_deals=len(deals),
        ),
        deals=tuple(deals),
        opening_balance=10_000.0,
        opening_balance_at=start,
    )


def _emit(root: Path, *, trial_count: int | None = 5) -> Path:
    return (
        ReportWriter(root=root, clock=lambda: CLOCK)
        .emit_backtest(
            _report(),
            RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001", stage="in-sample"),
            trial_count=trial_count,
        )
        .page_path
    )


def test_approval_sidecar_and_index_reuse_out_of_sample_search_cost(
    tmp_path: Path,
) -> None:
    writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
    identity = RunIdentity(
        symbol="EURUSD",
        period="D1",
        candidate_id="cand-001",
        stage="out-of-sample",
        **OOS_WINDOW,
        driven=True,
    )
    out_of_sample = writer.emit_backtest(_report(), identity, trial_count=5)
    approval = writer.emit_approval(
        ApprovalView(
            identity=RunIdentity(
                symbol="EURUSD",
                period="D1",
                candidate_id="cand-001",
                stage="approved-for-demo",
                **{
                    key: value
                    for key, value in OOS_WINDOW.items()
                    if key.startswith("out_of_sample_")
                },
                driven=True,
            ),
            approved_at="2026-08-11T12:00:00Z",
            code_sha256="a" * 64,
            windows=(
                StageWindow(
                    label="out-of-sample",
                    backtest_id=1,
                    points=(("2024-01-01T00:00:00", 10_000.0),),
                    summary=out_of_sample.analysis.summary,
                ),
            ),
            optimization=OptimizationSection(available=False),
            gates=(),
        )
    )

    expected = read_report_search_cost(out_of_sample.page_path)
    assert expected is not None
    assert read_report_search_cost(approval.page_path) == expected
    indexed = next(entry for entry in scan_reports(tmp_path) if entry.stage == "approved-for-demo")
    assert indexed.search_cost == expected


def test_newer_loose_out_of_sample_cannot_override_pipeline_search_cost(
    tmp_path: Path,
) -> None:
    stamps = iter((CLOCK, CLOCK + timedelta(seconds=1), CLOCK + timedelta(seconds=2)))
    writer = ReportWriter(root=tmp_path, clock=lambda: next(stamps))
    common = {
        "symbol": "EURUSD",
        "period": "D1",
        "candidate_id": "cand-001",
        "stage": "out-of-sample",
        **OOS_WINDOW,
    }
    authoritative = writer.emit_backtest(
        _report(), RunIdentity(**common, driven=True), trial_count=5
    )
    loose = writer.emit_backtest(_report(), RunIdentity(**common, driven=False), trial_count=99)
    approval = writer.emit_approval(
        ApprovalView(
            identity=RunIdentity(
                symbol="EURUSD",
                period="D1",
                candidate_id="cand-001",
                stage="approved-for-demo",
                **{
                    key: value
                    for key, value in OOS_WINDOW.items()
                    if key.startswith("out_of_sample_")
                },
                driven=True,
            ),
            approved_at="2026-08-11T12:00:02Z",
            code_sha256="a" * 64,
            windows=(
                StageWindow(
                    label="out-of-sample",
                    backtest_id=1,
                    points=(("2024-01-01T00:00:00", 10_000.0),),
                    summary=authoritative.analysis.summary,
                ),
            ),
            optimization=OptimizationSection(available=False),
            gates=(),
        )
    )

    loose_search_cost = read_report_search_cost(loose.page_path)
    assert loose_search_cost is not None
    assert loose_search_cost["trial_count"] == 99
    expected = read_report_search_cost(authoritative.page_path)
    assert expected is not None
    assert read_report_search_cost(approval.page_path) == expected


def test_loose_out_of_sample_alone_cannot_seed_approval_search_cost(
    tmp_path: Path,
) -> None:
    writer = ReportWriter(root=tmp_path, clock=lambda: CLOCK)
    loose = writer.emit_backtest(
        _report(),
        RunIdentity(
            symbol="EURUSD",
            period="D1",
            candidate_id="cand-001",
            stage="out-of-sample",
            **OOS_WINDOW,
            driven=False,
        ),
        trial_count=99,
    )
    approval = writer.emit_approval(
        ApprovalView(
            identity=RunIdentity(
                symbol="EURUSD",
                period="D1",
                candidate_id="cand-001",
                stage="approved-for-demo",
                **{
                    key: value
                    for key, value in OOS_WINDOW.items()
                    if key.startswith("out_of_sample_")
                },
                driven=True,
            ),
            approved_at="2026-08-11T12:00:00Z",
            code_sha256="a" * 64,
            windows=(
                StageWindow(
                    label="out-of-sample",
                    backtest_id=1,
                    points=(("2024-01-01T00:00:00", 10_000.0),),
                    summary=loose.analysis.summary,
                ),
            ),
            optimization=OptimizationSection(available=False),
            gates=(),
        )
    )

    assert read_report_search_cost(approval.page_path) is None


def _client(root: Path) -> TestClient:
    return TestClient(
        create_app(
            ApiSettings(db_path="unused.db", registry_path="unused.yaml", reports_root=root)
        ),
        base_url="http://127.0.0.1",
    )


def _sidecar(path: Path) -> dict[str, object]:
    return json.loads(metrics_path_for(path).read_text(encoding="utf-8"))


def _snapshot(root: Path) -> dict[str, object]:
    document = (root / "index.html").read_text(encoding="utf-8")
    match = re.search(
        r'<script id="report-data" type="application/json">(.*?)</script>',
        document,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1))["reports"][0]["search_cost"]


def _report_payload(report: Path) -> dict[str, object]:
    document = report.read_text(encoding="utf-8")
    match = re.search(
        r'<script id="report-data" type="application/json">(.*?)</script>',
        document,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1))["search_cost"]


def test_metric_fields_remain_the_performance_summary_contract() -> None:
    assert METRIC_FIELDS == (
        "profit_factor",
        "return_to_max_drawdown",
        "max_drawdown_percent",
        "max_stagnation_days",
        "trade_count",
    )


def test_funnel_search_cost_snapshot_and_api_match_stamped_evidence(tmp_path: Path) -> None:
    evidence = {
        "source": "funnel-grid", "status": "complete", "reason": None,
        "trial_count": 4, "selection_counts": {"screening_model1_m1_ohlc": 3,
            "winner_revalidation_model4": 1}, "validation_counts": {"final_oos_model4": 1},
    }
    outcome = ReportWriter(root=tmp_path, clock=lambda: CLOCK).emit_backtest(
        _report(), RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001",
                               stage="in-sample"), trial_count=1, funnel_search_cost=evidence,
    )
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>',
                      page, re.DOTALL)
    snapshot = json.loads(match.group(1))["reports"][0]["funnel_search_cost"]
    response = _client(tmp_path).get("/reports")
    assert response.status_code == 200
    api = response.json()[0]["funnel_search_cost"]
    assert api == snapshot
    assert api["source"] == "funnel-grid"
    assert api["status"] == "complete"
    assert api["trial_count"] == 4
    assert api["validation_counts"] == {"final_oos_model4": 1}
    assert api["undeflated_confidence"] is not None
    assert api["deflated_confidence"] is not None
    assert _sidecar(outcome.page_path)["search_cost"]["trial_count"] == 1


def test_funnel_invalid_count_suppresses_deflated_claim_without_hiding_report(
    tmp_path: Path,
) -> None:
    evidence = {"source": "funnel-grid", "status": "complete", "reason": None,
                "trial_count": 4, "selection_counts": {"screening_model1_m1_ohlc": 4},
                "validation_counts": {}}
    outcome = ReportWriter(root=tmp_path, clock=lambda: CLOCK).emit_backtest(
        _report(), RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001",
                               stage="in-sample"), trial_count=1, funnel_search_cost=evidence,
    )
    payload = _sidecar(outcome.page_path)
    payload["funnel_search_cost"]["trial_count"] = True
    metrics_path_for(outcome.page_path).write_text(json.dumps(payload), encoding="utf-8")
    response = _client(tmp_path).get("/reports")
    assert response.status_code == 200
    row = response.json()[0]
    assert row["name"] == outcome.page_path.name
    cost = row["funnel_search_cost"]
    assert cost["status"] == "unavailable"
    assert cost["trial_count"] is None
    assert cost["deflated_confidence"] is None
    assert cost["reason"]
    assert row["search_cost"]["trial_count"] == 1


@pytest.mark.parametrize("damage", ["unknown_category", "wrong_total", "missing_caveat"])
def test_funnel_corruption_cannot_publish_deflated_confidence(tmp_path: Path, damage: str) -> None:
    evidence = {"source": "funnel-grid", "status": "complete", "reason": None,
                "trial_count": 4, "selection_counts": {"screening_model1_m1_ohlc": 3,
                    "winner_revalidation_model4": 1}, "validation_counts": {}}
    outcome = ReportWriter(root=tmp_path, clock=lambda: CLOCK).emit_backtest(
        _report(), RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001",
                               stage="in-sample"), trial_count=1, funnel_search_cost=evidence,
    )
    payload = _sidecar(outcome.page_path)
    cost = payload["funnel_search_cost"]
    if damage == "unknown_category":
        cost["selection_counts"] = {"unknown": 4}
    elif damage == "wrong_total":
        cost["selection_counts"]["winner_revalidation_model4"] = 2
    else:
        cost["approximate"] = False
    metrics_path_for(outcome.page_path).write_text(json.dumps(payload), encoding="utf-8")
    row = _client(tmp_path).get("/reports").json()[0]["funnel_search_cost"]
    assert row["deflated_confidence"] is None
    if damage != "missing_caveat":
        assert row["status"] == "unavailable"
        assert row["trial_count"] is None


def test_one_fixed_series_matches_the_independent_arithmetic_everywhere(
    tmp_path: Path,
) -> None:
    """The constants come from the paper derivation in test_analytics_sharpe."""
    report = _emit(tmp_path)
    stamped = _sidecar(report)[SEARCH_COST_KEY]
    assert isinstance(stamped, dict)
    assert stamped["trade_count"] == 5
    assert stamped["trial_count"] == 5
    assert stamped["sharpe_per_trade"] == pytest.approx(0.3350831, abs=1e-6)
    assert stamped["undeflated_confidence"] == pytest.approx(0.7514497, abs=1e-6)
    assert stamped["selection_bar"] == pytest.approx(0.5962970, abs=1e-6)
    assert stamped["deflated_confidence"] == pytest.approx(0.2982779, abs=1e-6)

    parsed = read_report_search_cost(report)
    individual = _report_payload(report)
    snapshot = _snapshot(tmp_path)
    api = _client(tmp_path).get("/reports").json()[0]["search_cost"]
    assert parsed is not None
    for field in SEARCH_COST_FIELDS:
        assert individual[field] == parsed.get(field)
        assert snapshot[field] == parsed.get(field)
        assert api[field] == parsed.get(field)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("verdict", "not-a-verdict"),
        ("trial_count", 5.5),
        ("trade_count", True),
        ("sharpe_per_trade", float("nan")),
        ("undeflated_confidence", "0.75"),
        ("selection_bar", float("inf")),
        ("approximate", 1),
        ("measurable", "true"),
    ],
)
def test_each_invalid_field_isolated_from_valid_siblings(
    tmp_path: Path, field: str, bad: object
) -> None:
    report = _emit(tmp_path)
    payload = _sidecar(report)
    nested = payload[SEARCH_COST_KEY]
    assert isinstance(nested, dict)
    nested[field] = bad
    metrics_path_for(report).write_text(json.dumps(payload), encoding="utf-8")
    parsed = read_report_search_cost(report)
    assert parsed is not None
    assert field not in parsed
    if field == "verdict":
        assert parsed["trade_count"] == 5
    else:
        assert parsed["verdict"] == "below"


def test_partial_deflated_claim_is_suppressed_without_pair_and_caveat(
    tmp_path: Path,
) -> None:
    report = _emit(tmp_path)
    payload = _sidecar(report)
    nested = payload[SEARCH_COST_KEY]
    assert isinstance(nested, dict)
    nested["undeflated_confidence"] = None
    metrics_path_for(report).write_text(json.dumps(payload), encoding="utf-8")
    parsed = read_report_search_cost(report)
    assert parsed is not None
    assert "deflated_confidence" not in parsed
    assert "charged" not in parsed
    assert parsed["confident"] is False


@pytest.mark.parametrize("corruption", ["legacy", "shape", "json", "utf8"])
def test_legacy_and_corrupt_sidecars_keep_the_report_listable(
    tmp_path: Path, corruption: str
) -> None:
    report = _emit(tmp_path)
    sidecar = metrics_path_for(report)
    if corruption == "legacy":
        payload = _sidecar(report)
        payload.pop(SEARCH_COST_KEY)
        sidecar.write_text(json.dumps(payload), encoding="utf-8")
    elif corruption == "shape":
        payload = _sidecar(report)
        payload[SEARCH_COST_KEY] = []
        sidecar.write_text(json.dumps(payload), encoding="utf-8")
    elif corruption == "json":
        sidecar.write_text("{{", encoding="utf-8")
    else:
        sidecar.write_bytes(b"\xff\xfebroken")
    response = _client(tmp_path).get("/reports")
    assert response.status_code == 200
    assert response.json()[0]["name"] == report.name
    assert response.json()[0]["search_cost"] is None


def test_testclient_temporary_tree_matches_the_generated_snapshot(tmp_path: Path) -> None:
    _emit(tmp_path, trial_count=None)
    assert _client(tmp_path).get("/reports").json()[0]["search_cost"] == _snapshot(tmp_path)
    assert scan_reports(tmp_path)[0].search_cost is not None
