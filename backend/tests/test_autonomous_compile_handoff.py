"""Offline native generation/mint handoff; compiler bytes vary on every call."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

import rtb.orchestrator.autonomous as autonomous
from rtb.flow.deps import GenerationDeps, SmokeReport
from rtb.flow.errors import SourceArtifactMissingError, StaleCompiledArtifactError
from rtb.flow.models import Direction, StrategyDesign
from rtb.flow.verification import VerificationDeps
from rtb.orchestrator.models import (
    AutonomousDeps,
    AutonomousOutcome,
    AutonomousOutcomeKind,
    AutonomousRequest,
    OutcomeKind,
    PipelineOutcome,
)
from rtb.storage.campaigns import ExecutionProfileRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.errors import CompileError, CompileLaunchError
from tests.test_flow_generation import (
    _GOOD_SOURCE,
    _evidence_bytes,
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


# -- JD-001 (`odd/tasks/initial-authoring-corrections.md`, round 1): the
# end-to-end proof that a profile-bound design interrupted between a
# SUCCEEDED generation and its mint resumes THAT generation. The wiring
# below is deliberately separate from the fault taxonomy above (which is
# about tampering with a FRESH attempt's artifacts): here generation runs
# once, mint is withheld, and every instrumented effect is tagged with the
# stage that asked for it -- generation and mint diagnostics are counted
# separately because only a RE-RUN generation is the defect.
_GENERATION = "generation"
_MINT = "mint"


def _authority_state(conn: sqlite3.Connection) -> tuple[list[tuple], ...]:
    """Every persisted generation-authority row, for whole-state comparison."""
    return (
        conn.execute(
            "SELECT attempt_id,design_id,candidate_key,ordinal,generation_input_sha256,state,"
            "terminal_at_utc FROM generation_attempts ORDER BY ordinal"
        ).fetchall(),
        conn.execute(
            "SELECT attempt_id,source_sha256,plan_sha256,seed_sha256 FROM generation_seeds"
        ).fetchall(),
        conn.execute(
            "SELECT attempt_id,seed_sha256,ex5_sha256 FROM generation_code_authorities"
        ).fetchall(),
        conn.execute("SELECT candidate_key,attempt_id FROM successful_generations").fetchall(),
    )


@dataclass
class _ResumeHandoff:
    """One profile-bound handoff whose mint can be withheld on demand."""

    conn: sqlite3.Connection
    request: AutonomousRequest
    design: StrategyDesign
    generation: GenerationDeps
    verification: VerificationDeps
    calls: list[tuple[str, str]]
    mint_enabled: list[bool]

    @property
    def root(self) -> Path:
        return self.request.workspace_root / self.request.design_id

    def run(self) -> AutonomousOutcome:
        return autonomous.run_autonomous_design_pipeline(
            self.conn,
            self.request,
            AutonomousDeps(
                generation=self.generation,
                verification=self.verification,
                now_fn=lambda: "2026-08-11T00:00:00Z",
                claim_owner="pytest",
            ),
        )

    def stages_for(self, kind: str) -> list[str]:
        return [owner for owner, recorded in self.calls if recorded == kind]


def _resume_handoff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _ResumeHandoff:
    conn, campaign = _runtime_database(tmp_path / "resume-handoff.sqlite3")
    ExecutionProfileRepository(conn).bind_once(
        campaign.id,
        profile=_v2_binding(_v2_payload(_profile())),
        recorded_at_utc="2026-08-11T00:00:00Z",
    )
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
    calls: list[tuple[str, str]] = []
    stage: list[str] = []
    compiled: list[bytes] = []
    mint_enabled = [True]

    def note(kind: str) -> None:
        calls.append((stage[-1] if stage else "outside", kind))

    def staged(name: str, effect: Any, *args: Any, **kwargs: Any) -> Any:
        stage.append(name)
        try:
            return effect(*args, **kwargs)
        finally:
            stage.pop()

    def generate_mq5(*_args: object) -> str:
        note("codegen")
        return "// RTB_DEPENDENCY SMA PERIOD_M15 g_ma_handle 0 1 10\n" + _GOOD_SOURCE

    def compile_source(source: Path) -> Path:
        compiled.append(source.read_bytes())
        note("compile")
        binary = source.with_suffix(".ex5")
        binary.write_bytes(f"isolated-compiler-invocation-{len(compiled)}".encode())
        return binary

    def diagnostics(binary: Path, _inputs: dict[str, str] | None = None) -> str:
        note("diagnostic")
        return _make_two_bar_verifying_log(conditions={"fast_ma": 1.2345})

    def smoke(_binary: Path) -> SmokeReport:
        note("smoke")
        return SmokeReport(True, 1)

    generation = GenerationDeps(
        generate_mq5_fn=generate_mq5,
        compile_fn=compile_source,
        smoke_fn=smoke,
        diagnostic_backtest_fn=diagnostics,
    )
    verification = VerificationDeps(
        compile_fn=compile_source, smoke_fn=smoke, diagnostic_backtest_fn=diagnostics
    )
    real_generation = autonomous.run_generation_loop
    real_mint = autonomous.freeze_and_mint

    def tracked_generation(*args: Any, **kwargs: Any) -> Any:
        return staged(_GENERATION, real_generation, *args, **kwargs)

    def tracked_mint(*args: Any, **kwargs: Any) -> dict[str, object]:
        # A mint rejection is one of the two documented ways a design stays
        # DRAFTED with a SUCCEEDED generation attempt behind it -- the
        # pre-mint interruption window JD-001 is about.
        if not mint_enabled[0]:
            return {"status": "rejected"}
        return staged(_MINT, real_mint, *args, **kwargs)

    monkeypatch.setattr(autonomous, "run_generation_loop", tracked_generation)
    monkeypatch.setattr(autonomous, "freeze_and_mint", tracked_mint)
    monkeypatch.setattr(
        autonomous,
        "drive_candidate",
        lambda *_: (
            PipelineOutcome(kind=OutcomeKind.INCONCLUSIVE, final_state="GENERATED"),
            None,
        ),
    )
    return _ResumeHandoff(
        conn=conn,
        request=request,
        design=design,
        generation=generation,
        verification=verification,
        calls=calls,
        mint_enabled=mint_enabled,
    )


def _stage_seeded_crash(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """Stage the `SEEDED` + committed-code-authority interruption window.

    SYNTHETIC, and only about the window: no process is killed and no real
    compiler/MT5 is involved. The failure is raised from the repository's own
    success write, so it lands exactly between the committed code authority and
    the success status, and the non-success write keeps failing so `_abort()`'s
    cleanup (the `.ex5` unlink and the aborted manifest) cannot run -- which is
    the observable shape a killed process leaves behind. Clearing `blocked`
    afterwards restores normal transitions for the resume.
    """
    real_success = GenerationAttemptRepository.finish_success
    real_non_success = GenerationAttemptRepository.finish_non_success
    state = {"crash": True, "blocked": True}

    def crashing_success(self: GenerationAttemptRepository, **kwargs: Any) -> Any:
        if state["crash"]:
            state["crash"] = False
            raise RuntimeError("simulated generation crash after code authority")
        return real_success(self, **kwargs)

    def blocked_non_success(self: GenerationAttemptRepository, **kwargs: Any) -> Any:
        if state["blocked"]:
            raise RuntimeError("simulated crash: cleanup bookkeeping never ran")
        return real_non_success(self, **kwargs)

    monkeypatch.setattr(GenerationAttemptRepository, "finish_success", crashing_success)
    monkeypatch.setattr(GenerationAttemptRepository, "finish_non_success", blocked_non_success)
    return state


@pytest.mark.parametrize("window", ["rejected_mint", "seeded_crash"])
@pytest.mark.parametrize("receipt_fault", [None, "receipt_missing", "receipt_drifted"])
def test_certified_crash_window_resumes_and_mints_the_original_binary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    window: str,
    receipt_fault: str | None,
) -> None:
    """Either pre-mint interruption resumes into exactly one minted candidate.

    `rejected_mint` interrupts after certification completed; `seeded_crash`
    interrupts between the committed code authority and the success status.
    Both must purge nothing, recompile nothing, and mint the EX5 the
    interrupted run had already sealed.
    """
    subject = _resume_handoff(tmp_path, monkeypatch)
    subject.mint_enabled[0] = False
    crashed = _stage_seeded_crash(monkeypatch) if window == "seeded_crash" else None

    if crashed is None:
        interrupted = subject.run()
        assert interrupted.kind is AutonomousOutcomeKind.INCONCLUSIVE
        assert interrupted.final_state == "DRAFTED"
        assert interrupted.candidate_id is None
        interrupted_state = "SUCCEEDED"
    else:
        with pytest.raises(RuntimeError, match="simulated generation crash"):
            subject.run()
        crashed["blocked"] = False
        interrupted_state = "SEEDED"
    assert StrategyDesignRepository(subject.conn).get(subject.request.design_id).status == (
        "DRAFTED"
    )
    assert subject.conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == 0
    # The interrupted run's own generation callbacks, in order. Snapshotted
    # rather than assumed empty: the recorder is cumulative across every
    # invocation of this subject, so a later `calls == []` would compare
    # against the FIRST generation's own work instead of the resume's.
    first_generation = [
        (_GENERATION, "codegen"),
        (_GENERATION, "compile"),
        (_GENERATION, "smoke"),
        (_GENERATION, "diagnostic"),
    ]
    assert subject.calls == first_generation

    repository = GenerationAttemptRepository(subject.conn)
    attempt = repository.latest(subject.request.design_id)
    assert attempt is not None and attempt.state == interrupted_state
    expected = hashlib.sha256(b"isolated-compiler-invocation-1").hexdigest()
    assert repository.code_sha256(attempt.attempt_id) == expected
    evidence = _evidence_bytes(subject.root)

    assert subject.run().final_state == "DRAFTED"
    assert subject.calls == first_generation
    assert _evidence_bytes(subject.root) == evidence
    assert '"status": "generated"' in (subject.root / "manifest.json").read_text()
    certified_authority = _authority_state(subject.conn)
    certified = repository.selected(subject.request.candidate_id)
    assert certified.attempt_id == attempt.attempt_id

    if receipt_fault is not None:
        receipt = subject.root / ".rtb-verification" / "compile-receipt.json"
        if receipt_fault == "receipt_missing":
            receipt.unlink()
        else:
            receipt.write_bytes(b"{}")
        with pytest.raises(StaleCompiledArtifactError):
            subject.mint_enabled[0] = True
            subject.run()
        assert subject.conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == 0
        assert subject.calls == first_generation
        assert _authority_state(subject.conn) == certified_authority
        return

    subject.mint_enabled[0] = True
    minted = subject.run()
    assert minted.final_state == "GENERATED"
    assert minted.candidate_id == subject.request.candidate_id
    assert subject.calls == [*first_generation, (_MINT, "diagnostic")]
    assert subject.stages_for("codegen") == [_GENERATION]
    assert subject.stages_for("compile") == [_GENERATION]
    assert subject.stages_for("smoke") == [_GENERATION]
    assert subject.stages_for("diagnostic") == [_GENERATION, _MINT]
    assert _evidence_bytes(subject.root) == evidence
    assert _authority_state(subject.conn) == certified_authority
    assert repository.selected(subject.request.candidate_id).attempt_id == attempt.attempt_id
    assert StrategyDesignRepository(subject.conn).get(subject.request.design_id).code_sha256 == (
        expected
    )
