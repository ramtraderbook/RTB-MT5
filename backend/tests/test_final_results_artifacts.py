from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from rtb.report_archive_binding import encode_binding, make_binding
from rtb.storage.final_results_artifacts import _documented_metrics, historical_report

IDENTITY = {
    "candidate_id": "candidate-a",
    "campaign_id": "campaign-a",
    "design_id": "design-a",
    "code_sha256": "a" * 64,
    "symbol": "EURUSD",
    "period": "D1",
    "stage": "in-sample",
}


def write_report(root: Path, name: str = "in-sample-one.html", **identity: object) -> Path:
    target = root / "reports" / "candidate-a" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "identity": {
            **IDENTITY,
            "deposit": 100000,
            "window_from": "2020-01-01",
            "window_to": "2020-02-01",
            **identity,
        },
        "summary": {
            "net_profit": 155.3,
            "trade_count": 130,
            "max_drawdown": 215.1,
            "max_drawdown_percent": 0.21,
            "final_balance": 100155.3,
        },
        "curve": [["2020-01-01 00:00:00", 100000, 0], ["2020-01-31 00:00:00", 100155.3, 0]],
        "extremes": {"max_win_streak": 2, "largest_win": 44.5},
        "significance": {"confidence_low_percent": 12.5},
        "trades": [{
            "number": 1, "side": "long", "net": 155.3,
            "entry_time": "2020-01-01", "exit_time": "2020-01-02",
        }],
        "histogram": [{"lo": -1, "hi": 1, "n": 1}],
        "by_side": [{"key": "long", "n": 1, "net": 155.3, "wins": 1}],
        "costs": None,
    }
    target.write_text(
        '<script id="report-data" type="application/json">' + json.dumps(data) + "</script>",
        encoding="utf-8",
    )
    return target


def test_captured_report_data_preserves_summary_contract_units_and_typed_flags() -> None:
    captured = json.loads(
        (
            Path(__file__).parent
            / "fixtures"
            / "historical_metrics"
            / "captured-report-data.json"
        ).read_text()
    )
    documented = _documented_metrics(captured)
    values = {item["field"]: item for item in documented["summary"]["values"]}
    assert len(values) == 15
    assert values["profit_factor"]["unit"] == "ratio"
    assert values["trade_count"]["unit"] == "count"
    assert values["max_stagnation_days"]["unit"] == "days"
    assert values["net_profit"]["value"] == 3046.61
    assert len(documented["summary"]["timestamps"]) == 4
    significance = next(group for group in documented["groups"] if group["key"] == "significance")
    flags = {item["identifier"]: item for item in significance["metrics"]}
    assert flags["significance.crosses_breakeven"]["value"] is True
    captured["significance"]["crosses_breakeven"] = False
    significance_group = next(
        group
        for group in _documented_metrics(captured)["groups"]
        if group["key"] == "significance"
    )
    false_flags = {item["identifier"]: item for item in significance_group["metrics"]}
    assert false_flags["significance.crosses_breakeven"]["status"] == "available"
    assert false_flags["significance.crosses_breakeven"]["value"] is False


def test_historical_report_keeps_identity_capital_and_recorded_only_provenance(
    tmp_path: Path,
) -> None:
    write_report(tmp_path)
    run = historical_report(tmp_path, IDENTITY)
    assert run["available"] is True
    assert run["metrics"]["total_net_profit"] == 155.3
    assert run["metrics"]["total_trades"] == 130
    assert run["capital"]["initial"] == 100000
    assert run["balance"]["samples"][1]["balance"] == 100155.3
    assert run["backtest_id"] is None
    assert run["model"] is None
    assert run["authentication"]["status"] == "recorded_only"
    assert run["documented_metrics"]["summary"]["available"] is True
    assert run["documented_metrics"]["groups"][0]["metrics"][0]["value"] == 2
    assert run["documented_metrics"]["records"]["trades"][0]["net"] == 155.3
    assert run["documented_metrics"]["availability"]["costs"] == "unavailable"


