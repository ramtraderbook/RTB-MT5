# ruff: noqa: E501
from __future__ import annotations

import dataclasses
import hashlib
import json
from argparse import Namespace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import rtb.orchestrator.driver as production_driver
from rtb.api.routes.campaigns import _professional_evidence_projection
from rtb.broker_clock import BrokerClock
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.staged_optimization_gate import evaluate_funnel_selection_gate
from rtb.campaign.states import CandidateState
from rtb.causality import AuthenticatedCausalityEnvelope, CausalityEvidenceRepository
from rtb.causality.models import (
    CausalDependency,
    CausalityVerdict,
    CausalObservation,
    StrategyCausalityMetadata,
)
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.__main__ import _build_tester_deps, _now_utc_iso
from rtb.orchestrator.errors import InputBindingError
from rtb.orchestrator.models import (
    CandidateArtifacts,
    OperatorDecisionRequiredError,
    OutcomeKind,
    TrueWalkForwardInconclusiveError,
)
from rtb.orchestrator.producers import (
    ExploratoryBoundaryExecution,
    OwnedMt5ProfessionalBoundary,
    ProfessionalBoundaryExecution,
    _analyze_closed_bar_divergence,
    _canonicalize_divergence_value,
    _causal_diagnostic_bundle,
    _diagnostic_divergence,
    _professional_journal_date_stamp,
    _professional_journal_path,
    _reservation,
    build_final_oos_producer,
    build_revalidation_producer,
)
from rtb.orchestrator.professional import DiagnosticExecution, _metadata_from_log
from rtb.orchestrator.staged_optimization import run_funnel_selection
from rtb.owned_process import (
    OwnedProcessMetadata,
    owned_artifact_composite_sha256,
    seal_post_run_artifacts,
    snapshot_spawn_origin,
)
from rtb.registry.models import Mode
from rtb.storage.campaigns import (
    CandidateBacktestRepository,
    CandidateCausalAuthority,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.db import connect
from rtb.storage.divergence_decisions import (
    DIVERGENCE_CANONICAL_BUDGET_BYTES,
    DIVERGENCE_MAX_COLLECTION_ITEMS,
    DivergenceDecisionRepository,
    canonical_divergence_material,
)
from rtb.storage.evidence import (
    FinalOosRepository,
    ProfessionalAttemptRepository,
    StagedOptimizationRepository,
)
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.tester.attestation import (
    DependencyObservation,
    MarketDivergenceEvidence,
    TickStreamEvidence,
)
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from rtb.tester.professional_profile import canonical_symbol_contract_sha256
from rtb.tester.receipt import DatasetAttestation, EffectiveTesterConfiguration, PostRunEvidence
from rtb.tester.receipt import TesterExecutionReceipt as ExecutionReceipt
from rtb.tester.tick_divergence import DailyReachability
from rtb.tester.tickdata import (
    DatasetWindow,
    EvaluationDatasetManifestV2,
    canonical_evaluation_manifest_json,
    require_evaluation_window,
)
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode
from tests import test_orchestrator_driver as driver
from tests.test_professional_evidence import (
    _DEFAULT_POST_RUN_EVIDENCE,
    _DEFAULT_RESERVATION,
    _profile,
    _receipt,
)
from tests.test_professional_receipts import (
    _causal_authority,
    _database,
    _execution,
    _run_diagnostic,
)
from tests.test_staged_optimization_resume import _policy


def test_diagnostic_execution_preserves_immutable_report_payload() -> None:
    """Accepted Model4 evidence must retain the parsed report for later ingestion."""
    payload = {"metrics": {"total_net_profit": 1.0}, "deals": []}

    execution = DiagnosticExecution(
        receipt=object(), diagnostic_log=b"", report_payload=payload
    )

    assert execution.report_payload == payload


@pytest.mark.parametrize("confirmation", [{}, {"oos_spend_confirmed": False}, {"oos_spend_confirmed": None}, {"oos_spend_confirmed": 1}])
@pytest.mark.parametrize("stage_name", ["final-oos", "renamed-holdout-stage"])
def test_final_oos_reservation_requires_confirmation_before_authority_access(confirmation, stage_name, monkeypatch):
    monkeypatch.setattr(FinalOosRepository, "STAGE", stage_name, raising=False)
    # None dependencies make any access before the consent guard fail the test.
    with pytest.raises(OperatorDecisionRequiredError) as stopped:
        _reservation(
            None, None, None, None, None,
            stage=FinalOosRepository.STAGE, ordinal=1, from_date=None, to_date=None,
            **confirmation,
        )
    assert stopped.value.retry_hint == "confirm-oos-spend"


def test_final_oos_producer_requires_explicit_operator_answer():
    def boundary(**_kwargs):
        pytest.fail("construction must not execute OOS")
    with pytest.raises(TypeError, match="oos_spend_confirmed"):
        build_final_oos_producer(boundary)
    for answer in (None, 1, "true"):
        with pytest.raises(TypeError, match="oos_spend_confirmed"):
            build_final_oos_producer(boundary, oos_spend_confirmed=answer)
    for answer in (False, True):
        assert callable(build_final_oos_producer(boundary, oos_spend_confirmed=answer))


@pytest.fixture(autouse=True)
def _professional_evidence_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def test_revalidation_preserves_true_wfo_inconclusive_over_committed_technical_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A true-WFO stop must not acquire the retry-authorized classification."""
    class Connection:
        @staticmethod
        def execute(*_args):
            return SimpleNamespace(
                fetchone=lambda: (
                    '{"shortlist":[{"parameters_json":"{}","ordinal":1,'
                    '"quantized_objective":1.0}]}',
                    "promotion",
                )
            )

    technical_shape = SimpleNamespace(
        ordinal=1, shortlist_position=1, retry_ordinal=1,
        state="COMMITTED", verdict="INCONCLUSIVE", receipt_json=None,
    )
    ledger_calls = 0

    def ledger(**_kwargs):
        nonlocal ledger_calls
        ledger_calls += 1
        attempts = () if ledger_calls == 1 else (technical_shape,)
        return SimpleNamespace(attempts=attempts)

    monkeypatch.setattr(
        "rtb.orchestrator.producers.ExecutionFidelityRepository",
        lambda _conn: SimpleNamespace(
            require=lambda _campaign_id: SimpleNamespace(shortlist_size=1)
        ),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.FunnelCalibrationRepository",
        lambda _conn: SimpleNamespace(
            outcome=lambda _candidate_id: None,
            get_attempt=lambda _candidate_id, _position: None,
        ),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.require_funnel_selection_authority",
        lambda _conn, _candidate_id: SimpleNamespace(promotion_sha256="promotion"),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.ExecutionProfileRepository",
        lambda _conn: SimpleNamespace(
            project_for_campaign=lambda _campaign_id: SimpleNamespace(profile_id=1),
            runtime_projection=lambda _profile_id: SimpleNamespace(
                runtime_profile=SimpleNamespace(require_professional_decisive=lambda: None)
            ),
        ),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.CandidateCausalAuthorityRepository",
        lambda _conn: SimpleNamespace(require=lambda _candidate_id: object()),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.ProfessionalAttemptRepository",
        lambda _conn: SimpleNamespace(ledger=ledger),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.load_professional_evidence_authority",
        lambda **_k: object(),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.ProfessionalEvidenceCoordinator", lambda *_args: object(),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.CausalityEvidenceRepository", lambda *_args: object(),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.objective_from_config", lambda _config: lambda _point: 1.0,
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers._reservation", lambda *_args, **_kwargs: object(),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.run_attested_diagnostic",
        lambda **_kwargs: (_ for _ in ()).throw(TrueWalkForwardInconclusiveError("write-once WFO")),
    )

    produce = build_revalidation_producer(boundary=lambda **_kwargs: pytest.fail("spawned"))
    with pytest.raises(TrueWalkForwardInconclusiveError, match="write-once WFO"):
        produce(
            conn=Connection(), approved=object(), campaign=SimpleNamespace(
                id=1, campaign_id="campaign", train_start_utc="2026-01-01T00:00:00Z",
                validation_end_utc="2026-02-01T00:00:00Z",
            ),
            candidate=SimpleNamespace(id=1), artifacts=object(), optimization_config=object(),
            execution_fidelity=SimpleNamespace(shortlist_size=1), now_fn=lambda: "now",
        )


def test_professional_journal_date_uses_host_local_calendar_day() -> None:
    local_evening = datetime(
        2026, 8, 19, 17, 1, tzinfo=timezone(-timedelta(hours=7))
    )

    assert _professional_journal_date_stamp(local_evening) == "20260819"


def test_revalidation_retry_two_uses_fresh_sequence_identity_and_calibration_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retry two is a new claimed dispatch, not a replay of retry one."""
    policy = SimpleNamespace(shortlist_size=1)
    prior = SimpleNamespace(ordinal=1, shortlist_position=1, retry_ordinal=1,
                            verdict="INCONCLUSIVE", receipt_json=None, state="COMMITTED")
    rows = [prior]
    calls: list[dict[str, object]] = []
    calibration_rows: list[dict[str, object]] = []

    class Connection:
        def execute(self, sql, *_args):
            if "staged_promotions" in sql:
                return SimpleNamespace(fetchone=lambda: (
                    '{"shortlist":[{"parameters_json":"{}","ordinal":7,"quantized_objective":1.0}]}',
                    "promotion",
                ))
            return SimpleNamespace(fetchone=lambda: ("retry-2", '{"max_drawdown":1,"net_profit":2,"total_trades":3}', "receipt"))

    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionFidelityRepository", lambda _c: SimpleNamespace(require=lambda _id: policy))
    monkeypatch.setattr("rtb.orchestrator.producers.FunnelCalibrationRepository", lambda _c: SimpleNamespace(
        outcome=lambda _id: None, get_attempt=lambda _id, _position: None,
        append_attempt=lambda **kwargs: calibration_rows.append(kwargs), finalize=lambda **_k: None))
    monkeypatch.setattr("rtb.orchestrator.producers.require_funnel_selection_authority", lambda *_: SimpleNamespace(promotion_sha256="promotion"))
    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionProfileRepository", lambda _c: SimpleNamespace(
        project_for_campaign=lambda _id: SimpleNamespace(profile_id=1), runtime_projection=lambda _id: SimpleNamespace(runtime_profile=SimpleNamespace(require_professional_decisive=lambda: None))))
    monkeypatch.setattr("rtb.orchestrator.producers.CandidateCausalAuthorityRepository", lambda _c: SimpleNamespace(require=lambda _id: object()))
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalAttemptRepository", lambda _c: SimpleNamespace(has_authority=lambda: True, ledger=lambda **_k: SimpleNamespace(attempts=tuple(rows))))
    monkeypatch.setattr("rtb.orchestrator.producers.load_professional_evidence_authority", lambda **_k: object())
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalEvidenceCoordinator", lambda *_: object())
    monkeypatch.setattr("rtb.orchestrator.producers.CausalityEvidenceRepository", lambda *_: object())
    monkeypatch.setattr("rtb.orchestrator.producers.objective_from_config", lambda _c: lambda _p: 2.0)
    reservations: list[object] = []
    monkeypatch.setattr("rtb.orchestrator.producers._reservation", lambda *_a, **kw: reservations.append(kw) or object())
    monkeypatch.setattr("rtb.orchestrator.producers.TesterExecutionReceipt.from_json", lambda _r: object())

    def run(**kwargs):
        calls.append(kwargs)
        rows.append(SimpleNamespace(ordinal=2, shortlist_position=1, retry_ordinal=2,
                                    verdict="PASS", receipt_json="receipt", state="COMMITTED"))
        return SimpleNamespace(verdict=CausalityVerdict.PASS)
    monkeypatch.setattr("rtb.orchestrator.producers.run_attested_diagnostic", run)

    outcome = build_revalidation_producer(lambda **_k: pytest.fail("boundary should be mocked"))(
        conn=Connection(), approved=object(), campaign=SimpleNamespace(id=1, campaign_id="c", train_start_utc="2026-01-01T00:00:00Z", validation_end_utc="2026-02-01T00:00:00Z"),
        candidate=SimpleNamespace(id=1), artifacts=object(), optimization_config=object(), execution_fidelity=policy, now_fn=lambda: "now",
    )
    assert (calls[0]["ordinal"], calls[0]["shortlist_position"], calls[0]["retry_ordinal"]) == (2, 1, 2)
    assert reservations[0]["ordinal"] == 2
    assert calibration_rows[0]["professional_attempt_id"] == "retry-2"
    assert outcome.selected_shortlist_position == 1


