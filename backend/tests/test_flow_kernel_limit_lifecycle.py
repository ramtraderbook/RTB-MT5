"""Offline contracts for the fail-closed LIMIT arming journal phase.

These source checks are not native compilation or broker execution evidence.
"""
from tests.test_flow_kernel_pending_execution import KERNEL as _KERNEL
from tests.test_flow_kernel_pending_execution import body


def test_limit_arm_preserves_return_at_the_final_sdk_modify_boundary():
    code = body("RtbPending_ArmLimit")
    assert "RtbPending_LimitModify trade;" in code
    assert "trade.RequestTypeFilling() != ORDER_FILLING_RETURN" in code
    source = _KERNEL.read_text(encoding="utf-8")
    adapter = source.split("class RtbPending_LimitModify", 1)[1].split("\n  };", 1)[0]
    assert "request.action != TRADE_ACTION_MODIFY" in adapter
    assert "request.order != expected_ticket" in adapter
    assert "ZeroMemory(effective);" in adapter and "effective = request" not in adapter
    for field in ("type", "deviation", "comment"):
        assert f"request.{field} " not in adapter
        assert f"effective.{field} =" not in adapter
    assert adapter.count("CTrade::OrderSend(") == 1
    assert adapter.index("effective.type_filling = ORDER_FILLING_RETURN") < adapter.index(
        "CTrade::OrderSend(effective, result)",
    )


def test_limit_cash_risk_uses_loss_tick_value_without_changing_stop_sizing():
    admission = body("RtbPending_ValidRequest")
    limit, stop = admission.split("if(request.limit)", 1)[1].split("else", 1)
    assert "SYMBOL_TRADE_TICK_VALUE_LOSS" in limit
    assert "RtbPending_PriceCell(request.entry, tick)" in limit
    assert "RtbPending_PriceCell(request.sl, tick)" in limit
    assert "request.volume * unit_risk" in limit
    assert "projected > request.cash_risk" in limit
    assert "Risk_LotForCashRisk(ctx, request.cash_risk, protection / point)" in stop


def test_limit_history_refuses_deals_after_its_terminal_timestamp():
    history = body("RtbPending_LimitHistory")
    assert "setup, executed, (ulong)done" in history
    deals = body("RtbPending_Deals")
    assert "RtbPending_LimitTerminalStamp((ulong)stamp, terminal_msc)" in deals
    assert "stamp <= terminal_msc" in body("RtbPending_LimitTerminalStamp")


def test_arming_records_bind_deadline_to_live_limit_ticket_without_rewriting_spec():
    code = body("RtbPending_Apply")
    assert 'kind == "ARM_RESERVE" || kind == "ARM_ACK"' in code
    assert 'RtbPending_rows[index].deadline = deadline' in code
    assert 'RtbPending_rows[index].spec != ordinary_spec' in code
    assert 'prior != "LIVE"' in code
    assert 'prior != "ARM_RESERVE"' in code
    assert 'ticket != RtbPending_rows[index].ticket' in code
    assert '!limit || deadline == 0' in code
    assert 'RtbPending_rows[index].setup == 0' in code


def test_unacknowledged_arming_blocks_entries_and_completion():
    code = body("RtbPending_Apply")
    assert 'kind == "ARM_RESERVE"' in code
    assert 'RtbPending_unsettled++' in code
    assert 'RtbPending_unsettled--' in code
    assert 'prior == "ARM_RESERVE"' in code
    seal = body("RtbPending_WriteLimitCompletion")
    assert 'RtbPending_unsettled != 0' in seal
    assert 'RtbPending_active_count != 0' in seal


def test_finalizer_authenticates_before_publishing_seal():
    code = body("Trade_FinalizeOwnLimits")
    assert code.index('RtbPending_TesterLimitAllowed()') < code.index('RtbPending_Open(')
    assert 'RtbPending_service_ready' in code
    assert 'RtbPending_LimitHistory(' in code
    assert code.index('RtbPending_LimitHistory(') < code.index('RtbPending_WriteLimitCompletion(')
    assert 'RtbPending_active_count' in code and 'RtbPending_unsettled' in code
    assert 'g_trade_blocked' in code


