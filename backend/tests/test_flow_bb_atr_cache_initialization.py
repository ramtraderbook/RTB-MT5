"""Source contracts only: not MQL5 NULL semantics, compilation or native proof."""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = ROOT / "config/research-20261014-xauusd-h1-bb-atr/strategy.mq5"
CORRECTED = ROOT / "config/research-20261015-xauusd-h1-bb-atr-cachefix/strategy.mq5"
ORIGINAL_SHA = "13bd69496ef8b0f51c46ee0e4143c8b8938e134e8d51ef4de1dd4aaed4fae3c7"
INITIALIZATION = '   for(int i = 0; i < ArraySize(g_active); i++)\n      g_active[i] = "";\n'
EMPTY_ID_GUARD = '   if(StringLen(id) == 0)\n      return false;\n'


def test_original_raw_identity_is_frozen():
    assert hashlib.sha256(ORIGINAL.read_bytes()).hexdigest() == ORIGINAL_SHA


def test_all_slots_explicitly_initialized_before_first_tick():
    source = CORRECTED.read_text(encoding="utf-8")
    init = source.split("int OnInit()\n  {\n", 1)[1].split("void OnDeinit", 1)[0]
    assert init.startswith(INITIALIZATION)
    assert source.index(INITIALIZATION) < source.index("void OnTick()")
    assert "string g_active[66];" in source


def test_both_vacancy_paths_use_length_and_empty_ids_refuse_before_lookup():
    source = CORRECTED.read_text(encoding="utf-8")
    cache = source.split("bool CacheLive(const string id)\n  {\n", 1)[1].split(
        "void Diagnostic", 1,
    )[0]
    active = source.split("   int live = 0;", 1)[1].split("   int own = 0", 1)[0]
    assert cache.startswith(EMPTY_ID_GUARD)
    assert 'if(StringLen(g_active[i]) == 0)' in cache
    assert 'if(StringLen(g_active[i]) == 0)\n         continue;' in active
    assert 'g_active[i] == ""' not in source
    assert cache.endswith("   return false;\n  }\n\n")  # Full-cache refusal remains.


def test_entire_strategy_matches_original_except_exact_cache_correction():
    """Full-text comparison protects every kernel call and market/risk/exit section."""
    original = ORIGINAL.read_text(encoding="utf-8")
    corrected = CORRECTED.read_text(encoding="utf-8")
    assert corrected.count(INITIALIZATION) == 1
    assert corrected.count(EMPTY_ID_GUARD) == 1
    assert corrected.count("if(StringLen(g_active[i]) == 0)") == 2
    restored = corrected.replace(INITIALIZATION, "", 1).replace(EMPTY_ID_GUARD, "", 1)
    restored = restored.replace('if(StringLen(g_active[i]) == 0)', 'if(g_active[i] == "")')
    assert restored == original


def test_known_id_uncertainty_and_entry_latch_remain_unchanged():
    source = CORRECTED.read_text(encoding="utf-8")
    original = ORIGINAL.read_text(encoding="utf-8")
    start = "      const ENUM_TRADE_PENDING_STATUS state = Trade_OwnStopStatus(g_ctx, g_active[i]);"
    end = "   int own = 0, pending = 0;"
    assert source.split(start, 1)[1].split(end, 1)[0] == original.split(start, 1)[1].split(
        end, 1,
    )[0]
    assert "if(state == TRADE_PENDING_UNKNOWN || state == TRADE_PENDING_NEVER_RESERVED)" in source
    assert source.count("g_uncertain = false;") == original.count("g_uncertain = false;") == 1
    assert source.count("g_uncertain = true;") == original.count("g_uncertain = true;")
    assert (
        "if(own != 0 || pending != 0 || close_in_bar || g_uncertain || Trade_IsBlocked())"
    ) in source
