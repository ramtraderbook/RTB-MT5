"""RED tests for the CRLF/INI injection fix in `rtb.tester.config_gen`
(Judgment Day Phases 1-3 audit fix pass, Engram `rtb-mt5/phase1-3-audit`,
FIX 1 — HIGH).

`_assert_tester_only_keys()` validates per-line by `split('=', 1)[0]`,
but caller-controlled string fields (symbol, symbol_suffix, currency,
period, expert, report, and `.set` keys/values) were interpolated
verbatim into a single line and then joined with CRLF. A field
containing `\\r`/`\\n` could inject brand-new lines/sections — e.g. a
forged `[Common]` section carrying `Login`/`Password`/`Server` — that
bypass the per-line allowlist check entirely, since that check only
ever sees the lines this module intentionally builds.

These tests were written BEFORE the fix (`ConfigError` raised at the
point each field enters the builder) and are expected to FAIL
(RED) against the pre-fix `config_gen.py`/`backtest.py`, then PASS
once every caller-controlled field is validated for control
characters before any ini/set line is built.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import backtest as tester_backtest
from rtb.tester import config_gen, process
from rtb.tester.errors import BacktestError, ConfigError
from rtb.tester.guard import ApprovedTarget

_RESEARCH_PREFIX = "C:/MT5/Research-"

# The literal PoC from the fix instructions: a `symbol` value carrying
# an embedded CRLF-delimited forged `[Common]` section with
# live-account credential keys.
_INJECTION_POC = "EURUSD\r\n[Common]\r\nLogin=5\r\nPassword=p\r\nServer=Live"


def _terminal(
    terminal_id: str = "research_01",
    *,
    path: str = "C:/MT5/Research-01/terminal64.exe",
    mode: Mode = Mode.RESEARCH,
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=True)


def _approved(**kwargs: object) -> ApprovedTarget:
    return ApprovedTarget(_terminal(**kwargs), research_prefix=_RESEARCH_PREFIX)


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accepts (and ignores) a `strict` kwarg: `Path.resolve()` (used
    by `backtest.py`'s `Expert=` relativization, PR2) calls
    `os.path.realpath(self, strict=strict)` internally on this Python
    version -- since `process.os` IS the real `os` module, this patch
    is reached from that call too, not just `process.py`'s own direct
    `os.path.realpath(approved.path)` call."""
    monkeypatch.setattr(process.os.path, "realpath", lambda path, **_kwargs: path)


class TestCrlfInjectionIsRejectedInBacktestConfig:
    """A `BacktestConfig` string field carrying an embedded CRLF must
    be rejected BEFORE any `.ini` line is ever built — never silently
    written, and never merely caught by the after-the-fact per-line
    allowlist check (which cannot see lines smuggled inside a single
    field's value)."""

    def test_symbol_with_embedded_crlf_and_common_section_is_rejected(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ConfigError, match="symbol"):
            config_gen.BacktestConfig(
                expert="MyEA",
                symbol=_INJECTION_POC,
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                report=str(tmp_path / "report.xml"),
            )

    def test_no_ini_file_is_ever_written_for_a_rejected_config(
        self, tmp_path: Path
    ) -> None:
        ini_path = tmp_path / "tester.ini"

        with pytest.raises(ConfigError):
            config = config_gen.BacktestConfig(
                expert="MyEA",
                symbol=_INJECTION_POC,
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                report=str(tmp_path / "report.xml"),
            )
            config_gen.write_tester_ini(config, ini_path)

        assert not ini_path.exists()

    @pytest.mark.parametrize(
        "field",
        ["expert", "symbol", "symbol_suffix", "period", "report", "currency"],
    )
    def test_every_string_field_rejects_embedded_newline(
        self, tmp_path: Path, field: str
    ) -> None:
        kwargs: dict[str, object] = {
            "expert": "MyEA",
            "symbol": "EURUSD",
            "period": "M15",
            "from_date": date(2024, 1, 1),
            "to_date": date(2024, 6, 1),
            "report": str(tmp_path / "report.xml"),
        }
        kwargs[field] = "bad\r\nvalue"

        with pytest.raises(ConfigError):
            config_gen.BacktestConfig(**kwargs)


