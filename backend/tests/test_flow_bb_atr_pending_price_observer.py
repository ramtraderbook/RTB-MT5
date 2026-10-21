"""Structural contracts only: these tests do not execute or compile MQL5."""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "config/research-20261016-xauusd-h1-bb-atr-expiry/strategy.mq5"
SOURCE = ROOT / "config/research-20261017-xauusd-h1-bb-atr-quote-causality/strategy.mq5"
PIN = "36339b1635a5d74b7afc886685376734d847f753081a52bd122d0d024a012589"
BLOCK = re.compile(
    rb"// PENDING_PRICE_OBSERVER BEGIN ([A-Z_]+)\n.*?"
    rb"// PENDING_PRICE_OBSERVER END \1\n", re.S
)


def source():
    return SOURCE.read_text(encoding="utf-8")


def helper():
    blocks = dict((name.decode(), body.decode()) for name, body in re.findall(
        rb"// PENDING_PRICE_OBSERVER BEGIN ([A-Z_]+)\n(.*?)"
        rb"// PENDING_PRICE_OBSERVER END \1\n", SOURCE.read_bytes(), re.S
    ))
    assert "HELPERS" in blocks, "bounded observer helpers are missing"
    return blocks["HELPERS"]


def test_exact_baseline_erasure_and_input_identity():
    baseline = BASE.read_bytes()
    assert hashlib.sha256(baseline).hexdigest() == PIN
    restored = BLOCK.sub(b"", SOURCE.read_bytes())
    assert restored == baseline
    assert re.findall(rb"^input .*", restored, re.M) == re.findall(
        rb"^input .*", baseline, re.M
    )


def test_bounded_helpers_and_saturating_counters():
    text = helper()
    assert "PP_Row pp_rows[66];" in text
    assert "pp_value < 9007199254740991" in text
    assert "pp_saturated = true" in text
    assert "PP_Inc(pp_dropped)" in text
    assert "for(int pp_i = 0; pp_i < 66; pp_i++)" in text
    assert "ArrayResize" not in text


def test_helpers_have_no_sdk_or_trading_writes():
    text = re.sub(r'"(?:[^"\\]|\\.)*"|//[^\n]*', "", helper())
    calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", text))
    allowed = {"if", "for", "StringLen", "StringFormat", "IntegerToString",
               "MathIsValidNumber", "Signal_Log"}
    assert not {call for call in calls if not call.startswith("PP_")} - allowed
    writes = re.findall(r"\b([A-Za-z_]\w*(?:\[[^\]]+\])?(?:\.\w+)?)\s*"
                        r"(?:=(?!=)|\+\+|--|\+=|-=)", text)
    assert writes
    assert all(target.startswith("pp_") for target in writes), writes
    assert "&pp_" in text  # only observer-owned counters/rows passed by reference


def test_summary_is_not_signal_eval_or_first_only():
    text = helper()
    assert '"bbatr_pending_price"' in text
    assert '"bbatr_price_coverage"' in text
    assert "Diagnostic(" not in text and "SIGNAL_EVAL" not in text
    for field in ("intent_id", "max_ask", "min_bid", "max_at", "min_at",
                  "first_cross", "cross_expiry_side", "placement_ask",
                  "boundary_valid", "uncovered", "preterminal_superset",
                  "actual_interval_unknown", "saturated", "outstanding_unknown"):
        assert field in text


def test_no_expiry_cutoff_or_invented_zero_prices():
    text = helper()
    assert "pp_now > pp_row.pp_deadline" not in text
    assert "pp_ask >= pp_row.pp_entry" in text
    assert "pp_bid <= pp_row.pp_entry" in text
    assert "pp_row.pp_count == 0 || pp_ask > pp_row.pp_max_ask" in text
    assert "pp_row.pp_count == 0 || pp_bid < pp_row.pp_min_bid" in text
    assert "pp_boundary_valid" in text and "pp_count > 0" in text


def hooks():
    return {name: body for name, body in re.findall(
        r"// PENDING_PRICE_OBSERVER BEGIN ([A-Z_]+)\n(.*?)"
        r"// PENDING_PRICE_OBSERVER END \1\n", source(), re.S
    ) if name != "HELPERS"}


