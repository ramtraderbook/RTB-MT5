"""Offline contracts for the fail-closed LIMIT arming journal phase.

These source checks are not native compilation or broker execution evidence.
"""
from tests.test_flow_kernel_pending_execution import body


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


def test_limit_service_and_finalizer_remain_fail_closed():
    for name in ("Trade_ServiceOwnLimits", "Trade_FinalizeOwnLimits"):
        code = body(name)
        assert 'return false;' in code
        for forbidden in ('RtbPending_Open(', 'RtbPending_WriteLimitCompletion(',
                          'BuyLimit(', 'SellLimit(', 'OrderModify('):
            assert forbidden not in code


def test_limit_placement_is_gated_before_journal_and_reserves_before_dispatch():
    code = body("Trade_PlaceOwnLimit")
    assert body("RtbPending_LimitServiceReady").strip() == 'return false;'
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