class TestCrlfInjectionIsRejectedInEaSetFile:
    """`.set` keys/values are just as injectable as `.ini` fields —
    same fail-closed control-character rejection applies."""

    def test_set_value_with_embedded_crlf_is_rejected(self, tmp_path: Path) -> None:
        set_path = tmp_path / "tester.set"
        inputs = {"Comment": "hi\r\n[Common]\r\nLogin=5"}

        with pytest.raises(ConfigError):
            config_gen.write_ea_set_file(inputs, set_path)

        assert not set_path.exists()

    def test_set_key_with_embedded_crlf_is_rejected(self, tmp_path: Path) -> None:
        set_path = tmp_path / "tester.set"
        inputs = {"Comment\r\n[Common]\r\nLogin": "5"}

        with pytest.raises(ConfigError):
            config_gen.write_ea_set_file(inputs, set_path)

        assert not set_path.exists()


class TestExpertParametersMustBeBareFilename:
    """P2 (fix `phase-2-tester-hardening`): `expert_parameters` must be
    a BARE `.set` filename — MT5 resolves `ExpertParameters=` relative
    to the terminal's own `MQL5\\Profiles\\Tester\\` directory, never a
    path. Defense in depth on top of the existing control-character
    check: a path separator or `..` traversal segment must be rejected
    before a config is ever built."""

    @pytest.mark.parametrize(
        "value",
        ["..\\x.set", "sub/dir.set", "a\\b.set"],
    )
    def test_path_or_traversal_value_is_rejected(self, tmp_path: Path, value: str) -> None:
        with pytest.raises(ConfigError, match="expert_parameters"):
            config_gen.BacktestConfig(
                expert="MyEA",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                report=str(tmp_path / "report.xml"),
                expert_parameters=value,
            )

    def test_bare_filename_still_works(self, tmp_path: Path) -> None:
        config = config_gen.BacktestConfig(
            expert="MyEA",
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            report=str(tmp_path / "report.xml"),
            expert_parameters="rtb_deadbeef.set",
        )
        assert config.expert_parameters == "rtb_deadbeef.set"


class TestCrlfInjectionIsRejectedViaRunBacktest:
    """End-to-end: a caller-supplied `symbol` carrying the injection
    PoC must be rejected by `run_backtest()` itself, and no `[Common]`/
    `Login` line must ever reach disk (job dir stays empty of a
    poisoned `.ini`).

    Fix `phase-2-tester-hardening`, F5: `run_backtest()` now wraps a
    `ConfigError` raised while building the config as its OWN typed
    `BacktestError` (with the original `ConfigError` preserved as
    `__cause__`) — a caller that only catches `BacktestError` must never
    miss this. Updated from the original bare `pytest.raises(ConfigError)`
    expectation to reflect that deliberate, documented behavior change."""

    def test_run_backtest_rejects_injected_symbol_and_writes_no_common_section(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        job_dir = tmp_path / "job"
        # Under the terminal's own MQL5\Experts directory (PR2's
        # Expert= relativization runs BEFORE config validation inside
        # run_backtest() — this must resolve cleanly so the test
        # isolates the CRLF-injection failure mode alone, not a
        # `BacktestError` from an unrelated ex5-path check). No real
        # filesystem access is needed here: `_identity_realpath` above
        # makes every `Path.resolve()` call in this test a no-op.
        ex5_path = Path("C:/MT5/Research-01/MQL5/Experts/MyEA.ex5")

        with pytest.raises(BacktestError) as exc_info:
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol=_INJECTION_POC,
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                cwd=job_dir,
                research_prefix=_RESEARCH_PREFIX,
            )

        assert isinstance(exc_info.value.__cause__, ConfigError)

        ini_path = job_dir / "tester.ini"
        if ini_path.exists():
            content = process.read_utf16le_log(ini_path)
            assert "[Common]" not in content
            assert "Login" not in content
        else:
            assert not ini_path.exists()
