"""Source contracts and SYNTHETIC payloads, never MQL execution evidence."""

import hashlib
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "config/research-20261017-xauusd-h1-bb-atr-quote-causality/strategy.mq5"
VARIANT = ROOT / "config/research-20261018-xauusd-h1-bb-atr-own-close-observe/strategy.mq5"
FIXTURE_ROOT = ROOT / "backend/tests/fixtures/strategy_designs"
DESIGN = FIXTURE_ROOT / "h1_bb_atr_own_close_observer.json"
PIN = "6c6ab61edc5dcae9d7175ec0897626d7b4f0f0a84b1aa83369b8e344c8015f17"
OLD = b"Decision(bar, 0, false, own, 0.0, true, true, false);"
NEW = b"OC_Friday(bar, own);"
BLOCK = re.compile(rb"// OWN_CLOSE_OBSERVER BEGIN ([A-Z_]+)\n.*?"
                   rb"// OWN_CLOSE_OBSERVER END \1\n", re.S)


def load_design():
    from rtb.flow.models import StrategyDesign
    return StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))


def blocks():
    result = dict(re.findall(
        r"// OWN_CLOSE_OBSERVER BEGIN ([A-Z_]+)\n(.*?)"
        r"// OWN_CLOSE_OBSERVER END \1\n", VARIANT.read_text(encoding="utf-8"), re.S))
    assert "HELPERS" in result, "missing checked own-close observer helpers"
    return result


def function(name):
    return blocks()["HELPERS"].split(name + "(", 1)[1].split("\n  }", 1)[0]


def test_design_fixture_is_tracked_source_and_runtime_var_free(monkeypatch):
    """Clean-clone portability: the frozen design declaration lives under the
    tracked test fixture root, never under the ignored runtime tree."""
    from rtb.flow.models import StrategyDesign

    tests_root = ROOT / "backend/tests"
    assert FIXTURE_ROOT.is_relative_to(tests_root), FIXTURE_ROOT
    assert DESIGN.is_relative_to(FIXTURE_ROOT), DESIGN
    assert DESIGN.is_file(), f"missing frozen design fixture: {DESIGN}"
    var_root = (ROOT / "backend/var").resolve()
    real_read_text = Path.read_text

    def deny_runtime_read_text(path, *args, **kwargs):
        resolved = Path(path).resolve()
        if var_root == resolved or var_root in resolved.parents:
            raise AssertionError(
                "clean-clone portability violation: read of ignored runtime "
                f"path {resolved}")
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", deny_runtime_read_text)
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    assert design.strategy_id == "20261015-xauusd-h1-bb-atr-r2-001"
    assert len(design.acceptance_examples) == 9


def test_control_projection_and_original_phase_zero_bytes():
    baseline = BASE.read_bytes()
    assert hashlib.sha256(baseline).hexdigest() == PIN
    actual = VARIANT.read_bytes()
    assert actual.count(NEW) == 1, "Friday unknown must not be asserted false"
    restored = BLOCK.sub(b"", actual).replace(NEW, OLD)
    assert restored == baseline
    phase_zero = baseline.split(b'         Signal_Log(g_ctx, "SIGNAL_EVAL",', 1)[1]
    phase_zero = phase_zero.split(b"         continue;", 1)[0]
    assert phase_zero in actual
    assert re.findall(rb"^input .*", actual, re.M) == re.findall(rb"^input .*", baseline, re.M)


def test_observer_writes_and_calls_are_local():
    text = re.sub(r'"(?:[^"\\]|\\.)*"|//[^\n]*', "", blocks()["HELPERS"])
    writes = re.findall(r"\b([A-Za-z_]\w*(?:\[[^\]]+\])?(?:\.\w+)?)\s*"
                        r"(?:=(?!=)|\+\+|--|\+=|-=)", text)
    assert writes and all(name.startswith("oc_") for name in writes), writes
    allowed = {"if", "for", "StringFormat", "TimeToString", "Signal_Log",
               "Trade_ReadOwnCloseBetween", "Trade_ReadOwnBook"}
    calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", text))
    assert not {name for name in calls if not name.startswith("OC_")} - allowed
    for name, body in blocks().items():
        if name == "HELPERS":
            continue
        assert not re.search(r"\b(return|break|continue|while)\b", body), name
        assert not re.search(r"\bg_\w+\s*=", body), name


