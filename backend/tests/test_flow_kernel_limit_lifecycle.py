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


def test_public_limit_phase_refuses_without_dispatch_or_sealing():
    for name in ("Trade_PlaceOwnLimit", "Trade_ServiceOwnLimits", "Trade_FinalizeOwnLimits"):
        code = body(name)
        assert 'return false;' in code
        for forbidden in ('RtbPending_Open(', 'RtbPending_WriteLimitCompletion(',
                          'BuyLimit(', 'SellLimit(', 'OrderModify('):
            assert forbidden not in code
