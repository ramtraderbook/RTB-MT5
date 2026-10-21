"""Deterministic adapter checks; no native execution or encoding proof."""
import ast
import hashlib
import inspect
import io
import json
from collections import Counter
from pathlib import Path

import pytest

from rtb.flow.errors import DiagnosticParseError
from rtb.flow.verification import read_workspace_kernel_version
from rtb.tester.config_gen import write_ea_set_file
from tests import test_flow_post_fill_bracket_live as live
from tests.conftest import read_kernel_version


@pytest.mark.parametrize("identity", [(2**54 + 1, 2**63 + 7), [2**54 + 1, 2**63 + 7], None])
def test_actual_evidence_persistence_roundtrip(tmp_path, identity):
    evidence = {
        "capture": {"logs": [{"before_identity": identity}], "status": "captured"},
        "status": "FAILED", "inputs": {"InpProbeMode": 1},
        "report": {"sha256": "a" * 64},
    }
    path = tmp_path / "evidence.json"
    live._persist_evidence(path, evidence)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(evidence))
    if identity is not None:
        assert saved["capture"]["logs"][0]["before_identity"] == list(identity)
        assert all(type(value) is int for value in
                   saved["capture"]["logs"][0]["before_identity"])
    assert evidence["capture"]["logs"][0]["before_identity"] is identity
    with pytest.raises(FileExistsError):
        live._persist_evidence(path, evidence)


def test_evidence_persistence_rejects_tampered_readback(tmp_path, monkeypatch):
    path = tmp_path / "evidence.json"
    evidence = {"status": "FAILED", "report": {"sha256": "a" * 64}}
    original = Path.read_text

    def tampered_readback(self, **kwargs):
        saved = json.loads(original(self, **kwargs))
        saved["report"]["sha256"] = "b" * 64
        return json.dumps(saved)

    monkeypatch.setattr(Path, "read_text", tampered_readback)
    with pytest.raises(AssertionError):
        live._persist_evidence(path, evidence)
    assert json.loads(original(path, encoding="utf-8")) == evidence


def test_native_node_uses_checked_persistence_boundary():
    tree = ast.parse(inspect.getsource(live))
    native = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                  and node.name == "TestPostFillBracketProbeLive")
    calls = [node for node in ast.walk(native) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "_persist_evidence"]
    assert len(calls) == 1
    assert [ast.unparse(arg) for arg in calls[0].args] == ["evidence_path", "evidence"]
    assert ast.unparse(native.decorator_list[0]) == "pytest.mark.real_terminal"


def test_bounded_capture_is_bound_to_actual_native_call():
    body = inspect.getsource(live.TestPostFillBracketProbeLive)
    assert "before = _smoke_log_snapshot(approved)" in body
    assert body.index("_smoke_log_snapshot(approved)") < body.index("run_backtest(")
    assert ("_capture_smoke_diagnostics(\n"
            "            approved, ex5_path, staged_ex5_path, report_path, before, binary_sha256"
            in body)
    assert "_captured_payload(capture, workspace)" in body
    assert body.index("binary_sha256 = _sha256(ex5_path)") < body.index("run_backtest(")
    source = inspect.getsource(live)
    for legacy in ("_snapshot_log", "diagnostic_log_text_for_this_run", "_journal_candidates"):
        assert legacy not in source
    assert '"capture": capture' in body


@pytest.mark.parametrize("fault", [None, "status", "parse", "digest", "payload_hash",
                                     "json", "shape", "payload", "path", "missing", "alias",
                                     "io", "junction"])
def test_bounded_capture_payload_fail_closed(tmp_path, fault):
    artifact = tmp_path / ".rtb-verification/smoke-diagnostics.json"
    artifact.parent.mkdir()
    payload = f"RTB|{read_kernel_version()}|post_fill_probe_ready|result=close_ready;end=1\n"
    capture = {"status": "captured", "parse_status": "parsed",
               "payload_sha256": hashlib.sha256(payload.encode()).hexdigest(),
               "artifact_path": str(artifact)}
    document = {"payload": payload}
    if fault in ("status", "parse"):
        capture["status" if fault == "status" else "parse_status"] = "unavailable"
    if fault == "payload_hash":
        capture["payload_sha256"] = "wrong"
    if fault == "payload":
        document["payload"] = None
    raw = json.dumps([] if fault == "shape" else document).encode()
    if fault == "json":
        raw = b"{"
    artifact.write_bytes(raw)
    capture["artifact_sha256"] = hashlib.sha256(raw).hexdigest()
    if fault == "digest":
        capture["artifact_sha256"] = "wrong"
    if fault == "path":
        capture["artifact_path"] = str(tmp_path / "other.json")
    if fault == "missing":
        capture["artifact_path"] = None
    if fault in ("alias", "junction", "io"):
        # Synthetic refusals without platform-dependent privileges or native logs.
        from unittest.mock import patch
        method = {"alias": "is_symlink", "junction": "is_junction", "io": "open"}[fault]
        kwargs = {"side_effect": OSError("unreadable")} if fault == "io" else {"return_value": True}
        with patch.object(Path, method, **kwargs):
            assert live._captured_payload(capture, tmp_path)[0] is None
        return
    text, reason = live._captured_payload(capture, tmp_path)
    assert (text == payload and reason is None) if fault is None else (text is None and reason)
    if text:
        assert live._event_fields(text)[0][0] == "post_fill_probe_ready"
        with pytest.raises(DiagnosticParseError):
            live._event_fields(text.replace(read_kernel_version(), "wrong"))


