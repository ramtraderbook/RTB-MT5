"""Identity observation must not depend on a valid protective bracket.

Source checks supplement actual-production MQL execution in the authorized
controller fixture; these checks alone are not native behavior proof.
"""
from pathlib import Path

from tests.test_flow_kernel_checked_market_native import _definition

_KERNEL = Path(__file__).resolve().parents[1] / "mql5/kernel/TradeManagement.mqh"


def test_checked_identity_is_read_only_bracket_independent_and_fail_closed():
    source = _KERNEL.read_text(encoding="utf-8")
    by_ticket = _definition(source, "Trade_ReadOwnIdentityByTicket")
    at = _definition(source, "Trade_ReadOwnIdentityAt")
    identity = by_ticket + at
    assert "POSITION_SL" not in identity and "POSITION_TP" not in identity
    assert "ZeroMemory(value)" in by_ticket and "ZeroMemory(value)" in at
    for guard in ("ticket == 0", 'ctx.symbol == ""', "ctx.magic <= 0",
                  "magic != ctx.magic", "symbol != ctx.symbol",
                  "POSITION_IDENTIFIER", "POSITION_TYPE", "POSITION_VOLUME",
                  "POSITION_PRICE_OPEN", "MathIsValidNumber", "pass < 2"):
        assert guard in by_ticket
    assert "owned_index < 0" in at and "total > 4096" in at
    assert "Trade_ReadOwnIdentityByTicket(ctx, ticket, value)" in at
    assert "Trade_IsBlocked" not in identity and "g_trade_blocked" not in identity
    assert "PositionClose(" not in identity and "CTrade" not in identity
    # Existing stop readers still require protection; identity does not weaken them.
    stop = _definition(source, "Trade_ReadOwnStopByTicket")
    assert "observed.sl <= 0.0" in stop and "observed.tp < 0.0" in stop