def _revalidation_producer_harness(
    monkeypatch: pytest.MonkeyPatch,
    *,
    causal_results: list[object | None],
    scores: list[float | None],
) -> tuple[object, list[dict[str, object]], list[str]]:
    """Build one ordered revalidation run with controlled causal and score evidence."""
    policy = SimpleNamespace(shortlist_size=len(causal_results))
    rows: list[object] = []
    calibrations: list[dict[str, object]] = []
    finalizations: list[str] = []

    class Connection:
        def execute(self, sql, *_args):
            if "staged_promotions" in sql:
                shortlist = [
                    {
                        "parameters_json": json.dumps({"period": position}),
                        "ordinal": position,
                        "quantized_objective": float(position),
                    }
                    for position in range(1, len(causal_results) + 1)
                ]
                return SimpleNamespace(fetchone=lambda: (json.dumps({"shortlist": shortlist}), "promotion"))
            position = next(item.shortlist_position for item in rows[::-1])
            return SimpleNamespace(
                fetchone=lambda: (
                    f"attempt-{position}",
                    '{"max_drawdown":1,"net_profit":2,"total_trades":3}',
                    "receipt",
                )
            )

    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionFidelityRepository", lambda _c: SimpleNamespace(require=lambda _id: policy))
    monkeypatch.setattr("rtb.orchestrator.producers.FunnelCalibrationRepository", lambda _c: SimpleNamespace(
        outcome=lambda _id: None,
        get_attempt=lambda _id, _position: None,
        append_attempt=lambda **kwargs: calibrations.append(kwargs),
        finalize=lambda **kwargs: finalizations.append(kwargs["outcome"]),
    ))
    monkeypatch.setattr("rtb.orchestrator.producers.require_funnel_selection_authority", lambda *_: SimpleNamespace(promotion_sha256="promotion"))
    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionProfileRepository", lambda _c: SimpleNamespace(
        project_for_campaign=lambda _id: SimpleNamespace(profile_id=1),
        runtime_projection=lambda _id: SimpleNamespace(
            runtime_profile=SimpleNamespace(require_professional_decisive=lambda: None)
        ),
    ))
    monkeypatch.setattr("rtb.orchestrator.producers.CandidateCausalAuthorityRepository", lambda _c: SimpleNamespace(require=lambda _id: object()))
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalAttemptRepository", lambda _c: SimpleNamespace(ledger=lambda **_k: SimpleNamespace(attempts=tuple(rows))))
    monkeypatch.setattr("rtb.orchestrator.producers.load_professional_evidence_authority", lambda **_k: object())
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalEvidenceCoordinator", lambda *_args: object())
    monkeypatch.setattr("rtb.orchestrator.producers.CausalityEvidenceRepository", lambda *_args: object())
    score_values = iter(scores)
    monkeypatch.setattr("rtb.orchestrator.producers.objective_from_config", lambda _c: lambda _p: next(score_values))
    monkeypatch.setattr("rtb.orchestrator.producers._reservation", lambda *_a, **_kw: object())
    monkeypatch.setattr("rtb.orchestrator.producers.TesterExecutionReceipt.from_json", lambda _r: object())
    causal_values = iter(causal_results)

    def run(**kwargs):
        position = kwargs["shortlist_position"]
        rows.append(SimpleNamespace(
            ordinal=kwargs["ordinal"], shortlist_position=position,
            retry_ordinal=kwargs["retry_ordinal"], verdict="PASS", receipt_json="receipt",
            state="COMMITTED",
        ))
        return next(causal_values)

    monkeypatch.setattr("rtb.orchestrator.producers.run_attested_diagnostic", run)
    outcome = build_revalidation_producer(lambda **_k: pytest.fail("boundary should be mocked"))(
        conn=Connection(), approved=object(),
        campaign=SimpleNamespace(id=1, campaign_id="c", train_start_utc="2026-01-01T00:00:00Z", validation_end_utc="2026-02-01T00:00:00Z"),
        candidate=SimpleNamespace(id=1), artifacts=object(), optimization_config=object(),
        execution_fidelity=policy, now_fn=lambda: "now",
    )
    return outcome, calibrations, finalizations


_REVALIDATION_CAUSAL_CASES = {
    verdict: (SimpleNamespace(verdict=verdict), verdict is CausalityVerdict.PASS)
    for verdict in CausalityVerdict
}


def test_revalidation_causal_verdict_matrix_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every causal enum member is reachable and only PASS promotes the point."""
    assert set(_REVALIDATION_CAUSAL_CASES) == set(CausalityVerdict)
    for causal, expected_pass in _REVALIDATION_CAUSAL_CASES.values():
        outcome, calibrations, finalizations = _revalidation_producer_harness(
            monkeypatch, causal_results=[causal], scores=[1.0],
        )
        assert calibrations[0]["verdict"] == ("PASS" if expected_pass else "FAIL")
        assert finalizations == (["FIRST_PASS"] if expected_pass else ["NONE_PASS"])
        assert outcome.verdict == ("PASS" if expected_pass else "FAIL")


@pytest.mark.parametrize(
    ("causal", "score"),
    ((None, 1.0), (SimpleNamespace(verdict=CausalityVerdict.PASS), None)),
)
def test_revalidation_requires_causal_evidence_and_selectable_score(
    monkeypatch: pytest.MonkeyPatch,
    causal: object | None,
    score: float | None,
) -> None:
    outcome, calibrations, finalizations = _revalidation_producer_harness(
        monkeypatch, causal_results=[causal], scores=[score],
    )

    assert calibrations[0]["verdict"] == "FAIL"
    assert finalizations == ["NONE_PASS"]
    assert outcome.verdict == "FAIL"


def test_revalidation_reject_records_fail_and_advances_to_position_two(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcome, calibrations, finalizations = _revalidation_producer_harness(
        monkeypatch,
        causal_results=[
            SimpleNamespace(verdict=CausalityVerdict.REJECT),
            SimpleNamespace(verdict=CausalityVerdict.PASS),
        ],
        scores=[1.0, 1.0],
    )

    assert [(item["shortlist_position"], item["verdict"]) for item in calibrations] == [
        (1, "FAIL"), (2, "PASS"),
    ]
    assert finalizations == ["SECOND_PASS"]
    assert outcome.selected_shortlist_position == 2


def test_revalidation_reject_then_pass_persists_only_second_position_causality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rejected first shortlist point must not occupy the winner's causal slot."""
    conn = _database()
    profile = _profile()
    profile_id = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (1,4,?,?,?) RETURNING id",
        (profile.canonical_json(), profile.canonical_sha256(), "2026-08-14T00:00:00Z"),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO campaign_execution_profiles "
        "(campaign_id,profile_id,recorded_at_utc) VALUES (1,?,?)",
        (profile_id, "2026-08-14T00:00:00Z"),
    )
    authority = dataclasses.replace(
        _causal_authority(), campaign_profile_sha256=profile.canonical_sha256()
    )
    CandidateCausalAuthorityRepository(conn).put_once(authority)
    policy = SimpleNamespace(shortlist_size=2)
    calibrations: list[dict[str, object]] = []
    finalizations: list[str] = []
    shortlist = {
        "shortlist": [
            {"parameters_json": "{\"period\":1}", "ordinal": 1, "quantized_objective": 2.0},
            {"parameters_json": "{\"period\":2}", "ordinal": 2, "quantized_objective": 1.0},
        ]
    }

    class Connection:
        def __getattr__(self, name):
            return getattr(conn, name)

        def execute(self, sql, parameters=()):
            if "FROM staged_promotions" in sql:
                return SimpleNamespace(
                    fetchone=lambda: (json.dumps(shortlist, separators=(",", ":")), "promotion")
                )
            return conn.execute(sql, parameters)

    monkeypatch.setattr(
        "rtb.orchestrator.producers.ExecutionFidelityRepository",
        lambda _conn: SimpleNamespace(require=lambda _campaign_id: policy),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.FunnelCalibrationRepository",
        lambda _conn: SimpleNamespace(
            outcome=lambda _candidate_id: None,
            get_attempt=lambda _candidate_id, _position: None,
            append_attempt=lambda **kwargs: calibrations.append(kwargs),
            finalize=lambda **kwargs: finalizations.append(kwargs["outcome"]),
        ),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.require_funnel_selection_authority",
        lambda *_args: SimpleNamespace(promotion_sha256="promotion"),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.ExecutionProfileRepository",
        lambda _conn: SimpleNamespace(
            project_for_campaign=lambda _campaign_id: SimpleNamespace(profile_id=profile_id),
            runtime_projection=lambda _profile_id: SimpleNamespace(
                runtime_profile=SimpleNamespace(require_professional_decisive=lambda: None)
            ),
        ),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.CandidateCausalAuthorityRepository",
        lambda _conn: SimpleNamespace(require=lambda _candidate_id: authority),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.objective_from_config",
        lambda _config: lambda _point: 1.0,
    )

    def reservation(_conn, _campaign, _candidate, _artifacts, parameters, *, ordinal, **_kwargs):
        return dataclasses.replace(
            _DEFAULT_RESERVATION,
            campaign_profile_sha256=profile.canonical_sha256(),
            causal_authority_sha256=authority.authority_sha256,
            requested_parameters_json=json.dumps(parameters, sort_keys=True, separators=(",", ":")),
            attempt_nonce=str(ordinal) * 32,
        )

    monkeypatch.setattr("rtb.orchestrator.producers._reservation", reservation)
    monkeypatch.setattr(
        "rtb.orchestrator.producers._persisted_evaluation_mode",
        lambda _conn, _candidate: "bar_close",
    )
    attempts: list[str] = []

    def boundary(*, attempt_id, reservation, ordinal, **_kwargs):
        before_dispatch = _kwargs.get("before_dispatch")
        if before_dispatch is not None:
            before_dispatch()
        execution = _execution(attempt_id, reservation)
        receipt = dataclasses.replace(
            execution.receipt,
            recorded_at_utc=(
                "2026-08-14T00:00:02Z" if ordinal == 1 else "2026-08-14T00:00:10Z"
            ),
            post_run_evidence=dataclasses.replace(
                execution.receipt.post_run_evidence,
                effective_parameters_json=reservation.requested_parameters_json,
            ),
        )
        payload = json.loads(execution.diagnostic_log)
        payload["receipt_sha256"] = receipt.canonical_sha256()
        if ordinal == 1:
            payload["metadata"]["observations"][0]["decision_at_utc"] = (
                "2025-01-02T19:00:00Z"
            )
        execution = dataclasses.replace(
            execution,
            receipt=receipt,
            diagnostic_log=json.dumps(
                payload, sort_keys=True, separators=(",", ":")
            ).encode(),
        )
        attempts.append(attempt_id)
        return ProfessionalBoundaryExecution(
            execution.receipt,
            10.0,
            30,
            execution.diagnostic_log,
            SimpleNamespace(metrics=SimpleNamespace(max_drawdown=10.0)),
        )

    clock = iter(
        f"2026-08-14T00:00:{second:02d}Z"
        for second in (0, 3, 4, 5, 8, 11, 12, 13, 14)
    )
    outcome = build_revalidation_producer(boundary)(
        conn=Connection(),
        approved=object(),
        campaign=SimpleNamespace(
            id=1,
            campaign_id="c-1",
            train_start_utc="2025-01-01T00:00:00Z",
            validation_end_utc="2025-02-01T00:00:00Z",
        ),
        candidate=SimpleNamespace(id=1),
        artifacts=object(),
        optimization_config=object(),
        execution_fidelity=policy,
        now_fn=lambda: next(clock),
    )

    rows = conn.execute(
        "SELECT evidence_json FROM causal_validation_results WHERE candidate_id=1"
    ).fetchall()
    assert len(rows) == 1
    causal_payload = json.loads(rows[0][0])["payload"]
    assert causal_payload["identity"]["attempt_id"] == attempts[1]
    assert causal_payload["identity"]["parameters_json"] == "{\"period\":2}"
    assert causal_payload["result"]["verdict"] == "PASS"
    assert causal_payload["schema"] == "rtb.causality-evidence/v3"
    assert [item["indicator"] for item in causal_payload["manifest"]] == [
        item[0] for item in authority.manifest
    ]
    assert [(item["shortlist_position"], item["verdict"]) for item in calibrations] == [
        (1, "FAIL"),
        (2, "PASS"),
    ]
    assert finalizations == ["SECOND_PASS"]
    assert outcome.selected_shortlist_position == 2