def test_capture_reader_requests_only_limit_plus_one(tmp_path, monkeypatch):
    reads = []

    class Oversized(io.BytesIO):
        def read(self, size=-1):
            reads.append(size)
            assert size == 8 * 1024 * 1024 + 1
            return b"x" * size

    capture = {"status": "captured", "parse_status": "parsed",
               "artifact_path": str(tmp_path / ".rtb-verification/smoke-diagnostics.json")}
    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "open", lambda *args, **kwargs: Oversized())
        text, reason = live._captured_payload(capture, tmp_path)
    assert text is None and reason
    assert reads == [8 * 1024 * 1024 + 1]


def records(mode="MANAGEMENT", result=None, be="1", trail="1"):
    events = [(name, {"result": "verified"}) for name in live._SUCCESSFUL_CHAIN[:4]]
    events += [("post_fill_probe_ready", {"result": "close_ready"})]
    if mode == "MANAGEMENT":
        events += [("post_fill_probe_be", {"result": "verified"}),
                   ("post_fill_probe_trail", {"result": "verified"})]
    events += [("post_fill_probe_outcome", {
        "result": result or ("management_verified" if mode == "MANAGEMENT" else "close_verified"),
        "be_observed": be, "trail_observed": trail})]
    return events


def status(events, mode="MANAGEMENT", suffix=""):
    text = "\n".join(
        f"RTB|{read_kernel_version()}|{name}|"
        + ";".join(f"{key}={value}" for key, value in fields.items()) + ";end=1"
        for name, fields in events
    ) + suffix
    try:
        parsed = live._event_fields(text)
    except (DiagnosticParseError, TypeError, ValueError):
        return live._evidence_status(names=[], counts=Counter(), parse_error="invalid", mode=mode)
    names = [name for name, _ in parsed]
    return live._evidence_status(names=names, counts=Counter(names), parse_error=None,
                                 mode=mode, events=parsed)


def test_source_binding_and_single_gated_dispatch():
    source = inspect.getsource(live)
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert sum(isinstance(node.func, ast.Name) and node.func.id == "run_backtest"
               for node in calls) == 1
    body = inspect.getsource(live.TestPostFillBracketProbeLive)
    assert body.index("if not _OPT_IN") < body.index("_probe_inputs(")
    assert body.index("_probe_inputs(") < body.index("_required_evidence_path()")
    assert "read_workspace_kernel_version(workspace) == _KERNEL_VERSION" in body
    assert "1.10.0" not in source
    assert "env" not in inspect.getsource(live._probe_inputs)
    assert 'enum ENUM_PROBE_MODE { BRACKET_ONLY, CLOSE_ONLY, MANAGEMENT };' in (
        live._FIXTURE.read_text(encoding="utf-8"))
    assert 'value_text = str(value)' in inspect.getsource(write_ea_set_file)
    assert str(live._probe_inputs("MANAGEMENT", "8")["InpProbeMode"]) == "2"


def test_copied_version_helper_reads_include_root(monkeypatch):
    seen = []

    current = read_kernel_version()
    monkeypatch.setattr(Path, "read_text", lambda path, **kwargs: (
        seen.append(path) or f'#define RTB_KERNEL_VERSION "{current}"'))
    assert read_workspace_kernel_version(Path("synthetic")) == current
    assert seen == [Path("synthetic/Include/RTB/StrategyContext.mqh")]


def test_default_and_explicit_inputs(monkeypatch):
    monkeypatch.setenv("RTB_POST_FILL_BRACKET_MANAGEMENT_RR", "999")
    assert live._probe_inputs("BRACKET_ONLY", "bad") == {"InpDiagnosticMode": True}
    assert live._probe_inputs("CLOSE_ONLY", "bad") == {
        "InpDiagnosticMode": True, "InpProbeMode": 1}
    assert live._probe_inputs("MANAGEMENT", "7.5") == {
        "InpDiagnosticMode": True, "InpProbeMode": 2, "InpProbeRewardMultiple": 7.5}


@pytest.mark.parametrize("reward", [None, "bad", "nan", "inf", "0", "-1"])
def test_management_reward_refuses(reward):
    with pytest.raises(ValueError):
        live._probe_inputs("MANAGEMENT", reward)


def test_unknown_mode_refuses():
    with pytest.raises(ValueError):
        live._probe_inputs("other", "8")


def test_current_version_and_success():
    assert live._KERNEL_VERSION == read_kernel_version()
    assert status(records()) == "PASS"
    assert status(records("CLOSE_ONLY", be="0", trail="0"), "CLOSE_ONLY") == "PASS"


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "order", "flags", "error",
                                      "unknown", "readback", "unobserved", "result"])