@pytest.mark.parametrize("field", list(IDENTITY))
def test_historical_report_rejects_foreign_identity(tmp_path: Path, field: str) -> None:
    write_report(tmp_path, **{field: "foreign"})
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_historical_report_rejects_ambiguity_missing_root_and_malformed_data(
    tmp_path: Path,
) -> None:
    assert historical_report(None, IDENTITY)["available"] is False
    path = write_report(tmp_path)
    write_report(tmp_path, "in-sample-two.html")
    assert historical_report(tmp_path, IDENTITY)["available"] is False
    path.write_text(
        '<script id="report-data" type="application/json">{broken}</script>', encoding="utf-8"
    )
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_documented_metrics_separate_missing_invalid_and_declared_costs() -> None:
    cost = {
        "model": {"slippage_pips_per_side": 0.5, "pip_value_per_lot": 10,
                  "commission_per_lot_per_order": 2.5, "declared_spread_pips": 0.3},
        "trade_count": 3, "total_cost": 12.0,
        "reported_net_profit": 100.0, "adjusted_net_profit": 88.0,
        "reported_profit_factor": 1.4, "adjusted_profit_factor": 1.1,
        "survives": True,
    }
    data = {"summary": {"net_profit": "invalid", "trade_count": 3}, "costs": cost}
    projected = _documented_metrics(data)
    values = {item["field"]: item for item in projected["summary"]["values"]}
    assert values["net_profit"]["status"] == "unavailable"
    assert "invalid" in values["net_profit"]["reason"]
    assert "did not document" in values["gross_profit"]["reason"]
    costs = next(group for group in projected["groups"] if group["key"] == "costs")
    metrics = {item["identifier"]: item for item in costs["metrics"]}
    assert projected["availability"]["costs"] == "available"
    assert metrics["costs.model.slippage_pips_per_side"]["value"] == 0.5
    assert metrics["costs.model.declared_spread_pips"]["unit"] == "pips"
    assert metrics["costs.reported_net_profit"]["value"] == 100.0
    assert metrics["costs.adjusted_net_profit"]["value"] == 88.0
    assert metrics["costs.reported_profit_factor"]["unit"] == "ratio"
    assert metrics["costs.survives"]["value"] is True


def test_unsupported_only_costs_do_not_advertise_available_metrics(tmp_path: Path) -> None:
    target = write_report(tmp_path)
    contents = target.read_text(encoding="utf-8")
    target.write_text(
        contents.replace(
            '"costs": null',
            '"costs": {"unknown_future_cost": 10, "model": {"unknown_model_cost": 5}}',
        ),
        encoding="utf-8",
    )
    run = historical_report(tmp_path, IDENTITY)
    assert run["available"] is True
    documented = run["documented_metrics"]
    costs = next(group for group in documented["groups"] if group["key"] == "costs")
    assert costs["metrics"] == []
    assert documented["availability"]["costs"] == "unavailable"

    invalid = _documented_metrics({"summary": {}, "costs": {"total_cost": "not-measured"}})
    invalid_group = next(group for group in invalid["groups"] if group["key"] == "costs")
    assert invalid_group["metrics"][0]["status"] == "unavailable"
    assert invalid["availability"]["costs"] == "unavailable"

    for input_costs in ({"total_cost": 0}, {"model": {"slippage_pips_per_side": 0}}):
        projection = _documented_metrics({"summary": {}, "costs": input_costs})
        group = next(group for group in projection["groups"] if group["key"] == "costs")
        assert len(group["metrics"]) == 1
        assert group["metrics"][0]["status"] == "available"
        assert group["metrics"][0]["value"] == 0
        assert projection["availability"]["costs"] == "available"