def test_revalidation_candidate_pass_projection_crash_replays_without_model4_redispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _database()
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=1")
    campaign = driver.CampaignRepository(conn).get("c-1")
    profile = _profile()
    profile_id = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (1,4,?,?,?) RETURNING id",
        (profile.canonical_json(), profile.canonical_sha256(), "2026-08-14T00:00:00Z"),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO campaign_execution_profiles "
        "(campaign_id,profile_id,recorded_at_utc) VALUES (1,?,?)",
        (profile_id, "2026-08-14T00:00:00Z"),
    )
    fidelity = ExecutionFidelityPolicy()
    ExecutionFidelityRepository(conn).pin(
        campaign_id=1, policy=fidelity, recorded_at_utc="2026-08-14T00:00:00Z"
    )

    def screening(_stage, point, dispatch):
        reservation = ExploratoryReservation(
            "cand-1",
            dispatch.dispatch_id,
            dispatch.plan_sha256,
            "generation-1",
            "a" * 64,
            "b" * 64,
            json.dumps(point, sort_keys=True, separators=(",", ":")),
            "EURUSD",
            "H1",
            "2025-01-01T00:00:00Z",
            "2025-02-01T00:00:00Z",
            "c" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1,
            reservation,
            1,
            "M1_OHLC",
            *("c" * 64,) * 3,
            "d" * 64,
            "e" * 64,
            "f" * 64,
            "2026-08-14T00:00:00Z",
        )
        return {"objective": 40 - point["period"], "selectable": True}, json.loads(
            receipt.canonical_json()
        )

    selection = run_funnel_selection(
        StagedOptimizationRepository(conn),
        candidate_id=1,
        points=tuple({"period": period} for period in (20, 21, 22)),
        policy=dataclasses.replace(
            _policy(), normalization_bounds={"period": ("20", "22")}
        ),
        execute=screening,
        now_fn=lambda: "2026-08-14T00:00:00Z",
    )
    candidate = evaluate_funnel_selection_gate(
        conn,
        campaign=campaign,
        candidate=CandidateRepository(conn).get("cand-1"),
        result=selection,
        usage=CampaignUsage(1, 1, 1, 1.0, 1, 1.0),
        now_utc="2026-08-14T00:00:00Z",
    )
    authority = dataclasses.replace(
        _causal_authority(), campaign_profile_sha256=profile.canonical_sha256()
    )
    CandidateCausalAuthorityRepository(conn).put_once(authority)
    monkeypatch.setattr(
        "rtb.orchestrator.producers.objective_from_config",
        lambda _config: lambda _point: 1.0,
    )
    monkeypatch.setattr(
        "rtb.orchestrator.producers.ExecutionProfileRepository",
        lambda _conn: SimpleNamespace(
            project_for_campaign=lambda _campaign_id: SimpleNamespace(profile_id=profile_id),
            runtime_projection=lambda _profile_id: SimpleNamespace(
                runtime_profile=SimpleNamespace(require_professional_decisive=lambda: None)
            ),
        ),
    )

    def reservation(
        _conn, _campaign, _candidate, _artifacts, parameters, *, ordinal, **_kwargs
    ):
        return dataclasses.replace(
            _DEFAULT_RESERVATION,
            campaign_profile_sha256=profile.canonical_sha256(),
            causal_authority_sha256=authority.authority_sha256,
            requested_parameters_json=json.dumps(
                parameters, sort_keys=True, separators=(",", ":")
            ),
            attempt_nonce=str(ordinal) * 32,
        )

    monkeypatch.setattr("rtb.orchestrator.producers._reservation", reservation)
    monkeypatch.setattr(
        "rtb.orchestrator.producers._persisted_evaluation_mode",
        lambda _conn, _candidate: "bar_close",
    )
    dispatches: list[str] = []

    def boundary(*, attempt_id, reservation, recorded_at_utc, **_kwargs):
        before_dispatch = _kwargs.get("before_dispatch")
        if before_dispatch is not None:
            before_dispatch()
        execution = _execution(attempt_id, reservation)
        receipt_time = f"{recorded_at_utc[:17]}{int(recorded_at_utc[17:19]) + 1:02d}Z"
        receipt = dataclasses.replace(
            execution.receipt,
            recorded_at_utc=receipt_time,
            post_run_evidence=dataclasses.replace(
                execution.receipt.post_run_evidence,
                effective_parameters_json=reservation.requested_parameters_json,
            ),
        )
        payload = json.loads(execution.diagnostic_log)
        payload["receipt_sha256"] = receipt.canonical_sha256()
        if not dispatches:
            payload["metadata"]["observations"][0]["decision_at_utc"] = (
                "2025-01-02T19:00:00Z"
            )
        dispatches.append(attempt_id)
        return ProfessionalBoundaryExecution(
            receipt,
            10.0,
            30,
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(),
            SimpleNamespace(metrics=SimpleNamespace(max_drawdown=10.0)),
        )

    producer = build_revalidation_producer(boundary)
    call = {
        "conn": conn,
        "approved": object(),
        "campaign": campaign,
        "candidate": candidate,
        "artifacts": object(),
        "optimization_config": object(),
        "execution_fidelity": fidelity,
    }
    ticks = iter(
        f"2026-08-14T00:00:{second:02d}Z" for second in range(1, 60)
    )
    original_append = CausalityEvidenceRepository.append
    projection_interrupted = False

    def interrupt_after_candidate_pass_projection(self, **kwargs):
        nonlocal projection_interrupted
        saved = original_append(self, **kwargs)
        if not projection_interrupted:
            projection_interrupted = True
            raise RuntimeError("crashed after candidate PASS projection")
        return saved

    monkeypatch.setattr(
        CausalityEvidenceRepository, "append", interrupt_after_candidate_pass_projection
    )
    with pytest.raises(RuntimeError, match="after candidate PASS projection"):
        producer(**call, now_fn=lambda: next(ticks))
    assert len(dispatches) == 2
    assert conn.execute(
        "SELECT COUNT(*) FROM causal_validation_results WHERE candidate_id=1"
    ).fetchone()[0] == 1
    assert [
        (row.shortlist_position, row.verdict)
        for row in (FunnelCalibrationRepository(conn).get_attempt(1, 1),)
    ] == [(1, "FAIL")]
    assert FunnelCalibrationRepository(conn).get_attempt(1, 2) is None
    assert conn.execute("SELECT COUNT(*) FROM funnel_calibration_results").fetchone()[0] == 0
    attempt_ids_before_replay = tuple(
        row[0]
        for row in conn.execute(
            "SELECT attempt_id FROM professional_stage_attempts "
            "WHERE candidate_id=1 AND stage='winner-revalidation' ORDER BY ordinal"
        ).fetchall()
    )

    monkeypatch.setattr(CausalityEvidenceRepository, "append", original_append)
    outcome = producer(**call, now_fn=lambda: next(ticks))
    assert outcome.selected_shortlist_position == 2
    assert len(dispatches) == 2
    attempts = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="winner-revalidation"
    ).attempts
    assert [(item.ordinal, item.shortlist_position, item.retry_ordinal) for item in attempts] == [
        (1, 1, 1),
        (2, 2, 1),
    ]
    assert tuple(item.attempt_id for item in attempts) == attempt_ids_before_replay
    calibration = FunnelCalibrationRepository(conn)
    first = calibration.get_attempt(1, 1)
    second = calibration.get_attempt(1, 2)
    assert first is not None and second is not None
    assert (first.professional_attempt_id, second.professional_attempt_id) == (
        attempts[0].attempt_id,
        attempts[1].attempt_id,
    )
    assert calibration.outcome(1) == outcome
    assert conn.execute(
        "SELECT COUNT(*) FROM decisive_revalidation_attempts WHERE candidate_id=1"
    ).fetchone()[0] == 2
    assert conn.execute(
        "SELECT COUNT(*) FROM professional_attempt_causal_evidence WHERE candidate_id=1"
    ).fetchone()[0] == 2
    causal = CausalityEvidenceRepository(conn).get(1)
    assert causal is not None
    assert json.loads(causal.evidence_json)["payload"]["identity"]["attempt_id"] == attempts[1].attempt_id
    assert conn.execute(
        "SELECT COUNT(*) FROM causal_validation_results WHERE candidate_id=1"
    ).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM funnel_calibration_results").fetchone()[0] == 1


