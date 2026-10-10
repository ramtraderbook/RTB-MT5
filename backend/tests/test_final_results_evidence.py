from __future__ import annotations

# ruff: noqa: E501
import json
import subprocess
import sys

import pytest

from rtb.storage.final_results_report import _attempt_parameters


def test_attempt_parameters_only_expose_valid_canonical_requested_json() -> None:
    assert _attempt_parameters({"identity": {"parameters": {"period": 999}}})["available"] is False
    assert _attempt_parameters({"identity": {"requested_parameters_json": "not-json"}})["available"] is False
    assert _attempt_parameters({"identity": {"requested_parameters_json": "[1]"}})["available"] is False
    assert _attempt_parameters({
        "identity": {"requested_parameters_json": json.dumps({"period": 20})}
    }) == {
        "available": True,
        "values": {"period": 20},
        "source": "canonical_requested_parameters",
    }


def test_receipt_row_hash_and_canonical_identity_must_match() -> None:
    from rtb.storage.final_results_evidence import authenticate_receipt_row

    class Snapshot:
        canonical_sha256 = "a" * 64
        reservation_identity_json = (
            '{"requested_parameters_json":"{}","requested_window_from_utc":"a",'
            '"requested_window_to_utc":"b","requested_profile_sha256":"' + "b" * 64
            + '","requested_period":"H1","model":4}'
        )

    identity = {
        "candidate_id": "candidate-1", "campaign_id": "campaign-1",
        "code_sha256": "c" * 64, "design_sha256": "d" * 64,
        "campaign_profile_sha256": "e" * 64, "causal_authority_sha256": "f" * 64,
        "generation_attempt_id": "generation-1", "generation_seed_sha256": "1" * 64,
        "attestation_plan_sha256": "2" * 64, "terminal_id": "research-1",
        "terminal_build": 5000, "dataset_sha256": "3" * 64, "attempt_nonce": "nonce-1",
        "requested_parameters_json": "{}", "requested_window_from_utc": "a",
        "requested_window_to_utc": "b", "requested_profile_sha256": "b" * 64,
        "requested_period": "H1", "model": 4,
    }
    Snapshot.reservation_identity_json = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    assert authenticate_receipt_row(Snapshot(), "a" * 64, identity)["available"] is True
    assert authenticate_receipt_row(Snapshot(), "c" * 64, identity)["available"] is False
    for field, value in {
        "candidate_id": "candidate-2", "campaign_id": "campaign-2",
        "code_sha256": "0" * 64, "generation_attempt_id": "generation-2",
        "causal_authority_sha256": "4" * 64,
    }.items():
        assert authenticate_receipt_row(Snapshot(), "a" * 64, {**identity, field: value})["available"] is False


@pytest.mark.parametrize(
    ("net_profit", "max_drawdown", "expected_raw", "expected_ratio"),
    ((25.0, 5.0, 5.0, 5.0), (25.0, 0.0, 0.0, None),
     (25.0, None, None, None), (25.0, float("inf"), None, None),
     (25.0, -5.0, -5.0, None)),
)
def test_run_keeps_invalid_persisted_drawdown_raw_but_ratio_unavailable(
    net_profit: float, max_drawdown: float | None, expected_raw: float | None,
    expected_ratio: float | None,
) -> None:
    import sqlite3

    from rtb.storage import final_results_report as report_projection

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE backtests (id INTEGER PRIMARY KEY, symbol TEXT, timeframe TEXT, "
        "ingested_at_utc TEXT, total_net_profit REAL, gross_profit REAL, gross_loss REAL, "
        "profit_factor REAL, max_drawdown REAL, max_drawdown_percent REAL, total_trades REAL, "
        "expected_payoff REAL)"
    )
    conn.execute(
        "CREATE TABLE deals (backtest_id INTEGER, time_utc TEXT, balance REAL, seq INTEGER)"
    )
    conn.execute(
        "CREATE TABLE backtest_openings (backtest_id INTEGER, opening_balance REAL, "
        "opening_balance_at_utc TEXT)"
    )
    conn.execute(
        "INSERT INTO backtests VALUES (1,'EURUSD','H1','2024-01-01',?,?,?,?,?,?,?,?)",
        (net_profit, 40.0, -15.0, 1.5, max_drawdown, 2.5, 12, 2.0),
    )

    run = report_projection._run(conn, 1, label="OOS")

    assert run["metrics"]["max_drawdown"] == expected_raw
    assert run["metrics"]["return_to_max_drawdown"] == expected_ratio


def test_storage_final_results_projection_does_not_import_tester() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import rtb.storage.final_results_report; "
                "assert not any(name == 'rtb.tester' or name.startswith('rtb.tester.') "
                "for name in sys.modules)"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_exact_persisted_bytes_require_matching_sha256() -> None:
    from rtb.storage.final_results_evidence import exact_sha256_matches

    assert exact_sha256_matches('{"a":1}', "015abd7f5cc57a2dd94b7590f04ad808"
        "4273905efb2b0f3f3f1b4a0f7f4f3f5f") is False
    import hashlib

    payload = '{"a":1}'
    assert exact_sha256_matches(payload, hashlib.sha256(payload.encode()).hexdigest()) is True
