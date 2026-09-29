"""Offline native generation/mint handoff; compiler bytes vary on every call."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

import rtb.orchestrator.autonomous as autonomous
from rtb.flow.deps import GenerationDeps, SmokeReport
from rtb.flow.errors import SourceArtifactMissingError, StaleCompiledArtifactError
from rtb.flow.models import Direction
from rtb.flow.verification import VerificationDeps
from rtb.orchestrator.models import AutonomousDeps, OutcomeKind, PipelineOutcome
from rtb.storage.campaigns import ExecutionProfileRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.errors import CompileError, CompileLaunchError
from tests.test_flow_generation import (
    _GOOD_SOURCE,
    _make_two_bar_verifying_log,
    _structured_design,
)
from tests.test_flow_verification import _usage_fn
from tests.test_orchestrator_autonomous import _runtime_database, _runtime_request
from tests.test_professional_evidence import _profile
from tests.test_tester_profile import _v2_binding, _v2_payload


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "source",
        "missing_source",
        "binary",
        "receipt",
        "compile_error",
        "launch_error",
        "mid_compile_source",
    ],
)
def test_native_generation_mints_exact_certified_binary_without_recompile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str | None,
) -> None:
    conn, campaign = _runtime_database(tmp_path / "handoff.sqlite3")
    ExecutionProfileRepository(conn).bind_once(
        campaign.id,
        profile=_v2_binding(_v2_payload(_profile())),
        recorded_at_utc="2026-08-11T00:00:00Z",
    )
    # This module is the only one that REGISTERS the imported structural
    # fixture, and `register_strategy_design` now refuses an absent
    # `declared_directions` (`None` means UNKNOWN, never "trades nothing"),
    # so the support claim is stated here rather than inherited. It is
    # declared from this handoff's own subject: the MQL5 being compiled and
    # certified is `_GOOD_SOURCE` (`good.mq5`), whose `OnTick` opens LONG when
    # the fast MA is above the prior bar and SHORT when it is below. The
    # fixture's structured acceptance example observes only the long side, and
    # its absent `expected_short_signal` is UNOBSERVED, never "unsupported" --
    # so the example narrows the EVIDENCE, not the support claim. The
    # imported loop fixture itself is deliberately left untouched: it never
    # registers a design, so its `None` is correct where it lives.
    design = _structured_design().model_copy(
        update={"declared_directions": (Direction.LONG, Direction.SHORT)}
    )
    request = _runtime_request(tmp_path, campaign)
    request = replace(
        request,
        design=design,
        usage_fn=_usage_fn,
        generation=1,
        complexity_score=1.0,
        drive_input=replace(request.drive_input, strategy_id=design.strategy_id),
    )
    compiled: list[bytes] = []
    observed: list[bytes] = []

    def compile_source(source: Path) -> Path:
        if fault == "compile_error":
            raise CompileError("isolated compiler rejection")
        if fault == "launch_error":
            raise CompileLaunchError("isolated compiler unavailable")
        compiled.append(source.read_bytes())
        binary = source.with_suffix(".ex5")
        binary.write_bytes(f"isolated-compiler-invocation-{len(compiled)}".encode())
        if fault == "mid_compile_source":
            source.write_bytes(source.read_bytes() + b"\n// changed during compile")
        return binary

    def diagnostics(binary: Path, _inputs: dict[str, str] | None = None) -> str:
        observed.append(binary.read_bytes())
        return _make_two_bar_verifying_log(conditions={"fast_ma": 1.2345})

    generation = GenerationDeps(
        generate_mq5_fn=lambda *_: (
            "// RTB_DEPENDENCY SMA PERIOD_M15 g_ma_handle 0 1 10\n" + _GOOD_SOURCE
        ),
        compile_fn=compile_source,
        smoke_fn=lambda _: SmokeReport(True, 1),
        diagnostic_backtest_fn=diagnostics,
    )
    verification = VerificationDeps(
        compile_fn=compile_source, smoke_fn=generation.smoke_fn, diagnostic_backtest_fn=diagnostics
    )
    monkeypatch.setattr(
        autonomous,
        "drive_candidate",
        lambda *_: (
            PipelineOutcome(kind=OutcomeKind.INCONCLUSIVE, final_state="GENERATED"),
            None,
        ),
    )
    real_generation = autonomous.run_generation_loop

    def generate_then_tamper(*args, **kwargs):
        result = real_generation(*args, **kwargs)
        root = request.workspace_root / request.design_id
        source = root / "Experts" / f"{design.strategy_id}.mq5"
        if fault == "source":
            source.write_bytes(source.read_bytes() + b"\n// changed after certification")
        elif fault == "missing_source":
            source.unlink()
        elif fault == "binary":
            source.with_suffix(".ex5").write_bytes(b"substituted executable")
        elif fault == "receipt":
            (root / ".rtb-verification/compile-receipt.json").unlink()
        return result

    monkeypatch.setattr(autonomous, "run_generation_loop", generate_then_tamper)

    def run():
        return autonomous.run_autonomous_design_pipeline(
            conn,
            request,
            AutonomousDeps(
                generation=generation,
                verification=verification,
                now_fn=lambda: "2026-08-11T00:00:00Z",
                claim_owner="pytest",
            ),
        )

    if fault is not None:
        if fault == "compile_error":
            outcome = run()
            assert outcome.final_state == "GENERATION_FAILED"
        else:
            error, message = {
                "source": (StaleCompiledArtifactError, "no longer matches"),
                "missing_source": (SourceArtifactMissingError, "authored source"),
                "binary": (StaleCompiledArtifactError, "no longer matches"),
                "receipt": (StaleCompiledArtifactError, "compile receipt"),
                "launch_error": (CompileLaunchError, "isolated compiler unavailable"),
                "mid_compile_source": (StaleCompiledArtifactError, "changed while"),
            }[fault]
            with pytest.raises(error, match=message):
                run()
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == 0
        assert len(compiled) <= 1
        return

    outcome = run()
    assert outcome.final_state == "GENERATED"
    assert len(compiled) == 1
    expected = hashlib.sha256(b"isolated-compiler-invocation-1").hexdigest()
    repository = GenerationAttemptRepository(conn)
    selected = repository.selected(request.candidate_id)
    assert selected.attempt.state == "SUCCEEDED"
    plan = json.loads(selected.seed.plan_json)
    assert plan["authored_source"].endswith(_GOOD_SOURCE)
    assert (
        plan["authored_source_sha256"]
        == hashlib.sha256(plan["authored_source"].encode()).hexdigest()
    )
    assert repository.code_sha256(selected.attempt_id) == expected
    assert StrategyDesignRepository(conn).get(request.design_id).code_sha256 == expected
    receipt = json.loads(
        (
            request.workspace_root / request.design_id / ".rtb-verification/compile-receipt.json"
        ).read_text()
    )
    assert receipt["ex5_sha256"] == expected
    assert receipt["source_sha256"] == hashlib.sha256(compiled[0]).hexdigest()
    assert len(observed) == 2
    assert set(observed) == {b"isolated-compiler-invocation-1"}
