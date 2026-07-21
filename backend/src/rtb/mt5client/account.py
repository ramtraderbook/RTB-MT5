"""Read-only account info access + account-mode detection.

Selectively adapted from `ariadng/metatrader-mcp-server` (MIT): only the
`account_info()` read is ported. No trade/order method exists here — see
spec `mt5-readonly-client`, requirement "No Write/Trade Methods Exist".

`detect_account_mode()` (hedging vs. netting) is Phase 5 scope (spec
`account-mode-detection`). It reads `account_info().margin_mode` — a
read-only field — and RECORDS the result in-process, keyed by terminal
id. Detection has no deployment-gating side effect in this phase (spec
requirement "No Deployment Gating in This Phase"): it never blocks,
restricts, or alters any other behavior — it only classifies and
remembers.
"""

from __future__ import annotations

from enum import StrEnum

from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import AccountInfo

__all__ = [
    "AccountInfoUnavailableError",
    "AccountMode",
    "UnknownAccountMarginModeError",
    "detect_account_mode",
    "get_account_info",
    "get_recorded_account_mode",
]


class AccountInfoUnavailableError(RuntimeError):
    """Raised when `account_info()` returns `None` (not connected, or an
    MT5-side error)."""


def get_account_info(connection: MT5Connection) -> AccountInfo:
    """Read the connected terminal's current account info.

    Read-only: no parameter or return value of this function can mutate
    account or trade state.
    """
    raw = connection.api.account_info()
    if raw is None:
        code, message = connection.api.last_error()
        raise AccountInfoUnavailableError(
            f"account_info() returned None (code={code}, message={message!r})"
        )
    return AccountInfo(
        login=raw.login,
        balance=raw.balance,
        equity=raw.equity,
        margin=raw.margin,
        margin_free=raw.margin_free,
        currency=raw.currency,
        leverage=raw.leverage,
        margin_mode=raw.margin_mode,
        trade_mode=raw.trade_mode,
    )


class AccountMode(StrEnum):
    """A terminal's connected account margin mode."""

    HEDGING = "hedging"
    NETTING = "netting"
    EXCHANGE = "exchange"


class UnknownAccountMarginModeError(RuntimeError):
    """Raised when `account_info().margin_mode` does not match any known
    MT5 `ACCOUNT_MARGIN_MODE` constant. Fail-closed: `detect_account_mode`
    never guesses `HEDGING` or `NETTING` for an unrecognized value."""


# MT5 `ACCOUNT_MARGIN_MODE_*` constants (the raw integers the terminal
# API reports on `account_info().margin_mode`). Darwinex Zero is a
# hedging broker and reports `ACCOUNT_MARGIN_MODE_RETAIL_HEDGING`.
# `ACCOUNT_MARGIN_MODE_EXCHANGE` (=1) is the exchange-margin mode used by
# centralized-exchange accounts; without it an exchange account would be
# permanently unclassifiable and raise `UnknownAccountMarginModeError`.
_ACCOUNT_MARGIN_MODE_RETAIL_NETTING = 0
_ACCOUNT_MARGIN_MODE_EXCHANGE = 1
_ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 2

_MARGIN_MODE_TO_ACCOUNT_MODE: dict[int, AccountMode] = {
    _ACCOUNT_MARGIN_MODE_RETAIL_NETTING: AccountMode.NETTING,
    _ACCOUNT_MARGIN_MODE_EXCHANGE: AccountMode.EXCHANGE,
    _ACCOUNT_MARGIN_MODE_RETAIL_HEDGING: AccountMode.HEDGING,
}

# Recorded account mode per terminal id — record-only, in-process memory
# (spec `account-mode-detection`, requirement "Detect and Record Account
# Mode Per Terminal"). Persisting this across process restarts is
# SQLite/Phase-3 scope per the design's Data Flow section; not in Phase 1.
_RECORDED_ACCOUNT_MODES: dict[str, AccountMode] = {}


def detect_account_mode(connection: MT5Connection, terminal_id: str) -> AccountMode:
    """Detect the connected terminal's account margin mode and record it
    against `terminal_id`.

    Read-only and record-only: reads `account_info().margin_mode` (no
    write side effect on the account) and stores the classified result
    in-process. Raises `UnknownAccountMarginModeError` for any
    `margin_mode` value outside the known MT5 constants instead of
    defaulting to either mode. Has NO deployment-gating side effect —
    detecting `NETTING` does not block, restrict, or alter any other
    behavior in this phase.
    """
    raw = connection.api.account_info()
    if raw is None:
        code, message = connection.api.last_error()
        raise AccountInfoUnavailableError(
            f"account_info() returned None (code={code}, message={message!r})"
        )

    try:
        mode = _MARGIN_MODE_TO_ACCOUNT_MODE[raw.margin_mode]
    except KeyError as exc:
        raise UnknownAccountMarginModeError(
            f"account_info().margin_mode={raw.margin_mode!r} for terminal "
            f"{terminal_id!r} does not match any known MT5 ACCOUNT_MARGIN_MODE "
            "constant; refusing to guess hedging or netting."
        ) from exc

    _RECORDED_ACCOUNT_MODES[terminal_id] = mode
    return mode


def get_recorded_account_mode(terminal_id: str) -> AccountMode | None:
    """Return the previously recorded account mode for `terminal_id`
    without re-running detection, or `None` if detection has not run for
    this terminal yet (spec scenario "Recorded mode is retrievable")."""
    return _RECORDED_ACCOUNT_MODES.get(terminal_id)
