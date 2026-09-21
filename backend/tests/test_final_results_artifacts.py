from __future__ import annotations

import json
from pathlib import Path

import pytest

from rtb.storage.final_results_artifacts import historical_report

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
    }
    target.write_text(
        '<script id="report-data" type="application/json">' + json.dumps(data) + "</script>",
        encoding="utf-8",
    )
    return target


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
    assert historical_report(tmp_path, IDENTITY)["available"] is False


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
    "tamper", [None, "hash", "attempt", "symbol", "window", "parameters", "summary", "malformed"]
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
    target = tmp_path / "tester_jobs" / "professional" / attempt_id / "report.htm"
    target.parent.mkdir(parents=True)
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
