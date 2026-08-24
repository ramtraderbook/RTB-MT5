from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

import pytest

from rtb.tester.exploratory import (
    ExploratoryExecutionError,
    ExploratoryReservation,
    M1OhlcIdentityAccumulator,
    canonical_m1_ohlc_identity,
    execute_exploratory_backtest,
)

_BARS = (
    {"time": 1_704_067_200, "open": 1.1, "high": 1.2, "low": 1.0,
     "close": 1.15, "tick_volume": 12, "spread": 8, "real_volume": 0},
    {"time": 1_704_067_260, "open": 1.15, "high": 1.3, "low": 1.1,
     "close": 1.2, "tick_volume": 15, "spread": 9, "real_volume": 0},
)


def _reservation(dataset_sha256: str) -> ExploratoryReservation:
    return ExploratoryReservation(
        candidate_id="candidate-1",
        dispatch_id="d" * 64,
        plan_sha256="b" * 64,
        generation_attempt_id="e" * 64,
        code_sha256="c" * 64,
        runtime_profile_sha256="f" * 64,
        parameters_json='{"FastPeriod":10}',
        symbol="EURUSD",
        period="M15",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
        dataset_sha256=dataset_sha256,
    )


def test_owned_model1_receipt_binds_exact_bars_report_and_non_decisive_fidelity(
    tmp_path: Path,
) -> None:
    identity = canonical_m1_ohlc_identity(
        _BARS, symbol="EURUSD", period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
    )
    report = tmp_path / "report.htm"
    report.write_bytes(b"owned model1 report")
    calls: list[dict[str, object]] = []

    def runner(**kwargs: object) -> Path:
        calls.append(kwargs)
        return report

    receipt = execute_exploratory_backtest(
        _reservation(identity.canonical_sha256()),
        bar_probe=lambda _stage: identity,
        tester_runner=runner,
        owned_evidence_probe=lambda: (
            "1" * 64, hashlib.sha256(report.read_bytes()).hexdigest(), "a" * 64
        ),
        recorded_at_utc="2026-08-19T00:00:00Z",
    )
    receipt.require_non_decisive()
    with pytest.raises(ExploratoryExecutionError, match="never decisive"):
        receipt.require_decisive()
    assert calls == [{"model": 1, "optimization": False}]
    assert receipt.model == 1 and receipt.modelling == "M1_OHLC"
    assert receipt.report_sha256 == hashlib.sha256(report.read_bytes()).hexdigest()
    assert receipt.pre_identity_sha256 == receipt.consumed_identity_sha256
    assert receipt.canonical_sha256() == receipt.canonical_sha256()


@pytest.mark.parametrize("stage", ["pre", "consumed", "post"])
def test_exploratory_receipt_refuses_bar_drift(stage: str, tmp_path: Path) -> None:
    identity = canonical_m1_ohlc_identity(
        _BARS, symbol="EURUSD", period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
    )
    drift = canonical_m1_ohlc_identity(
        (*_BARS, {**_BARS[-1], "time": 1_704_067_320}),
        symbol="EURUSD", period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
    )
    report = tmp_path / "report.htm"
    report.write_text("report")
    with pytest.raises(ExploratoryExecutionError, match="bar identity"):
        execute_exploratory_backtest(
            _reservation(identity.canonical_sha256()),
            bar_probe=lambda observed: drift if observed == stage else identity,
            tester_runner=lambda **_kwargs: report,
            owned_evidence_probe=lambda: (
                "1" * 64, hashlib.sha256(report.read_bytes()).hexdigest(), "a" * 64
            ),
            recorded_at_utc="now",
        )


def test_exploratory_receipt_refuses_partial_owner_and_invalid_bars(tmp_path: Path) -> None:
    with pytest.raises(ExploratoryExecutionError, match="ordered"):
        canonical_m1_ohlc_identity(
            (_BARS[1], _BARS[0]), symbol="EURUSD", period="M1",
            window_from_utc="2024-01-01T00:00:00Z",
            window_to_utc="2024-02-01T00:00:00Z",
        )
    identity = canonical_m1_ohlc_identity(
        _BARS, symbol="EURUSD", period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
    )
    report = tmp_path / "report.htm"
    report.write_text("report")
    with pytest.raises(ExploratoryExecutionError, match="owned"):
        execute_exploratory_backtest(
            _reservation(identity.canonical_sha256()), bar_probe=lambda _stage: identity,
            tester_runner=lambda **_kwargs: report,
            owned_evidence_probe=lambda: ("", "", ""), recorded_at_utc="now",
        )


@pytest.mark.parametrize("timestamp", [1_704_067_199, 1_706_745_600, 1_706_745_601])
def test_m1_identity_refuses_bars_outside_declared_window(timestamp: int) -> None:
    with pytest.raises(ExploratoryExecutionError, match="outside declared window"):
        canonical_m1_ohlc_identity(
            ({**_BARS[0], "time": timestamp},), symbol="EURUSD", period="M1",
            window_from_utc="2024-01-01T00:00:00Z",
            window_to_utc="2024-02-01T00:00:00Z",
        )


def test_incremental_m1_identity_preserves_digest_and_chunk_order() -> None:
    kwargs = dict(
        symbol="EURUSD", period="M1", window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
    )
    expected = canonical_m1_ohlc_identity(_BARS, **kwargs)
    accumulator = M1OhlcIdentityAccumulator(**kwargs)
    accumulator.update(_BARS[:1])
    accumulator.update(_BARS[1:])
    assert accumulator.evidence() == expected

    duplicate = M1OhlcIdentityAccumulator(**kwargs)
    duplicate.update(_BARS[:1])
    with pytest.raises(ExploratoryExecutionError, match="strictly ordered"):
        duplicate.update(_BARS[:1])


def test_exploratory_receipt_refuses_window_or_owned_report_substitution(
    tmp_path: Path,
) -> None:
    identity = canonical_m1_ohlc_identity(
        _BARS, symbol="EURUSD", period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
    )
    report = tmp_path / "report.htm"
    report.write_text("report")
    reservation = _reservation(identity.canonical_sha256())
    with pytest.raises(ExploratoryExecutionError, match="window"):
        execute_exploratory_backtest(
            dataclasses.replace(reservation, window_to_utc="2024-03-01T00:00:00Z"),
            bar_probe=lambda _stage: identity, tester_runner=lambda **_kwargs: report,
            owned_evidence_probe=lambda: (
                "1" * 64, hashlib.sha256(report.read_bytes()).hexdigest(), "a" * 64
            ),
            recorded_at_utc="now",
        )
    with pytest.raises(ExploratoryExecutionError, match="owned report"):
        execute_exploratory_backtest(
            reservation, bar_probe=lambda _stage: identity,
            tester_runner=lambda **_kwargs: report,
            owned_evidence_probe=lambda: ("1" * 64, "2" * 64, "a" * 64),
            recorded_at_utc="now",
        )
