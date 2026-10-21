"""Gated real-terminal evidence probe for the audited post-fill bracket.

The source-contract test is deliberately non-live so the fixture stays reviewable
without terminal access.  The actual tester run is marked ``real_terminal`` and
also requires ``RTB_POST_FILL_BRACKET_E2E_OPT_IN=1``.
``RTB_POST_FILL_BRACKET_MODE`` selects BRACKET_ONLY (default), CLOSE_ONLY or
MANAGEMENT; only MANAGEMENT requires explicit finite positive
``RTB_POST_FILL_BRACKET_MANAGEMENT_RR``. Milestones are fixture-reported,
not independent order/SL reconciliation.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from rtb.flow.adapters import _capture_smoke_diagnostics, _smoke_log_snapshot
from rtb.flow.diagnostics import parse_diagnostic_log
from rtb.flow.errors import DiagnosticParseError
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.verification import read_workspace_kernel_version
from rtb.registry.loader import load_registry
from rtb.tester.backtest import run_backtest
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, approve
from tests.conftest import read_kernel_version

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REGISTRY_PATH = _REPO_ROOT / "config" / "terminals.yaml"
_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "mql5" / "post_fill_bracket_probe.mq5"
_KERNEL_VERSION = read_kernel_version()
_SYMBOL = "XAUUSD"
_PERIOD = "H1"
_FROM_DATE = date(2023, 6, 1)
_TO_DATE = date(2023, 6, 2)
_TERMINAL_ID = os.environ.get("RTB_POST_FILL_BRACKET_TERMINAL_ID", "research_01")
_OPT_IN = os.environ.get("RTB_POST_FILL_BRACKET_E2E_OPT_IN") == "1"
_BRACKET_EVENTS = (
    "trade_bracket_provisional",
    "trade_bracket_fill",
    "trade_bracket_final",
    "trade_bracket_finalized",
    "trade_bracket_blocked",
    "trade_bracket_escalated",
    "trade_bracket_closed",
    "trade_bracket_request_rejected",
)
_SUCCESSFUL_CHAIN = (
    "trade_bracket_provisional",
    "trade_bracket_fill",
    "trade_bracket_final",
    "trade_bracket_finalized",
    "post_fill_probe_readback",
)
_FAILURE_EVENTS = frozenset(_BRACKET_EVENTS) - frozenset(_SUCCESSFUL_CHAIN)
_FORBIDDEN_EVENTS = _FAILURE_EVENTS | {"post_fill_probe_outcome"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _kernel_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): _sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _captured_payload(capture: dict, workspace: Path) -> tuple[str | None, str | None]:
    """Consume only the canonical bounded artifact, never reopen native journals."""
    try:
        if capture.get("status") != "captured" or capture.get("parse_status") != "parsed":
            raise ValueError("capture-not-parsed")
        artifact = workspace / ".rtb-verification/smoke-diagnostics.json"
        if capture.get("artifact_path") != str(artifact):
            raise ValueError("unexpected-artifact-path")
        if any(path.is_symlink() or path.is_junction()
               for path in (artifact, *artifact.parents)):
            raise ValueError("aliased-artifact")
        limit = 8 * 1024 * 1024
        with artifact.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("oversized-artifact")
        if hashlib.sha256(raw).hexdigest() != capture.get("artifact_sha256"):
            raise ValueError("artifact-digest-mismatch")
        document = json.loads(raw)
        if not isinstance(document, dict) or not isinstance(document.get("payload"), str):
            raise ValueError("invalid-artifact-payload")
        payload = document["payload"]
        if hashlib.sha256(payload.encode("utf-8")).hexdigest() != capture.get("payload_sha256"):
            raise ValueError("payload-digest-mismatch")
        return payload, None
    except (OSError, ValueError, UnicodeError, RecursionError) as error:
        return None, f"capture-unavailable: {type(error).__name__}: {error}"


def _event_fields(text: str) -> list[tuple[str, dict[str, str]]]:
    records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
    return [(record.event, dict(record.fields)) for record in records]


def _probe_inputs(mode: str, raw_reward: str | None = None) -> dict[str, bool | int | float]:
    if mode not in ("BRACKET_ONLY", "CLOSE_ONLY", "MANAGEMENT"):
        raise ValueError("unknown probe mode")
    inputs: dict[str, bool | int | float] = {"InpDiagnosticMode": True}
    if mode != "BRACKET_ONLY":
        inputs["InpProbeMode"] = 1 if mode == "CLOSE_ONLY" else 2
    if mode == "MANAGEMENT":
        try:
            reward = float(raw_reward) if raw_reward is not None else float("nan")
        except (TypeError, ValueError) as error:
            raise ValueError("MANAGEMENT requires explicit finite positive reward") from error
        if not math.isfinite(reward) or reward <= 0:
            raise ValueError("MANAGEMENT requires explicit finite positive reward")
        inputs["InpProbeRewardMultiple"] = reward
    return inputs


def _evidence_status(
    *, names: list[str], counts: Counter[str], parse_error: str | None,
    mode: str = "BRACKET_ONLY", events: list[tuple[str, dict[str, str]]] | None = None,
) -> str:
    """Validate fixture telemetry, never infer unobserved native actions."""
    if parse_error is not None or counts != Counter(names):
        return "FAILED"
    if mode not in ("BRACKET_ONLY", "CLOSE_ONLY", "MANAGEMENT"):
        return "FAILED"
    if "trade_error" in names or _FAILURE_EVENTS & set(names):
        return "FAILED"
    relevant = [name for name in names if name.startswith(("trade_bracket_", "post_fill_probe_"))]
    if mode == "BRACKET_ONLY":
        return "PASS" if relevant == list(_SUCCESSFUL_CHAIN) else "FAILED"
    if events is None or [name for name, _ in events] != names:
        return "FAILED"
    fields = dict(events)
    prefix = list(_SUCCESSFUL_CHAIN[:4])
    ready, be, trail, outcome, unobserved = (
        "post_fill_probe_" + tail for tail in ("ready", "be", "trail", "outcome", "unobserved")
    )
    # The unreachable bracket path emits ready before either partial outcome.
    if relevant == prefix + [unobserved, ready, outcome] and mode == "MANAGEMENT":
        if (fields[unobserved] == {"result": "actual_bracket_unreachable"}
                and fields[ready] == {"result": "close_ready"}
                and fields[outcome] in (
                    {"result": "management_milestones_unobserved",
                     "be_observed": "0", "trail_observed": "0"},
                    {"result": "flat_unobserved_close",
                     "be_observed": "0", "trail_observed": "0"})):
            return "INCOMPLETE"
        return "FAILED"
    milestones = [name for name in (be, trail) if name in relevant]
    expected = prefix + [ready] + milestones + [outcome]
    if relevant != expected or (trail in milestones and be not in milestones):
        return "FAILED"
    if mode == "CLOSE_ONLY" and milestones:
        return "FAILED"
    if fields[ready] != {"result": "close_ready"}:
        return "FAILED"
    if any(fields[name] != {"result": "verified"} for name in milestones):
        return "FAILED"
    terminal = fields[outcome]
    flags = {"be_observed": str(int(be in milestones)),
             "trail_observed": str(int(trail in milestones))}
    result = terminal.get("result")
    if terminal != {"result": result, **flags}:
        return "FAILED"
    if result == "flat_unobserved_close":
        return "INCOMPLETE"
    if mode == "MANAGEMENT" and result == "management_milestones_unobserved":
        return "INCOMPLETE" if len(milestones) < 2 else "FAILED"
    success = "close_verified" if mode == "CLOSE_ONLY" else "management_verified"
    complete = len(milestones) == (0 if mode == "CLOSE_ONLY" else 2)
    return "PASS" if result == success and complete else "FAILED"


def _required_evidence_path() -> Path:
    value = os.environ.get("RTB_POST_FILL_BRACKET_EVIDENCE_PATH")
    if not value:
        pytest.fail(
            "RTB_POST_FILL_BRACKET_EVIDENCE_PATH is required when "
            "RTB_POST_FILL_BRACKET_E2E_OPT_IN=1; refusing to run evidence-producing work "
            "without a durable destination outside pytest temporary cleanup."
        )
    path = Path(value)
    if path.exists():
        pytest.fail(f"refusing to overwrite existing post-fill bracket evidence: {path}")
    if not path.parent.exists():
        path.parent.mkdir(parents=True)
    return path


class TestPostFillBracketProbeEvidenceStatus:
    def test_pass_requires_one_complete_ordered_successful_chain(self) -> None:
        names = list(_SUCCESSFUL_CHAIN)
        counts = Counter(names)
        assert _evidence_status(names=names, counts=counts, parse_error=None) == "PASS"

    @pytest.mark.parametrize(
        ("names", "parse_error"),
        (
            (list(_SUCCESSFUL_CHAIN[:-1]), None),
            (list(_SUCCESSFUL_CHAIN) + ["trade_bracket_final"], None),
            (list(_SUCCESSFUL_CHAIN) + ["trade_bracket_blocked"], None),
            (list(_SUCCESSFUL_CHAIN) + ["post_fill_probe_outcome"], None),
            (list(reversed(_SUCCESSFUL_CHAIN)), None),
            (list(_SUCCESSFUL_CHAIN), "DiagnosticParseError: malformed payload"),
        ),
    )
    def test_incomplete_invalid_or_failed_observations_are_failed(
        self, names: list[str], parse_error: str | None
    ) -> None:
        status = _evidence_status(names=names, counts=Counter(names), parse_error=parse_error)
        assert status == "FAILED"


class TestPostFillBracketProbeSource:
    def test_fixture_is_a_single_call_development_probe_for_current_kernel(self) -> None:
        assert _FIXTURE.is_file(), f"missing required live probe fixture: {_FIXTURE}"
        source = _FIXTURE.read_text(encoding="utf-8")

        assert source.count("Trade_OpenLongPostFillBracket(") == 1
        assert "const double lot = 0.01;" in source
        assert "post_fill_probe_readback" in source
        assert "tick_size=%.10f" in source
        assert "TradeManagement.mqh" in source
        assert "Context_Init" in source
        assert "InpDiagnosticMode" in source
        assert "Trade_OpenLong(" not in source
        assert "Trade_OpenShort(" not in source
        assert "input ENUM_PROBE_MODE InpProbeMode = BRACKET_ONLY;" in source
        assert "if(InpProbeMode != BRACKET_ONLY && g_ready)" in source
        assert source.count("Trade_CloseOwn(") == 1
        assert "const bool ack = Trade_CloseOwn(g_ctx, g_initial.ticket);" in source
        assert "const bool book_ok = Trade_ReadOwnBook(g_ctx, positions, pending);" in source
        assert "Probe_CloseVerified(ack, book_ok, positions, pending)" in source
        assert "Trade_CloseAllOwn(" not in source


def _persist_evidence(evidence_path: Path, evidence: dict) -> None:
    with evidence_path.open("x", encoding="utf-8") as handle:
        json.dump(evidence, handle, indent=2, sort_keys=True)
        handle.write("\n")

    # Compare complete JSON representations; capture identities may be tuples.
    expected = json.loads(json.dumps(evidence))
    assert json.loads(evidence_path.read_text(encoding="utf-8")) == expected


@pytest.mark.real_terminal
class TestPostFillBracketProbeLive:
    def test_current_kernel_actual_fill_bracket_evidence(self, tmp_path: Path) -> None:
        if not _OPT_IN:
            pytest.skip(
                "RTB_POST_FILL_BRACKET_E2E_OPT_IN is not set to '1'; this real tester probe "
                "requires explicit consent before touching a research terminal."
            )
        mode = os.environ.get("RTB_POST_FILL_BRACKET_MODE", "BRACKET_ONLY")
        inputs = _probe_inputs(mode, os.environ.get("RTB_POST_FILL_BRACKET_MANAGEMENT_RR"))
        evidence_path = _required_evidence_path()
        if not _REGISTRY_PATH.is_file():
            pytest.skip(f"project registry not found at {_REGISTRY_PATH}")

        registry = load_registry(_REGISTRY_PATH)
        try:
            terminal = registry.get(_TERMINAL_ID)
        except KeyError:
            pytest.skip(f"research terminal {_TERMINAL_ID!r} is not declared in {_REGISTRY_PATH}")
        if not terminal.installed:
            pytest.skip(f"research terminal {_TERMINAL_ID!r} is not installed")

        approved = approve(registry, _TERMINAL_ID, research_prefix=DEFAULT_RESEARCH_PREFIX)
        terminal_dir = Path(approved.path).parent
        workspace = tmp_path / "post-fill-bracket-probe"
        experts_dir = workspace / "Experts"
        copied_kernel = workspace / "Include" / "RTB"
        experts_dir.mkdir(parents=True)
        shutil.copytree(DEFAULT_KERNEL_ROOT, copied_kernel)
        probe_path = experts_dir / _FIXTURE.name
        shutil.copyfile(_FIXTURE, probe_path)

        current_kernel_hashes = _kernel_hashes(DEFAULT_KERNEL_ROOT)
        copied_kernel_hashes = _kernel_hashes(copied_kernel)
        kernel_copy_matches = copied_kernel_hashes == current_kernel_hashes
        kernel_version_matches = read_workspace_kernel_version(workspace) == _KERNEL_VERSION

        from rtb.flow.adapters import _safe_rmtree, _stage_ex5_for_backtest, make_real_compile_fn

        compile_fn = make_real_compile_fn(approved, terminal_dir)
        ex5_path = compile_fn(probe_path)
        staged_ex5_path, staged_dir = _stage_ex5_for_backtest(ex5_path, approved)
        binary_sha256 = _sha256(ex5_path)
        before = _smoke_log_snapshot(approved)
        try:
            report_path = run_backtest(
                approved,
                staged_ex5_path,
                symbol=_SYMBOL,
                period=_PERIOD,
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                model=1,
                inputs=inputs,
            )
        finally:
            _safe_rmtree(staged_dir, owned_root=staged_dir.parent)

        capture = _capture_smoke_diagnostics(
            approved, ex5_path, staged_ex5_path, report_path, before, binary_sha256
        )
        journal_text, parse_error = _captured_payload(capture, workspace)
        events: list[tuple[str, dict[str, str]]] = []
        if journal_text is not None:
            try:
                events = _event_fields(journal_text)
            except (DiagnosticParseError, TypeError, ValueError) as error:
                parse_error = f"{type(error).__name__}: {error}"
        names = [name for name, _fields in events]
        counts = Counter(names)
        fields = {name: values for name, values in events}
        final = fields.get("trade_bracket_final")
        readback = fields.get("post_fill_probe_readback")
        evidence_status = _evidence_status(
            names=names, counts=counts, parse_error=parse_error, mode=mode, events=events
        )
        actual_fill: dict[str, float] | None = None
        if final is not None and readback is not None:
            try:
                actual_fill = {
                    "requested_sl": float(readback["requested_sl"]),
                    "observed_sl": float(readback["observed_sl"]),
                    "fill": float(final["fill"]),
                    "raw_tp": float(final["raw_tp"]),
                    "final_tp": float(final["final_tp"]),
                    "rounding_delta": float(final["final_rounding"]),
                    "tick_size": float(readback["tick_size"]),
                }
            except (KeyError, TypeError, ValueError):
                pass

        # Persist all observed evidence before assertions classify the controlled
        # probe as success or failure; `_required_evidence_path()` still refuses
        # to overwrite an existing record.
        evidence = {
            "mode": mode,
            "inputs": inputs,
            "fixture_milestones": {
                tail: evidence_status in ("PASS", "INCOMPLETE")
                and fields.get("post_fill_probe_" + tail) == {"result": "verified"}
                for tail in ("be", "trail")
            },
            "fixture_sha256": _sha256(_FIXTURE),
            "kernel_version": _KERNEL_VERSION,
            "kernel_sha256s": copied_kernel_hashes,
            "kernel_copy_matches": kernel_copy_matches,
            "kernel_version_matches": kernel_version_matches,
            "compiled_ex5_sha256": _sha256(ex5_path),
            "terminal": {"id": terminal.id, "path": terminal.path, "mode": terminal.mode.value},
            "profile": {"symbol": _SYMBOL, "timeframe": _PERIOD, "model": 1},
            "dates": {"from": _FROM_DATE.isoformat(), "to": _TO_DATE.isoformat()},
            "report": {"path": str(report_path), "sha256": _sha256(report_path)},
            "capture": capture,
            "journal": None if journal_text is None else {
                "paths": [log["path"] for log in capture["logs"]],
                "payload_sha256": hashlib.sha256(journal_text.encode("utf-8")).hexdigest(),
                "status": capture["parse_status"],
            },
            "diagnostic_parse_error": parse_error,
            "status": evidence_status,
            "events": [{"event": name, "fields": values} for name, values in events],
            "bracket_event_counts": {name: counts[name] for name in _BRACKET_EVENTS},
            "actual_fill": actual_fill,
        }
        _persist_evidence(evidence_path, evidence)
        assert kernel_copy_matches
        assert kernel_version_matches
        assert journal_text is not None, (
            "tester journal did not expose a newly appended diagnostic payload for this run"
        )
        assert parse_error is None
        assert evidence_status == "PASS"
        assert all(counts[name] == 1 for name in _SUCCESSFUL_CHAIN[:4])
        indices = [names.index(name) for name in _SUCCESSFUL_CHAIN[:4]]
        assert indices == sorted(indices)
        assert not (_FAILURE_EVENTS & set(names))
        if mode != "BRACKET_ONLY":
            return
        assert not (_FORBIDDEN_EVENTS & set(names))
        assert counts["post_fill_probe_readback"] == 1
        assert final is not None and readback is not None
        raw_tp = float(final["raw_tp"])
        final_tp = float(final["final_tp"])
        rounding_delta = float(final["final_rounding"])
        tick_size = float(readback["tick_size"])
        tolerance = max(1e-9, tick_size * 1e-7)
        assert final_tp <= raw_tp + tolerance
        assert rounding_delta <= tolerance
        assert abs(rounding_delta) < tick_size + tolerance
        assert math.isclose(final_tp / tick_size, round(final_tp / tick_size), abs_tol=tolerance)
        assert float(readback["requested_sl"]) == pytest.approx(float(readback["observed_sl"]))
        assert readback["result"] == "finalized"