def test_verified_foreign_corrupt_sibling_does_not_hide_one_matching_report(
    tmp_path: Path,
) -> None:
    matching = write_report(tmp_path, "in-sample-two.html")
    foreign = write_report(tmp_path, "in-sample-one.html", design_id="foreign-design")
    foreign.write_text('<script id="report-data" type="application/json">{broken}</script>')
    binding = make_binding(tmp_path / "reports", foreign, foreign.read_bytes(), {
        **{key: None for key in (
            "candidate_id", "campaign_id", "design_id", "code_sha256", "symbol", "period",
            "stage", "window_from", "window_to", "in_sample_from", "in_sample_to",
            "out_of_sample_from", "out_of_sample_to",
        )},
        **{**IDENTITY, "design_id": "foreign-design",
           "window_from": "2020-01-01", "window_to": "2020-02-01"},
    })
    foreign.with_suffix(".identity.json").write_text(encode_binding(binding))
    assert matching.is_file()
    assert historical_report(tmp_path, IDENTITY)["available"] is True
    foreign.write_bytes(foreign.read_bytes() + b" ")
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_foreign_binding_cannot_hide_readable_embedded_identity_disagreement(
    tmp_path: Path,
) -> None:
    write_report(tmp_path, "in-sample-two.html")
    sibling = write_report(tmp_path, "in-sample-one.html")
    identity = {key: None for key in (
        "candidate_id", "campaign_id", "design_id", "code_sha256", "symbol", "period",
        "stage", "window_from", "window_to", "in_sample_from", "in_sample_to",
        "out_of_sample_from", "out_of_sample_to",
    )}
    identity.update(IDENTITY, design_id="foreign-design",
                    window_from="2020-01-01", window_to="2020-02-01")
    binding = make_binding(tmp_path / "reports", sibling, sibling.read_bytes(), identity)
    sibling.with_suffix(".identity.json").write_text(encode_binding(binding))
    assert historical_report(tmp_path, IDENTITY)["available"] is False
    sibling.with_suffix(".identity.json").unlink()
    assert historical_report(tmp_path, IDENTITY)["available"] is False  # duplicate exact match


