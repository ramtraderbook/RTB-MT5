from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from rtb.tester.exploratory import (
    ExploratoryExecutionError,
    ExploratoryReservation,
    canonical_m1_ohlc_identity,
    execute_exploratory_backtest,
)

_BARS = (
    {"time": 1_704_067_200, "open": 1.1, "high": 1.2, "low": 1.0,
     "close": 1.15, "tick_volume": 12, "spread": 8, "real_volume": 0},
)


def _identity():
    return canonical_m1_ohlc_identity(
        _BARS,
        symbol="EURUSD",
        period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
    )


def _reservation(dataset_sha256: str) -> ExploratoryReservation:
    return ExploratoryReservation(
        candidate_id="candidate-1",
        dispatch_id="d" * 64,
        plan_sha256="b" * 64,
        generation_attempt_id="e" * 64,
        code_sha256="c" * 64,
        runtime_profile_sha256="f" * 64,
        parameters_json="{}",
        symbol="EURUSD",
        period="M15",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-01T00:00:00Z",
        dataset_sha256=dataset_sha256,
    )


def test_exploratory_before_dispatch_runs_after_identity_preflight_and_before_tester(
    tmp_path: Path,
) -> None:
    identity = _identity()
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    events: list[str] = []

    execute_exploratory_backtest(
        _reservation(identity.canonical_sha256()),
        bar_probe=lambda _stage: identity,
        before_dispatch=lambda: events.append("reserved"),
        tester_runner=lambda **_kwargs: events.append("tester") or report,
        owned_evidence_probe=lambda: (
            "1" * 64, hashlib.sha256(report.read_bytes()).hexdigest(), "a" * 64,
        ),
        recorded_at_utc="2026-01-01T00:00:00Z",
    )

    assert events == ["reserved", "tester"]


def test_exploratory_identity_preflight_failure_does_not_reserve_or_dispatch(
    tmp_path: Path,
) -> None:
    identity = _identity()
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    events: list[str] = []

    with pytest.raises(ExploratoryExecutionError, match="symbol/window"):
        execute_exploratory_backtest(
            _reservation(identity.canonical_sha256()),
            bar_probe=lambda _stage: replace(identity, symbol="GBPUSD"),
            before_dispatch=lambda: events.append("reserved"),
            tester_runner=lambda **_kwargs: events.append("tester") or report,
            owned_evidence_probe=lambda: ("1" * 64, "2" * 64, "a" * 64),
            recorded_at_utc="2026-01-01T00:00:00Z",
        )

    assert events == []


@pytest.mark.parametrize("reason", ("replayed", "budget is exhausted"))
def test_exploratory_reservation_refusal_stops_before_tester(
    tmp_path: Path,
    reason: str,
) -> None:
    identity = _identity()
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    events: list[str] = []

    def refuse() -> None:
        events.append("reserved")
        raise ValueError(reason)

    with pytest.raises(ValueError, match=reason):
        execute_exploratory_backtest(
            _reservation(identity.canonical_sha256()),
            bar_probe=lambda _stage: identity,
            before_dispatch=refuse,
            tester_runner=lambda **_kwargs: events.append("tester") or report,
            owned_evidence_probe=lambda: ("1" * 64, "2" * 64, "a" * 64),
            recorded_at_utc="2026-01-01T00:00:00Z",
        )

    assert events == ["reserved"]