def test_revalidation_receipt_backed_fail_at_position_one_spawns_position_two(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A decisive position-one failure advances the ordered shortlist."""
    policy = SimpleNamespace(shortlist_size=2)
    rows = [SimpleNamespace(ordinal=1, shortlist_position=1, retry_ordinal=1,
                            verdict="FAIL", receipt_json="receipt", state="COMMITTED")]
    calls: list[dict[str, object]] = []
    calibrations: list[dict[str, object]] = []

    class Connection:
        def execute(self, sql, *_args):
            if "staged_promotions" in sql:
                return SimpleNamespace(fetchone=lambda: (
                    '{"shortlist":[{"parameters_json":"{}","ordinal":7,"quantized_objective":1.0},'
                    '{"parameters_json":"{\\"period\\":14}","ordinal":8,"quantized_objective":2.0}]}',
                    "promotion",
                ))
            return SimpleNamespace(fetchone=lambda: (
                "position-2", '{"max_drawdown":1,"net_profit":2,"total_trades":3}', "receipt",
            ))

    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionFidelityRepository", lambda _c: SimpleNamespace(require=lambda _id: policy))
    monkeypatch.setattr("rtb.orchestrator.producers.FunnelCalibrationRepository", lambda _c: SimpleNamespace(
        outcome=lambda _id: None, get_attempt=lambda _id, _position: None,
        append_attempt=lambda **kwargs: calibrations.append(kwargs), finalize=lambda **_k: None))
    monkeypatch.setattr("rtb.orchestrator.producers.require_funnel_selection_authority", lambda *_: SimpleNamespace(promotion_sha256="promotion"))
    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionProfileRepository", lambda _c: SimpleNamespace(
        project_for_campaign=lambda _id: SimpleNamespace(profile_id=1), runtime_projection=lambda _id: SimpleNamespace(runtime_profile=SimpleNamespace(require_professional_decisive=lambda: None))))
    monkeypatch.setattr("rtb.orchestrator.producers.CandidateCausalAuthorityRepository", lambda _c: SimpleNamespace(require=lambda _id: object()))
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalAttemptRepository", lambda _c: SimpleNamespace(ledger=lambda **_k: SimpleNamespace(attempts=tuple(rows))))
    monkeypatch.setattr("rtb.orchestrator.producers.load_professional_evidence_authority", lambda **_k: object())
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalEvidenceCoordinator", lambda *_args: object())
    monkeypatch.setattr("rtb.orchestrator.producers.CausalityEvidenceRepository", lambda *_args: object())
    monkeypatch.setattr("rtb.orchestrator.producers.objective_from_config", lambda _c: lambda _p: 2.0)
    monkeypatch.setattr("rtb.orchestrator.producers._reservation", lambda *_a, **_kw: object())
    monkeypatch.setattr("rtb.orchestrator.producers.TesterExecutionReceipt.from_json", lambda _r: object())

    def run(**kwargs):
        calls.append(kwargs)
        rows.append(SimpleNamespace(ordinal=2, shortlist_position=2, retry_ordinal=1,
                                    verdict="PASS", receipt_json="receipt", state="COMMITTED"))
        return SimpleNamespace(verdict=CausalityVerdict.PASS)

    monkeypatch.setattr("rtb.orchestrator.producers.run_attested_diagnostic", run)
    outcome = build_revalidation_producer(lambda **_k: pytest.fail("boundary should be mocked"))(
        conn=Connection(), approved=object(), campaign=SimpleNamespace(id=1, campaign_id="c", train_start_utc="2026-01-01T00:00:00Z", validation_end_utc="2026-02-01T00:00:00Z"),
        candidate=SimpleNamespace(id=1), artifacts=object(), optimization_config=object(), execution_fidelity=policy, now_fn=lambda: "now",
    )

    assert [(call["ordinal"], call["shortlist_position"], call["retry_ordinal"]) for call in calls] == [(2, 2, 1)]
    assert [(row["shortlist_position"], row["professional_attempt_id"]) for row in calibrations] == [(2, "position-2")]
    assert outcome.selected_shortlist_position == 2


def test_revalidation_technical_inconclusive_at_position_one_stops_before_position_two(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unreceipted technical miss is terminal for this drive, not a skip."""
    from rtb.orchestrator.models import WinnerRevalidationTechnicalInconclusiveError

    policy = SimpleNamespace(shortlist_size=2)
    rows: list[object] = []
    calls: list[dict[str, object]] = []
    calibrations: list[dict[str, object]] = []

    class Connection:
        def execute(self, sql, *_args):
            if "staged_promotions" in sql:
                return SimpleNamespace(fetchone=lambda: (
                    '{"shortlist":[{"parameters_json":"{}","ordinal":7,"quantized_objective":1.0},'
                    '{"parameters_json":"{\\"period\\":14}","ordinal":8,"quantized_objective":2.0}]}',
                    "promotion",
                ))
            pytest.fail(f"unexpected query after technical miss: {sql}")

    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionFidelityRepository", lambda _c: SimpleNamespace(require=lambda _id: policy))
    monkeypatch.setattr("rtb.orchestrator.producers.FunnelCalibrationRepository", lambda _c: SimpleNamespace(
        outcome=lambda _id: None, get_attempt=lambda _id, _position: None,
        append_attempt=lambda **kwargs: calibrations.append(kwargs), finalize=lambda **_k: None))
    monkeypatch.setattr("rtb.orchestrator.producers.require_funnel_selection_authority", lambda *_: SimpleNamespace(promotion_sha256="promotion"))
    monkeypatch.setattr("rtb.orchestrator.producers.ExecutionProfileRepository", lambda _c: SimpleNamespace(
        project_for_campaign=lambda _id: SimpleNamespace(profile_id=1), runtime_projection=lambda _id: SimpleNamespace(runtime_profile=SimpleNamespace(require_professional_decisive=lambda: None))))
    monkeypatch.setattr("rtb.orchestrator.producers.CandidateCausalAuthorityRepository", lambda _c: SimpleNamespace(require=lambda _id: object()))
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalAttemptRepository", lambda _c: SimpleNamespace(ledger=lambda **_k: SimpleNamespace(attempts=tuple(rows))))
    monkeypatch.setattr("rtb.orchestrator.producers.load_professional_evidence_authority", lambda **_k: object())
    monkeypatch.setattr("rtb.orchestrator.producers.ProfessionalEvidenceCoordinator", lambda *_args: object())
    monkeypatch.setattr("rtb.orchestrator.producers.CausalityEvidenceRepository", lambda *_args: object())
    monkeypatch.setattr("rtb.orchestrator.producers.objective_from_config", lambda _c: lambda _p: 2.0)
    monkeypatch.setattr("rtb.orchestrator.producers._reservation", lambda *_a, **_kw: object())

    def run(**kwargs):
        calls.append(kwargs)
        rows.append(SimpleNamespace(ordinal=1, shortlist_position=1, retry_ordinal=1,
                                    verdict="INCONCLUSIVE", receipt_json=None, state="COMMITTED"))
        raise RuntimeError("journal seal missing")

    monkeypatch.setattr("rtb.orchestrator.producers.run_attested_diagnostic", run)
    produce = build_revalidation_producer(lambda **_k: pytest.fail("boundary should not be reached"))
    with pytest.raises(WinnerRevalidationTechnicalInconclusiveError, match="committed a technical"):
        produce(
            conn=Connection(), approved=object(), campaign=SimpleNamespace(id=1, campaign_id="c", train_start_utc="2026-01-01T00:00:00Z", validation_end_utc="2026-02-01T00:00:00Z"),
            candidate=SimpleNamespace(id=1), artifacts=object(), optimization_config=object(), execution_fidelity=policy, now_fn=lambda: "now",
        )

    assert [(call["ordinal"], call["shortlist_position"], call["retry_ordinal"]) for call in calls] == [(1, 1, 1)]
    assert calibrations == []


def test_production_orchestrator_clock_emits_canonical_evidence_time() -> None:
    value = _now_utc_iso()

    assert value.endswith("Z")
    assert "." not in value


def test_diagnostic_bundle_uses_the_frozen_broker_clock_for_weekend_causality() -> None:
    """#8362: producer -> attributed metadata -> validator keeps Friday sources."""
    from rtb.causality.models import CausalDependency
    from rtb.causality.validator import validate_professional_causality
    from tests.test_causality import _identity

    class Receipt:
        def __init__(self) -> None:
            profile = dataclasses.replace(
                _profile(), timezone=None,
                broker_clock=BrokerClock(
                    "dst_schedule", standard_utc_offset_minutes=120,
                    daylight_utc_offset_minutes=180,
                    daylight_schedule_timezone="America/New_York",
                ),
            )
            self.requested_profile_json = profile.canonical_json()
            self.requested_profile_sha256 = profile.canonical_sha256()
            self.effective = SimpleNamespace(timezone=profile.clock.reference())

        def require_decisive(self) -> None:
            return None

        @staticmethod
        def canonical_sha256() -> str:
            return "b" * 64

    class Reservation:
        @staticmethod
        def canonical_sha256() -> str:
            return "a" * 64

    manifest = (("ATR", "H1", 20), ("EMA_FAST", "H1", 20), ("EMA_SLOW", "H1", 20))
    payload = _causal_diagnostic_bundle(
        attempt_id="c" * 64,
        reservation=Reservation(),  # type: ignore[arg-type]
        receipt=Receipt(),  # type: ignore[arg-type]
        manifest=manifest,
        observations=(
            DependencyObservation("ATR", "H1", "2020-03-02T00:00:00", "2020-03-02T01:00:00", True, "2020-03-02T01:00:00", 7213),
            DependencyObservation("EMA_FAST", "H1", "2020-02-28T22:00:00", "2020-02-28T23:00:00", True, "2020-03-02T00:05:16", 7212),
            DependencyObservation("EMA_SLOW", "H1", "2020-02-28T22:00:00", "2020-02-28T23:00:00", True, "2020-03-02T00:05:16", 7212),
        ),
    )
    metadata = _metadata_from_log(
        payload, attempt_id="c" * 64, reservation=Reservation(), receipt=Receipt(),  # type: ignore[arg-type]
    )
    identity = _identity(
        window_from_utc="2020-03-01T00:00:00Z", window_to_utc="2025-03-01T00:00:00Z",
    )
    result = validate_professional_causality(
        metadata, identity=identity,
        manifest=tuple(CausalDependency(*item) for item in manifest), expected_identity=identity,
    )

    assert json.loads(payload)["schema"] == "rtb.attested-diagnostic/v3"
    assert metadata.broker_clock == BrokerClock.from_reference(Receipt().effective.timezone)
    assert metadata.observations[0].source_close_utc == "2020-03-01T23:00:00Z"
    assert metadata.observations[0].decision_at_utc == "2020-03-01T23:00:00Z"
    assert result.verdict is CausalityVerdict.PASS

    aware_payload = _causal_diagnostic_bundle(
        attempt_id="c" * 64, reservation=Reservation(), receipt=Receipt(),  # type: ignore[arg-type]
        manifest=(("RSI", "M15", 15),),
        observations=(DependencyObservation(
            "RSI", "M15", "2020-03-01T02:00:00+02:00", "2020-03-01T00:15:00Z",
            True, "2020-03-01T02:15:00+02:00", 60,
        ),),
    )
    aware = _metadata_from_log(
        aware_payload, attempt_id="c" * 64, reservation=Reservation(), receipt=Receipt(),  # type: ignore[arg-type]
    )

    assert aware.observations[0].source_open_utc == "2020-03-01T00:00:00Z"
    assert aware.observations[0].source_close_utc == "2020-03-01T00:15:00Z"
    assert aware.observations[0].decision_at_utc == "2020-03-01T00:15:00Z"


@pytest.mark.parametrize("local", ["2020-03-08T02:00:00", "2020-11-01T01:00:00"])
def test_diagnostic_bundle_rejects_nonunique_frozen_broker_local_time(local: str) -> None:
    profile = dataclasses.replace(
        _profile(), timezone=None, broker_clock=BrokerClock("iana", timezone="America/New_York"),
    )

    class Receipt:
        requested_profile_json = profile.canonical_json()
        requested_profile_sha256 = profile.canonical_sha256()
        effective = SimpleNamespace(timezone=profile.clock.reference())

        @staticmethod
        def require_decisive() -> None:
            return None

        @staticmethod
        def canonical_sha256() -> str:
            return "b" * 64

    with pytest.raises(ValueError, match="frozen broker clock"):
        _causal_diagnostic_bundle(
            attempt_id="c" * 64, reservation=SimpleNamespace(canonical_sha256=lambda: "a" * 64),
            receipt=Receipt(), manifest=(("ATR", "H1", 1),),  # type: ignore[arg-type]
            observations=(DependencyObservation("ATR", "H1", local, "2020-11-01T02:00:00", True, "2020-11-01T03:00:00", 1),),
        )


def test_diagnostic_bundle_rejects_missing_or_mismatched_frozen_profile() -> None:
    class Receipt:
        requested_profile_json = "{}"
        requested_profile_sha256 = "0" * 64
        effective = SimpleNamespace(timezone="UTC")

        @staticmethod
        def require_decisive() -> None:
            return None

    with pytest.raises(ValueError, match="receipt/profile broker clock"):
        _causal_diagnostic_bundle(
            attempt_id="c" * 64, reservation=SimpleNamespace(canonical_sha256=lambda: "a" * 64),
            receipt=Receipt(), manifest=(("ATR", "H1", 1),),  # type: ignore[arg-type]
            observations=(DependencyObservation("ATR", "H1", "2020-03-02T00:00:00", "2020-03-02T01:00:00", True, "2020-03-02T01:00:00", 1),),
        )


def test_diagnostic_bundle_refuses_unavailable_dependency_and_effective_clock_mismatch() -> None:
    profile = dataclasses.replace(
        _profile(), timezone=None,
        broker_clock=BrokerClock(
            "dst_schedule", standard_utc_offset_minutes=120,
            daylight_utc_offset_minutes=180,
            daylight_schedule_timezone="America/New_York",
        ),
    )

    class Receipt:
        requested_profile_json = profile.canonical_json()
        requested_profile_sha256 = profile.canonical_sha256()
        effective = SimpleNamespace(timezone=profile.clock.reference())

        @staticmethod
        def require_decisive() -> None:
            return None

        @staticmethod
        def canonical_sha256() -> str:
            return "b" * 64

    reservation = SimpleNamespace(canonical_sha256=lambda: "a" * 64)
    observation = DependencyObservation(
        "ATR", "H1", "2020-03-02T00:00:00", "2020-03-02T01:00:00",
        False, "2020-03-02T01:00:00", 1,
    )
    with pytest.raises(ValueError, match="source is unavailable"):
        _causal_diagnostic_bundle(
            attempt_id="c" * 64, reservation=reservation, receipt=Receipt(),
            manifest=(("ATR", "H1", 1),), observations=(observation,),
        )

    Receipt.effective = SimpleNamespace(timezone="UTC")
    with pytest.raises(ValueError, match="receipt/profile broker clock"):
        _causal_diagnostic_bundle(
            attempt_id="c" * 64, reservation=reservation, receipt=Receipt(),
            manifest=(("ATR", "H1", 1),),
            observations=(dataclasses.replace(observation, available=True),),
        )


def test_diagnostic_bundle_refuses_incomplete_or_foreign_manifest() -> None:
    common = {
        "attempt_id": "c" * 64,
        "reservation": SimpleNamespace(canonical_sha256=lambda: "a" * 64),
        "receipt": SimpleNamespace(canonical_sha256=lambda: "b" * 64),
        "manifest": (("ATR", "H1", 1),),
    }
    with pytest.raises(ValueError, match="causal dependency observations are incomplete"):
        _causal_diagnostic_bundle(**common, observations=())
    with pytest.raises(ValueError, match="do not match manifest"):
        _causal_diagnostic_bundle(
            **common,
            observations=(DependencyObservation(
                "foreign", "H1", "2020-03-02T00:00:00", "2020-03-02T01:00:00",
                True, "2020-03-02T01:00:00", 1,
            ),),
        )


def test_receipt_parameter_bindings_remain_distinct_and_refuse_substitution() -> None:
    reservations = tuple(
        dataclasses.replace(
            _DEFAULT_RESERVATION,
            requested_parameters_json=json.dumps(values, sort_keys=True, separators=(",", ":")),
        )
        for values in ({"fast": 20, "slow": 40}, {"fast": 15, "slow": 60})
    )
    receipts = tuple(
        _receipt(
            reservation_identity=reservation,
            post_run_evidence=dataclasses.replace(
                _DEFAULT_POST_RUN_EVIDENCE,
                reservation_sha256=reservation.canonical_sha256(),
                effective_parameters_json=reservation.requested_parameters_json,
            ),
        )
        for reservation in reservations
    )

    for receipt in receipts:
        receipt.require_decisive()
    substituted = dataclasses.replace(receipts[0], reservation_identity=reservations[1])

    assert receipts[0].canonical_sha256() != receipts[1].canonical_sha256()
    with pytest.raises(Exception, match="reservation|parameters"):
        substituted.require_decisive()


def test_exact_8362_metadata_is_signed_persisted_and_replayed_as_v3() -> None:
    """The typed diagnostic authority preserves the corrected #8362 observations."""
    conn = _database()
    manifest = (
        ("ATR", "H1", 7213),
        ("EMA_FAST", "H1", 7212),
        ("EMA_SLOW", "H1", 7212),
    )
    authority = dataclasses.replace(_causal_authority(), manifest=manifest)
    metadata = StrategyCausalityMetadata(7213, 7213, (
        CausalObservation("ATR", "H1", "2020-03-01T22:00:00Z", "2020-03-01T23:00:00Z", "2020-03-01T23:00:00Z", "2020-03-01T23:00:00Z", 7213),
        CausalObservation("EMA_FAST", "H1", "2020-02-28T20:00:00Z", "2020-02-28T21:00:00Z", "2020-02-28T21:00:00Z", "2020-03-01T22:05:16Z", 7212),
        CausalObservation("EMA_SLOW", "H1", "2020-02-28T20:00:00Z", "2020-02-28T21:00:00Z", "2020-02-28T21:00:00Z", "2020-03-01T22:05:16Z", 7212),
    ))

    def spawn(attempt_id, reservation):
        execution = _execution(attempt_id, reservation)
        receipt = dataclasses.replace(
            execution.receipt,
            post_run_evidence=dataclasses.replace(
                execution.receipt.post_run_evidence,
                actual_window_from_utc=reservation.requested_window_from_utc,
                actual_window_to_utc=reservation.requested_window_to_utc,
                effective_parameters_json=reservation.requested_parameters_json,
            ),
        )
        bundle = json.dumps({
            "attempt_id": attempt_id,
            "metadata": json.loads(metadata.canonical_json()),
            "receipt_sha256": receipt.canonical_sha256(),
            "reservation_sha256": reservation.canonical_sha256(),
            "schema": "rtb.attested-diagnostic/v2",
        }, sort_keys=True, separators=(",", ":")).encode()
        return dataclasses.replace(execution, receipt=receipt, diagnostic_log=bundle)

    saved = _run_diagnostic(
        conn,
        spawn,
        authority=authority,
        reservation_changes={
            "requested_window_from_utc": "2020-03-01T00:00:00Z",
            "requested_window_to_utc": "2025-03-01T00:00:00Z",
        },
    )
    assert saved is not None
    envelope = AuthenticatedCausalityEnvelope.from_json(saved.evidence_json)

    assert envelope.schema_version == 3
    assert envelope.result.verdict is CausalityVerdict.PASS
    assert envelope.manifest == tuple(CausalDependency(*item) for item in manifest)
    assert [item.rule_id for item in envelope.metadata.observations] == [item[0] for item in manifest]
    assert CausalityEvidenceRepository(conn).get(1) == saved


def test_empty_manifest_diagnostic_bundle_is_canonical() -> None:
    class Identity:
        @staticmethod
        def canonical_sha256() -> str:
            return "a" * 64

    payload = _causal_diagnostic_bundle(
        attempt_id="b" * 64,
        reservation=Identity(),  # type: ignore[arg-type]
        receipt=Identity(),  # type: ignore[arg-type]
        observations=(),
        manifest=(),
    )

    document = json.loads(payload)
    assert document["metadata"] == {
        "available_warmup_bars": 0,
        "observations": [],
        "required_warmup_bars": 0,
    }
    assert payload.decode() == json.dumps(document, sort_keys=True, separators=(",", ":"))
    with pytest.raises(ValueError, match="observations are incomplete"):
        _causal_diagnostic_bundle(
            attempt_id="b" * 64,
            reservation=Identity(),  # type: ignore[arg-type]
            receipt=Identity(),  # type: ignore[arg-type]
            observations=(object(),),
            manifest=(),
        )


def test_production_root_constructs_owned_mt5_boundary(tmp_path) -> None:
    deps = _build_tester_deps(Namespace(no_report=True, tick_pin_terminal_dir=str(tmp_path), oos_spend_confirmed=False))

    assert deps.causal_producer_fn is not None
    assert deps.true_walk_forward_fn is not None
    assert deps.final_oos_fn is not None
    assert deps.optimization_fn is not None
    boundaries = [
        value.cell_contents
        for producer in (
            deps.causal_producer_fn,
            deps.true_walk_forward_fn,
            deps.final_oos_fn,
            deps.optimization_fn,
        )
        for value in (producer.__closure__ or ())
        if isinstance(value.cell_contents, OwnedMt5ProfessionalBoundary)
    ]
    assert len(boundaries) == 4
    assert all(boundary.terminal_data_dir == tmp_path for boundary in boundaries)


@pytest.mark.parametrize("symbol", ("EURUSD", "XAUUSD"))
def test_owned_boundary_exposes_streamed_ticks_to_independent_attestor(
    tmp_path, monkeypatch: pytest.MonkeyPatch, symbol: str,
) -> None:
    from rtb.tester.attestation import TickStreamEvidence

    streamed = TickStreamEvidence(None, 1, "a" * 64)
    calls: list[tuple[object, ...]] = []

    def read_stream(*args, **kwargs):
        calls.append((*args, kwargs))
        return streamed

    monkeypatch.setattr("rtb.tester.read_owned_tick_stream", read_stream)
    deadlines = iter((120.0, 45.5))
    boundary = OwnedMt5ProfessionalBoundary(
        terminal_data_dir=tmp_path,
        progress=SimpleNamespace(remaining_deadline_seconds=lambda: next(deadlines), advance=lambda *_args, **_kwargs: None),
    )

    assert boundary.copy_ticks_range(symbol, "from", "to", -1) is streamed
    assert boundary.copy_ticks_range(symbol, "from", "to", -1) is streamed
    assert [(call[:5], call[-1]["timeout"]) for call in calls] == [
        ((tmp_path / "terminal64.exe", symbol, "from", "to", -1), 120.0),
        ((tmp_path / "terminal64.exe", symbol, "from", "to", -1), 45.5),
    ]


def test_owned_boundary_refuses_independent_tick_probe_without_authenticated_deadline(
    tmp_path: Path,
) -> None:
    boundary = OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path)

    with pytest.raises(RuntimeError, match="authenticated.*deadline"):
        boundary.copy_ticks_range("EURUSD", "from", "to", -1)