def test_server_cancel_settles_only_as_a_proven_unexecuted_no_fill():
    """Native 2026-11-29: the tester cancelled an activated 2.17-lot SELL LIMIT with
    "not enough money" (state CANCELED, executed 0, full remaining)."""
    code = body('RtbPending_LimitHistory')
    rule = ('if(state == ORDER_STATE_CANCELED && executed == 0.0 && '
            'RtbPending_SameVolume(remaining, request.volume))')
    assert rule in code
    assert code.index('RtbPending_Deals(') < code.index(rule)
    assert code.index('OrderSelect(ticket)') < code.index(rule)
    service = body('Trade_ServiceOwnLimits')
    assert '(status == TRADE_PENDING_CANCELED ? "CANCELED" : "")' in service
    finalizer = body('Trade_FinalizeOwnLimits')
    assert '(row.state == "CANCELED" && status == TRADE_PENDING_CANCELED)' in finalizer


def test_late_limit_cancel_reauthenticates_before_the_completion_seal():
    code = body("Trade_FinalizeOwnLimits")
    own_book = code.index("own_pending != 0")
    single = code.index("RtbPending_active_count != 1")
    proof = code.index(
        'last.state != "LIVE" || RtbPending_LimitHistory(ctx, last) != TRADE_PENDING_CANCELED'
    )
    append = code.index('RtbPending_Append("CANCELED", last.id, last.spec, last.ticket)')
    counters = code.index("RtbPending_active_count != 0 || RtbPending_unsettled != 0", append)
    recheck = code.index("RtbPending_LimitHistory(ctx, row)", counters)
    seal = code.index("RtbPending_WriteLimitCompletion(ctx)")
    assert own_book < single < proof < append < counters < recheck < seal
    assert code.count("RtbPending_Append(") == 1


def test_terminal_proof_requires_expiry_or_full_timely_fills():
    code = body('RtbPending_LimitHistory')
    for token in ('ORDER_STATE_EXPIRED', 'ORDER_STATE_FILLED', 'ORDER_TIME_DONE_MSC',
                  'row.deadline', 'RtbPending_Deals(', 'request.volume', 'OrderSelect('):
        assert token in code
    assert 'RtbPending_LimitDealTime(' in body('RtbPending_Deals')
    clock = body('RtbPending_LimitDealTime')
    for token in ('iBarShift(', 'iTime(', 'SERIES_SYNCHRONIZED', 'deadline', 'stamp'):
        assert token in clock
    assert 'stamp >= deadline * 1000' in clock


def test_service_reconciles_history_before_current_bar_and_requires_context():
    code = body('Trade_ServiceOwnLimits')
    assert code.index('RtbPending_LimitContext(') < code.index('RtbPending_service_ready = true')
    assert code.index('RtbPending_LimitHistory(') < code.index('RtbPending_LimitBar(')
    assert 'RtbPending_Append(' in code
    assert 'RtbPending_LimitContext(' in body('Trade_PlaceOwnLimit')
    arm = body('RtbPending_ArmLimit')
    before_dispatch = arm[:arm.index('trade.OrderModify(')]
    assert before_dispatch.rindex('TimeCurrent()') > before_dispatch.rindex('RtbPending_LimitLive(')


def test_limit_bar_clock_uses_synchronized_exact_chart_bars():
    code = body('RtbPending_LimitBar')
    for token in ('SERIES_SYNCHRONIZED', '_Symbol', '_Period', 'iBarShift(',
                  'iTime(', 'PeriodSeconds(', 'setup / 1000', 'shift + 1'):
        assert token in code
    assert 'shift > 3' in code
    assert 'now >= end' in code
    assert 'PERIOD_D1' not in code


def test_arm_is_reserved_once_before_modify_and_ack_only_after_proof():
    code = body('RtbPending_ArmLimit')
    assert code.index('RtbPending_LimitLive(') < code.index('"ARM_RESERVE"')
    assert code.index('"ARM_RESERVE"') < code.index('trade.OrderModify(')
    assert code.count('trade.OrderModify(') == 1
    readback = code.rindex('RtbPending_LimitLive(')
    assert code.index('trade.OrderModify(') < readback < code.index('"ARM_ACK"')
    for token in ('ORDER_TIME_SPECIFIED', 'TRADE_RETCODE_DONE', 'Trade_Block('):
        assert token in code
    assert 'deadline > 32535215999' in body('RtbPending_Apply')
    assert 'deadline <= RtbPending_rows[index].setup / 1000' in body('RtbPending_Apply')


def test_service_refuses_unproven_terminal_and_overdue_without_retry():
    code = body('Trade_ServiceOwnLimits')
    assert code.index('RtbPending_TesterLimitAllowed()') < code.index('RtbPending_Open(')
    assert 'RtbPending_LimitBar(' in code and 'RtbPending_ArmLimit(' in code
    assert 'row.state != "LIVE"' in code and 'row.deadline' in code
    assert 'RtbPending_LimitLive(' in code
    assert 'TimeCurrent()' in code and 'Trade_Block(' in code
    assert 'RtbPending_WriteLimitCompletion(' not in code


