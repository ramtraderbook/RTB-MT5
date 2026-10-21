"""Evaluate only whitelisted production predicates; not MQL/native runtime proof."""
import re

import pytest

from tests.test_flow_kernel_pending_execution import KERNEL, Facts, classify
from tests.test_flow_kernel_pending_observation import erase


def history_status(state, remaining, executed):
    source = erase(KERNEL.read_text())
    block = source[source.index("if(state == ORDER_STATE_FILLED &&"):]
    expressions = re.search(
        r"if\((executed != 0\.0) \|\| (.*?)\) return TRADE_PENDING_UNKNOWN;", block
    )
    assert expressions
    residual = expressions[2]
    assert residual in {"remaining != request.volume",
                         "remaining != 0.0 && remaining != request.volume"}
    # No arbitrary source evaluation: this closed grammar maps each production term.
    values = {"remaining != 0.0": remaining != 0.0,
              "remaining != request.volume": remaining != .05}
    refused = all(values[term] for term in residual.split(" && "))
    if state == "FILLED" and remaining == 0 and executed == .05:
        return "FILLED"
    if executed != 0 or refused:
        return "UNKNOWN"
    return state if state in {"CANCELED", "EXPIRED"} else "UNKNOWN"


@pytest.mark.parametrize("state", ["EXPIRED", "CANCELED"])
@pytest.mark.parametrize("remaining", [0.0, .05])
def test_unfilled_terminal_archived_residual(state, remaining):
    assert history_status(state, remaining, 0) == state


@pytest.mark.parametrize("state", ["EXPIRED", "CANCELED"])
@pytest.mark.parametrize("remaining,executed", [
    (.025, 0), (0, .025), (.05, .025), (0, .05),
    (-.01, 0), (float("nan"), 0), (float("inf"), 0),
])
def test_partial_or_invalid_quantities_refuse(state, remaining, executed):
    assert history_status(state, remaining, executed) == "UNKNOWN"


@pytest.mark.parametrize("state", ["UNKNOWN", "PLACED", "PARTIAL", "FILLED"])
@pytest.mark.parametrize("remaining", [0, .05])
def test_zero_execution_never_promotes_other_states(state, remaining):
    assert history_status(state, remaining, 0) == "UNKNOWN"


def test_full_fill_and_live_contract_unchanged():
    assert history_status("FILLED", 0, .05) == "FILLED"
    assert classify(Facts(), Facts(remaining=0), live=True) == "UNKNOWN"


def test_production_mandatory_proof_order_and_checked_quantity():
    raw = KERNEL.read_text()
    assert ('"history_remaining", StringFormat("%.17g", remaining), '
            'StringFormat("0|%.17g", request.volume)') in raw
    source = erase(raw)
    start = source.index("if(!RtbPending_Order(ctx, request, ticket, row.setup, true")
    block = source[start:source.index("ENUM_TRADE_PENDING_STATUS RtbPending_Reconcile")]
    assert block.index("RtbPending_Order(") < block.index("RtbPending_Deals(")
    assert block.index("RtbPending_Deals(") < block.index("if(OrderSelect(ticket))")
    assert block.index("if(OrderSelect(ticket))") < block.index("ORDER_STATE_FILLED")
    assert block.index("executed != 0.0") < block.index("ORDER_STATE_CANCELED")
    assert "return ok && MathIsValidNumber(value);" in source
    for guard in ("remaining < 0.0", "remaining > initial", "initial != request.volume",
                  "done < stamp", "done <= 0", "(ulong)done / 1000 > (ulong)now"):
        assert guard in source