def test_professional_journal_is_the_local_tester_agent_log(tmp_path) -> None:
    assert _professional_journal_path(tmp_path, "20260819") == (
        tmp_path / "Tester" / "Agent-127.0.0.1-3000" / "logs" / "20260819.log"
    )


@pytest.mark.parametrize("timeout", (0, -1, float("inf"), float("nan")))
def test_professional_boundary_refuses_non_positive_or_non_finite_tester_timeout(
    tmp_path: Path, timeout: float,
) -> None:
    with pytest.raises(ValueError, match="finite positive"):
        OwnedMt5ProfessionalBoundary(
            terminal_data_dir=tmp_path, tester_timeout_seconds=timeout,
        )


def test_professional_boundary_shares_rotating_journal_with_observer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rtb.tester.journal import RotatingJournal

    source = tmp_path / "candidate.mq5"
    source.write_text("// instrumented", encoding="utf-8")
    captured: dict[str, object] = {}

    def observer(journal, *_args, **kwargs):
        captured["observer_journal"] = journal
        captured["observer_mode"] = kwargs["journal_mode"]
        return object()

    def runner(**kwargs):
        captured["runner_journal"] = kwargs["journal_reader"]
        captured["runner_mode"] = kwargs["journal_mode"]
        captured["journal_ready"] = kwargs["journal_ready"]
        captured["journal_diagnostics"] = kwargs["journal_diagnostics"]
        return object()

    def execute(*_args, **kwargs):
        assert kwargs["independent_observer"] is not None
        captured["log_probe"] = kwargs["log_probe"]
        captured["tester_timeout"] = kwargs["timeout"]
        raise RuntimeError("stop after observer construction")

    monkeypatch.setattr("rtb.tester.attestation.parse_mql_dependency_plan", lambda _text: ((), ()))
    monkeypatch.setattr("rtb.tester.attestation.IndependentRunObserver", observer)
    monkeypatch.setattr("rtb.orchestrator.producers.make_owned_process_runner", runner)
    monkeypatch.setattr("rtb.orchestrator.producers.execute_attested_diagnostic_backtest", execute)
    monkeypatch.setattr(
        "rtb.orchestrator.producers.EffectiveTesterConfiguration.from_profile",
        lambda _profile: object(),
    )
    profile = SimpleNamespace(
        require_professional_decisive=lambda: None, symbol="EURUSD", model=4,
    )
    artifacts = SimpleNamespace(mq5_path=source, ex5_path=source, jobs_cwd=str(tmp_path))
    reservation = SimpleNamespace(
        canonical_sha256=lambda: "a" * 64,
        requested_period="M1",
        requested_parameters_json="{}",
        requested_window_from_utc="2026-08-19T00:00:00Z",
        requested_window_to_utc="2026-08-20T00:00:00Z",
    )

    with pytest.raises(RuntimeError, match="stop after observer construction"):
        OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path)(
            approved=object(), artifacts=artifacts, reservation=reservation,
            stage="oos", ordinal=1, professional_profile=profile,
            attempt_id="attempt-1", evaluation_mode="tick",
        )

    journal = captured["observer_journal"]
    assert isinstance(journal, RotatingJournal)
    assert journal.journal_mode == "replace"
    assert captured["runner_journal"] is journal
    assert captured["runner_mode"] == captured["observer_mode"] == "replace"
    assert captured["journal_ready"](b"") is False
    diagnostics = captured["journal_diagnostics"](
        b'RTB_ATTEST_DIAG|{"schema":"rtb.attest-diag/v1","event":"END_FAILED",'
        b'"reason":"sha256_final_hex_len","attempt_id":"attempt-1",'
        b'"reservation_sha256":"' + (b"a" * 64) + b'"}\n'
        b'RTB_ATTEST_DIAG|{"schema":"rtb.attest-diag/v1","event":"END_FAILED",'
        b'"reason":"end_print_failed","attempt_id":"foreign",'
        b'"reservation_sha256":"' + (b"a" * 64) + b'"}\n'
    )
    assert diagnostics == ("sha256_final_hex_len",)
    assert captured["log_probe"].__self__ is journal
    assert captured["tester_timeout"] == 300.0


@pytest.mark.parametrize("stage", ("winner-revalidation", "final-oos"))
def test_professional_boundary_preflight_failure_does_not_reserve_or_run_tester(
    tmp_path: Path,
    stage: str,
) -> None:
    source = tmp_path / "candidate.mq5"
    source.write_text("// instrumented", encoding="utf-8")
    events: list[str] = []
    profile = SimpleNamespace(
        require_professional_decisive=lambda: (_ for _ in ()).throw(ValueError("profile invalid")),
        symbol="EURUSD",
        model=4,
    )
    artifacts = SimpleNamespace(mq5_path=source, ex5_path=source, jobs_cwd=str(tmp_path))
    reservation = SimpleNamespace(canonical_sha256=lambda: "a" * 64)

    with pytest.raises(ValueError, match="profile invalid"):
        OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path)(
            approved=object(), artifacts=artifacts, reservation=reservation,
            stage=stage, ordinal=1, professional_profile=profile,
            attempt_id="attempt-1", evaluation_mode="tick",
            before_dispatch=lambda: events.append("reserved"),
        )

    assert events == []