def test_management_adverse(mutation):
    events = records()
    if mutation == "missing":
        events.pop(5)
    elif mutation == "duplicate":
        events.insert(5, events[5])
    elif mutation == "order":
        events[5], events[6] = events[6], events[5]
    elif mutation == "flags":
        events[-1][1]["be_observed"] = "0"
    elif mutation == "result":
        events[5][1]["result"] = "not_verified"
    else:
        name = {"error": "trade_error", "unknown": "post_fill_probe_unknown",
                "readback": "post_fill_probe_readback",
                "unobserved": "post_fill_probe_unobserved"}[mutation]
        events.append((name, {"result": "unknown"}))
    assert status(events) == "FAILED"


@pytest.mark.parametrize("suffix", ["\nRTB|broken", "\nRTB|wrong|event|end=1",
                                    "\nRTB|wrong|event|x=1|forged;end=1"])
def test_real_parser_failure_beats_success(suffix):
    assert status(records(), suffix=suffix) == "FAILED"


@pytest.mark.parametrize("mode", ["BRACKET_ONLY", "CLOSE_ONLY", "MANAGEMENT"])
@pytest.mark.parametrize("change", ["missing", "duplicate", "order", "failure"])
def test_shared_chain_strict(mode, change):
    events = records(mode, be="0", trail="0") if mode == "CLOSE_ONLY" else records()
    if mode == "BRACKET_ONLY":
        events = [(name, {}) for name in live._SUCCESSFUL_CHAIN]
    if change == "missing":
        events.pop(1)
    elif change == "duplicate":
        events.insert(1, events[1])
    elif change == "order":
        events[0], events[1] = events[1], events[0]
    else:
        events.append(("trade_bracket_blocked", {}))
    assert status(events, mode) == "FAILED"


@pytest.mark.parametrize("change", ["be", "flags", "duplicate", "unknown", "partial"])
def test_close_outcomes(change):
    events = records("CLOSE_ONLY", be="0", trail="0")
    if change == "be":
        events.insert(5, ("post_fill_probe_be", {"result": "verified"}))
    elif change == "flags":
        events[-1][1]["trail_observed"] = "1"
    elif change == "duplicate":
        events.append(events[-1])
    elif change == "unknown":
        events[-1][1]["result"] = "unknown_failure"
    else:
        events[-1][1]["result"] = "flat_unobserved_close"
    assert status(events, "CLOSE_ONLY") == ("INCOMPLETE" if change == "partial" else "FAILED")


def test_no_fields_cannot_verify_management_and_default_tp_guard_remains():
    names = [name for name, _ in records()]
    assert live._evidence_status(names=names, counts=Counter(names), parse_error=None,
                                 mode="MANAGEMENT") == "FAILED"
    source = inspect.getsource(live.TestPostFillBracketProbeLive)
    assert 'assert evidence_status == "PASS"' in source
    assert 'assert final_tp <= raw_tp + tolerance' in source
    assert 'assert rounding_delta <= tolerance' in source
    assert 'assert readback["result"] == "finalized"' in source


@pytest.mark.parametrize("result", ["management_milestones_unobserved", "flat_unobserved_close"])
@pytest.mark.parametrize("change", [None, "flags", "order", "duplicate", "missing",
                                    "cause", "ready", "unknown", "failure"])
def test_unreachable_partial_strict(result, change):
    events = records(be="0", trail="0", result=result)
    events[4:7] = [("post_fill_probe_unobserved", {"result": "actual_bracket_unreachable"}),
                   ("post_fill_probe_ready", {"result": "close_ready"})]
    if change == "flags":
        events[-1][1]["be_observed"] = "1"
    elif change == "order":
        events[4], events[5] = events[5], events[4]
    elif change == "duplicate":
        events.insert(4, events[4])
    elif change == "missing":
        events.pop(5)
    elif change in ("cause", "ready", "unknown"):
        index = {"cause": 4, "ready": 5, "unknown": -1}[change]
        events[index][1]["result"] = "unknown"
    elif change == "failure":
        events.append(("trade_error", {}))
    assert status(events) == ("INCOMPLETE" if change is None else "FAILED")


def test_actual_unreachable_partial_and_hard_failure():
    events = records(be="0", trail="0", result="management_milestones_unobserved")
    events[4:7] = [("post_fill_probe_unobserved", {"result": "actual_bracket_unreachable"}),
                   ("post_fill_probe_ready", {"result": "close_ready"})]
    assert status(events) == "INCOMPLETE"
    assert status(events + [("trade_error", {})]) == "FAILED"
    events.pop(5)
    assert status(events) == "FAILED"


@pytest.mark.parametrize("result", ["flat_unobserved_close", "management_milestones_unobserved"])
def test_partial_not_pass(result):
    events = records(result=result, trail="0")
    events.pop(6)
    assert status(events) == "INCOMPLETE"
    assert status(events + [("trade_error", {})]) == "FAILED"