def test_snapshot_identity_volume_and_complete_commit():
    text = VARIANT.read_text(encoding="utf-8")
    assert "OC_Stage(i, snapshot.identifier, snapshot.ticket, snapshot.volume);" in text
    assert text.index("OC_Stage(", text.index("void OnTick")) > text.index(
        'Diagnostic("owned_snapshot_changed");')
    assert text.index("OC_Commit(own);") < text.index("   double tick_size = 0.0;")
    commit = function("OC_Commit")
    assert "oc_j < oc_count" in commit and "oc_i < oc_previous_count" in commit
    assert "oc_ids[oc_i] == oc_stage_ids[oc_j]" in commit
    assert "oc_tickets[oc_i] == oc_stage_tickets[oc_j]" in commit
    assert "oc_stage_volumes[oc_j] < oc_volumes[oc_i]" in commit
    assert "if(!oc_found)" in commit
    assert commit.index("if(!oc_found)") < commit.index("oc_previous_count = oc_count;")


def test_bar_roll_unknown_and_bounded_history_seed_hints():
    begin = function("OC_Begin")
    for reset in ("oc_positive = false;", "oc_queries = 0;", "oc_emit_attempted = false;",
                  "oc_saturated = false;", "oc_hint = true;"):
        assert reset in begin
    assert "oc_bar != oc_current_bar" in begin
    assert "oc_close_attempt = false;" in begin
    observe = function("OC_NoEntry")
    assert "if(!oc_positive && oc_hint)" in observe
    assert "oc_hint = false;" in observe
    assert "if(oc_queries < 4)" in observe
    assert observe.index("oc_queries++;") < observe.index("Trade_ReadOwnCloseBetween")
    assert "Trade_ReadOwnCloseBetween(g_ctx, oc_bar, oc_now, oc_closed) && oc_closed" in observe
    assert "else if(!oc_saturated)" in observe and "oc_saturated = true;" in observe
    assert "oc_positive = false" not in observe


@pytest.mark.parametrize("predicate", [
    "oc_current_bar < oc_bar",  # A -> B -> A cannot reopen A's budgets.
    "oc_now - oc_current_bar >= 3600",  # 22:05 / 21:00 cannot label a 22:01 close.
    "oc_now < oc_high_now",  # Same-bar regression cannot reuse later positive proof.
])
def test_temporal_counterexamples_rejected_before_authority(predicate):
    begin = function("OC_Begin")
    assert predicate in begin, "missing observer temporal rejection predicate"
    rejection = begin.index("return;")
    assert begin.index("oc_frame_valid = false;") < begin.index(predicate) < rejection
    assert rejection < begin.index("oc_high_now = oc_now;") < begin.index("oc_queries = 0;")
    assert "oc_now <= 0 || oc_current_bar <= 0 || oc_now < oc_current_bar" in begin
    assert begin.index("oc_now < oc_current_bar") < begin.index("oc_now - oc_current_bar")
    assert "oc_now <= oc_high_now" not in begin  # Equal-time callbacks remain valid.
    assert "oc_current_bar <= oc_bar" not in begin
    assert "OC_Begin(bar, now);" in blocks()["BAR"]


def test_invalid_frames_cannot_project_cache_or_commit_snapshot():
    for name in ("OC_Stage", "OC_Commit", "OC_Attempt", "OC_Learn", "OC_Emit", "OC_NoEntry"):
        body = function(name).split("\n  {", 1)[1]
        assert body.lstrip().startswith("if(!oc_frame_valid)\n      return;"), name
    assert "oc_frame_valid && oc_bar == oc_record_bar && oc_positive" in function("OC_Friday")
    text = VARIANT.read_text(encoding="utf-8").split("void OnTick()", 1)[1]
    assert text.index("OC_Begin(bar, now);") < text.index("MqlDateTime clock;")


