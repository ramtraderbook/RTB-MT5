"""Focused SC2 tests for the IS-only operator checkpoint's own label surfaces.

Two surfaces are pinned here, and neither substitutes for the other:

1. the launcher's pause recorder must file the checkpoint under
   `in-sample-checkpoint`, never under `screening-decision` (a screening pause
   happens AFTER M1 robustness and asks about Model4 continuation; this one
   happens at persisted `BACKTESTED` and asks whether to spend anything);
2. the native classifier accepts ONE document shape, so neither checkpoint's
   document can satisfy the other's classifier.

Everything here is synthetic: in-memory SQLite or plain JSON. No MT5, no native
opt-in, no operational database, no tester dispatch. A classifier accepting an
exactly-shaped document is NOT evidence that any MQL5 source compiled or that an
EURUSD backtest ran.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from rtb.operator_jobs.native_outcome import (
    NativeOperatorDecisionRequired,
    classify_native_in_sample_checkpoint,
    classify_native_operator_decision_required,
)
from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
from rtb.orchestrator.models import OutcomeKind, PipelineOutcome
from rtb.storage.operator_jobs import OperatorJobProgressRepository, OperatorJobRepository
from rtb.storage.schema import apply_migrations

_CANDIDATE = "20261021-eurusd-h1-bb-atr-001-c001"
_CAMPAIGN = "20261021-eurusd-h1-bb-atr-001"


def _document(**overrides: object) -> dict[str, object]:
    """The exact native `stop_after_in_sample` pause document."""
    document: dict[str, object] = {
        "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
        "candidate_id": _CANDIDATE, "campaign_id": _CAMPAIGN,
        "retry_hint": "confirm-in-sample-checkpoint", "divergence_incident_id": None,
        "final_state": "BACKTESTED", "stopped_at": "BACKTESTED",
    }
    document.update(overrides)
    return document


def _classify(document: dict[str, object], **overrides: object) -> object:
    fields: dict[str, object] = {
        "state": "succeeded", "exit_code": 0, "stdout": json.dumps(document),
        "candidate_id": _CANDIDATE, "campaign_id": _CAMPAIGN,
    }
    fields.update(overrides)
    return classify_native_in_sample_checkpoint(**fields)  # type: ignore[arg-type]


class TestInSampleCheckpointClassifierAcceptsOnlyItsOwnDocument:
    """Post-behaviour-witness coverage; the RED witness is the mission projection.

    Staged AFTER that RED because the classifier did not exist during it, and a
    missing-import failure is not a behavioural RED.
    """

    def test_exact_document_is_accepted(self) -> None:
        assert isinstance(_classify(_document()), NativeOperatorDecisionRequired)

    @pytest.mark.parametrize(
        "overrides",
        (
            {"final_state": "OPTIMIZED"}, {"stopped_at": "OPTIMIZED"},
            {"final_state": "BACKTESTED", "stopped_at": "COMPILED"},
            {"retry_hint": "screening-continue"}, {"retry_hint": "confirm-oos-spend"},
            {"retry_hint": None}, {"divergence_incident_id": 7},
            {"kind": "INCONCLUSIVE"}, {"kind": None},
        ),
    )
    def test_mismatched_documents_refuse(self, overrides: dict[str, object]) -> None:
        assert _classify(_document(**overrides)) is None

    def test_divergence_incident_key_must_be_present(self) -> None:
        document = _document()
        del document["divergence_incident_id"]
        assert _classify(document) is None

    @pytest.mark.parametrize(("document_exit", "job_exit"), [(True, 0), (0, True)])
    def test_exit_code_is_never_a_bool(self, document_exit: object, job_exit: object) -> None:
        """`bool` subclasses `int`, so `True` would satisfy `== 0`-style checks."""
        assert _classify(_document(exit_code=document_exit), exit_code=job_exit) is None

    def test_subjects_and_job_state_must_match_exactly(self) -> None:
        assert _classify(_document(candidate_id="other")) is None
        assert _classify(_document(campaign_id="other")) is None
        for state in ("failed", "refused", "lost", "running"):
            assert _classify(_document(), state=state) is None
        for exit_code in (1, 3, 4):
            assert _classify(_document(), exit_code=exit_code) is None

    @pytest.mark.parametrize("stdout", ("", "not json", "[]", "null", '"text"'))
    def test_malformed_stdout_refuses(self, stdout: str) -> None:
        assert _classify(_document(), stdout=stdout) is None

    def test_the_two_checkpoints_never_accept_each_other(self) -> None:
        screening = _document(
            retry_hint="screening-continue", final_state="OPTIMIZED", stopped_at="OPTIMIZED"
        )
        assert _classify(screening) is None
        assert classify_native_operator_decision_required(
            state="succeeded", exit_code=0, stdout=json.dumps(_document()),
            candidate_id=_CANDIDATE, campaign_id=_CAMPAIGN,
        ) is None
        # Existing screening acceptance is unchanged by this unit.
        assert isinstance(
            classify_native_operator_decision_required(
                state="succeeded", exit_code=0, stdout=json.dumps(screening),
                candidate_id=_CANDIDATE, campaign_id=_CAMPAIGN,
            ),
            NativeOperatorDecisionRequired,
        )


def _running_job(conn: sqlite3.Connection):
    deadline = (datetime.now(UTC) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="terminal", arguments=("python",), deadline_at_utc=deadline,
    )
    repository.mark_running(
        job.id, pid=1, process_started_at_utc="2026-08-26T10:00:00Z",
        executable="python.exe", fingerprint="f" * 64,
    )
    return job


def _recorded_pause(monkeypatch, **overrides: object):
    from rtb.orchestrator.__main__ import _record_operator_decision_pause

    fields: dict[str, object] = {
        "kind": OutcomeKind.OPERATOR_DECISION_REQUIRED, "final_state": "BACKTESTED",
        "stopped_at": "BACKTESTED", "retry_hint": "confirm-in-sample-checkpoint",
    }
    fields.update(overrides)
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job = _running_job(conn)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, str(job.owner_name))
    _record_operator_decision_pause(conn, PipelineOutcome(**fields))  # type: ignore[arg-type]
    return OperatorJobProgressRepository(conn).history(job.id)[-1]


class TestRecordOperatorDecisionPauseInSampleCheckpoint:
    """RED (SC2): an unrecognised retry hint fell through to the screening branch,
    so this checkpoint was recorded as `screening-decision`."""

    def test_in_sample_checkpoint_pause_is_not_labelled_screening(self, monkeypatch):
        record = _recorded_pause(monkeypatch)

        assert (record.activity_id, record.phase, record.total_units) == (
            "in-sample-checkpoint", "COMPLETE", 1,
        )
        assert "screening" not in record.unit.lower()
        assert "in-sample" in record.unit.lower()

    def test_true_wfo_budget_pause_is_not_labelled_screening(self, monkeypatch):
        record = _recorded_pause(
            monkeypatch, final_state="OPTIMIZED", stopped_at="OPTIMIZED",
            retry_hint="true-walk-forward-budget-unavailable",
        )
        assert record.activity_id == "true-walk-forward-budget"
        assert "budget" in record.unit.lower()
        assert "screening" not in record.unit.lower()

    def test_screening_hint_still_records_the_screening_pause(self, monkeypatch):
        """Control: the pre-existing screening branch is unchanged."""
        record = _recorded_pause(
            monkeypatch, final_state="OPTIMIZED", stopped_at="OPTIMIZED",
            retry_hint="screening-continue",
        )

        assert record.activity_id == "screening-decision"
        assert "screening" in record.unit.lower()