@pytest.mark.parametrize("limit_pin", (None, "b" * 64))
def test_professional_boundary_reserves_immediately_before_owned_tester(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit_pin: str | None,
) -> None:
    source = tmp_path / "candidate.mq5"
    source.write_text("// instrumented", encoding="utf-8")
    events: list[str] = []
    monkeypatch.setattr("rtb.tester.attestation.parse_mql_dependency_plan", lambda _text: ((), ()))
    monkeypatch.setattr("rtb.tester.attestation.IndependentRunObserver", lambda *_a, **_k: object())
    monkeypatch.setattr("rtb.orchestrator.producers.make_owned_process_runner", lambda **_k: object())
    monkeypatch.setattr(
        "rtb.orchestrator.producers.EffectiveTesterConfiguration.from_profile", lambda _p: object(),
    )
    def run_owned(*_args, **kwargs):
        assert ("expected_limit_ex5_sha256" in kwargs) is (limit_pin is not None)
        assert ("require_limit_completion" in kwargs) is (limit_pin is not None)
        if limit_pin is not None:
            assert kwargs["expected_limit_ex5_sha256"] == limit_pin
            assert kwargs["require_limit_completion"] is True
        events.append("tester")
        return source

    monkeypatch.setattr("rtb.tester.backtest.run_backtest", run_owned)
    if limit_pin is not None:
        monkeypatch.setattr(
            "rtb.tester.backtest._bind_profile_pending_authority",
            lambda _profile, kwargs: kwargs.update(pending_registry_authority=object()),
        )

    def execute(*_args, **kwargs):
        kwargs["tester_runner"]()
        raise RuntimeError("stop after tester")

    monkeypatch.setattr("rtb.orchestrator.producers.execute_attested_diagnostic_backtest", execute)
    profile = SimpleNamespace(require_professional_decisive=lambda: None, symbol="EURUSD", model=4)
    artifacts = SimpleNamespace(mq5_path=source, ex5_path=source, jobs_cwd=str(tmp_path),
                                verified_limit_ex5_sha256=limit_pin)
    reservation = SimpleNamespace(
        canonical_sha256=lambda: "a" * 64,
        requested_period="M1", requested_parameters_json="{}",
        requested_window_from_utc="2026-08-19T00:00:00Z",
        requested_window_to_utc="2026-08-20T00:00:00Z",
    )

    with pytest.raises(RuntimeError, match="stop after tester"):
        OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path)(
            approved=object(), artifacts=artifacts, reservation=reservation,
            stage="winner-revalidation", ordinal=1, professional_profile=profile,
            attempt_id="attempt-1", evaluation_mode="tick",
            before_dispatch=lambda: events.append("reserved"),
        )

    assert events == ["reserved", "tester"]


def _native_boundary_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, defect: str | None):
    """Drive the REAL boundary with a tester result that produced real native bytes.

    The stub replaces `execute_attested_diagnostic_backtest` (the external boundary),
    so `result.report_path` is a file this test wrote and `result.receipt` carries the
    digest it attests. Everything the boundary itself does -- parsing the report,
    publishing the fresh facts, sealing -- is production code.
    """
    from rtb.native_report import parse_report_bytes
    from rtb.orchestrator.producers import professional_attempt_report_path
    from rtb.report_errors import ReportParseError
    from rtb.storage.backtest_snapshot_service import (
        FreshProfessionalReportCapture,
        SnapshotEvidenceError,
    )
    from tests.test_backtest_snapshot import render_native_report

    source = tmp_path / "candidate.mq5"
    source.write_text("// instrumented", encoding="utf-8")
    attempt_id = "a" * 64
    report = driver._make_profitable_report(n_trades=40, max_drawdown=10.0)
    native = render_native_report(report)
    path = professional_attempt_report_path(tmp_path, attempt_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if defect != "missing":
        path.write_bytes(
            render_native_report(driver._make_profitable_report(n_trades=9))
            if defect == "replaced" else native
        )
    events: list[str] = []
    published: list[dict[str, object]] = []
    channel = FreshProfessionalReportCapture()

    monkeypatch.setattr("rtb.tester.attestation.parse_mql_dependency_plan", lambda _text: ((), ()))
    monkeypatch.setattr("rtb.tester.attestation.IndependentRunObserver", lambda *_a, **_k: object())
    monkeypatch.setattr("rtb.orchestrator.producers.make_owned_process_runner", lambda **_k: object())
    monkeypatch.setattr(
        "rtb.orchestrator.producers.EffectiveTesterConfiguration.from_profile",
        lambda _profile: object(),
    )

    def execute(*_args, **_kwargs):
        return SimpleNamespace(
            report_path=path,
            receipt=SimpleNamespace(report_sha256=hashlib.sha256(native).hexdigest()),
            observations=(), market_divergence=None, diagnostic_log=b"",
        )

    monkeypatch.setattr("rtb.orchestrator.producers.execute_attested_diagnostic_backtest", execute)
    profile = SimpleNamespace(require_professional_decisive=lambda: None, symbol="EURUSD", model=4)
    artifacts = SimpleNamespace(mq5_path=source, ex5_path=source, jobs_cwd=str(tmp_path))
    reservation = SimpleNamespace(
        canonical_sha256=lambda: "a" * 64,
        requested_period="M1", requested_parameters_json="{}",
        requested_window_from_utc="2026-08-19T00:00:00Z",
        requested_window_to_utc="2026-08-20T00:00:00Z",
    )

    def capture(**kwargs):
        located = channel.capture(**kwargs)
        events.append("publish")
        published.append(kwargs)
        return located

    def call():
        return OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path)(
            approved=object(), artifacts=artifacts, reservation=reservation,
            stage="final-oos", ordinal=1, professional_profile=profile,
            attempt_id=attempt_id, evaluation_mode="tick",
            capture_fresh_report_fn=capture,
            seal_execution_fn=lambda _execution: events.append("seal"),
        )

    return SimpleNamespace(
        call=call, events=events, published=published, path=path, native=native,
        attempts=attempt_id, error=SnapshotEvidenceError, parse=parse_report_bytes,
        channel=channel, errors={"parse": ReportParseError, "capture": SnapshotEvidenceError},
    )


def test_the_real_boundary_publishes_its_own_bytes_before_it_seals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = _native_boundary_case(tmp_path, monkeypatch, defect=None)
    execution = case.call()

    assert case.events == ["publish", "seal"]
    assert len(case.published) == 1
    published = case.published[0]
    assert published["attempt_id"] == case.attempts
    assert published["report_path"] == case.path
    assert published["expected_sha256"] == hashlib.sha256(case.native).hexdigest()
    assert published["report"] == case.parse(case.native)
    assert case.parse(case.native) == execution.report
    retained = case.channel.take(case.attempts)
    assert retained is not None and retained.raw == case.native
    assert retained.locator == str(case.path)


@pytest.mark.parametrize(
    ("defect", "expected"),
    [("missing", "parse"), ("replaced", "capture")],
)
def test_the_real_boundary_refuses_an_unpublished_report_before_sealing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defect: str, expected: str,
) -> None:
    """A fresh run whose own report cannot be retained never reaches its seal.

    The refusal belongs to whichever layer sees the defect first: a report file that
    is GONE is refused by the boundary's own parse, and a file that holds a
    DIFFERENT measurement is refused by the fresh-report capture. Both happen before
    the seal callback, which is the ordering this integration depends on.
    """
    case = _native_boundary_case(tmp_path, monkeypatch, defect=defect)
    with pytest.raises(case.errors[expected]):
        case.call()
    assert case.events == []
    assert case.published == []


@pytest.mark.parametrize(("explicit_timeout", "expected_timeout"), ((None, 300.0), (780, 780.0)))
def test_professional_boundary_forwards_tester_timeout_to_execution_and_startup_wait(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    explicit_timeout: float | None,
    expected_timeout: float,
) -> None:
    source = tmp_path / "candidate.mq5"
    source.write_text("// instrumented", encoding="utf-8")
    captured: dict[str, object] = {}
    monkeypatch.setattr("rtb.tester.attestation.parse_mql_dependency_plan", lambda _text: ((), ()))
    monkeypatch.setattr("rtb.tester.attestation.IndependentRunObserver", lambda *_args, **_kwargs: object())
    def runner(**kwargs):
        captured["startup_wait"] = kwargs["startup_wait_seconds"]
        return object()

    monkeypatch.setattr("rtb.orchestrator.producers.make_owned_process_runner", runner)
    monkeypatch.setattr(
        "rtb.orchestrator.producers.EffectiveTesterConfiguration.from_profile",
        lambda _profile: object(),
    )

    def execute(*_args, **kwargs):
        captured["timeout"] = kwargs["timeout"]
        raise RuntimeError("stop after timeout forwarding")

    monkeypatch.setattr("rtb.orchestrator.producers.execute_attested_diagnostic_backtest", execute)
    profile = SimpleNamespace(require_professional_decisive=lambda: None, symbol="EURUSD", model=4)
    artifacts = SimpleNamespace(mq5_path=source, ex5_path=source, jobs_cwd=str(tmp_path))
    reservation = SimpleNamespace(
        canonical_sha256=lambda: "a" * 64,
        requested_period="M1", requested_parameters_json="{}",
        requested_window_from_utc="2026-08-19T00:00:00Z",
        requested_window_to_utc="2026-08-20T00:00:00Z",
    )

    with pytest.raises(RuntimeError, match="timeout forwarding"):
        OwnedMt5ProfessionalBoundary(
            terminal_data_dir=tmp_path,
            **({} if explicit_timeout is None else {"tester_timeout_seconds": explicit_timeout}),
        )(
            approved=object(), artifacts=artifacts, reservation=reservation,
            stage="oos", ordinal=1, professional_profile=profile,
            attempt_id="attempt-1", evaluation_mode="tick",
        )

    assert captured == {"timeout": expected_timeout, "startup_wait": expected_timeout}


def test_producer_rejects_analyzer_collection_before_primitive_list_construction() -> None:
    evidence = MarketDivergenceEvidence(
        TickStreamEvidence(None, 0, "a" * 64),
        TickStreamEvidence(None, 0, "b" * 64),
        (object(),) * (DIVERGENCE_MAX_COLLECTION_ITEMS + 1),
    )
    with pytest.raises(ValueError, match="collection exceeds"):
        _canonicalize_divergence_value(evidence)


def _diagnostic_with_material(value: object) -> SimpleNamespace:
    return SimpleNamespace(
        market_divergence=SimpleNamespace(evidence=value, weights={}, exposure=({"no_exposure": True},))
    )


def test_diagnostic_divergence_aborts_shared_list_expansion_at_node_budget() -> None:
    shared = [0] * DIVERGENCE_MAX_COLLECTION_ITEMS
    with pytest.raises(ValueError, match="node count exceeds"):
        _diagnostic_divergence(_diagnostic_with_material({str(index): shared for index in range(5)}))


def test_diagnostic_divergence_refuses_excess_depth_without_recursion_error() -> None:
    value: object = "leaf"
    for _ in range(13):
        value = {"nested": value}
    with pytest.raises(ValueError, match="nesting exceeds"):
        _diagnostic_divergence(_diagnostic_with_material(value))


def test_diagnostic_divergence_stops_before_over_budget_list_tail() -> None:
    class ObservedList(list[object]):
        consumed = 0

        def __iter__(self):
            for item in super().__iter__():
                self.consumed += 1
                yield item

    values = ObservedList(["x" * DIVERGENCE_CANONICAL_BUDGET_BYTES, "unreachable-tail"])
    with pytest.raises(ValueError, match="total canonical byte budget"):
        _diagnostic_divergence(_diagnostic_with_material(values))
    assert values.consumed == 1


def test_real_divergence_analyzer_canonicalizes_supported_2048_day_geometry() -> None:
    report = dataclasses.replace(
        driver._optimization_probe_report(), orders=(), orders_evidence_complete=True
    )
    reachability = tuple(
        DailyReachability(
            f"{(date(2020, 1, 1) + timedelta(days=offset)).isoformat()}",
            1.0,
            2.0,
            1.01,
            2.01,
            1.1,
            2.1,
            1.11,
            2.11,
        )
        for offset in range(2048)
    )
    divergence = _analyze_closed_bar_divergence(
        report,
        MarketDivergenceEvidence(
            TickStreamEvidence(None, 2048, "a" * 64),
            TickStreamEvidence(None, 2048, "b" * 64),
            reachability,
        ),
    )

    assert len(divergence.evidence.reachability) == 2048
    assert divergence.exposure == (
        {
            "no_exposure": True,
            "operations": [],
            "potentially_exposed_ids": [],
            "unexposed_divergent_days": [item.day for item in reachability],
        },
    )
    execution = ProfessionalBoundaryExecution(
        _execution("unused", _DEFAULT_RESERVATION).receipt,
        0.0,
        0,
        b"",
        report,
        divergence,
    )
    material = _diagnostic_divergence(execution)

    def strict_primitive(value: object) -> bool:
        if value is None or type(value) in {str, bool, int, float}:
            return True
        if type(value) is list:
            return all(strict_primitive(item) for item in value)
        if type(value) is dict:
            return all(type(key) is str and strict_primitive(item) for key, item in value.items())
        return False

    assert strict_primitive(material)
    canonical = canonical_divergence_material(material)
    assert isinstance(canonical["source_evidence"]["reachability"], list)
    assert len(canonical["source_evidence"]["reachability"]) == 2048
    assert canonical["exposure"][0]["unexposed_divergent_days"] == [
        item.day for item in reachability
    ]

    conn = _database()

    def spawn(attempt_id, reservation):
        return dataclasses.replace(
            _execution(attempt_id, reservation), divergence=material,
        )

    committed = _run_diagnostic(conn, spawn)
    assert committed is not None and committed.verdict == "PASS"
    attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality"
    ).attempts[0]
    incident = DivergenceDecisionRepository(conn).get_incident(attempt.attempt_id)
    assert incident is not None and incident.status == "continued"