def test_same_callback_attempt_and_failed_book_never_emit_or_retry():
    observe = function("OC_NoEntry")
    assert "if(!oc_positive || oc_close_attempt || oc_emit_attempted)" in observe
    assert observe.index("oc_emit_attempted = true;") < observe.index("Trade_ReadOwnBook")
    assert "if(!Trade_ReadOwnBook(g_ctx, oc_own, oc_pending))" in observe
    assert observe.index("Trade_ReadOwnBook") < observe.index("OC_Emit(")
    text = VARIANT.read_text(encoding="utf-8")
    assert text.index("OC_Attempt();") < text.index("const bool accepted = Trade_CloseOwn")
    assert "oc_close_attempt = true;" in function("OC_Attempt")
    assert "oc_hint = true;" in function("OC_Attempt")


def test_no_entry_only_query_placement_core_query_unchanged_and_early_gaps():
    text = VARIANT.read_text(encoding="utf-8").split("void OnTick()", 1)[1]
    call = "if(friday_block || !new_bar)\n      OC_NoEntry(now, friday_block);"
    assert call in blocks()["NO_ENTRY"]
    assert text.index("OC_NoEntry(now") > text.index("Trade_TightenOwnStopByTicket")
    assert text.index("OC_NoEntry(now") < text.index("   if(friday_block)\n      return;")
    assert text.index("OC_Learn(close_in_bar);") > text.index(
        "if(!Trade_ReadOwnCloseBetween(g_ctx, bar, now, close_in_bar))")
    prefix = text.split("   double tick_size = 0.0;", 1)[0]
    assert "OC_NoEntry" not in prefix  # all early returns omit unknown evidence
    assert "if(oc_checked_positive)" in function("OC_Learn")


def test_friday_unknown_omission_and_positive_official_template():
    friday = function("OC_Friday")
    assert '";close_in_bar=1" : ""' in friday
    assert "oc_bar == oc_record_bar && oc_positive" in friday
    assert "close_in_bar=0" not in friday
    emit = function("OC_Emit")
    assert "exit=0;phase=1;direction=0;eligible=0;geometry_ok=1;" in emit
    assert "close_in_bar=1" in emit and '"SIGNAL_EVAL"' in emit


@pytest.mark.parametrize("close_fact", [None, 0, 1])
def test_synthetic_official_payloads_consume_unchanged_examples(close_fact):
    from rtb.flow.diagnostics import extract_signal_evals, parse_diagnostic_log
    from rtb.flow.semantics import ExampleVerdict, evaluate_semantics

    design = load_design()
    # Explicit SYNTHETIC parser fixture, not the actual 003 capture or native evidence.
    template = function("OC_Emit").split("StringFormat(", 1)[1].split(",\n", 1)[0]
    payload = "".join(re.findall(r'"([^"\n]*)"', template))
    values = iter(("2026.10.16 21:00:00", "0", "2", "1"))
    payload = re.sub(r"%[sd]", lambda _: next(values), payload)
    assert "%" not in payload
    if close_fact is None:
        payload = payload.replace(";close_in_bar=1", "")
    else:
        payload = payload.replace(";close_in_bar=1", f";close_in_bar={close_fact}")
    records = extract_signal_evals(parse_diagnostic_log(
        "RTB|1.15.0|SIGNAL_EVAL|" + payload + ";end=1", expected_kernel_version="1.15.0"))
    result = evaluate_semantics(design, records)
    for name in ("own-close-entry-block", "own-close-entry-block-short"):
        assert (result.example_verdicts[name] == ExampleVerdict.VERIFIED) == (close_fact == 1)
    assert len(design.parameters) == 9


def test_offline_static_actual_design_and_machine_contract():
    from rtb.flow.staticcheck import run_static_checks

    design = load_design()
    report = run_static_checks(VARIANT.read_text(encoding="utf-8"), design,
                               require_dependency_declarations=True)
    assert not report.findings, report.findings
    contract = json.loads(
        VARIANT.with_name("observation-contract.json").read_text(encoding="utf-8"))
    assert contract["baseline_sha256"] == PIN
    assert contract["additional_history_queries_per_h1_max"] == 4
    assert contract["additional_positive_signal_eval_per_h1_max"] == 1
    assert contract["additional_emission_book_attempts_per_h1_max"] == 1
    assert contract["noNativeVerified"] is True