def test_limit_placement_is_gated_before_journal_and_reserves_before_dispatch():
    code = body("Trade_PlaceOwnLimit")
    assert 'RtbPending_service_ready' in body("RtbPending_LimitServiceReady")
    assert code.index('RtbPending_TesterLimitAllowed()') < code.index('RtbPending_Open(')
    assert code.index('RtbPending_LimitServiceReady()') < code.index('RtbPending_Open(')
    assert code.index('RtbPending_Reserve(') < code.index('trade.BuyLimit(')
    assert code.count('trade.BuyLimit(') == code.count('trade.SellLimit(') == 1
    assert 'ORDER_TIME_GTC' in code and 'request.expiry = 0' in code
    assert code.index('RtbPending_LimitLive(') < code.index('"BIND"')
    assert code.index('"BIND"') < code.index('"LIVE"')
    assert '"UNCERTAIN"' in code and 'Trade_Block(' in code
    assert 'trade.ResultDeal() == 0' in code and 'trade.ResultOrder()' in code
    assert 'RtbPending_LimitResultVolume(trade.ResultVolume(), volume)' in code
    volume = body('RtbPending_LimitResultVolume')
    assert 'observed == 0.0 || observed == requested' in volume


def test_limit_request_checks_permissions_geometry_and_shared_risk():
    code = body('RtbPending_ValidRequest')
    for token in ('SYMBOL_ORDER_LIMIT', 'SYMBOL_EXPIRATION_GTC',
                  'SYMBOL_EXPIRATION_SPECIFIED', 'request.limit',
                  'Risk_LotForCashRisk(', 'RtbPending_Book(', 'freeze_distance'):
        assert token in code
    assert 'request.limit ? -direction : direction' in code


def test_limit_live_readback_is_typed_gtc_and_refuses_executions():
    code = body('RtbPending_LimitLive')
    assert 'RtbPending_Order(' in code and 'RtbPending_Deals(' in code
    assert 'executed != 0.0' in code
    assert code.count('RtbPending_Order(') == 2
    order = body('RtbPending_Order')
    for token in ('ORDER_TYPE_BUY_LIMIT', 'ORDER_TYPE_SELL_LIMIT', 'ORDER_TIME_GTC'):
        assert token in order


def test_pending_volume_readback_tolerates_the_broker_fixed_point_round_trip():
    """A live 1.61 lot reads back as 1.6099999999999999 against a requested
    1.6100000000000001 (native mission log 2026-11-28); exact equality blocked
    pending service authority and therefore the completion seal."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "mql5/kernel/TradeManagement.mqh").read_text(
        encoding="utf-8")
    # Only the authenticated tester LIMIT may use tolerance against a requested lot.
    stop = body("RtbPending_Observe")
    assert "RtbPending_SameVolume(" not in stop
    assert "remaining != request.volume" in stop and "executed == request.volume" in stop
    assert "remaining == volume" in body("Trade_PlaceOwnStop")
    assert "current != initial" in body("RtbPending_Book")
    assert ("request.limit ? !RtbPending_SameVolume(initial, request.volume) : "
            "initial != request.volume") in body("RtbPending_Order")
    exact = re.compile(
        r"\b(?:initial|remaining|executed|current)\s*(?:==|!=)\s*(?:request\.volume|initial|volume)\b")
    for function in ("RtbPending_LimitLive", "RtbPending_LimitHistory", "Trade_PlaceOwnLimit"):
        assert not exact.findall(body(function)), function
    # Kernel bytes are pinned by every minted version's manifest, so the bound
    # stays absolute: 1e-8 lots absorbs the fixed-point round trip and is far
    # below the 0.01 EURUSD step. Symbols with steps near 1e-8 are out of scope.
    assert "MathAbs(observed - requested) <= 1e-8" in source

    def same(observed, requested):  # mirror of RtbPending_SameVolume
        return abs(observed - requested) <= 1e-8

    assert same(1.6099999999999999, 1.6100000000000001)
    assert not same(0.01, 0.02) and not same(2.17, 2.16) and not same(0.001, 0.002)
    assert "RtbPending_SameVolume(remaining, volume)" in body("Trade_PlaceOwnLimit")
    assert "RtbPending_SameVolume(executed, request.volume)" in body("RtbPending_LimitHistory")