@pytest.mark.parametrize("losing_optimization_point", [False, True])
def test_composition_root_runs_authenticated_wfo_through_pipeline_boundary(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    losing_optimization_point: bool,
) -> None:
    conn = connect(":memory:")
    campaign, candidate, strategy, _ = driver._setup(
        conn, name="production_wfo", entry_state=CandidateState.GENERATED
    )
    profile = _profile()
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
    )
    base_configs = driver._configs()
    pipeline_configs = dataclasses.replace(
        base_configs,
        execution_fidelity=ExecutionFidelityPolicy(),
        true_walk_forward=config,
    )
    manifest_json = canonical_evaluation_manifest_json(
        EvaluationDatasetManifestV2(
            2,
            profile.terminal_id,
            profile.terminal_build,
            4,
            profile.symbol.casefold(),
            canonical_symbol_contract_sha256(profile),
            "M15",
            tuple(
                DatasetWindow(start, end, 1, "5" * 64)
                for start, end in production_driver.required_evaluation_windows(
                    campaign, pipeline_configs
                )
            ),
        )
    )
    profile = dataclasses.replace(
        profile,
        dataset_snapshot_json=manifest_json,
        dataset_sha256=hashlib.sha256(manifest_json.encode()).hexdigest(),
    )
    values = json.loads(profile.canonical_json())
    declared = set(
        "model deposit tester_agent commission_per_lot slippage_points sessions "
        "timezone".split()
    )
    envelope = {
        name: {
            "value": value,
            "source_kind": "declared" if name in declared else "observed",
            "source_identity": "operator" if name in declared else "research_01",
            "captured_at": "2020-02-01T00:00:00Z",
            "verification": "verified",
        }
        for name, value in values.items()
    }
    profile_json = json.dumps(envelope, sort_keys=True, separators=(",", ":"))
    conn.execute(
        "INSERT INTO tester_execution_profiles"
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) VALUES (2,4,?,?,?)",
        (profile_json, hashlib.sha256(profile_json.encode()).hexdigest(), "2020-02-01T00:00:00Z"),
    )
    profile_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        (
            (
                profile_id,
                name,
                json.dumps(field["value"], separators=(",", ":")),
                field["source_kind"],
                field["source_identity"],
                field["captured_at"],
                field["verification"],
            )
            for name, field in envelope.items()
        ),
    )
    conn.execute(
        "INSERT INTO campaign_execution_profiles"
        "(campaign_id,profile_id,recorded_at_utc) VALUES (?,?,?)",
        (campaign.id, profile_id, "2020-02-01T00:00:00Z"),
    )
    projection = ExecutionProfileRepository(conn).runtime_projection(profile_id)
    conn.execute(
        "INSERT INTO strategy_designs"
        "(design_id,campaign_id,design_json,status,created_at_utc) VALUES (?,?,?,'DRAFTED',?)",
        ("design-wfo", campaign.id, "{}", "2020-02-01T00:00:00Z"),
    )
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"owned executable")
    mq5 = tmp_path / "candidate.mq5"
    mq5.write_text("// generated candidate", encoding="utf-8")
    approved = Namespace(
        terminal_id="research_01",
        mode=Mode.RESEARCH,
        path=str(tmp_path / "terminal64.exe"),
        research_prefix=str(tmp_path),
    )
    monkeypatch.setattr(driver, "_approved_target", lambda: approved)
    code_sha = hashlib.sha256(ex5.read_bytes()).hexdigest()
    repo = GenerationAttemptRepository(conn)
    attempt = repo.allocate(
        design_id="design-wfo",
        candidate_key=candidate.candidate_id,
        generation_input_sha256="1" * 64,
        recorded_at_utc="2020-02-01T00:00:01Z",
    )
    seed = repo.append_seed(
        attempt_id=attempt.attempt_id,
        source_text="// generated candidate",
        plan_json='{"dependencies":[["EMA","H1",14]]}',
        recorded_at_utc="2020-02-01T00:00:02Z",
    )
    repo.append_code_authority(
        attempt_id=attempt.attempt_id,
        seed_sha256=seed.seed_sha256,
        ex5_sha256=code_sha,
        recorded_at_utc="2020-02-01T00:00:03Z",
    )
    repo.finish_success(
        attempt_id=attempt.attempt_id, ex5_path=ex5, recorded_at_utc="2020-02-01T00:00:04Z"
    )
    repo.select_success(
        candidate_key=candidate.candidate_id,
        attempt_id=attempt.attempt_id,
        recorded_at_utc="2020-02-01T00:00:05Z",
    )
    CandidateCausalAuthorityRepository(conn).put_once(
        CandidateCausalAuthority(
            campaign.id,
            candidate.id,
            candidate.candidate_id,
            "2" * 64,
            code_sha,
            projection.campaign_profile_sha256,
            projection.runtime_profile_sha256,
            "UTC",
            (("EMA", "H1", 14),),
            "2020-02-01T00:00:06Z",
        )
    )
    calls: list[str] = []
    crash_after_final_oos_seal = True

    def boundary(**kwargs) -> ProfessionalBoundaryExecution:
        nonlocal crash_after_final_oos_seal
        before_dispatch = kwargs.get("before_dispatch")
        if before_dispatch is not None:
            before_dispatch()
        reservation = kwargs["reservation"]
        window = require_evaluation_window(
            __import__("rtb.tester.tickdata", fromlist=["parse_evaluation_dataset_manifest"])
            .parse_evaluation_dataset_manifest(profile.dataset_snapshot_json),
            reservation.requested_window_from_utc,
            reservation.requested_window_to_utc,
        )
        calls.append(kwargs["stage"])
        journal, report = tmp_path / "journal.log", tmp_path / "report.htm"
        journal.write_bytes(b"before")
        report.write_bytes(b"report")
        origin = snapshot_spawn_origin(
            owner_name="Global\\wfo",
            metadata=OwnedProcessMetadata(
                len(calls) + 10,
                kwargs["recorded_at_utc"],
                "terminal64.exe",
                "terminal64.exe /portable",
            ),
            terminal_data_dir=tmp_path,
            lease_sha256="3" * 64,
            journal_path=journal,
            report_path=report,
        )
        journal.write_bytes(b"before\nowned")
        sealed = seal_post_run_artifacts(
            origin, owner_name="Global\\wfo", journal_path=journal, report_path=report
        )
        post = PostRunEvidence(
            reservation_sha256=reservation.canonical_sha256(),
            causal_authority_sha256=reservation.causal_authority_sha256,
            terminal_id=profile.terminal_id,
            terminal_build=profile.terminal_build,
            dataset_sha256=profile.dataset_sha256,
            model=4,
            actual_period=reservation.requested_period,
            effective_parameters_json=reservation.requested_parameters_json,
            actual_window_from_utc=reservation.requested_window_from_utc,
            actual_window_to_utc=reservation.requested_window_to_utc,
            report_sha256=sealed.report_sha256,
            delivered_stream_count=1,
            delivered_stream_sha256="5" * 64,
            frame_sha256="6" * 64,
            spawn_origin_json=origin.canonical_json(),
            artifact_evidence_json=sealed.canonical_json(),
            owned_composite_sha256=owned_artifact_composite_sha256(origin, sealed),
        )
        receipt = ExecutionReceipt.create(
            requested_profile=profile,
            effective=EffectiveTesterConfiguration.from_profile(profile),
                dataset=DatasetAttestation(
                    profile.dataset_sha256,
                    window.tick_sha256,
                    window.tick_sha256,
                    window.tick_sha256,
                    reservation.requested_window_from_utc,
                    reservation.requested_window_to_utc,
                    window.tick_sha256,
                    window.count,
                    window.count,
                    window.count,
                    window.count,
                ),
            report_sha256=sealed.report_sha256,
            recorded_at_utc=kwargs["recorded_at_utc"],
            reservation_identity=reservation,
            post_run_evidence=post,
        )
        receipt.require_decisive()
        diagnostic = b""
        if kwargs["stage"] == "causality":
            metadata = StrategyCausalityMetadata(
                required_warmup_bars=14,
                available_warmup_bars=20,
                observations=(
                    CausalObservation(
                        "EMA",
                        "H1",
                        "2020-01-01T00:00:00Z",
                        "2020-01-01T01:00:00Z",
                        "2020-01-01T01:00:00Z",
                        "2020-01-01T01:00:00Z",
                        20,
                    ),
                ),
            )
            diagnostic = json.dumps(
                {
                    "attempt_id": kwargs["attempt_id"],
                    "metadata": json.loads(metadata.canonical_json()),
                    "receipt_sha256": receipt.canonical_sha256(),
                    "reservation_sha256": reservation.canonical_sha256(),
                    "schema": "rtb.attested-diagnostic/v1",
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        parsed_report = (
            driver._optimization_probe_report()
            if kwargs["stage"] == "optimization"
            else driver._make_profitable_report()
        )
        if (losing_optimization_point and kwargs["stage"] == "optimization"
                and calls.count("optimization") == 1):
            parsed_report = dataclasses.replace(
                parsed_report,
                metrics=dataclasses.replace(parsed_report.metrics, total_net_profit=-2.0),
            )
        market_divergence = None
        if kwargs["stage"] == "final-oos":
            parsed_report = dataclasses.replace(parsed_report, orders_evidence_complete=True)
            market_divergence = _analyze_closed_bar_divergence(
                parsed_report,
                MarketDivergenceEvidence(
                    TickStreamEvidence(None, 3, "a" * 64),
                    TickStreamEvidence(None, 3, "b" * 64),
                    (DailyReachability(
                        "2020-02-01", 1.0, 2.0, 1.0, 2.0, 1.1, 2.1, 1.1, 2.1
                    ),),
                ),
            )
        execution = ProfessionalBoundaryExecution(
            receipt,
            parsed_report.metrics.total_net_profit,
            parsed_report.metrics.total_trades,
            diagnostic,
            parsed_report,
            market_divergence,
        )
        if kwargs["stage"] == "final-oos" and crash_after_final_oos_seal:
            kwargs["seal_execution_fn"](execution)
            crash_after_final_oos_seal = False
            raise SystemExit("crash after sealed final OOS response")
        return execution

    def exploratory(**kwargs) -> ExploratoryBoundaryExecution:
        before_dispatch = kwargs.get("before_dispatch")
        if before_dispatch is not None:
            before_dispatch()
        dispatch = kwargs["dispatch"]
        reservation = ExploratoryReservation(
            candidate.candidate_id, dispatch.dispatch_id, dispatch.plan_sha256,
            kwargs["generation"].attempt_id, code_sha,
            kwargs["professional_profile"].canonical_sha256(),
            json.dumps(dict(kwargs["parameters"]), sort_keys=True, separators=(",", ":")),
            profile.symbol, "M1", "2020-01-01T00:00:00Z",
            "2020-01-31T00:00:00Z", "8" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "8" * 64, "8" * 64, "8" * 64,
            "9" * 64, "a" * 64, "b" * 64, kwargs["recorded_at_utc"],
        )
        receipt.require_non_decisive()
        return ExploratoryBoundaryExecution(receipt, driver._optimization_probe_report())

    boundary.execute_exploratory = exploratory  # type: ignore[attr-defined]

    deps = _build_tester_deps(Namespace(no_report=True, oos_spend_confirmed=False), conn, professional_boundary=boundary)
    fake = driver.FakeTester(
        [driver._make_profitable_report(), driver._make_profitable_report()]
            + [driver._make_profitable_report()] * driver._OPTIMIZATION_GRID_SIZE
        + [driver._make_profitable_report()]
    )
    fake_deps = fake.deps()
    deps = dataclasses.replace(
        deps,
        run_backtest_fn=fake_deps.run_backtest_fn,
        parse_report_fn=fake_deps.parse_report_fn,
        compile_ea_fn=lambda *_args, **_kwargs: ex5,
    )
    run_args = {
        "campaign": campaign,
        "candidate": candidate,
        "strategy": strategy,
        "deps": deps,
        "configs": pipeline_configs,
        "artifacts": CandidateArtifacts(
            ex5, "EURUSD", "M15", code_sha, mq5_path=mq5, design_id="design-wfo"
        ),
    }
    monkeypatch.setattr(
        "rtb.orchestrator.producers._persisted_evaluation_mode", lambda *_args: "tick"
    )
    real_append_sealed = StagedOptimizationRepository.append_sealed
    crashed_wfo_dispatch: str | None = None

    def crash_after_wfo_attempt(self, dispatch_id, *args, **kwargs):
        nonlocal crashed_wfo_dispatch
        dispatch = self.get_dispatch(dispatch_id)
        if (
            dispatch is not None
            and dispatch.stage == "WFO_SELECTION_MODEL4"
            and crashed_wfo_dispatch is None
        ):
            crashed_wfo_dispatch = dispatch_id
            raise RuntimeError("crash after WFO attempt before staged seal")
        return real_append_sealed(self, dispatch_id, *args, **kwargs)

    monkeypatch.setattr(StagedOptimizationRepository, "append_sealed", crash_after_wfo_attempt)
    monkeypatch.setattr(
        "rtb.orchestrator.driver.ExecutionFidelityRepository",
        lambda _conn: SimpleNamespace(
            require=lambda _campaign_id: (_ for _ in ()).throw(ValueError("missing policy"))
        ),
    )
    with pytest.raises(
        InputBindingError,
        match="campaign has no persisted execution fidelity policy",
    ):
        driver._run(conn, **run_args)
    assert calls == []
    assert crashed_wfo_dispatch is None
    return

    assert conn.execute(
        "SELECT count(*) FROM professional_stage_attempts WHERE candidate_id=? "
        "AND stage='wfo-train-0' AND state='COMMITTED' AND verdict='PASS'",
        (candidate.id,),
    ).fetchone() == (1,)
    first_wfo_stage = next(call for call in calls if call.startswith("wfo-train-"))
    monkeypatch.setattr(StagedOptimizationRepository, "append_sealed", real_append_sealed)
    paused = driver._run(conn, **run_args, oos_spend_confirmed=False)
    assert paused.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert paused.retry_hint == "confirm-oos-spend"
    assert "final-oos" not in calls
    assert conn.execute("SELECT COUNT(*) FROM final_oos_owners").fetchone()[0] == 0
    pre_oos_calls = list(calls)
    repeated_pause = driver._run(conn, **run_args, oos_spend_confirmed=False)
    assert repeated_pause.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert calls == pre_oos_calls
    authorized_deps = _build_tester_deps(
        Namespace(no_report=True, oos_spend_confirmed=True), conn,
        professional_boundary=boundary,
    )
    run_args["deps"] = dataclasses.replace(deps, final_oos_fn=authorized_deps.final_oos_fn)
    with pytest.raises(SystemExit, match="crash after sealed final OOS response"):
        first_outcome = driver._run(conn, **run_args)
        pytest.fail(f"pipeline stopped before final OOS: {first_outcome}")
    assert calls.count(first_wfo_stage) == driver._OPTIMIZATION_GRID_SIZE
    assert conn.execute(
        "SELECT count(*) FROM professional_stage_attempts WHERE candidate_id=? "
        "AND stage='wfo-train-0' AND ordinal=1",
        (candidate.id,),
    ).fetchone() == (1,)
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None
    assert conn.execute(
        "SELECT state FROM professional_stage_attempts "
        "WHERE candidate_id=? AND stage='final-oos'",
        (candidate.id,),
    ).fetchall() == [("DISPATCHED",)]

    real_record_oos = production_driver.record_oos_result

    def crash_after_ingest(*args, **kwargs):
        assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is not None
        raise SystemExit("crash after OOS ingest")

    monkeypatch.setattr(production_driver, "record_oos_result", crash_after_ingest)
    with pytest.raises(SystemExit, match="crash after OOS ingest"):
        driver._run(conn, **run_args)
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM final_oos_bindings").fetchone()[0] == 0

    monkeypatch.setattr(production_driver, "record_oos_result", real_record_oos)
    real_append_binding = FinalOosRepository.append_binding

    def crash_before_binding(self, **kwargs):
        assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is not None
        assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 1
        assert CandidateRepository(conn).get(candidate.candidate_id).state == "OUT_OF_SAMPLE_PASSED"
        raise SystemExit("crash after OOS result before binding")

    monkeypatch.setattr(FinalOosRepository, "append_binding", crash_before_binding)
    with pytest.raises(SystemExit, match="crash after OOS result before binding"):
        driver._run(conn, **run_args)
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM final_oos_bindings").fetchone()[0] == 0
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"

    monkeypatch.setattr(FinalOosRepository, "append_binding", real_append_binding)
    outcome = driver._run(conn, **run_args)
    assert outcome.kind is OutcomeKind.APPROVED
    assert conn.execute(
        "SELECT status FROM divergence_incidents WHERE candidate_id=?",
            (candidate.id,),
        ).fetchone() == ("auto_continued",)
    final_attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=candidate.id, stage="final-oos"
    ).attempts[0]
    authenticated = ProfessionalAttemptRepository(conn).require_passing_attempt(
        attempt_id=final_attempt.attempt_id, candidate_id=candidate.id, stage="final-oos"
    )
    final_receipt = ExecutionReceipt.from_json(authenticated.receipt_json or "")
    assert final_receipt.reservation_identity is not None
    assert final_receipt.reservation_identity.candidate_id == candidate.candidate_id
    assert final_receipt.reservation_identity.campaign_id == campaign.campaign_id
    assert final_receipt.reservation_identity.requested_window_from_utc.startswith(
        campaign.oos_start_utc[:10]
    )

    assert calls == ["optimization"] * 3 + ["wfo-train-0"] * 3 + [
        "wfo-validate-0", "causality", "final-oos"
    ]
    optimization_ledger = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=candidate.id, stage="optimization"
    )
    assert optimization_ledger.complete is True
    assert optimization_ledger.total_search_cost == 3
    assert all(item.evidence_valid for item in optimization_ledger.attempts)
    staged_cost = conn.execute(
        "SELECT stage,count(*),sum(search_cost_charge) FROM staged_attempt_dispatches "
        "WHERE candidate_id=? GROUP BY stage ORDER BY stage", (candidate.id,),
    ).fetchall()
    assert staged_cost == [
        ("DECISIVE_MODEL4", 3, 3),
        ("SCREENING_MODEL1_M1_OHLC", 3, 3),
        ("WFO_SELECTION_MODEL4", 3, 3),
    ]
    screening_receipts = conn.execute(
        "SELECT o.receipt_json FROM staged_attempt_outcomes o "
        "JOIN staged_attempt_dispatches d ON d.dispatch_id=o.dispatch_id "
        "WHERE d.candidate_id=? AND d.stage='SCREENING_MODEL1_M1_OHLC'",
        (candidate.id,),
    ).fetchall()
    assert len(screening_receipts) == 3
    for (raw,) in screening_receipts:
        receipt = ExploratoryExecutionReceipt(**{
            **json.loads(raw),
            "reservation": ExploratoryReservation(**json.loads(raw)["reservation"]),
        })
        receipt.require_non_decisive()
    transitions = [
        row[0]
        for row in conn.execute(
            "SELECT to_state FROM transition_log WHERE candidate_id=? AND from_state<>'IDEA' "
            "ORDER BY id",
            (candidate.id,),
        )
    ]
    assert transitions == [
        "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED", "OPTIMIZED",
        "OUT_OF_SAMPLE_PASSED", "WALK_FORWARD_PASSED", "SENSITIVITY_PASSED",
        "MONTE_CARLO_PASSED", "APPROVED_FOR_DEMO",
    ]
    evidence = conn.execute(
        "SELECT tester_profile_status,statistical_status,causality_status,"
        "walk_forward_status FROM professional_approval_evidence WHERE candidate_id=?",
        (candidate.id,),
    ).fetchall()
    assert evidence == [("PASS", "PASS", "PASS", "PASS")]
    lineage_json = conn.execute(
        "SELECT lineage_json FROM professional_approval_evidence WHERE candidate_id=?",
        (candidate.id,),
    ).fetchone()[0]
    assert "final-oos" in {item["stage"] for item in json.loads(lineage_json)["attempts"]}
    lineage = json.loads(lineage_json)
    assert lineage["schema_version"] == 2
    assert lineage["staged_search"]["selection_total"] == 9
    before_projection = conn.total_changes
    dossier = _professional_evidence_projection(
        conn, campaign=campaign, candidate=CandidateRepository(conn).get(candidate.candidate_id),
        oos=production_driver.OOSResultRepository(conn).get(campaign.id),
    )
    assert conn.total_changes == before_projection
    assert dossier.integrity == "PASS"
    assert dossier.total_search_cost == 9
    assert dossier.staged_search.integrity == "PASS"
    assert dossier.staged_search.categories == {
        "screening_model1_m1_ohlc": 3,
        "decisive_model4": 3,
        "wfo_selection_model4": 3,
    }
    assert dossier.staged_search.validation_counts == {
        "wfo_validation_model4": 1,
        "final_oos_model4": 1,
    }
    assert all(lineage["staged_search"]["roots"].values())

    original_decisive_root = conn.execute(
        "SELECT decisive_root_sha256 FROM staged_decisive_results WHERE candidate_id=?",
        (candidate.id,),
    ).fetchone()[0]
    conn.execute("DROP TRIGGER staged_decisive_no_update")
    conn.execute(
        "UPDATE staged_decisive_results SET decisive_root_sha256=? WHERE candidate_id=?",
        ("e" * 64, candidate.id),
    )
    before_drift_projection = conn.total_changes
    drifted = _professional_evidence_projection(
        conn, campaign=campaign, candidate=CandidateRepository(conn).get(candidate.candidate_id),
        oos=production_driver.OOSResultRepository(conn).get(campaign.id),
    )
    assert conn.total_changes == before_drift_projection
    assert drifted.integrity == "INCONCLUSIVE"
    assert drifted.staged_search.integrity == "INCONCLUSIVE"
    assert len(drifted.staged_search.attempts) == 9
    conn.execute(
        "UPDATE staged_decisive_results SET decisive_root_sha256=? WHERE candidate_id=?",
        (original_decisive_root, candidate.id),
    )
    conn.execute(
        "CREATE TRIGGER staged_decisive_no_update BEFORE UPDATE ON "
        "staged_decisive_results BEGIN SELECT RAISE(ABORT,'staged decisive results "
        "are append-only'); END"
    )

    calls_before_tamper = list(calls)
    conn.execute("DROP TRIGGER final_oos_bindings_no_update")
    conn.execute(
        "UPDATE final_oos_bindings SET run_hash=? WHERE campaign_id=?",
        ("f" * 64, campaign.id),
    )
    refused = driver._run(conn, **run_args)
    assert refused.kind is OutcomeKind.INCONCLUSIVE
    assert "binding" in (refused.failure or "")
    assert calls == calls_before_tamper


