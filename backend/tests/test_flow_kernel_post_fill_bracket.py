"""Deterministic contract for the audited transaction-bound post-fill bracket."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRADE_KERNEL = _REPO_ROOT / "backend" / "mql5" / "kernel" / "TradeManagement.mqh"

# The one retcode the kernel may treat as a DEFINITIVE request rejection. The
# official MT5 return-code reference defines TRADE_RETCODE_INVALID_STOPS (10016)
# as "Invalid stops in the request" -- the server refused the request itself, so
# nothing was executed. Every other non-fill retcode (10012 TIMEOUT, 10011
# ERROR, 0/local failure, 10008 PLACED, ...) leaves execution uncertain.
_DEFINITIVE_REQUEST_REJECTION_RETCODE = "INVALID_STOPS"


@dataclass
class _Book:
    own: dict[int, tuple[float, float]]
    live_brackets: dict[int, tuple[float, float]] = field(default_factory=dict)
    blocked: bool = False
    modify_calls: int = 0
    close_calls: int = 0


def _floor_tick(value: float, tick: float) -> float | None:
    if not math.isfinite(value) or not math.isfinite(tick) or tick <= 0:
        return None
    return math.floor(value / tick + 1e-8) * tick


def _model_open_bracket(
    book: _Book,
    *,
    lot: float,
    sl: float,
    ask: float,
    reward: float,
    tick: float,
    retcode: str,
    result_deal: int,
    result_price: float,
    result_volume: float,
    open_positions: list[tuple[int, int, bool]],
    own_count_before: int = 0,
    own_count_after: int | None = None,
    deal_position_identifier: int | None = None,
    modify_ok: bool = True,
    modify_retcode: str = "DONE",
    readback_ok: bool = True,
    live_bracket: tuple[float, float] | None = None,
    close_ok: bool = True,
    recount: int | None = None,
) -> str:
    """Mirror the intended single-attempt safety state machine only.

    `own_count_before` is the owned-position count recorded immediately before
    the request was sent and `own_count_after` the count observed once it
    returned (`None` means "unchanged"), which together are half of the
    definitive-rejection proof.
    """
    if book.blocked:
        return "REFUSED_BLOCKED"
    provisional = _floor_tick(ask + reward * (ask - sl), tick)
    if lot <= 0 or sl <= 0 or ask <= 0 or reward <= 0 or provisional is None:
        return "REFUSED_INPUT"
    if retcode not in {"DONE", "DONE_PARTIAL"}:
        observed_own_after = own_count_before if own_count_after is None else own_count_after
        if (
            retcode == _DEFINITIVE_REQUEST_REJECTION_RETCODE
            and result_deal == 0
            and observed_own_after == own_count_before
        ):
            return "REQUEST_REJECTED"
        book.blocked = True
        return "CLOSE_UNCONFIRMED_ESCALATED"
    if result_deal == 0 or not math.isfinite(result_price) or result_price <= 0:
        book.blocked = True
        return "CLOSE_UNCONFIRMED_ESCALATED"
    if not math.isfinite(result_volume) or result_volume <= 0:
        book.blocked = True
        return "CLOSE_UNCONFIRMED_ESCALATED"
    if deal_position_identifier is None:
        book.blocked = True
        return "CLOSE_UNCONFIRMED_ESCALATED"
    matches = [
        ticket
        for ticket, identifier, owned in open_positions
        if identifier == deal_position_identifier and owned
    ]
    if len(matches) != 1:
        book.blocked = True
        return "CLOSE_UNCONFIRMED_ESCALATED"
    ticket = matches[0]
    book.own[ticket] = (result_price, result_volume)
    final_tp = _floor_tick(result_price + reward * (result_price - sl), tick)
    if final_tp is None:
        book.blocked = True
    else:
        current_sl, current_tp = live_bracket or (sl, provisional)
        book.live_brackets[ticket] = (current_sl, current_tp)
        tolerance = tick * 1e-7
        if abs(current_sl - sl) <= tolerance and abs(current_tp - final_tp) <= tolerance:
            return "FINALIZED"
        book.modify_calls += 1
        if modify_ok and modify_retcode in {"DONE", "NO_CHANGES"} and readback_ok:
            book.live_brackets[ticket] = (sl, final_tp)
            return "FINALIZED"
        book.blocked = True
    book.close_calls += 1
    if close_ok:
        book.own.pop(ticket, None)
    remaining = len(book.own) if recount is None else recount
    if ticket not in book.own and remaining == 0:
        return "CLOSED_VERIFIED"
    return "CLOSE_UNCONFIRMED_ESCALATED"


class TestPostFillBracketStateMachine:
    def test_netting_existing_position_uses_transaction_fill_not_preorder_ask(self) -> None:
        book = _Book({10: (99.5, 0.4)})
        result = _model_open_bracket(
            book, lot=0.2, sl=95.0, ask=100.0, reward=3.0, tick=0.1,
            retcode="DONE", result_deal=7001, deal_position_identifier=7001,
            result_price=101.2, result_volume=0.2, open_positions=[(10, 7001, True)],
        )
        assert result == "FINALIZED"
        assert _floor_tick(101.2 + 3 * (101.2 - 95.0), 0.1) == pytest.approx(119.8)
        assert book.modify_calls == 1

    def test_hedging_new_position_partial_fill_uses_result_volume(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE_PARTIAL", result_deal=7002, deal_position_identifier=7002,
            result_price=100.5, result_volume=0.1, open_positions=[(11, 7002, True)],
        ) == "FINALIZED"
        assert book.own[11] == (100.5, 0.1)

    def test_result_deal_resolves_its_distinct_position_identifier(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE", result_deal=7009, deal_position_identifier=81,
            result_price=100.5, result_volume=0.1, open_positions=[(11, 81, True)],
        ) == "FINALIZED"
        assert book.own[11] == (100.5, 0.1)

    def test_missing_deal_position_mapping_or_wrong_identifier_blocks(self) -> None:
        for mapping, positions in ((None, [(11, 81, True)]), (81, [(11, 82, True)])):
            book = _Book({})
            assert _model_open_bracket(
                book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
                retcode="DONE", result_deal=7009, deal_position_identifier=mapping,
                result_price=100.5, result_volume=0.1, open_positions=positions,
            ) == "CLOSE_UNCONFIRMED_ESCALATED"
            assert book.blocked is True

    def test_missing_deal_wrong_identifier_or_ambiguous_ownership_blocks(self) -> None:
        cases = (
            ("PLACED", 0, 100.0, 0.2, []),
            ("DONE", 0, 100.0, 0.2, []),
            ("DONE", 7003, 100.0, 0.2, [(1, 9999, True)]),
            ("DONE", 7003, 100.0, 0.2, [(1, 7003, True), (2, 7003, True)]),
            ("DONE", 7003, 100.0, 0.2, [(1, 7003, False)]),
        )
        for retcode, deal, price, volume, positions in cases:
            book = _Book({})
            assert _model_open_bracket(
                book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
                retcode=retcode, result_deal=deal, deal_position_identifier=deal,
                result_price=price, result_volume=volume, open_positions=positions,
            ) == "CLOSE_UNCONFIRMED_ESCALATED"
            assert book.blocked is True
            assert book.modify_calls == 0

    def test_already_equal_actual_fill_bracket_finalizes_without_modify(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE", result_deal=7004, deal_position_identifier=7004,
            result_price=100, result_volume=0.2, open_positions=[(7, 7004, True)],
            live_bracket=(95, 115),
        ) == "FINALIZED"
        assert book.modify_calls == 0
        assert book.close_calls == 0

    def test_bracket_comparison_accepts_binary_noise_but_not_material_tick_fraction(self) -> None:
        within_tick_tolerance = _Book({})
        assert _model_open_bracket(
            within_tick_tolerance, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE", result_deal=70041, deal_position_identifier=70041,
            result_price=100, result_volume=0.2, open_positions=[(7, 70041, True)],
            live_bracket=(95.0 + 5e-9, 115.0 - 5e-9),
        ) == "FINALIZED"
        assert within_tick_tolerance.modify_calls == 0

        material_difference = _Book({})
        assert _model_open_bracket(
            material_difference, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE", result_deal=70042, deal_position_identifier=70042,
            result_price=100, result_volume=0.2, open_positions=[(7, 70042, True)],
            live_bracket=(95, 115.001),
        ) == "FINALIZED"
        assert material_difference.modify_calls == 1

    def test_modify_no_changes_with_verified_readback_finalizes_after_one_request(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE", result_deal=70043, deal_position_identifier=70043,
            result_price=100, result_volume=0.2, open_positions=[(7, 70043, True)],
            live_bracket=(95, 114.9), modify_retcode="NO_CHANGES",
        ) == "FINALIZED"
        assert book.modify_calls == 1

    def test_modify_failure_closes_only_proven_ticket_and_requires_recount(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE", result_deal=7004, deal_position_identifier=7004,
            result_price=100, result_volume=0.2, open_positions=[(7, 7004, True)],
            live_bracket=(95, 114.9), modify_ok=False,
        ) == "CLOSED_VERIFIED"
        assert book.close_calls == 1
        assert book.blocked is True

    def test_close_failure_or_survivor_stays_blocked_and_escalated(self) -> None:
        for close_ok, recount in ((False, None), (True, 1)):
            book = _Book({})
            assert _model_open_bracket(
                book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
                retcode="DONE", result_deal=7005, deal_position_identifier=7005,
                result_price=100, result_volume=0.2, open_positions=[(7, 7005, True)],
                live_bracket=(95, 114.9), modify_ok=False, close_ok=close_ok, recount=recount,
            ) == "CLOSE_UNCONFIRMED_ESCALATED"
            assert book.blocked is True

    def test_invalid_tick_refuses_and_block_prevents_duplicates(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.2, sl=95, ask=100, reward=3, tick=0,
            retcode="DONE", result_deal=7006, result_price=100, result_volume=0.2,
            open_positions=[(7, 7006, True)],
        ) == "REFUSED_INPUT"
        book.blocked = True
        assert _model_open_bracket(
            book, lot=0.2, sl=95, ask=100, reward=3, tick=0.1,
            retcode="DONE", result_deal=7006, result_price=100, result_volume=0.2,
            open_positions=[(7, 7006, True)],
        ) == "REFUSED_BLOCKED"
        assert book.modify_calls == 0 and book.close_calls == 0


class TestDefinitiveRequestRejection:
    """Measured AUDCAD Model1 case (2024.06.04 00:04:30): a market Buy whose
    server answer was 10016 with no deal and no ownership change is a rejected
    REQUEST, not an unconfirmed fill. Latching it permanently is what made 89
    later eligible bars unreachable."""

    def test_invalid_stops_without_deal_or_ownership_change_does_not_latch(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.30, sl=0.91019, ask=0.91242, reward=3.0, tick=0.00001,
            retcode="INVALID_STOPS", result_deal=0, result_price=0.0,
            result_volume=0.0, open_positions=[],
        ) == "REQUEST_REJECTED"
        assert book.blocked is False
        assert book.own == {}
        assert book.modify_calls == 0 and book.close_calls == 0

    def test_a_later_eligible_bar_is_still_allowed_after_a_rejection(self) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.30, sl=0.91019, ask=0.91242, reward=3.0, tick=0.00001,
            retcode="INVALID_STOPS", result_deal=0, result_price=0.0,
            result_volume=0.0, open_positions=[],
        ) == "REQUEST_REJECTED"
        assert _model_open_bracket(
            book, lot=0.30, sl=0.91019, ask=0.91242, reward=3.0, tick=0.00001,
            retcode="DONE", result_deal=7101, deal_position_identifier=7101,
            result_price=0.91250, result_volume=0.30, open_positions=[(21, 7101, True)],
        ) == "FINALIZED"
        assert book.blocked is False

    def test_an_unchanged_but_nonzero_ownership_count_still_proves_rejection(self) -> None:
        """The proof is *unchanged*, never *zero*: unrelated own positions may
        already exist when the request is refused."""
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.30, sl=0.91019, ask=0.91242, reward=3.0, tick=0.00001,
            retcode="INVALID_STOPS", result_deal=0, result_price=0.0,
            result_volume=0.0, open_positions=[], own_count_before=2, own_count_after=2,
        ) == "REQUEST_REJECTED"
        assert book.blocked is False

    @pytest.mark.parametrize(
        ("retcode", "result_deal", "own_count_before", "own_count_after"),
        (
            ("INVALID_STOPS", 7100, 0, 0),  # a deal exists: not a rejection
            ("INVALID_STOPS", 0, 0, 1),  # ownership changed across the request
            ("INVALID_STOPS", 0, 1, 0),  # ownership changed the other way
            ("TIMEOUT", 0, 0, 0),
            ("ERROR", 0, 0, 0),
            ("NO_RESULT", 0, 0, 0),  # retcode 0 / local request failure
            ("PLACED", 0, 0, 0),
            ("REQUOTE", 0, 0, 0),
        ),
    )
    def test_every_other_non_fill_outcome_keeps_the_permanent_block(
        self,
        retcode: str,
        result_deal: int,
        own_count_before: int,
        own_count_after: int,
    ) -> None:
        book = _Book({})
        assert _model_open_bracket(
            book, lot=0.30, sl=0.91019, ask=0.91242, reward=3.0, tick=0.00001,
            retcode=retcode, result_deal=result_deal, result_price=0.0,
            result_volume=0.0, open_positions=[],
            own_count_before=own_count_before, own_count_after=own_count_after,
        ) == "CLOSE_UNCONFIRMED_ESCALATED"
        assert book.blocked is True
        assert book.modify_calls == 0 and book.close_calls == 0

    def test_an_existing_latch_is_never_cleared(self) -> None:
        book = _Book({}, blocked=True)
        assert _model_open_bracket(
            book, lot=0.30, sl=0.91019, ask=0.91242, reward=3.0, tick=0.00001,
            retcode="INVALID_STOPS", result_deal=0, result_price=0.0,
            result_volume=0.0, open_positions=[],
        ) == "REFUSED_BLOCKED"
        assert book.blocked is True


class TestPostFillBracketSourceContract:
    def test_kernel_contains_the_audited_one_modify_transaction_bound_flow(self) -> None:
        text = _TRADE_KERNEL.read_text(encoding="utf-8")
        required = (
            "enum ENUM_TRADE_BRACKET_RESULT",
            "Trade_OpenLongPostFillBracket",
            "Trade_IsBlocked()",
            "Trade_LastBracketResult()",
            "TRADE_RETCODE_DONE_PARTIAL",
            "trade.ResultDeal()",
            "TRADE_RETCODE_INVALID_STOPS",
            "TRADE_BRACKET_REQUEST_REJECTED",
            "trade_bracket_request_rejected",
            "trade.ResultPrice()",
            "trade.ResultVolume()",
            "HistoryDealSelect(deal)",
            "HistoryDealGetInteger(deal, DEAL_POSITION_ID, position_identifier)",
            "if(!HistoryDealSelect(deal))",
            "if(!HistoryDealGetInteger(deal, DEAL_POSITION_ID, position_identifier))",
            "POSITION_IDENTIFIER",
            "PositionModify(ticket, sl, final_tp)",
            "PositionClose(ticket)",
            "Trade_NormalizeLongTpDown",
            "Trade_FindExactResultPosition",
            "Trade_VerifyClosedOwnTicket",
            "Trade_BracketMatchesLive",
            "Trade_ModifyRetcodeCompleted",
            "TRADE_RETCODE_NO_CHANGES",
            "ask=%.10f;raw_tp=%.10f;provisional_tp=%.10f;provisional_rounding=%.10f",
            "ticket=%I64u;requested_volume=%.8f;executed_volume=%.8f;partial=%s",
            "ticket=%I64u;fill=%.10f;raw_tp=%.10f;final_tp=%.10f;final_rounding=%.10f",
            "ticket=%I64u;modified=%s;retcode=%u",
        )
        assert not [item for item in required if item not in text]
        # Assertions concern the bracket transaction, not later independent wrappers.
        body = text[
            text.index("ENUM_TRADE_BRACKET_RESULT Trade_OpenLongPostFillBracket") :
            text.index("// BEGIN CHECKED OWN IDENTITY")
        ]
        assert "Trade_SnapshotOwnTickets" not in body
        assert "Trade_FindExactNewOwnPosition" not in body
        assert "POSITION_VOLUME" not in body
        assert "POSITION_PRICE_OPEN" not in body
        assert "(ulong)HistoryDealGetInteger(deal, DEAL_POSITION_ID)" not in body
        assert "if(position_identifier <= 0)" in body
        assert "if(!PositionGetInteger(POSITION_IDENTIFIER, observed_identifier))" in text
        assert "if(observed_identifier != position_identifier)" in text
        assert body.count("PositionModify(ticket, sl, final_tp)") == 1
        assert "if(Trade_BracketMatchesLive(ctx, ticket, sl, final_tp, tick_size))" in body
        assert "if(Trade_ModifyRetcodeCompleted(modify_retcode)" in body
        assert "if(g_trade_blocked)" in body
        long_body = text[text.index("bool Trade_OpenLong(") : text.index("bool Trade_OpenShort(")]
        short_body = text[text.index("bool Trade_OpenShort(") : text.index("bool Trade_CloseOwn(")]
        assert "if(g_trade_blocked)" in long_body
        assert "if(g_trade_blocked)" in short_body

    def test_only_definitive_invalid_stops_with_proof_reaches_the_new_branch(self) -> None:
        """The MQL5 branch must be the conjunction the Python model asserts:
        one named retcode, zero result deal, and an unchanged own-position count
        against the count recorded immediately before the request."""
        text = _TRADE_KERNEL.read_text(encoding="utf-8")
        body = text[text.index("ENUM_TRADE_BRACKET_RESULT Trade_OpenLongPostFillBracket") :]
        assert body.count("retcode == TRADE_RETCODE_INVALID_STOPS") == 1
        assert body.count("TRADE_BRACKET_REQUEST_REJECTED") == 1
        assert "if(retcode == TRADE_RETCODE_INVALID_STOPS" in body
        assert "trade.ResultDeal() == 0" in body
        assert "const int own_before_request = Ownership_CountOwn(ctx);" in body
        assert "Ownership_CountOwn(ctx) == own_before_request" in body

    def test_the_rejection_branch_notifies_without_blocking_or_retrying(self) -> None:
        text = _TRADE_KERNEL.read_text(encoding="utf-8")
        # Scoped to the bracket wrapper itself: `Trade_OpenLong` below it also
        # calls `trade.Buy(`, and counting across both would say nothing about
        # this function's own single-attempt discipline.
        function_body = text[
            text.index("ENUM_TRADE_BRACKET_RESULT Trade_OpenLongPostFillBracket") :
            text.index("// Checked snapshots keep a ticket")
        ]
        rejection_start = function_body.index("if(retcode == TRADE_RETCODE_INVALID_STOPS")
        fallback_start = function_body.index("retcode != TRADE_RETCODE_DONE", rejection_start)
        assert rejection_start < fallback_start
        rejection_region = function_body[rejection_start:fallback_start]
        assert "TRADE_BRACKET_REQUEST_REJECTED" in rejection_region
        assert "trade_bracket_request_rejected" in rejection_region
        assert "Trade_Block(" not in rejection_region
        assert "trade.Buy(" not in rejection_region
        # One attempt per call: no same-bar retry, and no unlatch path anywhere.
        assert function_body.count("trade.Buy(") == 1
        # The only `g_trade_blocked = false` in the kernel is the global's own
        # initializer; this function only ever reads the latch.
        assert "g_trade_blocked =" not in function_body
        assert text.count("g_trade_blocked = false") == 1
        assert "bool g_trade_blocked = false;" in text

    def test_the_new_member_is_appended_after_every_existing_member(self) -> None:
        """Enum members are ordinal and `(int)result` is what the probe writes
        into its own evidence, so a new member is appended, never inserted."""
        text = _TRADE_KERNEL.read_text(encoding="utf-8")
        enum_start = text.index("enum ENUM_TRADE_BRACKET_RESULT")
        declaration = text[enum_start : text.index("}", enum_start)]
        members = [
            item.strip()
            for item in declaration.split("{", 1)[1].split(",")
            if item.strip()
        ]
        assert members == [
            "TRADE_BRACKET_FINALIZED",
            "TRADE_BRACKET_CLOSED_VERIFIED",
            "TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED",
            "TRADE_BRACKET_REFUSED_BLOCKED",
            "TRADE_BRACKET_REFUSED_INPUT",
            "TRADE_BRACKET_REQUEST_REJECTED",
        ]
