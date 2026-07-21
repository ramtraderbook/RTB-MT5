"""RED tests for WU-3 (`BacktestConfig` numeric field validation) of
`phase-4b-resilience-hardening` (Engram
`sdd/phase-4b-resilience-hardening/design` #2880, decision 6; backlog
#2877, gap 3(a)).

`BacktestConfig.__post_init__` rejects control characters in its 6
STRING fields (`expert`, `symbol`, `symbol_suffix`, `period`, `report`,
`currency`) but never runtime-validated `deposit`/`leverage`/`model` —
they are type-HINTED as `float`/`int`/`int`, but Python dataclasses do
not enforce type hints at runtime. A caller (or a value round-tripped
through an external form/JSON) could pass a `str` for `deposit`
carrying an embedded CRLF (e.g.
`"10\\r\\n[Common]\\r\\nLogin=x"`), which `_build_tester_ini_lines()`
would interpolate verbatim via an f-string — the exact same
`[Common]`-section injection class the 6 string fields are already
defended against, just through an unguarded field.

These tests were written BEFORE the fix and are expected to FAIL (RED):
`BacktestConfig` is a plain frozen dataclass with no runtime check on
these three fields, so passing a CRLF-carrying string (or any other
non-numeric/invalid value) for `deposit`/`leverage`/`model`
constructs successfully instead of raising `ConfigError`. Once
`__post_init__` strictly validates `deposit` (real `int`/`float`,
finite, > 0), `leverage` (`int`, not `bool`, > 0), and `model` (`int`,
not `bool`, one of the 5 valid MT5 model values), they PASS (GREEN).
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from rtb.tester import config_gen
from rtb.tester.errors import ConfigError

# The same CRLF-injection PoC class already proven against the 6 string
# fields, applied to `deposit` — a `str` where a `float` is expected.
_CRLF_INJECTION_DEPOSIT = "10\r\n[Common]\r\nLogin=5\r\nPassword=p\r\nServer=Live"


def _valid_kwargs(tmp_path: Path, **overrides: object) -> dict[str, object]:
    kwargs: dict[str, object] = {
        "expert": "MyEA",
        "symbol": "EURUSD",
        "period": "M15",
        "from_date": date(2024, 1, 1),
        "to_date": date(2024, 6, 1),
        "report": str(tmp_path / "report.xml"),
    }
    kwargs.update(overrides)
    return kwargs


class TestDepositStrictNumericValidation:
    def test_crlf_injected_string_deposit_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="deposit"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, deposit=_CRLF_INJECTION_DEPOSIT))

    def test_no_ini_file_is_ever_written_for_a_crlf_injected_deposit(
        self, tmp_path: Path
    ) -> None:
        ini_path = tmp_path / "tester.ini"

        with pytest.raises(ConfigError):
            config = config_gen.BacktestConfig(
                **_valid_kwargs(tmp_path, deposit=_CRLF_INJECTION_DEPOSIT)
            )
            config_gen.write_tester_ini(config, ini_path)

        assert not ini_path.exists()

    def test_plain_non_numeric_string_deposit_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="deposit"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, deposit="not-a-number"))

    def test_boolean_deposit_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="deposit"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, deposit=True))

    def test_zero_deposit_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="deposit"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, deposit=0))

    def test_negative_deposit_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="deposit"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, deposit=-500.0))

    def test_valid_float_deposit_passes_through(self, tmp_path: Path) -> None:
        config = config_gen.BacktestConfig(**_valid_kwargs(tmp_path, deposit=25000.0))
        assert config.deposit == 25000.0

    def test_valid_int_deposit_passes_through(self, tmp_path: Path) -> None:
        config = config_gen.BacktestConfig(**_valid_kwargs(tmp_path, deposit=25000))
        assert config.deposit == 25000


class TestLeverageStrictIntValidation:
    def test_crlf_injected_string_leverage_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="leverage"):
            config_gen.BacktestConfig(
                **_valid_kwargs(
                    tmp_path, leverage="100\r\n[Common]\r\nLogin=5\r\nPassword=p"
                )
            )

    def test_float_leverage_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="leverage"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, leverage=100.5))

    def test_boolean_leverage_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="leverage"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, leverage=False))

    def test_zero_leverage_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="leverage"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, leverage=0))

    def test_negative_leverage_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="leverage"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, leverage=-100))

    def test_valid_leverage_passes_through(self, tmp_path: Path) -> None:
        config = config_gen.BacktestConfig(**_valid_kwargs(tmp_path, leverage=500))
        assert config.leverage == 500


class TestModelStrictEnumValidation:
    def test_crlf_injected_string_model_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="model"):
            config_gen.BacktestConfig(
                **_valid_kwargs(tmp_path, model="1\r\n[Common]\r\nLogin=5\r\nPassword=p")
            )

    def test_out_of_range_model_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="model"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, model=99))

    def test_negative_model_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="model"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, model=-1))

    def test_float_model_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="model"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, model=1.0))

    def test_boolean_model_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="model"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, model=True))

    @pytest.mark.parametrize("valid_model", [0, 1, 2, 3, 4])
    def test_every_valid_model_value_passes_through(
        self, tmp_path: Path, valid_model: int
    ) -> None:
        config = config_gen.BacktestConfig(**_valid_kwargs(tmp_path, model=valid_model))
        assert config.model == valid_model


class TestDefaultsStillConstructCleanly:
    def test_default_deposit_leverage_model_pass_through_unchanged(
        self, tmp_path: Path
    ) -> None:
        config = config_gen.BacktestConfig(**_valid_kwargs(tmp_path))
        assert config.deposit == 10000.0
        assert config.leverage == 100
        assert config.model == 1


class TestFromToDateStrictValidation:
    """MANDATORY RED tests (fix `phase-2-tester-hardening`, F7):
    `from_date`/`to_date` are type-HINTED as `datetime.date` but
    `__post_init__` never runtime-validated them, and
    `_build_tester_ini_lines()` trusted `strftime()` output without
    control-char checking — unlike the 6 string fields, which already
    get that defense."""

    def test_non_date_from_date_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="from_date"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, from_date="2024-01-01"))

    def test_non_date_to_date_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="to_date"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, to_date="2024-06-01"))

    def test_none_from_date_is_rejected(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="from_date"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, from_date=None))

    def test_malicious_strftime_subclass_is_rejected(self, tmp_path: Path) -> None:
        """A hostile `date` SUBCLASS overriding `strftime()` to return a
        control-character-carrying string must still be caught — the
        `isinstance(value, date)` check alone is not enough, since a
        real subclass passes it while still being able to render
        arbitrary text via an overridden `strftime()`."""

        class _HostileDate(date):
            def strftime(self, _fmt: str) -> str:  # noqa: D102
                return "2024.01.01\r\n[Common]\r\nLogin=5"

        hostile = _HostileDate(2024, 1, 1)

        with pytest.raises(ConfigError, match="from_date"):
            config_gen.BacktestConfig(**_valid_kwargs(tmp_path, from_date=hostile))

    def test_datetime_instance_is_accepted_as_a_date_subclass(self, tmp_path: Path) -> None:
        config = config_gen.BacktestConfig(
            **_valid_kwargs(
                tmp_path,
                from_date=datetime(2024, 1, 1, 9, 30),
                to_date=datetime(2024, 6, 1, 17, 0),
            )
        )
        assert config.from_date == datetime(2024, 1, 1, 9, 30)

    def test_valid_dates_pass_through_and_render_in_ini(self, tmp_path: Path) -> None:
        config = config_gen.BacktestConfig(**_valid_kwargs(tmp_path))
        ini_path = tmp_path / "tester.ini"

        config_gen.write_tester_ini(config, ini_path)

        content = ini_path.read_text(encoding="utf-16-le")
        assert "FromDate=2024.01.01" in content.splitlines()
        assert "ToDate=2024.06.01" in content.splitlines()