def test_exploratory_boundary_seals_its_agent_journal_in_replace_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MetaTester can recreate the same-name Agent log mid-run; the hashed-only
    exploratory journal uses the professional runner's replace semantics."""
    captured: dict[str, object] = {}

    def runner(**kwargs):
        captured.update(kwargs)
        raise RuntimeError("stop after runner construction")

    pinned = SimpleNamespace(
        window_from_utc="2022-01-01T00:00:00Z", window_to_utc="2022-02-01T00:00:00Z",
        canonical_sha256=lambda: "d" * 64,
    )
    monkeypatch.setattr("rtb.tester.read_owned_m1_identity", lambda *_args: pinned)
    monkeypatch.setattr("rtb.orchestrator.producers.make_owned_process_runner", runner)
    profile = SimpleNamespace(symbol="EURUSD", canonical_sha256=lambda: "c" * 64)

    with pytest.raises(RuntimeError, match="stop after runner construction"):
        OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path).execute_exploratory(
            approved=object(),
            artifacts=SimpleNamespace(code_sha256="b" * 64, jobs_cwd=str(tmp_path),
                                      ex5_path=tmp_path / "x.ex5", period="M30"),
            candidate=SimpleNamespace(candidate_id="candidate-1"),
            parameters={"InpSwingBars": 5},
            dispatch=SimpleNamespace(dispatch_id="e" * 64, plan_sha256="f" * 64),
            generation=SimpleNamespace(attempt_id="a" * 64),
            professional_profile=profile,
            from_date=date(2022, 1, 1), to_date=date(2022, 1, 31),
            recorded_at_utc="2026-11-10T00:00:00Z",
        )

    assert captured["journal_mode"] == "replace"
    assert captured["owner_name"] == "Global\\rtb-exploratory-" + "e" * 16
