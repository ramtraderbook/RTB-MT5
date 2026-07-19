"""Tester config generation — `.ini` + `.set` writers (PR4, Phase 2).

This module writes files, never spawns a process — it imports no
`subprocess`/`os.system`/... and contains no research-terminal or
MetaEditor executable-name literal (standing structural gate in
`backend/tests/test_tester_structural_guard.py`).

## SAFETY — this generator can ONLY ever produce a tester-only config

`write_tester_ini()` writes a single `[Tester]` section (design's Key
Contracts, donor pattern from psyb0t/mt5-httpapi) containing ONLY:
`Expert`, `Symbol`, `Period`, `Model`, `FromDate`, `ToDate`, `Deposit`,
`Currency`, `Leverage`, `Report`, `ReplaceReport=1`,
`ShutdownTerminal=1`. There is NO parameter anywhere on `BacktestConfig`
or `write_tester_ini()` through which a caller can inject a
`Login`/`Password`/`Server` (live-account credential) key or an
`AutoTrading`/`EnableAutoTrading`/`TradeAllowed` (live-trading-enabling)
key. As defense in depth — not just "we never wrote the code path", but
a runtime-enforced guarantee — every line this module builds is passed
through `_assert_tester_only_keys()`, which raises `ValueError` unless
every key is a member of the fixed `_ALLOWED_TESTER_INI_KEYS` allowlist
(a positive allowlist, not a blocklist of forbidden names, mirroring
`rtb.registry.models.TerminalConfig`'s `extra="forbid"` philosophy and
`rtb.tester.guard`'s fail-closed style elsewhere in this codebase).

`Symbol` is suffix-aware (design's Key Contracts): brokers commonly
append a suffix to raw symbol names (e.g. `EURUSD.m`, `EURUSDpro`);
`BacktestConfig.symbol_suffix` is concatenated onto `symbol` so callers
never have to string-format this themselves.

## Encoding

MT5 `.ini`/`.set` files are ALWAYS UTF-16LE, never UTF-8 (design's
"Encodings" decision, PR2's `process.read_utf16le_log()` docstring).
Both writers here use `encoding="utf-16-le"`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

__all__ = ["BacktestConfig", "write_ea_set_file", "write_tester_ini"]

# Positive allowlist of every key `write_tester_ini()` may ever emit.
# Any other key — including every live-account/credential or
# live-trading-enabling key — is refused by `_assert_tester_only_keys()`
# before a single byte is written to disk.
_ALLOWED_TESTER_INI_KEYS = frozenset(
    {
        "Expert",
        "Symbol",
        "Period",
        "Model",
        "FromDate",
        "ToDate",
        "Deposit",
        "Currency",
        "Leverage",
        "Report",
        "ReplaceReport",
        "ShutdownTerminal",
    }
)

_DATE_FORMAT = "%Y.%m.%d"


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    """Everything needed to render a tester-only `.ini` for exactly
    ONE backtest run. Deliberately has no field through which a
    caller could smuggle a credential or live-trading key — the
    generator only ever knows how to render the fixed set of keys in
    `_ALLOWED_TESTER_INI_KEYS`."""

    expert: str
    symbol: str
    period: str
    from_date: date
    to_date: date
    report: str
    symbol_suffix: str = ""
    deposit: float = 10000.0
    currency: str = "USD"
    leverage: int = 100
    model: int = 1

    @property
    def full_symbol(self) -> str:
        """`symbol` with `symbol_suffix` appended — donor-pattern
        broker-suffix handling (e.g. `EURUSD` + `.m` -> `EURUSD.m`)."""
        return f"{self.symbol}{self.symbol_suffix}"


def _build_tester_ini_lines(config: BacktestConfig) -> list[str]:
    return [
        "[Tester]",
        f"Expert={config.expert}",
        f"Symbol={config.full_symbol}",
        f"Period={config.period}",
        f"Model={config.model}",
        f"FromDate={config.from_date.strftime(_DATE_FORMAT)}",
        f"ToDate={config.to_date.strftime(_DATE_FORMAT)}",
        f"Deposit={config.deposit}",
        f"Currency={config.currency}",
        f"Leverage={config.leverage}",
        f"Report={config.report}",
        "ReplaceReport=1",
        "ShutdownTerminal=1",
    ]


def _assert_tester_only_keys(lines: list[str]) -> None:
    """Runtime, defense-in-depth enforcement that every key in `lines`
    (excluding the `[Tester]` section header) is a member of the fixed
    allowlist — never a credential or live-trading key. Raises
    `ValueError` (never silently drops/skips the offending line) so a
    future accidental addition of a forbidden key fails loudly instead
    of shipping a live-capable config."""
    for line in lines:
        if line == "[Tester]" or not line:
            continue
        key = line.split("=", 1)[0]
        if key not in _ALLOWED_TESTER_INI_KEYS:
            raise ValueError(
                f"refusing to write tester .ini key {key!r}: it is not a "
                f"member of the fixed tester-only allowlist "
                f"{sorted(_ALLOWED_TESTER_INI_KEYS)}; this generator must "
                "never be able to emit a credential/live-trading key."
            )


def write_tester_ini(config: BacktestConfig, path: str | Path) -> Path:
    """Write a `[Tester]`-section-only `.ini` for `config` to `path`,
    UTF-16LE encoded (spec `backtest-single-run`, requirement
    "Generated config is tester-section only")."""
    lines = _build_tester_ini_lines(config)
    _assert_tester_only_keys(lines)

    path = Path(path)
    content = "\r\n".join(lines) + "\r\n"
    path.write_text(content, encoding="utf-16-le")
    return path


def write_ea_set_file(inputs: Mapping[str, object], path: str | Path) -> Path:
    """Write an MT5 `.set` EA-inputs file containing EXACTLY the given
    keys/values — nothing added, nothing dropped (spec
    `backtest-single-run`, requirement ".set reflects only requested
    EA inputs"). UTF-16LE encoded, same as the `.ini` writer above."""
    lines = [f"{key}={value}" for key, value in inputs.items()]

    path = Path(path)
    content = "\r\n".join(lines)
    if content:
        content += "\r\n"
    path.write_text(content, encoding="utf-16-le")
    return path
