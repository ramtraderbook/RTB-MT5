"""Tests for `rtb.audit.adapter` (change `phase-7-audit-tooling`, PR1).

Covers spec `live-deal-adaptation` scenarios: full sequence adapts
without loss, deterministic double-run reconstruction, fail-closed on
every unmet precondition, and no new MT5 API surface.

`Deal` (the existing `rtb.storage.repositories.Deal` dataclass, per
design decision "Module layout") has no `fee` or `position_id` column
-- `fee` is folded into `commission` (design decision, module
docstring), and `position_id` is not surfaced as a separate field on
the adapted output; this test suite verifies exactly what the actual
`Deal` shape preserves, not the spec's implementation-agnostic prose
listing verbatim.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from rtb.audit import adapter
from rtb.audit.adapter import adapt_live_deals
from rtb.audit.errors import BalanceReconstructionError
from rtb.mt5client.types import DealRecord

_BALANCE = 2
_BUY = 0
_SELL = 1
_IN = 0
_OUT = 1


def _deal(
    *,
    ticket: int,
    time: float,
    type: int,  # noqa: A002 - mirrors MT5's own field name
    entry: int = 0,
    profit: float,
    commission: float = 0.0,
    swap: float = 0.0,
    fee: float = 0.0,
    symbol: str = "EURUSD",
    volume: float = 0.1,
    price: float = 1.1,
    order: int = 0,
    position_id: int = 0,
) -> DealRecord:
    return DealRecord(
        ticket=ticket,
        order=order,
        time=time,
        symbol=symbol,
        type=type,
        volume=volume,
        price=price,
        profit=profit,
        entry=entry,
        commission=commission,
        swap=swap,
        fee=fee,
        position_id=position_id,
    )


def _sound_history() -> list[DealRecord]:
    """Anchor deposit + one closed round-trip trade. Reconstructs to a
    final balance of 1048.9 (1000 + 0 - 0.5 + 50 - 0.5 - 0.1)."""
    return [
        _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0, position_id=0),
        _deal(
            ticket=2,
            time=1_001.0,
            type=_BUY,
            entry=_IN,
            profit=0.0,
            commission=-0.5,
            position_id=10,
        ),
        _deal(
            ticket=3,
            time=1_002.0,
            type=_SELL,
            entry=_OUT,
            profit=50.0,
            commission=-0.5,
            swap=-0.1,
            position_id=10,
        ),
    ]


class TestFullSequenceAdapts:
    """Spec scenario: Full sequence adapts without loss."""

    def test_one_deal_shaped_record_per_input_deal(self) -> None:
        records = _sound_history()

        adapted = adapt_live_deals(records, terminal_balance=1_048.9)

        assert len(adapted) == len(records)
        assert [d.deal_ticket for d in adapted] == [1, 2, 3]
        assert [d.symbol for d in adapted] == ["EURUSD", "EURUSD", "EURUSD"]
        assert [d.volume for d in adapted] == [0.1, 0.1, 0.1]
        assert [d.price for d in adapted] == [1.1, 1.1, 1.1]
        assert [d.profit for d in adapted] == [1_000.0, 0.0, 50.0]
        # fee folded into commission (design decision) -- both deals here
        # have fee=0.0, so commission is unchanged.
        assert [d.commission for d in adapted] == [0.0, -0.5, -0.5]
        assert [d.swap for d in adapted] == [0.0, 0.0, -0.1]
        assert adapted[0].type == "balance"
        assert adapted[1].type == "buy"
        assert adapted[1].direction == "in"
        assert adapted[2].type == "sell"
        assert adapted[2].direction == "out"


class TestDeterministicReconstruction:
    """Spec scenarios: balance accumulates deterministically; balance-
    type deals are included in accumulation."""

    def test_double_run_byte_identical_balances(self) -> None:
        records = _sound_history()

        first = adapt_live_deals(records, terminal_balance=1_048.9)
        second = adapt_live_deals(records, terminal_balance=1_048.9)

        assert [d.balance for d in first] == [d.balance for d in second]
        assert [d.balance for d in first] == [1_000.0, 999.5, 1_048.9]

    def test_balance_deal_between_two_trade_deals_folds_before_next(self) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                commission=-1.0,
                position_id=10,
            ),
            _deal(
                ticket=3,
                time=1_002.0,
                type=_SELL,
                entry=_OUT,
                profit=20.0,
                commission=-1.0,
                position_id=10,
            ),
            # a mid-history withdrawal -- must be folded in before the
            # next trade deal's own running balance is computed
            _deal(ticket=4, time=1_003.0, type=_BALANCE, entry=_IN, profit=-500.0),
            _deal(
                ticket=5,
                time=1_004.0,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                commission=-1.0,
                position_id=20,
            ),
            _deal(
                ticket=6,
                time=1_005.0,
                type=_SELL,
                entry=_OUT,
                profit=10.0,
                commission=-1.0,
                position_id=20,
            ),
        ]
        # running: 1000 -> 999 -> 1018 -> 518 -> 517 -> 526
        adapted = adapt_live_deals(records, terminal_balance=526.0)

        assert [d.balance for d in adapted] == [1_000.0, 999.0, 1_018.0, 518.0, 517.0, 526.0]


class TestPreconditionsFailClosed:
    """Spec scenario: Non-anchored window rejected / Malformed deal
    rejected -- one case per precondition."""

    def test_empty_history_rejected(self) -> None:
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals([], terminal_balance=0.0)

    def test_missing_anchor_rejected(self) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BUY, entry=_IN, profit=0.0, position_id=10),
            _deal(ticket=2, time=1_001.0, type=_SELL, entry=_OUT, profit=5.0, position_id=10),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=5.0)

    def test_anchor_with_non_positive_profit_rejected(self) -> None:
        """First ordered deal is balance-typed but not a deposit
        (profit <= 0) -- still refused as an unverified anchor."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=-10.0),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=-10.0)

    def test_anchor_with_zero_profit_rejected(self) -> None:
        """C6 (`jd-fix-round-8`), boundary case: the anchor precondition
        is `profit > 0`, strictly -- `profit == 0.0` sits exactly on that
        boundary and must still be refused, not just a negative profit."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=0.0),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=0.0)

    def test_duplicate_ticket_rejected(self) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(ticket=1, time=1_001.0, type=_BUY, entry=_IN, profit=0.0, position_id=10),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_000.0)

    @pytest.mark.parametrize("unmapped_type", [3, 4, 5])  # credit, charge, correction
    def test_unmapped_type_code_rejected(self, unmapped_type: int) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(ticket=2, time=1_001.0, type=unmapped_type, entry=_IN, profit=0.0),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_000.0)

    @pytest.mark.parametrize("unmapped_entry", [2, 3])  # INOUT, OUT_BY
    def test_unmapped_entry_code_rejected(self, unmapped_entry: int) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=unmapped_entry,
                profit=0.0,
                position_id=10,
            ),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_000.0)

    def test_terminal_cross_check_outside_tolerance_rejected(self) -> None:
        records = _sound_history()
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_048.9 + 10.0)

    def test_no_partial_output_on_failure(self) -> None:
        """A failure partway through the ordered history raises before
        any adapted list is returned -- the caller never sees a
        partial result."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                commission=-0.5,
                position_id=10,
            ),
            # an unmapped code deep in the sequence
            _deal(ticket=3, time=1_002.0, type=99, entry=_IN, profit=0.0),
        ]
        try:
            adapt_live_deals(records, terminal_balance=999.5)
        except BalanceReconstructionError as exc:
            assert exc is not None
        else:
            pytest.fail("expected BalanceReconstructionError, got a return value instead")


