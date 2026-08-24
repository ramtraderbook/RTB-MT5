from __future__ import annotations

from pathlib import Path

import pytest

from rtb.tester.m1_capacity import M1CapacityError, validate_m1_capacity


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_m1_capacity_accepts_supported_encoding_and_estimates_campaign_window(
    tmp_path: Path, encoding: str,
) -> None:
    terminal = tmp_path / "terminal64.exe"
    config = tmp_path / "Config"
    config.mkdir()
    (config / "common.ini").write_text(
        "[Charts]\nMaxBars=5000000\n", encoding=encoding
    )

    evidence = validate_m1_capacity(
        profile_bound=True, candidate_state="GENERATED", terminal_path=terminal,
        train_start_utc="2020-01-01", oos_start_utc="2025-01-01",
    )

    assert evidence is not None
    assert evidence.declared_capacity == 5_000_000
    assert evidence.required_capacity == 2_630_880
    timestamp_evidence = validate_m1_capacity(
        profile_bound=True, candidate_state="BACKTESTED", terminal_path=terminal,
        train_start_utc="2020-01-01T00:00:00Z",
        oos_start_utc="2025-01-01T00:00:00Z",
    )
    assert timestamp_evidence == evidence


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2020-01-01T00:01:00Z", "2025-01-01T00:00:00Z"),
        ("2020-01-01T00:00:00+00:00", "2025-01-01T00:00:00Z"),
        ("2020-01-01T00:00:00", "2025-01-01T00:00:00Z"),
        ("2020-01-01", "2025-01-01T00:00:00z"),
        ("2025-01-01", "2020-01-01"),
        ("2020-01-01T00:00:00Z", "malformed"),
    ],
)
def test_m1_capacity_rejects_noncanonical_or_reversed_bounds(
    tmp_path: Path, start: str, end: str,
) -> None:
    config = tmp_path / "Config"
    config.mkdir()
    (config / "common.ini").write_text("[Charts]\nMaxBars=5000000\n")
    with pytest.raises(M1CapacityError, match="bounds are invalid"):
        validate_m1_capacity(
            profile_bound=True, candidate_state="BACKTESTED",
            terminal_path=tmp_path / "terminal64.exe",
            train_start_utc=start, oos_start_utc=end,
        )


@pytest.mark.parametrize(
    "common_ini",
    [
        "[Charts]\n",
        "[Charts]\nMaxBars=0\n",
        "[Charts]\nMaxBars=100\nMaxBars=200\n",
        "[Charts]\nMaxBars=100\n[Charts]\nOther=1\n",
        "[charts]\nMaxBars=100\n",
        "[Charts]\nMaxBars=not-a-number\n",
    ],
)
def test_m1_capacity_rejects_missing_duplicate_or_malformed_declaration(
    tmp_path: Path, common_ini: str,
) -> None:
    config = tmp_path / "Config"
    config.mkdir()
    (config / "common.ini").write_text(common_ini, encoding="utf-8")

    with pytest.raises(M1CapacityError):
        validate_m1_capacity(
            profile_bound=True, candidate_state="BACKTESTED",
            terminal_path=tmp_path / "terminal64.exe",
            train_start_utc="2020-01-01", oos_start_utc="2025-01-01",
        )


def test_m1_capacity_is_not_required_after_screening_or_without_profile(tmp_path: Path) -> None:
    kwargs = dict(
        terminal_path=tmp_path / "missing" / "terminal64.exe",
        train_start_utc="2020-01-01", oos_start_utc="2025-01-01",
    )
    assert validate_m1_capacity(
        profile_bound=True, candidate_state="OPTIMIZED", **kwargs
    ) is None
    assert validate_m1_capacity(
        profile_bound=False, candidate_state="GENERATED", **kwargs
    ) is None