def test_callback_and_all_prequote_returns_are_covered():
    text = source().split("void OnTick()", 1)[1]
    prefix = text.split("   double tick_size = 0.0;", 1)[0]
    assert "PP_Begin(now, bar);" in prefix
    assert prefix.index("PP_Begin(now, bar);") < prefix.index("MqlDateTime clock;")
    paths = re.findall(r"Diagnostic\(\"([^\"]+)\"\);\n(.*?)return;", prefix, re.S)
    expected = {"clock_or_bar_unavailable", "book_uncertain_not_flat",
                "unexpected_owned_capacity", "owned_snapshot_uncertain",
                "owned_snapshot_changed"}
    for reason in expected:
        anchor = f'Diagnostic("{reason}");'
        tail = prefix.split(anchor, 1)[1].split("return;", 1)[0]
        assert "PP_NoQuote(now, false);" in tail, reason
    assert paths  # source shape was actually inspected
    assert prefix.count("PP_NoQuote(now, false);") == prefix.count("return;") == 5


def test_market_dispatch_short_circuits_uninitialized_quote():
    assert hooks()["QUOTE"].strip() == (
        "if(market_ok)\n      PP_Quote(now, quote.bid, quote.ask);\n"
        "   else\n      PP_NoQuote(now, true);"
    )
    text = source()
    assert text.index("quote.ask >= quote.bid;") < text.index("BEGIN QUOTE")
    assert text.index("BEGIN QUOTE") < text.index('Diagnostic("management_market')
    assert "quote." not in hooks()["QUOTE"].split("else", 1)[1]


def test_deferred_terminals_and_successful_cached_placement_only():
    text = source()
    assert "PP_Status(g_active[i], state);" in hooks()["STATUS"]
    assert text.index("BEGIN STATUS") < text.index("BEGIN QUOTE")
    tick = text.split("void OnTick()", 1)[1]
    assert tick.index("PP_Canceled(g_active[i]);") < tick.index('g_active[i] = "";')
    placement = hooks()["PLACEMENT"]
    assert "if(accepted && state == TRADE_PENDING_LIVE && market_ok)" in placement
    assert "PP_Start(id, direction, entry[side], deadline, now, quote.bid, quote.ask);" in placement
    assert text.index("BEGIN PLACEMENT") > text.rindex("if(!CacheLive(id))")
    text = helper()
    assert "if(pp_cached)" in text and "g_active[pp_i] == pp_id" in text
    quote = text.split("void PP_Quote", 1)[1].split("void PP_End", 1)[0]
    assert re.search(r"if\(StringLen.*?PP_Emit.*?else\s+PP_Sample", quote, re.S)
    gaps = text.split("void PP_NoQuote", 1)[1].split("void PP_Sample", 1)[0]
    assert "PP_Emit" in gaps and "false, 0.0, 0.0" in gaps
    assert "PP_End(reason);" in hooks()["DEINIT"]
    end = text.split("void PP_End", 1)[1]
    assert "outstanding_unknown" in end and "pp_last_now" in end
    assert "TimeCurrent" not in end and "PP_Status" not in end


def test_hook_control_and_sdk_trace_unchanged():
    assert hooks(), "callback wiring missing"
    for body in hooks().values():
        assert not re.search(r"\b(return|break|continue|while)\b|(?<![=!<>])=(?!=)", body)
        calls = re.findall(r"\b([A-Za-z_]\w*)\s*\(", body)
        assert all(call == "if" or call.startswith("PP_") for call in calls)
    # Byte erasure above protects every original guard/assignment/API argument.
    # Additionally compare original lexical calls excluding permitted new helpers.
    def calls(text):
        text = re.sub(r'"(?:[^"\\]|\\.)*"|//[^\n]*', "", text)
        return re.findall(r"\b([A-Za-z_]\w*)\s*\(", text)
    projected = BLOCK.sub(b"", SOURCE.read_bytes()).decode()
    assert calls(projected) == calls(BASE.read_text())


def test_emitted_payload_templates_parse_without_signal_semantic_fields():
    from rtb.flow.diagnostics import extract_signal_evals, parse_diagnostic_log

    text = helper()
    for event, function in (("bbatr_pending_price", "PP_Emit"),
                            ("bbatr_price_coverage", "PP_End")):
        body = text.split("void " + function + "(", 1)[1]
        formats = body.split("StringFormat(", 1)[1].split(",\n", 1)[0]
        payload = "".join(re.findall(r'"([^"\n]*)"', formats))
        payload = re.sub(r"%(?:I64[du]|\.10f|[ds])", "1", payload)
        assert "%" not in payload
        records = parse_diagnostic_log(
            f"RTB|1.15.0|{event}|{payload};end=1", expected_kernel_version="1.15.0"
        )
        assert len(records) == 1 and records[0].event == event
        assert extract_signal_evals(records) == ()
