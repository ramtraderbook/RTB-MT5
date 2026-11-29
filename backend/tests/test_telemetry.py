from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.operator_jobs.supervisor import _terminal_job_event
from rtb.orchestrator.models import OutcomeKind, PipelineOutcome
from rtb.orchestrator.service import drive_candidate
from rtb.storage.operator_jobs import OperatorJob
from rtb.telemetry import (
    EventOutcome,
    PipelineEvent,
    RecordingTelemetrySink,
    TelemetryReason,
    emit_safely,
)


def test_pipeline_event_is_canonical_queryable_and_secret_safe() -> None:
    event = PipelineEvent(
        campaign_id="campaign-1",
        candidate_id="candidate-1",
        design_id="design-1",
        job_id=None,
        stage="optimization",
        attempt=2,
        duration_ms=17,
        cost=11,
        outcome=EventOutcome.REFUSED,
        reason=TelemetryReason.GATE_REFUSED,
        profile_sha256="a" * 64,
        evidence_sha256="b" * 64,
    )

    payload = json.loads(event.to_json())
    assert list(payload) == sorted(payload)
    assert payload["reason"] == "gate_refused"
    assert payload["candidate_id"] == "candidate-1"
    assert set(payload) == {
        "attempt",
        "campaign_id",
        "candidate_id",
        "cost",
        "design_id",
        "duration_ms",
        "evidence_sha256",
        "event_version",
        "job_id",
        "outcome",
        "profile_sha256",
        "reason",
        "stage",
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [("attempt", 0), ("duration_ms", -1), ("cost", -1), ("profile_sha256", "secret")],
)
def test_pipeline_event_rejects_invalid_values(field: str, value: object) -> None:
    values: dict[str, object] = {
        "stage": "candidate_pipeline",
        "attempt": 1,
        "duration_ms": 0,
        "outcome": EventOutcome.COMPLETED,
    }
    values[field] = value
    with pytest.raises((TypeError, ValueError)):
        PipelineEvent(**values)  # type: ignore[arg-type]


def test_sink_failure_never_changes_the_domain_result() -> None:
    class BrokenSink:
        def emit(self, event: PipelineEvent) -> None:
            raise RuntimeError("credential=value-must-not-escape")

    event = PipelineEvent(
        stage="candidate_pipeline",
        attempt=1,
        duration_ms=0,
        outcome=EventOutcome.COMPLETED,
    )
    emit_safely(BrokenSink(), event)


def test_drive_candidate_emits_typed_refusal_without_raw_failure(tmp_path: Path) -> None:
    sink = RecordingTelemetrySink()
    clock_values = iter((1_000_000_000, 1_025_000_000))
    drive = SimpleNamespace(
        candidate=SimpleNamespace(candidate_id="candidate-1"),
        campaign=SimpleNamespace(campaign_id="campaign-1"),
        approved=object(),
        design_id="design-1",
        workspace_root=tmp_path,
        deps=object(),
        configs=object(),
        now_fn=lambda: "2026-08-14T00:00:00Z",
        retry_policy=object(),
        tracking=None,
        tick_pin_terminal_dir=object(),
        oos_spend_confirmed=True,
    )
    outcome = PipelineOutcome(
        kind=OutcomeKind.REJECTED_BY_GATE,
        final_state="CANDIDATE_REJECTED",
        stopped_at="optimization",
        failure="provider token=must-not-escape",
        attempts=2,
    )

    actual, _strategy = drive_candidate(
        object(),  # type: ignore[arg-type]
        drive,  # type: ignore[arg-type]
        compose_artifacts_fn=lambda _drive: object(),  # type: ignore[arg-type]
        compose_usage_fn=lambda _drive: SimpleNamespace(optimization_passes=11),
        stage_fn=lambda _stack, _drive, artifact: artifact,  # type: ignore[arg-type]
        resolve_identity_fn=lambda _drive: object(),
        run_pipeline_fn=lambda *_args, **_kwargs: outcome,
        telemetry_sink=sink,
        monotonic_ns=lambda: next(clock_values),
    )

    assert actual is outcome
    assert sink.events == [
        PipelineEvent(
            campaign_id="campaign-1",
            candidate_id="candidate-1",
            design_id="design-1",
            stage="optimization",
            attempt=2,
            duration_ms=25,
            cost=11,
            outcome=EventOutcome.REFUSED,
            reason=TelemetryReason.GATE_REFUSED,
        )
    ]
    assert "token" not in sink.events[0].to_json()


def test_drive_preflights_limit_before_the_deferred_cli_factory(tmp_path, monkeypatch):
    from rtb.orchestrator import limit_dispatch
    from rtb.orchestrator.errors import InputBindingError

    staged = object()
    candidate = SimpleNamespace(candidate_id="candidate-limit")
    approved = object()
    drive = SimpleNamespace(candidate=candidate, campaign=SimpleNamespace(campaign_id="campaign"),
                            approved=approved, design_id="design", workspace_root=tmp_path)
    ran = []

    def refuse(conn, target, subject, artifacts):
        assert target is approved and subject is candidate and artifacts is staged
        ran.append("preflight")
        raise InputBindingError("LIMIT staged binary drift")

    def late_step(*_args):
        pytest.fail("identity resolution or the write-capable factory ran before LIMIT preflight")

    monkeypatch.setattr(limit_dispatch, "verify_limit_dispatch_admission", refuse)
    with pytest.raises(InputBindingError, match="staged binary drift"):
        drive_candidate(
            object(), drive,
            compose_artifacts_fn=lambda _: staged,
            compose_usage_fn=lambda _: SimpleNamespace(optimization_passes=0),
            stage_fn=lambda _stack, _drive, artifact: artifact,
            resolve_identity_fn=late_step, tester_deps_fn=late_step,
        )
    assert ran == ["preflight"]


def test_operator_job_event_uses_persisted_attribution_without_process_details() -> None:
    job = OperatorJob(
        id="job-1",
        kind="drive",
        state="failed",
        candidate_public_id="candidate-1",
        campaign_public_id="campaign-1",
        terminal_id="terminal-secret",
        arguments=("python", "--credential", "must-not-escape"),
        pid=12,
        process_started_at_utc=None,
        executable_path="C:/sensitive/python.exe",
        command_fingerprint=None,
        created_at_utc="2026-08-14T00:00:00Z",
        started_at_utc=None,
        finished_at_utc=None,
        exit_code=1,
        stdout="token=must-not-escape",
        stderr="secret=must-not-escape",
        error="credential=must-not-escape",
        result_path=None,
        owner_kind="windows-job",
        owner_name="sensitive-owner",
    )

    event = _terminal_job_event(job, 9)

    assert event is not None
    assert event.job_id == "job-1"
    assert event.design_id is None
    assert event.reason is TelemetryReason.JOB_FAILED
    encoded = event.to_json()
    assert "must-not-escape" not in encoded
    assert "terminal-secret" not in encoded
