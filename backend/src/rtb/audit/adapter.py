"""Live-deal adapter: widened `DealRecord` sequences -> analytics `Deal`
shape, with deterministic running-balance reconstruction (change
`phase-7-audit-tooling`, PR1, spec `live-deal-adaptation`).

`adapt_live_deals()` consumes ONLY already-widened `DealRecord` values
already fetched via `mt5client.history.get_deals()` -- it issues no MT5
API call of its own (spec requirement "No New MT5 API Surface").

Design decision "Balance reconstruction (anchor + preconditions)": the
caller passes the FULL account history (epoch -> NOW, not merely to the
audited window's end -- bugfix, `jd-fix-round-2`: reconstructing only
to `window_end` while cross-checking against the CURRENT live balance
made any account with activity after the window ALWAYS fail this
precondition, permanently blocking every historical/retrospective
window), already read via `get_deals()`. This function orders it by
`(time, ticket)` ascending, requires the first ordered deal to be a
balance-type deposit (`profit > 0`) as the reconstruction anchor,
accumulates `profit + commission + swap + fee` across EVERY deal in
order (including balance-type deals), and cross-checks the final
running balance against the live terminal's `AccountInfo.balance`
within `balance_tolerance`. Any unmet precondition raises
`BalanceReconstructionError` BEFORE any adapted `Deal` is returned --
no partial output. The caller then slices only the audited window out
of this full, already-verified reconstruction for analytics -- see
`rtb.audit.runner.run_audit()`'s own docstring.

Output `Deal` rows are in-memory only -- NEVER inserted into the
`deals` table (design decision "Module layout"): `id`/`seq` are the
deal's 0-based position in the ordered full history, `backtest_id` is
the sentinel `-1`, and `fee` is folded into `commission` (the `Deal`
shape has no separate `fee` column). `time_value` is rendered in canonical
ISO-UTC format (`YYYY-MM-DDTHH:MM:SSZ`) with an explicit UTC basis.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime

from rtb.audit.config import DEFAULT_BALANCE_TOLERANCE
from rtb.audit.errors import BalanceReconstructionError
from rtb.clock import TimestampBasis
from rtb.mt5client.types import DealRecord
from rtb.storage.repositories import Deal

__all__ = ["adapt_live_deals"]

# MT5 `ENUM_DEAL_TYPE` codes this adapter recognizes -- DEAL_TYPE_BUY=0,
# DEAL_TYPE_SELL=1, DEAL_TYPE_BALANCE=2. Every other code (credit,
# charge, correction, bonus, commission, ...) is deliberately unmapped
# and refused (design decision, spec requirement 4).
_TYPE_MAP: dict[int, str] = {0: "buy", 1: "sell", 2: "balance"}

# MT5 `ENUM_DEAL_ENTRY` codes recognized for TRADING deals (buy/sell)
# only -- DEAL_ENTRY_IN=0, DEAL_ENTRY_OUT=1. DEAL_ENTRY_INOUT(2) and
# DEAL_ENTRY_OUT_BY(3) are deliberately unmapped and refused. Balance
# deals carry no `entry` requirement at all.
_ENTRY_MAP: dict[int, str] = {0: "in", 1: "out"}


def _to_iso_utc(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def adapt_live_deals(
    deal_records: Sequence[DealRecord],
    *,
    terminal_balance: float,
    balance_tolerance: float = DEFAULT_BALANCE_TOLERANCE,
) -> list[Deal]:
    """Adapt the FULL, already-fetched account deal history into
    `Deal`-shaped rows with reconstructed running balances (spec
    `live-deal-adaptation`).

    Raises `BalanceReconstructionError` -- and returns no adapted
    output at all -- if (list kept exhaustive, `jd-fix-round-8`):
      1. `deal_records` is empty.
      2. `terminal_balance` is not finite (NaN/inf).
      3. `balance_tolerance` is not finite (NaN/inf).
      4. Any deal's `profit`/`commission`/`swap`/`fee`/`time`/`volume`/
         `price` is not finite (NaN/inf), checked in a pre-pass over the
         raw, unordered `deal_records` -- before any sort or anchor
         check sees them.
      5. Any deal's (finite) `time` cannot be converted to a UTC instant
         (out of `datetime`'s representable range).
      6. The first deal ordered by `(time, ticket)` is not a
         balance-type deposit (`type` maps to `"balance"` AND
         `profit > 0`).
      7. Any deal ticket is duplicated.
      8. Any deal's `type` does not map to `buy`/`sell`/`balance`, or
         any `buy`/`sell` deal's `entry` does not map to `in`/`out`.
      9. A deal's `commission + fee` sum overflows to a non-finite value
         (`jd-fix-round-9`) -- finite inputs, non-finite arithmetic
         result.
      10. The running-balance accumulation (`profit + commission + swap`,
          per deal, in order) overflows to a non-finite value at any
          point during reconstruction (`jd-fix-round-9`) -- checked
          immediately after each deal's contribution is added, before it
          can poison anything downstream.
      11. The final reconstructed balance is not within
          `balance_tolerance` of `terminal_balance` (the live terminal's
          `AccountInfo.balance`).
    """
    if not deal_records:
        raise BalanceReconstructionError(
            "adapt_live_deals() received an empty deal history -- there is no "
            "anchor to reconstruct a running balance from"
        )

    if not math.isfinite(terminal_balance):
        raise BalanceReconstructionError(
            f"terminal_balance {terminal_balance!r} is not finite -- refusing to "
            "cross-check a reconstructed balance against a non-finite AccountInfo.balance"
        )

    # C3 (jd-fix-round-8): `balance_tolerance` is this function's OWN
    # parameter -- a caller passing it directly (bypassing
    # `AuditThresholdConfig`, the only place it is otherwise validated)
    # with a non-finite value would make the final `abs(...) >
    # balance_tolerance` cross-check `abs(...) > NaN`, which is ALWAYS
    # False, silently reconciling ANY mismatch. Guarded here the same
    # way `terminal_balance` is, closing the same defeat pattern this
    # round closes everywhere else.
    if not math.isfinite(balance_tolerance):
        raise BalanceReconstructionError(
            f"balance_tolerance {balance_tolerance!r} is not finite -- refusing to "
            "cross-check a reconstructed balance against a non-finite tolerance"
        )

    # This pre-pass MUST run BEFORE `sorted(...)` below: `time` is part
    # of the sort key, and a non-finite `time` would corrupt the sort
    # order (NaN comparisons are all False, so Python's sort yields an
    # undefined order) before it is ever rejected -- silently feeding a
    # wrong `ordered[0]` into the anchor check. Validating every raw
    # `deal_records` entry here, unordered, closes that gap fail-closed.
    # C4 (jd-fix-round-8): `volume`/`price` are included too -- a NaN
    # `volume` defeats the pairing module's `deal.volume < 0.0` guard,
    # and a NaN `volume`/`price` serializes into the canonical
    # `deals_sha256` JSON via `json.dumps`'s non-standard `NaN` token,
    # breaking canonical-JSON determinism -- so "no non-finite value
    # enters the reconstruction" is now TOTAL, not merely partial.
    for record in deal_records:
        non_finite_fields = [
            name
            for name, value in (
                ("profit", record.profit),
                ("commission", record.commission),
                ("swap", record.swap),
                ("fee", record.fee),
                ("time", record.time),
                ("volume", record.volume),
                ("price", record.price),
            )
            if not math.isfinite(value)
        ]
        if non_finite_fields:
            raise BalanceReconstructionError(
                f"deal ticket {record.ticket!r} has non-finite field(s) "
                f"{non_finite_fields!r} -- refusing to reconstruct a running balance "
                "over a non-finite value"
            )

        # C2 (jd-fix-round-8): `math.isfinite(record.time)` above only
        # refuses NaN/inf -- a FINITE but out-of-range `time` (e.g.
        # `1e18`) still raises `OverflowError`/`OSError`/`ValueError` out
        # of `_to_iso_utc()`'s `datetime.fromtimestamp()` call later,
        # none of which is a `BalanceReconstructionError`, letting it
        # escape `run_audit()` uncaught AFTER account provenance is
        # already resolved. Proving convertibility here, in the same
        # pre-pass, makes `_to_iso_utc()` structurally safe afterwards.
        try:
            datetime.fromtimestamp(record.time, tz=UTC)
        except (OverflowError, OSError, ValueError) as exc:
            raise BalanceReconstructionError(
                f"deal ticket {record.ticket!r} has an out-of-range time "
                f"{record.time!r} that cannot be converted to a UTC instant: {exc}"
            ) from exc

    ordered = sorted(deal_records, key=lambda record: (record.time, record.ticket))

    anchor = ordered[0]
    anchor_type = _TYPE_MAP.get(anchor.type)
    if anchor_type != "balance" or anchor.profit <= 0:
        raise BalanceReconstructionError(
            f"history does not start at a verified anchor: the first ordered deal "
            f"(ticket={anchor.ticket!r}) must be a balance-type deposit with "
            f"profit > 0, got type={anchor.type!r} profit={anchor.profit!r}"
        )

    seen_tickets: set[int] = set()
    adapted: list[Deal] = []
    running_balance = 0.0

    for seq, record in enumerate(ordered):
        if record.ticket in seen_tickets:
            raise BalanceReconstructionError(
                f"duplicate deal ticket {record.ticket!r} in history -- refusing "
                "to reconstruct a running balance over a non-chronological or "
                "duplicated window"
            )
        seen_tickets.add(record.ticket)

        deal_type = _TYPE_MAP.get(record.type)
        if deal_type is None:
            raise BalanceReconstructionError(
                f"deal ticket {record.ticket!r} has an unmapped MT5 type code "
                f"{record.type!r}"
            )

        direction: str | None = None
        if deal_type != "balance":
            direction = _ENTRY_MAP.get(record.entry)
            if direction is None:
                raise BalanceReconstructionError(
                    f"deal ticket {record.ticket!r} (type={deal_type!r}) has an "
                    f"unmapped MT5 entry code {record.entry!r}"
                )

        commission = record.commission + record.fee
        # jd-fix-round-9: every raw per-deal field was already proven
        # finite by the pre-pass above (round-8) -- but that only bounds
        # the INPUTS, not the RESULT of arithmetic performed on them.
        # Two finite operands can still sum to a non-finite float
        # (e.g. `1e308 + 1e308` overflows to `inf`; `inf + -inf` is
        # `nan`), and a `nan`/`inf` running balance then defeats the
        # tolerance cross-check below (`abs(nan - x) > tol` is always
        # `False`) -- silently "reconciling" instead of raising.
        # Validating inputs alone is therefore insufficient; the
        # COMPUTED sums must be checked too, immediately after each is
        # produced, before either poisons anything downstream.
        if not math.isfinite(commission):
            raise BalanceReconstructionError(
                f"deal ticket {record.ticket!r} has a commission+fee sum "
                f"{commission!r} that overflowed to a non-finite value -- "
                "refusing to reconstruct a running balance over it"
            )
        running_balance += record.profit + commission + record.swap
        if not math.isfinite(running_balance):
            raise BalanceReconstructionError(
                f"deal ticket {record.ticket!r} drove the running balance "
                f"accumulation to a non-finite value ({running_balance!r}) -- "
                "finite inputs overflowed during accumulation; refusing to "
                "reconstruct a running balance over it"
            )

        adapted.append(
            Deal(
                id=seq,
                backtest_id=-1,
                seq=seq,
                time_value=_to_iso_utc(record.time),
                deal_ticket=record.ticket,
                symbol=record.symbol,
                type=deal_type,
                direction=direction,
                volume=record.volume,
                price=record.price,
                order_ticket=record.order,
                commission=commission,
                swap=record.swap,
                profit=record.profit,
                balance=running_balance,
                comment=None,
                # Change `audit-queue-hardening`: carried through instead
                # of dropped. `DealRecord` has always had it -- it
                # arrives on the same record as every other field here,
                # from the same history read -- and this adapter silently
                # discarded it, leaving `pair_deals()` to attribute
                # closes FIFO.
                # On a HEDGING account (which this broker's is) that
                # mis-pairs every trade whose legs do not close in the
                # order they opened, reporting a wrong entry price and
                # duration while `pairing_ok` stays True.
                position_id=record.position_id,
                timestamp_basis=TimestampBasis.UTC,
            )
        )

    if abs(running_balance - terminal_balance) > balance_tolerance:
        raise BalanceReconstructionError(
            f"reconstructed final balance {running_balance!r} does not match the "
            f"live terminal's AccountInfo.balance {terminal_balance!r} within "
            f"balance_tolerance {balance_tolerance!r}"
        )

    return adapted
