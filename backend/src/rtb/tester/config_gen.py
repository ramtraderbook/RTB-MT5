"""Tester config generation — `.ini` + `.set` writers (PR4, Phase 2).

This module writes files, never spawns a process — it imports no
`subprocess`/`os.system`/... and contains no research-terminal or
MetaEditor executable-name literal (standing structural gate in
`backend/tests/test_tester_structural_guard.py`).

## SAFETY — this generator can ONLY ever produce a tester-only config

`write_tester_ini()` writes a single `[Tester]` section (design's Key
Contracts, donor pattern from psyb0t/mt5-httpapi) containing ONLY:
`Expert`, `ExpertParameters` (only emitted when EA `inputs` were given —
fix `phase-2-tester-hardening`, F1), `Symbol`, `Period`, `Model`,
`FromDate`, `ToDate`, `Deposit`, `Currency`, `Leverage`, `Report`,
`ReplaceReport=1`, `ShutdownTerminal=1`. There is NO parameter anywhere
on `BacktestConfig`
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

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from rtb.tester.errors import ConfigError

__all__ = ["BacktestConfig", "write_ea_set_file", "write_tester_ini"]

# Matches a newline (`\r`/`\n`) or any other ASCII control character.
# Any caller-supplied config field VALUE (or `.set` key) matching this
# is rejected BEFORE it is ever interpolated into an ini/set line —
# CRLF/INI injection defense (see `_reject_control_characters()`).
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


def _reject_control_characters(field: str, value: str) -> None:
    """Fail-closed defense against CRLF/INI injection: reject `value`
    if it contains a newline (`\\r`/`\\n`) or any other control
    character, BEFORE it is interpolated into a single ini/set line
    and joined with CRLF.

    `_assert_tester_only_keys()` below can only validate the KEY of
    each line THIS module intentionally builds — it has no way to see
    additional lines/sections smuggled inside a single caller-supplied
    field's VALUE (e.g. `symbol="EURUSD\\r\\n[Common]\\r\\nLogin=5"`
    would otherwise inject a forged `[Common]` section carrying
    live-account credential keys). Raising here, at the point each
    field enters the builder, ensures no injected line can ever be
    written to disk.

    T1 (apply `phase-2-concurrency-hardening`): `value` is type-HINTED
    as `str`, but Python dataclasses do not enforce type hints at
    runtime, and this function is the ONLY guard for the 6 string
    fields (the numeric/date fields already `isinstance`-check
    themselves). A non-str `value` previously reached
    `_CONTROL_CHAR_PATTERN.search(value)` directly, which raises a raw
    `TypeError` -- escaping `run_backtest()`'s own
    `ConfigError`/`ValueError` -> `BacktestError` mapping untyped.
    Checked here, first, so every caller-controlled string field fails
    closed with the same typed `ConfigError` regardless of which
    invalid shape it takes."""
    if not isinstance(value, str):
        raise ConfigError(
            f"refusing to build tester config: field {field!r} must be a "
            f"str, got {value!r} ({type(value).__name__}); a non-str "
            "value could bypass the control-character/injection check "
            "this module depends on."
        )
    if _CONTROL_CHAR_PATTERN.search(value):
        raise ConfigError(
            f"refusing to build tester config: field {field!r} contains a "
            f"newline or other control character ({value!r}); writing it "
            "verbatim into a single ini/set line could inject additional "
            "lines/sections (e.g. a forged [Common] section with "
            "Login/Password/Server) that bypass the tester-only allowlist."
        )


# Valid MT5 Strategy Tester `Model` values (Every tick=0, 1-minute
# OHLC=1, Open prices only=2, Math calculations=3, Every tick based on
# real ticks=4). Any other value is refused before a config is built.
_VALID_MODELS = frozenset({0, 1, 2, 3, 4})


def _reject_invalid_deposit(value: object) -> None:
    """Fail-closed runtime validation for `BacktestConfig.deposit`
    (change `phase-4b-resilience-hardening`, WU-3): `deposit` is
    type-HINTED as `float` but Python dataclasses do not enforce type
    hints at runtime — a caller could pass a `str` (including one
    carrying an embedded CRLF, e.g. a forged `[Common]` section) and it
    would be interpolated verbatim into the `Deposit=` ini line by
    `_build_tester_ini_lines()`, completing the SAME injection class
    `_reject_control_characters()` defends the 6 string fields against.
    Requires a real, finite, positive `int`/`float` (`bool` is
    deliberately excluded — `bool` is a subclass of `int` in Python but
    is never a meaningful deposit amount)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(
            f"refusing to build tester config: field 'deposit' must be a "
            f"real number (int or float), got {value!r} "
            f"({type(value).__name__}); a non-numeric value could smuggle "
            "control characters/injected lines into the generated .ini."
        )
    if not math.isfinite(value) or value <= 0:
        raise ConfigError(
            f"refusing to build tester config: field 'deposit' must be a "
            f"finite, positive number, got {value!r}"
        )


