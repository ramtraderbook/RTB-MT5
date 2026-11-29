"""Observational source contracts, not native MQL execution evidence."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KERNEL = ROOT / "backend/mql5/kernel/TradeManagement.mqh"
EA = ROOT / "config/research-20261016-xauusd-h1-bb-atr-expiry/strategy.mq5"
BASE_KERNEL = "f326a502c43e8ee91d050ee571b24088e0422bb2dc93689f06067eddec7ff78e"
BASE_EA = "c6f8b0cb1cb9b97528d3c775d075a3856678cb734db67920c70e49e981d91afe"


def erase(source):
    source = re.sub(r"// OBSERVER BEGIN\r?\n.*?// OBSERVER END\r?\n", "", source, flags=re.S)
    # Each annotation keeps its original predicate verbatim as the first argument.
    pattern = r'RtbPending_Failed\(\((.*?)\), ctx, .*? /\*OBS\*/\)'
    source = re.sub(pattern, lambda m: m[1], source)
    # The original final enumeration query is captured once before formatting.
    return source.replace("return !!(total == observed_total);",
                          "return total == HistoryDealsTotal();")


def erase_tick_observer(source):
    return re.sub(r"[ ]*// TICK METADATA OBSERVER BEGIN\r?\n.*?"
                  r"[ ]*// TICK METADATA OBSERVER END\r?\n", "", source, flags=re.S)


def legacy_kernel_projection(source):
    """Exclude only independently tested additive entry/identity reader APIs.

    Observer erasure/query comparisons still run against the COMPLETE kernel;
    historical byte/hash assertions retain their original legacy authority.
    """
    source, count = re.subn(
        r"// BEGIN CHECKED OWN IDENTITY\r?\n.*?// END CHECKED OWN IDENTITY"
        r"\r?\n\r?\n", "", source, flags=re.S,
    )
    assert count == 1
    source, count = re.subn(
        r"// BEGIN CHECKED MARKET ENTRY\r?\n.*?// END CHECKED MARKET ENTRY"
        r"\r?\n\r?\n//\+[-]+\+\r?\n", "", source, flags=re.S,
    )
    assert count == 1
    source, count = re.subn(
        r"^//\|  Trade_OpenLongChecked, Trade_OpenShortChecked,[ ]*\|\r?\n",
        "", source, flags=re.M,
    )
    assert count == 1
    return source


def test_tick_observer_erasure_and_query_sequence():
    source = KERNEL.read_bytes().decode()
    restored = inverse_volume_fix(erase_tick_observer(source))
    assert digest(legacy_kernel_projection(restored)) == (
        "ee82f13a48b183ee38b3f518cd022e4fb8d718778bcacb7135357131af2dc849"
    )
    assert '"pending_tick_metadata"' in source
    queries = (r"\b(?:SymbolInfo\w+|History\w+|Order\w+|TimeCurrent|GetLastError|"
               r"ResetLastError)\s*\([^;\n]*?\)")
    assert re.findall(queries, source) == re.findall(queries, restored)


def test_tick_metadata_is_first_only_checked_actual_value():
    source = KERNEL.read_text()
    blocks = re.findall(r"// TICK METADATA OBSERVER BEGIN\n(.*?)"
                        r"[ ]*// TICK METADATA OBSERVER END", source, re.S)
    assert len(blocks) == 2
    assert blocks[0].strip() == "bool g_pending_tick_metadata_seen = false;"
    logger = blocks[1]
    assert "if(ctx.diagnostic && !g_pending_tick_metadata_seen)" in logger
    assert "g_pending_tick_metadata_seen = true;" in logger
    assert "first_only=1;symbol=%s;trade_tick_size=%.17g;ticket=%I64u;history=%d" in logger
    assert "ctx.symbol, tick, ticket, history ? 1 : 0" in logger
    assert set(re.findall(r"\b(\w+)\s*\(", logger)) == {"if", "Signal_Log", "StringFormat"}
    order = source.split("bool RtbPending_Order(", 1)[1]
    assert order.index("tick < DBL_MIN") < order.index(logger) < order.index("string symbol;")
    assert "return false;" in order[:order.index(logger)]


VOLUME_FIX = (
    ("remaining != 0.0 && !RtbPending_SameVolume(remaining, request.volume)",
     "remaining != 0.0 && remaining != request.volume", 1),
    ("(!RtbPending_SameVolume(initial, request.volume))", "(initial != request.volume)", 1),
    ("!RtbPending_SameVolume(remaining, request.volume)", "remaining != request.volume", 3),
    ("RtbPending_SameVolume(remaining, request.volume)", "remaining == request.volume", 2),
    ("RtbPending_SameVolume(executed, request.volume)", "executed == request.volume", 2),
    ("current <= 0.0 || !RtbPending_SameVolume(current, initial)",
     "current <= 0.0 || current != initial", 1),
    ("state == ORDER_STATE_PLACED && RtbPending_SameVolume(remaining, volume)",
     "state == ORDER_STATE_PLACED && remaining == volume", 2),
)


def inverse_volume_fix(source):
    """Named volume-identity deltas only (2026-11-28 native 1.61-lot readback)."""
    helper = re.search(r"// VOLUME IDENTITY BEGIN\r?\n.*?// VOLUME IDENTITY END\r?\n\r?\n",
                       source, re.S)
    assert helper
    source = source.replace(helper[0], "", 1)
    for new, old, count in VOLUME_FIX:
        assert source.count(new) == count, new
        source = source.replace(new, old)
    assert "RtbPending_SameVolume" not in source
    return source


def inverse_price_fix(source):
    """Named PI1 deltas only; retain original byte/hash authority."""
    newline = "\r\n" if "\r\n" in source else "\n"
    helper = re.search(r"// PRICE IDENTITY BEGIN\r?\n.*?// PRICE IDENTITY END\r?\n",
                       source, re.S)
    assert helper
    replacements = [(helper[0], "")]
    metadata = (
        "   // Checked runtime metadata, never point/digits or a cached default.\n"
        "   double tick = 0.0;\n"
        "   if(!SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick)\n"
        "      || !MathIsValidNumber(tick) || tick < DBL_MIN)\n"
        "     {\n"
        '      RtbPending_Failed(true, ctx, ticket, history, "trade_tick_metadata");\n'
        "      return false;\n"
        "     }\n"
    ).replace("\n", newline)
    replacements.append((metadata, ""))
    for field in ("entry", "sl", "tp"):
        predicate = f"!RtbPending_SamePrice({field}, request.{field}, tick)"
        if field == "tp":
            predicate = "request.tp == 0.0 ? tp != 0.0 : " + predicate
        replacements.append((f"({predicate})", f"({field} != request.{field})"))
        replacements.append((f'StringFormat("price=%.17g,tick=%.17g", {field}, tick)',
                             f'StringFormat("%.17g", {field})'))
        replacements.append((f"RtbPending_PriceCell(request.{field}, tick) == 0.0",
                             f"!Trade_StopOnTickGrid(request.{field}, tick)"))
    for approved, original in replacements:
        assert source.count(approved) == 1, approved
        source = source.replace(approved, original, 1)
    return source


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_kernel_erasure_restores_every_original_byte_and_short_circuit():
    source = KERNEL.read_bytes().decode()
    assert "RtbPending_Failed" in source
    source = erase_tick_observer(source)
    baseline = inverse_price_fix(inverse_volume_fix(source))
    assert digest(legacy_kernel_projection(baseline)) == (
        "9883a1c9c70616aab3580e9bc9d57eada13b69d2c582db1394676e586521dd21"
    )
    restored = erase(baseline)
    correction = "remaining != 0.0 && remaining != request.volume"
    assert restored.count(correction) == 1
    comment = ("   // Archived residual may be zero; only checked unfilled terminal "
               "states below settle.\r\n")
    assert restored.count(comment) == 1
    original = restored.replace(correction, "remaining != request.volume", 1)
    original = original.replace(comment, "", 1)
    assert digest(legacy_kernel_projection(original)) == BASE_KERNEL
    calls = r"\b(?:History\w+|Order\w+|TimeCurrent|GetLastError|ResetLastError)\s*\([^;\n]*?\)"
    assert re.findall(calls, source) == re.findall(calls, restored)
    queries = r"\bSymbolInfoDouble\([^;\n]*?\)"
    observed = re.findall(queries, source)
    approved = "SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick)"
    order_prefix = source.split("bool RtbPending_Order(")[0]
    position = len(re.findall(queries, order_prefix))
    assert observed[position] == approved
    assert observed[:position] + observed[position + 1:] == re.findall(queries, baseline)


def test_failure_observer_never_queries_native_state_or_changes_decisions():
    source = KERNEL.read_text()
    helpers = re.findall(r"// OBSERVER BEGIN\n(.*?)// OBSERVER END", source, re.S)
    helper = next(block for block in helpers if "bool RtbPending_Failed(" in block)
    assert "return failed;" in helper
    assert "if(failed && ctx.diagnostic" in helper
    assert "g_observation_count < 128" in helper
    for field in ("ticket=", "history=", "predicate=", "observed=", "expected="):
        assert field in helper
    native_call = r"\b(?:TimeCurrent|GetLastError|ResetLastError|History\w+|Order\w+)\s*\("
    assert not re.search(native_call, helper)
    assert 'RtbPending_Append("UNCERTAIN", row.id, row.spec, row.ticket);' in source
    assert 'Trade_Block(ctx, "reason=pending_identity_uncertain");' in source


def test_critical_history_and_volume_predicates_have_individual_annotations():
    source = KERNEL.read_text()
    for predicate in ("filling != ORDER_FILLING_RETURN", "done < stamp", "done <= 0",
                      "(ulong)done / 1000 > (ulong)now", "executed != 0.0",
                      "!RtbPending_SameVolume(remaining, request.volume)",
                      "executed > request.volume",
                      "remaining != 0.0 && !RtbPending_SameVolume(remaining, request.volume)",
                      "!RtbPending_SameVolume(initial, request.volume)"):
        assert f"RtbPending_Failed(({predicate}), ctx," in source
    assert '"getter:ORDER_TYPE_FILLING"' in source
    assert '"getter:ORDER_TIME_DONE_MSC"' in source
    assert '"unavailable"' in source
    assert 'cause = g_pending_double_read_ok ? "nonfinite" : "getter_failure";' in source
    assert 'if(ok) g_pending_double_observed = StringFormat("%.17g", value);' in source


def test_ea_first_only_observation_restores_canonical_source():
    assert EA.exists(), "new isolated observational source must exist"
    source = EA.read_bytes().decode()
    assert "string g_diagnostic_seen[32];" in source
    assert "StringLen(g_diagnostic_seen[i]) == 0" in source
    assert "g_diagnostic_seen[i] == reason" in source
    assert "first_only=1" in source
    restored = erase(source).replace(' + ";first_only=1"', '')
    assert digest(restored) == BASE_EA
    # Byte restoration includes SIGNAL_EVAL, all branch ordering, latches and inputs.
    assert source.count("g_uncertain = true;") == restored.count("g_uncertain = true;")


def test_annotation_arguments_do_not_query_or_consume_getter_outputs():
    source = KERNEL.read_text()
    annotations = re.findall(
        r'RtbPending_Failed\(\((.*?)\), ctx, (.*?) /\*OBS\*/\)', source
    )
    assert len(annotations) >= 60
    for predicate, arguments in annotations:
        assert not re.search(r"\b(?:History\w+|Order\w+|TimeCurrent)\s*\(", arguments)
        if re.search(r"(?:Get|RtbPending_(?:Integer|Double|String))\w*\(", predicate):
            # No dependent native output is formatted beside a getter argument.
            assert "StringFormat" not in arguments
    # Original accepted frame is untouched, including FILLED/partial disagreement.
    assert ('if(state == ORDER_STATE_FILLED && remaining == 0.0 '
            '&& RtbPending_SameVolume(executed, request.volume))') in source
    assert "if(state == ORDER_STATE_CANCELED) return TRADE_PENDING_CANCELED;" in source
    assert "if(state == ORDER_STATE_EXPIRED) return TRADE_PENDING_EXPIRED;" in source