def test_original_report_symlink_is_refused_before_canonicalization(tmp_path: Path) -> None:
    original = write_report(tmp_path, "original.html")
    linked = original.with_name("in-sample-link.html")
    try:
        os.symlink(original, linked)
    except OSError as exc:
        pytest.skip(f"Windows symlink unavailable: {exc}")
    assert linked.is_symlink()
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_original_directory_symlink_is_refused_before_canonicalization(tmp_path: Path) -> None:
    original = write_report(tmp_path, "in-sample-one.html")
    target = tmp_path / "other" / "candidate-a"
    target.parent.mkdir()
    original.parent.rename(target)
    try:
        os.symlink(target, original.parent, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Windows directory symlink unavailable: {exc}")
    assert original.parent.is_symlink()
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_foreign_binding_cannot_hide_readable_target_with_nonfinite_summary(
    tmp_path: Path,
) -> None:
    write_report(tmp_path, "in-sample-match.html")
    sibling = write_report(tmp_path, "in-sample-sibling.html")
    raw = sibling.read_bytes().replace(b'"net_profit": 155.3', b'"net_profit": 1e309')
    sibling.write_bytes(raw)
    identity = {key: None for key in (
        "candidate_id", "campaign_id", "design_id", "code_sha256", "symbol", "period",
        "stage", "window_from", "window_to", "in_sample_from", "in_sample_to",
        "out_of_sample_from", "out_of_sample_to",
    )}
    identity.update(IDENTITY, design_id="foreign-design",
                    window_from="2020-01-01", window_to="2020-02-01")
    binding = make_binding(tmp_path / "reports", sibling, raw, identity)
    sibling.with_suffix(".identity.json").write_text(encode_binding(binding), encoding="utf-8")
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_historical_report_rejects_path_escape_and_invalid_sample(tmp_path: Path) -> None:
    assert (
        historical_report(tmp_path, {**IDENTITY, "candidate_id": "../candidate-a"})["available"]
        is False
    )
    path = write_report(tmp_path)
    path.write_text(path.read_text().replace("100155.3, 0", "true, 0"), encoding="utf-8")
    assert historical_report(tmp_path, IDENTITY)["available"] is False


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity", "true"])
def test_historical_report_fails_closed_on_invalid_measured_values(
    tmp_path: Path, constant: str
) -> None:
    path = write_report(tmp_path)
    path.write_text(
        path.read_text().replace('"net_profit": 155.3', '"net_profit": ' + constant),
        encoding="utf-8",
    )
    run = historical_report(tmp_path, IDENTITY)
    assert run["available"] is True
    assert run["metrics"]["total_net_profit"] is None


@pytest.mark.parametrize("bad_count", [-1, 1.5, True, "165", float("nan")])
def test_historical_report_headline_count_uses_the_strict_count_contract(
    tmp_path: Path, bad_count: object
) -> None:
    fixture_root = Path(__file__).parent / "fixtures" / "historical_metrics"
    captured = json.loads(
        (fixture_root / "captured-is-report-data.json").read_text(encoding="utf-8")
    )
    expected = {**captured["identity"]}
    expected["stage"] = "in-sample"
    report_root = tmp_path / "reports" / expected["candidate_id"]
    report_root.mkdir(parents=True)
    source = (
        fixture_root / "actual-reports" / expected["candidate_id"]
        / "in-sample-20260805-035944.html"
    )
    target = report_root / source.name
    shutil.copyfile(source, target)
    text = target.read_text(encoding="utf-8")
    old = '"trade_count": 165'
    replacement = json.dumps(bad_count, allow_nan=True)
    target.write_text(
        text.rsplit(old, 1)[0] + '"trade_count": ' + replacement + text.rsplit(old, 1)[1],
        encoding="utf-8",
    )
    run = historical_report(tmp_path, expected)
    assert run["available"] is True
    assert run["metrics"]["total_trades"] is None


def test_actual_historical_headline_count_is_available_on_the_reader_path(tmp_path: Path) -> None:
    fixture_root = Path(__file__).parent / "fixtures" / "historical_metrics"
    captured = json.loads(
        (fixture_root / "captured-is-report-data.json").read_text(encoding="utf-8")
    )
    expected = {**captured["identity"], "stage": "in-sample"}
    report_root = tmp_path / "reports" / expected["candidate_id"]
    report_root.mkdir(parents=True)
    source = (
        fixture_root / "actual-reports" / expected["candidate_id"]
        / "in-sample-20260805-035944.html"
    )
    shutil.copyfile(source, report_root / source.name)
    run = historical_report(tmp_path, expected)
    assert run["metrics"]["total_trades"] == 165
    assert run["documented_metrics"]["summary"]["values"]


def test_historical_report_rejects_duplicate_report_data_keys(tmp_path: Path) -> None:
    target = write_report(tmp_path)
    target.write_text(
        '<script id="report-data" type="application/json">'
        '{"identity":{},"identity":{}}</script>',
        encoding="utf-8",
    )
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_documented_counts_use_paired_slices_and_reject_wrong_scalar_types() -> None:
    data = {
        "summary": {
            "trade_count": "165", "deal_count": 0, "net_profit": float("nan"),
        },
        "significance": {
            "trade_count": 7, "win_count": False, "crosses_breakeven": False,
        },
        "extremes": {
            "max_win_streak": "2", "max_loss_streak": 0.5,
        },
        "by_side": [{"key": "long", "n": 2.0, "wins": 0}],
    }
    documented = _documented_metrics(data)
    significance = next(group for group in documented["groups"] if group["key"] == "significance")
    by_side = next(group for group in documented["groups"] if group["key"] == "by_side")
    metrics = {item["identifier"]: item for item in significance["metrics"] + by_side["metrics"]}
    assert metrics["significance.trade_count"]["value"] == 7
    assert metrics["significance.trade_count"]["count_basis"] == "paired_net_slices"
    assert metrics["significance.win_count"]["status"] == "unavailable"
    assert metrics["significance.crosses_breakeven"]["value"] is False
    assert metrics["by_side.long.n"]["status"] == "unavailable"
    assert metrics["by_side.long.wins"]["value"] == 0
    extremes = next(group for group in documented["groups"] if group["key"] == "extremes")
    streaks = {item["identifier"]: item for item in extremes["metrics"]}
    assert streaks["extremes.max_win_streak"]["status"] == "unavailable"
    assert streaks["extremes.max_loss_streak"]["status"] == "unavailable"
    summary = {item["field"]: item for item in documented["summary"]["values"]}
    assert summary["trade_count"]["status"] == "unavailable"


def test_historical_report_accepts_date_window_end_of_day_and_rejects_both_sides(
    tmp_path: Path,
) -> None:
    path = write_report(tmp_path)
    text = path.read_text()
    text = text.replace(
        '"2020-01-31 00:00:00"',
        '"2020-02-01 23:59:59"',
    )
    path.write_text(text, encoding="utf-8")
    assert historical_report(tmp_path, IDENTITY)["available"] is True

    path.write_text(
        text.replace("2020-02-01 23:59:59", "2020-02-02 00:00:00"),
        encoding="utf-8",
    )
    assert historical_report(tmp_path, IDENTITY)["available"] is False

    path.write_text(
        text.replace("2020-01-01 00:00:00", "2019-12-31 23:59:59"),
        encoding="utf-8",
    )
    assert historical_report(tmp_path, IDENTITY)["available"] is False


def test_historical_report_preserves_unknown_currency_and_original_clock(tmp_path: Path) -> None:
    write_report(tmp_path)
    run = historical_report(tmp_path, IDENTITY)
    assert run["currency"] == {
        "status": "unknown",
        "value": None,
        "reason": "historical report does not declare currency",
    }
    assert run["window"]["timezone_status"] == "unknown"
    assert run["balance"]["samples"][0]["time_utc"] == "2020-01-01 00:00:00"


def test_actual_archived_is_and_oos_captures_keep_values_and_unknown_basis() -> None:
    fixture_root = Path(__file__).parent / "fixtures" / "historical_metrics"
    captures = {
        "in-sample": json.loads(
            (fixture_root / "captured-is-report-data.json").read_text(encoding="utf-8")
        ),
        "out-of-sample": json.loads(
            (fixture_root / "captured-oos-report-data.json").read_text(encoding="utf-8")
        ),
    }
    assert (
        captures["in-sample"]["identity"]["candidate_id"]
        == captures["out-of-sample"]["identity"]["candidate_id"]
    )
    assert captures["in-sample"]["summary"]["net_profit"] == 3046.61
    assert captures["in-sample"]["summary"]["final_balance"] == 13046.61
    assert captures["in-sample"]["summary"]["trade_count"] == 165
    assert captures["out-of-sample"]["summary"]["net_profit"] == 3038.87
    assert captures["out-of-sample"]["summary"]["final_balance"] == 13038.87
    assert captures["out-of-sample"]["summary"]["trade_count"] == 75
    assert captures["in-sample"]["identity"]["currency"] is None
    assert captures["out-of-sample"]["identity"]["currency"] is None
    assert captures["in-sample"]["identity"]["window_from"] == "2018-01-01"
    assert captures["out-of-sample"]["identity"]["window_from"] == "2024-01-01"
    for data in captures.values():
        documented = _documented_metrics(data)
        assert documented["summary"]["time_context"]["window_status"] == "available"
        assert len(documented["records"]["trades"]) == len(data["trades"])


def test_historical_report_supports_an_explicit_oos_report_without_replacing_execution(
    tmp_path: Path,
) -> None:
    write_report(tmp_path, "out-of-sample-one.html", stage="out-of-sample")
    run = historical_report(tmp_path, {**IDENTITY, "stage": "out-of-sample"})
    assert run["kind"] == "historical_reported_oos"
    assert run["authentication"]["status"] == "recorded_only"
    assert run["artifact_provenance"]["execution_key_available"] is False


def test_historical_report_confines_resolved_symlinks(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    write_report(outside)
    root = tmp_path / "source"
    (root / "reports").mkdir(parents=True)
    try:
        (root / "reports" / "candidate-a").symlink_to(
            outside / "reports" / "candidate-a", target_is_directory=True
        )
    except OSError:
        pytest.skip("symlink creation unavailable on this host")
    assert historical_report(root, IDENTITY)["available"] is False


def test_historical_opening_can_be_an_explicit_curve_sample_without_deposit_metadata(
    tmp_path: Path,
) -> None:
    write_report(tmp_path, deposit=None)
    run = historical_report(tmp_path, IDENTITY)
    assert run["capital"]["initial"] == 100000
    assert run["capital"]["source"] == "first_recorded_curve_sample"


@pytest.mark.parametrize(
    "tamper", [None, "hash", "attempt", "symbol", "window", "parameters", "summary", "malformed",
               "accepted", "status", "capital", "missing"]
)
def test_native_archive_requires_exact_receipt_bytes_identity_and_summary(
    tmp_path: Path, tamper: str | None
) -> None:
    import hashlib
    import re

    from rtb.native_report import _decode_report_bytes, _parse_html_rows, parse_report_bytes
    from rtb.storage.final_results_artifacts import archived_selected_report

    fixture = Path(__file__).parent / "fixtures" / "tester_reports" / "real_backtest_report.htm"
    text = _decode_report_bytes(fixture.read_bytes(), path=fixture)
    attempt_id = "a" * 64
    text = re.sub(
        r"(<table[^>]*>)",
        lambda match: (
            match[1] + f"<tr><td>Inputs:</td><td>InpAttestationAttemptId={attempt_id}</td></tr>"
        ),
        text,
        count=1,
        flags=re.I,
    )
    raw = text.encode("utf-8")
    report = parse_report_bytes(raw)
    rows = _parse_html_rows(text, path=fixture)
    settings = {row[0]: row[1] for row in rows if len(row) == 2 and row[0]}
    period = re.fullmatch(r"(\w+) \(([^ ]+) - ([^ ]+)\)", settings["Period:"])
    assert period
    context = {
        "available": True,
        "report_sha256": hashlib.sha256(raw).hexdigest(),
        "effective_parameters": {},
        "effective_window": {
            "from_utc": period[2].replace(".", "-") + "T00:00:00Z",
            "to_utc": period[3].replace(".", "-") + "T00:00:00Z",
        },
        "capital": report.opening_balance,
    }
    outcome = {
        "report_sha256": context["report_sha256"],
        "accepted": True,
        "status": "completed",
        "net_profit": report.metrics.total_net_profit,
        "total_trades": report.metrics.total_trades,
        "max_drawdown": report.metrics.max_drawdown,
    }
    attempt = {"attempt_id": attempt_id, "identity": {"requested_period": period[1]}}
    symbol = settings["Symbol:"]
    if tamper == "hash":
        context["report_sha256"] = "b" * 64
    elif tamper == "attempt":
        attempt["attempt_id"] = "../foreign"
    elif tamper == "symbol":
        symbol = "foreign"
    elif tamper == "window":
        context["effective_window"]["from_utc"] = "1999-01-01T00:00:00Z"
    elif tamper == "parameters":
        context["effective_parameters"] = {"missing": 3}
    elif tamper == "summary":
        outcome["net_profit"] += 1
    elif tamper == "malformed":
        raw = b"malformed report"
        outcome["report_sha256"] = context["report_sha256"] = hashlib.sha256(raw).hexdigest()
    if tamper == "accepted":
        outcome["accepted"] = False
    elif tamper == "status":
        outcome["status"] = "pending"
    elif tamper == "capital":
        context["capital"] += 1
    target = tmp_path / "tester_jobs" / "professional" / attempt_id / "report.htm"
    target.parent.mkdir(parents=True)
    if tamper != "missing":
        target.write_bytes(raw)
    recovered = archived_selected_report(tmp_path, attempt, context, outcome, symbol=symbol)
    if tamper is None:
        assert recovered == report
        assert recovered.opening_balance == 10000
    else:
        assert recovered is None


@pytest.mark.parametrize("value", ["1e309", "-1e309", "9" * 400])
@pytest.mark.parametrize("field", ["deposit", "unrelated_metadata"])
def test_historical_report_rejects_overflow_anywhere_before_response_serialization(
    tmp_path: Path, value: str, field: str
) -> None:
    path = write_report(tmp_path)
    original = path.read_text()
    if field == "deposit":
        damaged = original.replace('"deposit": 100000', '"deposit": ' + value)
    else:
        damaged = original.replace(
            '"deposit": 100000', '"deposit": 100000, "unrelated_metadata": ' + value
        )
    path.write_text(damaged, encoding="utf-8")
    assert historical_report(tmp_path, IDENTITY)["available"] is False



def test_empty_native_archive_does_not_invent_paired_statistics() -> None:
    from dataclasses import asdict

    from rtb.storage.final_results_artifacts import archived_run_detail
    from tests.reporting_builders import build_report

    report = build_report([])
    detail = archived_run_detail(report, asdict(report.metrics))
    for item in detail["groups"][0]["metrics"]:
        assert item["status"] == "unavailable" and item["value"] is None
    values = {item["field"]: item for item in detail["summary"]["values"]}
    assert values["trade_count"]["value"] == 0
    assert values["net_profit"]["value"] == 0
