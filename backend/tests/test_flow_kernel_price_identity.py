"""Closed arithmetic interpreter for extracted MQL helpers; not native execution."""
import ast
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

import pytest

KERNEL = Path(__file__).resolve().parents[1] / "mql5/kernel/TradeManagement.mqh"
FUNCTIONS = {
    "MathIsValidNumber": math.isfinite, "MathAbs": abs, "MathMax": max,
    "MathRound": lambda x: float(math.floor(x + 0.5)),
}


def body(name):
    source = KERNEL.read_text()
    match = re.search(r"(?:double|bool) " + name + r"\([^{}]*\)\s*\{([^{}]*)\}", source)
    assert match, f"missing closed production helper {name}"
    return re.sub(r"//[^\n]*", "", match[1])


def expression(text, values):
    text = text.replace("&&", " and ").replace("||", " or ")
    text = re.sub(r"!(?!=)", " not ", text).strip()
    if "?" in text:
        condition, branches = text.split("?", 1)
        yes, no = branches.split(":", 1)
        return expression(yes if expression(condition, values) else no, values)
    node = ast.parse(" ".join(text.split()), mode="eval").body

    def visit(n):
        if isinstance(n, ast.Constant) and type(n.value) in (float, int, bool):
            return n.value
        if isinstance(n, ast.Name):
            return values[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not visit(n.operand)
        if isinstance(n, ast.BoolOp):
            if isinstance(n.op, ast.And):
                return all(visit(v) for v in n.values)
            if isinstance(n.op, ast.Or):
                return any(visit(v) for v in n.values)
        if isinstance(n, ast.BinOp):
            a, b = visit(n.left), visit(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                return a / b
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            a, b = visit(n.left), visit(n.comparators[0])
            op = n.ops[0]
            for kind, result in ((ast.Lt, a < b), (ast.LtE, a <= b),
                                 (ast.Gt, a > b), (ast.GtE, a >= b),
                                 (ast.Eq, a == b), (ast.NotEq, a != b)):
                if isinstance(op, kind):
                    return result
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            name = n.func.id
            args = [visit(a) for a in n.args]
            if name in FUNCTIONS:
                return FUNCTIONS[name](*args)
            if name == "RtbPending_PriceCell":
                return cell(*args)
            if name == "RtbPending_SamePrice":
                return same(*args)
        raise AssertionError(f"unsupported production expression: {ast.dump(n)}")

    return visit(node)


def execute(name, **values):
    values.update(DBL_MIN=sys.float_info.min, DBL_EPSILON=sys.float_info.epsilon,
                  true=True, false=False)
    for statement in body(name).split(";"):
        statement = statement.strip()
        if not statement:
            continue
        conditional = re.fullmatch(r"if\((.*)\)\s*return (.*)", statement, re.S)
        if conditional:
            if expression(conditional[1], values):
                return expression(conditional[2], values)
            continue
        declaration = re.fullmatch(r"double (\w+) = (.*)", statement, re.S)
        if declaration:
            values[declaration[1]] = expression(declaration[2], values)
            continue
        assert statement.startswith("return "), statement
        return expression(statement[7:], values)
    raise AssertionError("helper has no return")


def cell(price, tick):
    return execute("RtbPending_PriceCell", price=price, tick=tick)


def same(observed, requested, tick):
    return execute("RtbPending_SamePrice", observed=observed, requested=requested, tick=tick)


def test_recorded_binary64_pair():
    assert same(1776.8699999999999, 1776.8700000000001, .01)


@pytest.mark.parametrize("tick", [.001, .01, .05, .1, .25])
def test_exact_oracle_and_neighbor_matrix(tick):
    accepted = 0
    for n in [1, 2, 19, 177687, 1000000]:
        price = n * tick
        for value in [price, math.nextafter(price, 0), math.nextafter(price, math.inf)]:
            index = cell(value, tick)
            assert index == n
            exact = Fraction(value) / Fraction(tick)
            assert abs(exact - int(index)) < Fraction("1e-7")
            assert same(value, price, tick) and same(price, value, tick)
            assert not same(value, (n + 1) * tick, tick)
            accepted += 1
        for offset in [.5, .01, 2e-7]:
            assert cell((n + offset) * tick, tick) == 0
    assert accepted == 15


@pytest.mark.parametrize("price,tick", [
    (0, .01), (-1, .01), (math.nan, .01), (math.inf, .01),
    (1, 0), (1, -1), (1, math.nan), (1, math.inf),
    (sys.float_info.min / 2, .01), (1, sys.float_info.min / 2),
    (sys.float_info.max, sys.float_info.min), (sys.float_info.min, sys.float_info.max),
    (45035996273703.703125, .01),
    *[(float(2**power) * .01, .01) for power in [50, 51, 52, 53]],
    (.01, .05), (1 + 1e-7, 1),
])
def test_unsupported_or_off_grid(price, tick):
    assert cell(price, tick) == 0
    assert not same(price, price, tick)


def test_zero_tp_is_not_positive_price_identity():
    assert not same(0, 0, .01)
    source = KERNEL.read_text()
    assert "request.tp == 0.0 ? tp != 0.0 : !RtbPending_SamePrice(tp, request.tp, tick)" in source


def test_checked_metadata_and_shared_preflight_contract():
    source = KERNEL.read_text()
    order = source.split("bool RtbPending_Order(")[1].split("bool RtbPending_Deals(")[0]
    assert order.count("SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick)") == 1
    assert "!MathIsValidNumber(tick) || tick < DBL_MIN" in order
    assert '"trade_tick_metadata"' in order
    assert "SYMBOL_POINT" not in order
    for field in ["entry", "sl", "tp"]:
        assert f"RtbPending_SamePrice({field}, request.{field}, tick)" in order
    preflight = source.split("bool RtbPending_ValidRequest(")[1].split("double direction")[0]
    for field in ["entry", "sl", "tp"]:
        assert f"RtbPending_PriceCell(request.{field}, tick) == 0.0" in preflight
    assert "stoplimit != 0.0" in order


def test_extracted_metadata_failure_condition():
    source = KERNEL.read_text().split("bool RtbPending_Order(")[1]
    condition, failure = re.search(
        r"if\((!SymbolInfoDouble.*?)\)\s*\{(.*?)\}", source, re.S
    ).groups()
    assert 'RtbPending_Failed(true, ctx, ticket, history, "trade_tick_metadata");' in failure
    assert "return false;" in failure
    query = "SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick)"
    condition = condition.replace(query, "metadata_ok")
    for ok in [True, False]:
        for tick in [.01, 0, -1, math.nan, math.inf, sys.float_info.min / 2]:
            failed = expression(condition, dict(metadata_ok=ok, tick=tick,
                                                DBL_MIN=sys.float_info.min))
            assert failed == (not ok or not math.isfinite(tick) or tick < sys.float_info.min)


def test_extracted_broker_predicates_and_tp_sentinel():
    source = KERNEL.read_text().split("bool RtbPending_Order(")[1]
    for field in ["entry", "sl", "tp"]:
        predicate = re.search(
            r'RtbPending_Failed\(\(((?:request.tp == 0.0 \? tp != 0.0 : )?'
            r'!RtbPending_SamePrice\(' + field + r', request\.' + field
            + r', tick\).*?)\), ctx', source
        )[1].replace(f"request.{field}", "requested")
        for observed, requested, expected_failure in [
            (1776.8699999999999, 1776.8700000000001, False),
            (1776.8700000000001, 1776.8699999999999, False),
            (1776.88, 1776.87, True), (0, 0, field != "tp"),
            (sys.float_info.min, 0, True), (math.nan, 0, True),
        ]:
            # The checked getter precedes this comparison; no default output is evidence.
            result = expression(predicate, {field: observed, "requested": requested, "tick": .01})
            assert result == expected_failure


def test_exact_oracle_precision_boundary_sweep():
    accepted = 0
    for tick in [.001, .01, .05, .1, .25]:
        for n in [1, 177687, 2**26, 2**27, 225179980, 225179982, 2**28]:
            for offset in [0, 2e-8, 8e-8, 1e-7, .5]:
                price = (n + offset) * tick
                index = cell(price, tick)
                if index:
                    accepted += 1
                    assert index == n
                    assert abs(Fraction(price) / Fraction(tick) - n) < Fraction("1e-7")
    assert accepted > 0
    # Exactly computed certificate budget reaches the threshold: strict refusal.
    threshold = 1e-7 / (2 * sys.float_info.epsilon)
    n = math.ceil(threshold)
    assert cell(float(n), 1.0) == 0