def _reject_invalid_leverage(value: object) -> None:
    """Fail-closed runtime validation for `BacktestConfig.leverage`
    (change `phase-4b-resilience-hardening`, WU-3) — same rationale as
    `_reject_invalid_deposit()`. Requires a real, positive `int`
    (`bool` excluded)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(
            f"refusing to build tester config: field 'leverage' must be "
            f"an integer, got {value!r} ({type(value).__name__}); a "
            "non-integer value could smuggle control characters/injected "
            "lines into the generated .ini."
        )
    if value <= 0:
        raise ConfigError(
            f"refusing to build tester config: field 'leverage' must be "
            f"a positive integer, got {value!r}"
        )


def _reject_invalid_model(value: object) -> None:
    """Fail-closed runtime validation for `BacktestConfig.model`
    (change `phase-4b-resilience-hardening`, WU-3) — same rationale as
    `_reject_invalid_deposit()`. Requires an `int` (`bool` excluded)
    that is one of the 5 legitimate MT5 tester model values."""
    if isinstance(value, bool) or not isinstance(value, int) or value not in _VALID_MODELS:
        raise ConfigError(
            f"refusing to build tester config: field 'model' must be one "
            f"of {sorted(_VALID_MODELS)}, got {value!r} "
            f"({type(value).__name__}); a non-numeric/out-of-range value "
            "could smuggle control characters/injected lines into the "
            "generated .ini."
        )


def _reject_invalid_date_field(field: str, value: object) -> None:
    """Fail-closed runtime validation for `BacktestConfig.from_date`/
    `.to_date` (fix `phase-2-tester-hardening`, F7). These are
    type-HINTED as `datetime.date`, but Python dataclasses do not
    enforce type hints at runtime — a caller could pass an arbitrary
    object. Requires a genuine `datetime.date` instance
    (`datetime.datetime` is deliberately ACCEPTED — it is a `date`
    subclass and `strftime()` on it is safe), then, defense in depth,
    runs `_reject_control_characters()` on the exact rendered
    `strftime(_DATE_FORMAT)` text: a hostile `date` SUBCLASS could
    override `strftime()` itself to return a control-character-carrying
    string, which would otherwise be interpolated verbatim into the
    generated `.ini`'s `FromDate=`/`ToDate=` line — the same CRLF/INI
    injection class the 6 string fields already defend against."""
    if not isinstance(value, date):
        raise ConfigError(
            f"refusing to build tester config: field {field!r} must be a "
            f"real datetime.date (datetime.datetime is accepted, it is a "
            f"date subclass), got {value!r} ({type(value).__name__})."
        )
    _reject_control_characters(field, value.strftime(_DATE_FORMAT))


# I1 (apply `phase-2-concurrency-hardening`): a POSITIVE allowlist for
# a bare `.set` filename — letters/digits/space/`.`/`_`/`-` only,
# ending in a literal `.set` extension. The prior blocklist-style check
# (reject '/', '\\', '..') let a drive-relative colon path
# ('C:evil.set') and an NTFS Alternate Data Stream suffix
# ('name.set:stream') through — neither contains '/', '\\', or '..',
# but both are ways to escape the intended bare-filename resolution
# under MQL5\Profiles\Tester. A positive allowlist closes every such
# unnamed escape at once, rather than reactively blocking each one.
#
# R2-4 (apply `phase-2-concurrency-hardening`, round 2, SUGGESTION):
# broadened to also permit `(`, `)`, and `+`/`#` — characters MT5 ITSELF
# commonly uses in real `.set`/profile names (e.g. a user-saved
# "Moving Average (2).set", or an EA name containing `C++`/`#`-derived
# tokens) — which the original allowlist rejected outright, an
# over-strict false positive against legitimate MT5 output. Still no
# path separator (`/`, `\\`), no `:`, no `..` traversal segment, and no
# control character can ever reach this pattern — none of the newly
# allowed characters overlaps with any of those, so every original
# rejection above (`"..\\x.set"`, `"sub/dir.set"`, `"a\\b.set"`,
# `"C:evil.set"`, `"a:b.set"`, `"name.set:stream"`) still fails closed
# unchanged.
_BARE_SET_FILENAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()+#-]*\.set$")


def _reject_non_bare_expert_parameters(value: str) -> None:
    """Fail-closed defense in depth for `BacktestConfig.expert_parameters`
    (P2, fix `phase-2-tester-hardening`; strengthened to a positive
    allowlist, I1, apply `phase-2-concurrency-hardening`): this
    module's docstring ("F1: EA inputs (`.set`) wiring") documents
    `ExpertParameters=` as a BARE `.set` filename, resolved by MT5
    relative to the terminal's own `MQL5\\Profiles\\Tester\\`
    directory — never a path. The ORIGINAL blocklist check (reject
    `/`, `\\`, `..`) ACCEPTED a drive-relative colon path
    (`C:evil.set`) and an NTFS Alternate Data Stream suffix
    (`name.set:stream`) — neither contains a rejected substring, but
    both defeat the bare-filename intent. `value` must fullmatch
    `_BARE_SET_FILENAME_PATTERN`: a colon, path separator, `..`
    traversal segment, or anything not ending in a literal `.set`
    extension is refused."""
    if not _BARE_SET_FILENAME_PATTERN.fullmatch(value):
        raise ConfigError(
            f"refusing to build tester config: field 'expert_parameters' "
            f"must be a bare .set filename, got {value!r}; an "
            "ExpertParameters value must be a bare .set filename (letters, "
            "digits, spaces, '.', '_', '-', '(', ')', '+', '#' only, ending "
            "in '.set') resolved under MQL5\\Profiles\\Tester — no path "
            "separator, ':', or '..' traversal segment."
        )


# Positive allowlist of every key `write_tester_ini()` may ever emit.
# Any other key — including every live-account/credential or
# live-trading-enabling key — is refused by `_assert_tester_only_keys()`
# before a single byte is written to disk.
_ALLOWED_TESTER_INI_KEYS = frozenset(
    {
        "Expert",
        "ExpertParameters",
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
    # Bare `.set` filename (no path), resolved by MT5 relative to the
    # terminal's own `MQL5\Profiles\Tester\` directory — the ONLY way
    # the Strategy Tester actually loads EA inputs (fix
    # `phase-2-tester-hardening`, F1). `None` (the default) omits the
    # `ExpertParameters=` line entirely, leaving input-less runs
    # unchanged.
    expert_parameters: str | None = None

    @property
    def full_symbol(self) -> str:
        """`symbol` with `symbol_suffix` appended — donor-pattern
        broker-suffix handling (e.g. `EURUSD` + `.m` -> `EURUSD.m`)."""
        return f"{self.symbol}{self.symbol_suffix}"

    def __post_init__(self) -> None:
        """CRLF/INI injection defense in depth: every caller-controlled
        string field is rejected here, at construction time, if it
        contains a newline or other control character — BEFORE
        `write_tester_ini()` ever builds a single ini line from it
        (see `_reject_control_characters()`).

        `deposit`/`leverage`/`model` (change
        `phase-4b-resilience-hardening`, WU-3) get the same
        defense-in-depth treatment via strict runtime numeric/enum
        validation — they are type-HINTED as `float`/`int`/`int` but,
        unlike the string fields above, were never runtime-checked, so
        a `str` value (including one carrying an embedded CRLF) could
        reach `_build_tester_ini_lines()` unchecked."""
        for field_name in ("expert", "symbol", "symbol_suffix", "period", "report", "currency"):
            _reject_control_characters(field_name, getattr(self, field_name))
        if self.expert_parameters is not None:
            _reject_control_characters("expert_parameters", self.expert_parameters)
            _reject_non_bare_expert_parameters(self.expert_parameters)
        _reject_invalid_deposit(self.deposit)
        _reject_invalid_leverage(self.leverage)
        _reject_invalid_model(self.model)
        _reject_invalid_date_field("from_date", self.from_date)
        _reject_invalid_date_field("to_date", self.to_date)


def _build_tester_ini_lines(config: BacktestConfig) -> list[str]:
    lines = [
        "[Tester]",
        f"Expert={config.expert}",
    ]
    if config.expert_parameters is not None:
        # MT5's Strategy Tester loads EA inputs ONLY via this key,
        # resolved relative to the terminal data directory's
        # `MQL5\Profiles\Tester\` folder (fix `phase-2-tester-hardening`,
        # F1) — placed immediately after `Expert=`, mirroring MT5's own
        # tester `.ini` convention.
        lines.append(f"ExpertParameters={config.expert_parameters}")
    lines += [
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
    return lines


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
    # Write BYTES, never `write_text()`: on Windows `write_text()` opens in
    # text mode and translates every `\n` to `\r\n`, so the already-`\r\n`
    # `content` would hit disk as `\r\r\n` (double CR). MT5's tester tolerates
    # that in the `.ini` but its `.set` parser silently rejects a `\r\r\n`
    # line and falls back to the EA's COMPILED defaults — the real-terminal
    # bug that made ExpertParameters inputs never take effect (F1). Written as
    # bytes here too for consistency and to keep both files byte-clean.
    path.write_bytes(content.encode("utf-16-le"))
    return path


def write_ea_set_file(inputs: Mapping[str, object], path: str | Path) -> Path:
    """Write an MT5 `.set` EA-inputs file containing EXACTLY the given
    keys/values — nothing added, nothing dropped (spec
    `backtest-single-run`, requirement ".set reflects only requested
    EA inputs"). UTF-16LE encoded, same as the `.ini` writer above."""
    lines: list[str] = []
    for key, value in inputs.items():
        # I2 (apply `phase-2-concurrency-hardening`), part (b):
        # `key` is type-HINTED as `str` (via `Mapping[str, object]`),
        # but that is not runtime-enforced -- a non-str key previously
        # reached `str(key)` for the control-character check and
        # `f"{key}={value_text}"` (which calls `format(key)`) for the
        # emitted line SEPARATELY, so the two could disagree for a
        # hostile `__format__`/`__str__` override. Reject a non-str key
        # up front, then use the SAME validated string form for both
        # the check and the emitted line.
        if not isinstance(key, str):
            raise ConfigError(
                f"refusing to write .set file: key {key!r} must be a str, "
                f"got {type(key).__name__}; a non-str key could bypass the "
                "control-character/injection check this module depends on."
            )
        # I2, part (a): an '=' inside the key shifts the key/value
        # split when this line is later re-parsed (MT5's own `.set`
        # reader, and any code in this codebase that round-trips a
        # `.set` file, splits on the FIRST '=') -- reject it here
        # rather than silently writing a line whose key/value boundary
        # is ambiguous.
        if "=" in key:
            raise ConfigError(
                f"refusing to write .set file: key {key!r} contains '='; "
                "an '=' inside the key would shift the key/value split "
                "when this line is re-parsed."
            )
        if isinstance(value, bool):
            # MUST be checked BEFORE the general `str(value)` fallback
            # (fix `phase-2-tester-hardening`, F9): `bool` is a
            # subclass of `int` in Python, but MT5 `.set` boolean
            # inputs use lowercase `true`/`false`, never Python's
            # `str(True)` == `"True"`.
            value_text = "true" if value else "false"
        else:
            value_text = str(value)
        # CRLF/INI injection defense, same discipline as
        # `BacktestConfig.__post_init__` above: a `.set` key or value
        # carrying an embedded newline could otherwise inject
        # additional lines into the generated `.set` file.
        _reject_control_characters(f".set key {key!r}", key)
        _reject_control_characters(f".set value for key {key!r}", value_text)
        lines.append(f"{key}={value_text}")

    path = Path(path)
    content = "\r\n".join(lines)
    if content:
        # Two real-terminal requirements MT5's `.set` parser enforces that a
        # `FakeBacktestRunner` never exercised (F1, proven against a real
        # terminal with RtbSmokeTest.ex5 — an EA input had NO effect until
        # BOTH were satisfied):
        #  1. A leading UTF-16LE BOM (`﻿`). Without it MT5 fails to
        #     detect the encoding and silently ignores the whole file,
        #     falling back to the EA's COMPILED defaults.
        #  2. Clean `\r\n` line endings. `write_text()` on Windows opens in
        #     text mode and turns each `\r\n` into `\r\r\n`; MT5's `.set`
        #     parser drops a `\r\r\n`-terminated input line. Writing BYTES
        #     (below) avoids that translation entirely.
        content = "﻿" + content + "\r\n"
    path.write_bytes(content.encode("utf-16-le"))
    return path