_NON_FINITE_VALUES = [float("nan"), float("inf"), float("-inf")]
_NON_FINITE_IDS = ["nan", "inf", "neg_inf"]


class TestNonFiniteFieldsFailClosed:
    """`jd-fix-round-8` (NaN/idempotency hardening): every non-finite
    (NaN/inf) input -- `terminal_balance`, `balance_tolerance`, any
    per-deal numeric field, or the anchor's `profit` -- is refused
    fail-closed rather than silently corrupting the reconstructed
    running balance."""

    @pytest.mark.parametrize("bad_balance", _NON_FINITE_VALUES, ids=_NON_FINITE_IDS)
    def test_non_finite_terminal_balance_rejected(self, bad_balance: float) -> None:
        """Regression power per parametrization (`jd-fix-round-9`, G3b,
        verified empirically against the pre-round-8 code, i.e. before
        `math.isfinite(terminal_balance)` existed at all):
          - `nan`: GENUINE regression -- `abs(1_048.9 - nan)` is `nan`,
            and `nan > tolerance` is `False`, so pre-fix this silently
            reconciled instead of raising.
          - `inf`/`neg_inf`: COVERAGE-ONLY, NOT regressions -- with the
            SOUND history this test uses (reconstructs to a FINITE
            1_048.9), `abs(1_048.9 - (+-)inf)` is already `inf`, and
            `inf > tolerance` was already `True` pre-fix -- these two
            parametrizations were already caught by the bare
            `abs(...) > balance_tolerance` bound check that predates
            `math.isfinite()` being added. See
            `test_terminal_balance_positive_inf_with_overflowing_reconstruction_rejected`
            below for the genuine `+inf`-specific regression case this
            gap actually needs."""
        records = _sound_history()
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=bad_balance)

    @pytest.mark.parametrize("bad_tolerance", _NON_FINITE_VALUES, ids=_NON_FINITE_IDS)
    def test_non_finite_balance_tolerance_rejected(self, bad_tolerance: float) -> None:
        """C3 (`jd-fix-round-8`): `balance_tolerance` is `adapt_live_deals()`'s
        OWN parameter -- a caller passing it directly (bypassing
        `AuditThresholdConfig`, the only place it is otherwise validated)
        with a non-finite value would make the final
        `abs(running_balance - terminal_balance) > balance_tolerance`
        cross-check `abs(...) > NaN`, always False, silently reconciling
        ANY mismatch -- the exact defeat pattern this round closes
        everywhere else.

        Regression power per parametrization (`jd-fix-round-9`, G3c,
        verified empirically against the pre-round-8 code): with this
        test's SOUND history and an EXACT-MATCH `terminal_balance=
        1_048.9` (`abs(running_balance - terminal_balance) == 0.0`):
          - `nan`: GENUINE regression -- `0.0 > nan` is `False`.
          - `inf`: GENUINE regression -- `0.0 > inf` is `False`.
          - `neg_inf`: COVERAGE-ONLY, NOT a regression -- `0.0 > -inf`
            is `True`, so this parametrization was already caught by the
            bare bound check pre-fix; kept for coverage symmetry only."""
        records = _sound_history()
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_048.9, balance_tolerance=bad_tolerance)

    def test_terminal_balance_positive_inf_with_overflowing_reconstruction_rejected(
        self,
    ) -> None:
        """GENUINE pre-fix regression (`jd-fix-round-9`, G3b), the case
        `test_non_finite_terminal_balance_rejected[inf]` above does NOT
        exercise: `terminal_balance=+inf` TOGETHER WITH a history whose
        reconstruction ALSO overflows to `+inf` (from entirely finite
        per-deal inputs -- `1e308 + 1e308` overflows to `inf`). Pre the
        round-8 `math.isfinite(terminal_balance)` guard, the final
        cross-check would have been `abs(inf - inf) > tolerance`, i.e.
        `nan > tolerance`, which is `False` -- pre-fix this would NOT
        have raised, silently reconciling an entirely unverifiable
        balance. Verified empirically against a scratch copy of the
        pre-round-8 `adapt_live_deals()`: it returns a (non-raising)
        adapted list with balances `[1e308, inf]` for this exact input.
        The round-8 `terminal_balance` guard (and, independently, this
        round's G1 running-balance overflow guard in the accumulation
        loop) both now catch it."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1e308),
            _deal(ticket=2, time=1_001.0, type=_BUY, entry=_IN, profit=1e308, position_id=10),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=float("inf"))

    def test_nan_anchor_profit_rejected(self) -> None:
        """Anchor deposit path: the sole deal is balance-typed but its
        `profit` is NaN -- rejected by the same pre-pass every other
        deal is validated by, not merely by the anchor precondition."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=float("nan")),
        ]
        with pytest.raises(BalanceReconstructionError, match="profit"):
            adapt_live_deals(records, terminal_balance=1_000.0)

    def test_nan_profit_rejected_instead_of_silently_reconciling(self) -> None:
        """CRITICAL regression: pre-fix, a NaN `profit` deal poisoned
        `running_balance` to NaN; the final cross-check `abs(running_balance
        - terminal_balance) > balance_tolerance` is `abs(nan) > tol`, which
        is ALWAYS False for NaN -- so the old code silently RECONCILED
        (returned a "matching" adapted history) instead of raising. This
        history's terminal_balance is set so the old, buggy comparison
        would have passed silently."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=float("nan"),
                position_id=10,
            ),
        ]
        with pytest.raises(BalanceReconstructionError, match="profit"):
            adapt_live_deals(records, terminal_balance=123_456.0)

    @pytest.mark.parametrize(
        "field", ["profit", "commission", "swap", "fee", "time", "volume", "price"]
    )
    @pytest.mark.parametrize("bad_value", _NON_FINITE_VALUES, ids=_NON_FINITE_IDS)
    def test_non_finite_value_in_each_deal_field_rejected(
        self, bad_value: float, field: str
    ) -> None:
        """C4/C6 (`jd-fix-round-8`): every per-deal numeric field --
        including `volume`/`price` (a NaN `volume` defeats the pairing
        module's `deal.volume < 0.0` guard, and a NaN `volume`/`price`
        serializes into the canonical `deals_sha256` JSON via
        `json.dumps`'s non-standard `NaN` token, breaking canonical-JSON
        determinism) -- is refused for every non-finite value (NaN,
        +inf, -inf), not merely NaN."""
        second_deal_kwargs: dict[str, object] = {
            "ticket": 2,
            "time": 1_001.0,
            "type": _BUY,
            "entry": _IN,
            "profit": 0.0,
            "position_id": 10,
        }
        second_deal_kwargs[field] = bad_value
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(**second_deal_kwargs),
        ]
        with pytest.raises(BalanceReconstructionError, match=field):
            adapt_live_deals(records, terminal_balance=1_000.0)

    def test_non_finite_time_rejected_before_any_sort_ordering_effect(self) -> None:
        """FIX (Part A, `jd-fix-round-8`): `time` is part of the sort key
        `sorted(..., key=lambda r: (r.time, r.ticket))` -- validating it
        AFTER that sort (the previous round's in-loop check) let a NaN
        `time` corrupt the sort order first: Python's Timsort leaves a
        NaN-keyed element roughly where it started (NaN comparisons are
        always False), so placing the bad record FIRST in the raw,
        unordered input made it silently become `ordered[0]` -- the
        anchor -- and the run failed with the WRONG error ("does not
        start at a verified anchor") instead of naming the real,
        non-finite `time` field. Validating in a PRE-PASS over the raw,
        unordered `deal_records` (this round's fix) closes that gap."""
        records = [
            _deal(
                ticket=2,
                time=float("nan"),
                type=_BUY,
                entry=_IN,
                profit=0.0,
                position_id=10,
            ),
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(ticket=3, time=1_002.0, type=_SELL, entry=_OUT, profit=5.0, position_id=10),
        ]
        with pytest.raises(BalanceReconstructionError, match="time") as exc_info:
            adapt_live_deals(records, terminal_balance=1_005.0)
        assert "verified anchor" not in str(exc_info.value)

    def test_out_of_range_finite_time_rejected_as_balance_reconstruction_error(
        self,
    ) -> None:
        """C2 (`jd-fix-round-8`): `math.isfinite(1e18)` is `True`, but
        `datetime.fromtimestamp(1e18, tz=UTC)` (used by `_to_iso_utc()`)
        raises `OverflowError`/`OSError`/`ValueError` -- none of which is
        `BalanceReconstructionError` -- so a FINITE but out-of-range
        `time` used to escape `run_audit()` uncaught, AFTER account
        provenance was already resolved. Verifying convertibility in the
        same pre-pass that already checks `math.isfinite()` closes this:
        the raised type must be exactly `BalanceReconstructionError`,
        never one of the raw builtin exceptions `datetime.fromtimestamp()`
        itself raises."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1e18,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                position_id=10,
            ),
        ]
        with pytest.raises(BalanceReconstructionError, match="time") as exc_info:
            adapt_live_deals(records, terminal_balance=1_000.0)
        assert not isinstance(exc_info.value, OverflowError | OSError | ValueError)


class TestComputedOverflowFailClosed:
    """`jd-fix-round-9`, G1 (the round's core defect): `jd-fix-round-8`
    guarded every raw INPUT field against non-finite values, but not the
    COMPUTED RESULT of arithmetic performed on them. Two entirely
    finite per-deal fields can still sum to a non-finite float --
    `1e308 + 1e308` overflows to `inf`; `inf + -inf` is `nan` -- which
    then defeats the final tolerance cross-check (`abs(nan - x) >
    tolerance` is always `False`), silently "reconciling" instead of
    raising. Every case here uses ONLY finite per-deal inputs (so the
    round-8 pre-pass does not fire) and proves the round-9 fix instead:
    the COMPUTED `commission`/`running_balance` are checked immediately
    after each is produced, in the accumulation loop, before either can
    poison anything downstream."""

    def test_commission_plus_fee_overflow_rejected(self) -> None:
        """Both `commission` and `fee` are individually finite, but
        their SUM overflows to `inf` -- caught right after it is
        computed, in the accumulation loop, before it is ever added
        into `running_balance`, and correctly ATTRIBUTED to the
        overflowing `commission+fee` sum in the raised message.

        COVERAGE/ATTRIBUTION test, NOT a pure non-raising regression
        (verified empirically): with a SINGLE overflowing deal like this
        one, `running_balance` itself only reaches `inf` (never `nan` --
        that requires an OPPOSING overflow to cancel it, see
        `test_running_balance_accumulation_overflow_rejected` below for
        that genuine case), so for any FINITE `terminal_balance` the
        pre-fix final cross-check `abs(running_balance -
        terminal_balance) > balance_tolerance` already reduces to `abs(inf
        - finite) > tol`, i.e. `inf > tol`, which is `True` -- pre-fix
        code already raised for this exact input, just via the WRONG,
        misleading message (a final-balance mismatch, not a commission
        overflow). What this test actually proves the round-9 fix adds is
        CORRECT ATTRIBUTION -- the error now names `commission` -- not
        that a raise happens at all (it already did)."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                commission=1.7e308,
                fee=1.7e308,
                position_id=10,
            ),
        ]
        with pytest.raises(BalanceReconstructionError, match="commission"):
            adapt_live_deals(records, terminal_balance=1_000.0)

    def test_running_balance_accumulation_overflow_rejected(self) -> None:
        """The reproduction chain from this round's own task: an anchor
        deposit plus a buy/sell pair whose `profit`/`commission` are
        each individually finite (`1e308`) but whose ACCUMULATION
        overflows first to `inf` then to `nan` -- every raw field passes
        the round-8 pre-pass untouched, so only a post-computation guard
        on `running_balance` itself can catch this. Without the fix,
        this returns balances `[1000.0, inf, nan]` and does NOT raise;
        with it, it raises `BalanceReconstructionError` before any
        adapted `Deal` is returned."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=1e308,
                commission=1e308,
                position_id=10,
            ),
            _deal(
                ticket=3,
                time=1_002.0,
                type=_SELL,
                entry=_OUT,
                profit=-1e308,
                commission=-1e308,
                position_id=10,
            ),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_234.56)

    def test_no_partial_output_when_running_balance_overflows_mid_history(self) -> None:
        """The overflow happens on the SECOND deal of a longer history
        -- proves no adapted list at all is returned, not merely a
        wrong/partial one silently returned.

        COVERAGE test, NOT a round-9-attributable regression (verified
        empirically, same caveat as `test_commission_plus_fee_overflow_
        rejected` above): this input drives `running_balance` to `+inf`
        (never `NaN` -- there is no OPPOSING overflow here to cancel it,
        unlike `test_running_balance_accumulation_overflow_rejected`),
        so the pre-existing final cross-check `abs(running_balance -
        terminal_balance) > balance_tolerance` already reduces to `abs(inf
        - 1000.0) > 0.01`, i.e. `inf > 0.01`, which is `True` -- pre-fix
        code ALREADY raised for this exact input. Separately, the "no
        partial output" property this test asserts is not something
        round-9 added either: `adapt_live_deals()` has always built its
        full `adapted` list across the WHOLE loop before ever checking
        the final balance or returning, so it was already atomic
        (raise-or-full-list, never partial) before this round's fix.
        What this test actually covers is that atomicity holding for a
        LONGER, multi-deal history with the overflow positioned mid-
        sequence rather than at the very end -- not a round-9 regression
        guard."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=1e308,
                commission=1e308,
                position_id=10,
            ),
            _deal(
                ticket=3,
                time=1_002.0,
                type=_SELL,
                entry=_OUT,
                profit=5.0,
                position_id=10,
            ),
        ]
        try:
            adapt_live_deals(records, terminal_balance=1_000.0)
        except BalanceReconstructionError as exc:
            assert exc is not None
        else:
            pytest.fail("expected BalanceReconstructionError, got a return value instead")


class TestNoNewApiSurface:
    """Spec scenario: No live API access from the adapter -- the
    adapter module contains zero MT5 API calls; only `mt5client` touches
    the API."""

    def test_adapter_module_defines_no_mt5_connection_symbol(self) -> None:
        names = [name for name, _ in inspect.getmembers(adapter) if not name.startswith("_")]
        assert "MT5Connection" not in names
        assert "connection" not in [n.lower() for n in names]

    def test_adapter_source_contains_no_mt5_api_call(self) -> None:
        source_path = Path(inspect.getfile(adapter))
        text = source_path.read_text(encoding="utf-8")
        for forbidden in ("history_deals_get", "account_info(", ".api."):
            assert forbidden not in text, f"{forbidden!r} found in adapter.py source"
