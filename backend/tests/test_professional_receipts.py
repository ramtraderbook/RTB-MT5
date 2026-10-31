# ruff: noqa: E501
from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from rtb.api.projections import divergence_incident
from rtb.audit.window import InvalidWindowBoundError
from rtb.broker_clock import BrokerClock
from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.states import CandidateState
from rtb.causality import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalityEvidenceRepository,
    CausalityPreconditionError,
    CausalObservation,
    StrategyCausalityMetadata,
)
from rtb.causality.precondition import require_oos_causality_precondition
from rtb.causality.storage import AttemptCausalityEvidenceRepository
from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult, build_optimization_result
from rtb.optimization.objective import objective_from_config
from rtb.orchestrator.driver import _produce_revalidation_or_reject_inconclusive
from rtb.orchestrator.models import OperatorDecisionRequiredError
from rtb.orchestrator.professional import (
    DiagnosticExecution,
    ProfessionalEvidenceCoordinator,
    _identity_from_attempt,
    _metadata_from_log,
    run_attested_diagnostic,
)
from rtb.owned_process import (
    OwnedProcessMetadata,
    owned_artifact_composite_sha256,
    seal_post_run_artifacts,
    snapshot_spawn_origin,
)
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateCausalAuthority,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
    TransitionLogRepository,
)
from rtb.storage.db import connect
from rtb.storage.divergence_decisions import DivergenceDecisionRepository
from rtb.storage.evidence import (
    HmacEvidenceAuthority,
    ProfessionalAttemptRepository,
    ProfessionalEvidenceValidationCheck,
    ProfessionalEvidenceValidationError,
)
from rtb.storage.schema import apply_migrations
from rtb.tester.receipt import (
    DatasetAttestation,
    EffectiveTesterConfiguration,
    InconclusiveTesterReceiptError,
    PostRunEvidence,
    ReservationIdentity,
)
from tests.test_professional_evidence import (
    _DEFAULT_POST_RUN_EVIDENCE,
    _DEFAULT_RESERVATION,
    _profile,
    _receipt,
)


@pytest.fixture(autouse=True)
def _professional_evidence_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def test_execution_receipt_snapshot_rejects_noncanonical_and_preserves_tester_hash() -> None:
    receipt = _execution("a" * 64, _DEFAULT_RESERVATION).receipt
    canonical = receipt.canonical_json()

    snapshot = ExecutionReceiptSnapshot.from_json(canonical)

    assert snapshot.canonical_json == canonical
    assert snapshot.canonical_sha256 == receipt.canonical_sha256()
    assert snapshot.reservation_identity_json == receipt.reservation_identity_json()
    assert snapshot.reservation_identity_sha256 == receipt.reservation_identity_sha256()
    with pytest.raises(ValueError, match="canonical"):
        ExecutionReceiptSnapshot.from_json(canonical + " ")
    with pytest.raises(ValueError, match="unknown"):
        ExecutionReceiptSnapshot.from_json(json.dumps(
            {**json.loads(canonical), "extra": True}, sort_keys=True, separators=(",", ":")
        ))


def _receipt_with_broker_clock(clock: BrokerClock):
    profile = dataclasses.replace(_profile(), timezone=None, broker_clock=clock)
    profile_sha256 = profile.canonical_sha256()
    receipt = _receipt()
    reservation = dataclasses.replace(
        receipt.reservation_identity, requested_profile_sha256=profile_sha256,
    )
    assert reservation is not None
    observed = dataclasses.replace(
        receipt.post_run_evidence, reservation_sha256=reservation.canonical_sha256(),
    )
    return dataclasses.replace(
        receipt,
        requested_profile_json=profile.canonical_json(),
        requested_profile_sha256=profile_sha256,
        effective=EffectiveTesterConfiguration.from_profile(profile),
        reservation_identity=reservation,
        post_run_evidence=observed,
    )


# T3a: optional native cost facts observed at profile capture (MetaTrader5 values).
_NATIVE_FACTS = {
    "trade_calc_mode": 0, "currency_profit": "USD", "currency_margin": "USD",
    "swap_mode": 4, "swap_rollover3days": 3,
}


def _receipt_with_profile_json(profile, profile_json: str):
    profile_sha256 = hashlib.sha256(profile_json.encode("utf-8")).hexdigest()
    receipt = _receipt()
    reservation = dataclasses.replace(
        receipt.reservation_identity, requested_profile_sha256=profile_sha256,
    )
    observed = dataclasses.replace(
        receipt.post_run_evidence, reservation_sha256=reservation.canonical_sha256(),
    )
    return dataclasses.replace(
        receipt, requested_profile_json=profile_json, requested_profile_sha256=profile_sha256,
        effective=EffectiveTesterConfiguration.from_profile(profile),
        reservation_identity=reservation, post_run_evidence=observed,
    )


def test_optional_margin_currency_preserves_existing_positional_constructor() -> None:
    legacy_facts = {name: value for name, value in _NATIVE_FACTS.items()
                    if name != "currency_margin"}
    profile = dataclasses.replace(_profile(), **legacy_facts)
    legacy_arguments = [getattr(profile, field.name) for field in dataclasses.fields(profile)
                        if field.name != "currency_margin"]
    rebuilt = type(profile)(*legacy_arguments)
    assert rebuilt.currency_margin is None
    assert rebuilt.canonical_json() == profile.canonical_json()
    assert rebuilt.canonical_sha256() == profile.canonical_sha256()


def test_missing_margin_currency_preserves_profile_and_receipt_identity() -> None:
    legacy_facts = {name: value for name, value in _NATIVE_FACTS.items()
                    if name != "currency_margin"}
    profile = dataclasses.replace(_profile(), **legacy_facts)
    explicit_missing = dataclasses.replace(profile, currency_margin=None)
    assert "currency_margin" not in json.loads(profile.canonical_json())
    assert explicit_missing.canonical_json() == profile.canonical_json()
    assert explicit_missing.canonical_sha256() == profile.canonical_sha256()
    receipt = _receipt_with_profile_json(profile, profile.canonical_json())
    snapshot = ExecutionReceiptSnapshot.from_json(receipt.canonical_json())
    assert snapshot.canonical_sha256 == receipt.canonical_sha256()


def test_execution_receipt_snapshot_accepts_a_profile_with_native_cost_facts() -> None:
    profile = dataclasses.replace(_profile(), **_NATIVE_FACTS)
    receipt = _receipt_with_profile_json(profile, profile.canonical_json())

    snapshot = ExecutionReceiptSnapshot.from_json(receipt.canonical_json())

    assert snapshot.canonical_sha256 == receipt.canonical_sha256()


@pytest.mark.parametrize("bad", [
    {"swap_mode": "4"}, {"trade_calc_mode": True}, {"trade_calc_mode": 99},
    {"swap_rollover3days": 7}, {"currency_profit": "usd"}, {"currency_profit": ""},
    {"currency_margin": "usd"}, {"currency_margin": ""}, {"currency_margin": 840},
], ids=repr)
def test_execution_receipt_snapshot_refuses_malformed_native_cost_facts(bad) -> None:
    profile = dataclasses.replace(_profile(), **_NATIVE_FACTS)
    tampered = json.dumps({**json.loads(profile.canonical_json()), **bad},
                          sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    receipt = _receipt_with_profile_json(profile, tampered)

    with pytest.raises(ValueError, match=f"receipt profile {next(iter(bad))} is invalid"):
        ExecutionReceiptSnapshot.from_json(receipt.canonical_json())


@pytest.mark.parametrize("clock", [
    BrokerClock("iana", timezone="UTC"),
    BrokerClock(
        "dst_schedule", standard_utc_offset_minutes=120,
        daylight_utc_offset_minutes=180, daylight_schedule_timezone="Europe/Athens",
    ),
])
def test_execution_receipt_snapshot_accepts_canonical_broker_clock_receipts(
    clock: BrokerClock,
) -> None:
    receipt = _receipt_with_broker_clock(clock)
    receipt.require_decisive()

    snapshot = ExecutionReceiptSnapshot.from_json(receipt.canonical_json())

    assert snapshot.canonical_json == receipt.canonical_json()
    assert snapshot.canonical_sha256 == receipt.canonical_sha256()


@pytest.mark.parametrize("mutation", [
    lambda clock: {key: value for key, value in clock.items() if key != "timezone"},
    lambda clock: {**clock, "unknown": None},
    lambda clock: {**clock, "timezone": "UTC"},
    lambda clock: {**clock, "standard_utc_offset_minutes": None},
    lambda clock: {**clock, "standard_utc_offset_minutes": True},
    lambda clock: {**clock, "daylight_utc_offset_minutes": 120},
    lambda clock: {**clock, "daylight_schedule_timezone": " Europe/Athens"},
])
def test_execution_receipt_snapshot_rejects_noncanonical_broker_clock_shapes(mutation) -> None:
    receipt = _receipt_with_broker_clock(BrokerClock(
        "dst_schedule", standard_utc_offset_minutes=120,
        daylight_utc_offset_minutes=180, daylight_schedule_timezone="Europe/Athens",
    ))
    payload = json.loads(receipt.canonical_json())
    payload["requested_profile_json"] = json.dumps(
        {
            **json.loads(payload["requested_profile_json"]),
            "broker_clock": mutation(
                json.loads(payload["requested_profile_json"])["broker_clock"]
            ),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    payload["requested_profile_sha256"] = hashlib.sha256(
        payload["requested_profile_json"].encode()
    ).hexdigest()
    payload["reservation_identity"]["requested_profile_sha256"] = payload[
        "requested_profile_sha256"
    ]
    payload["post_run_evidence"]["reservation_sha256"] = hashlib.sha256(json.dumps(
        payload["reservation_identity"], sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))

    with pytest.raises(ValueError, match="broker clock|unknown|missing"):
        ExecutionReceiptSnapshot.from_json(canonical)


@pytest.mark.parametrize("mutation", [
    lambda clock: {**clock, "timezone": None},
    lambda clock: {**clock, "standard_utc_offset_minutes": 0},
    lambda clock: {**clock, "timezone": "Unknown/Nowhere"},
])
def test_execution_receipt_snapshot_rejects_invalid_iana_clock_values(mutation) -> None:
    receipt = _receipt_with_broker_clock(BrokerClock("iana", timezone="UTC"))
    payload = json.loads(receipt.canonical_json())
    profile = json.loads(payload["requested_profile_json"])
    profile["broker_clock"] = mutation(profile["broker_clock"])
    payload["requested_profile_json"] = json.dumps(
        profile, sort_keys=True, separators=(",", ":")
    )
    payload["requested_profile_sha256"] = hashlib.sha256(
        payload["requested_profile_json"].encode()
    ).hexdigest()
    payload["reservation_identity"]["requested_profile_sha256"] = payload[
        "requested_profile_sha256"
    ]
    payload["post_run_evidence"]["reservation_sha256"] = hashlib.sha256(json.dumps(
        payload["reservation_identity"], sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()

    with pytest.raises(ValueError, match="broker clock"):
        ExecutionReceiptSnapshot.from_json(json.dumps(
            payload, sort_keys=True, separators=(",", ":")
        ))


def test_execution_receipt_snapshot_rejects_ambiguous_profile_clock_fields() -> None:
    receipt = _receipt_with_broker_clock(BrokerClock("iana", timezone="UTC"))
    payload = json.loads(receipt.canonical_json())
    profile = json.loads(payload["requested_profile_json"])
    profile["timezone"] = "UTC"
    payload["requested_profile_json"] = json.dumps(
        profile, sort_keys=True, separators=(",", ":")
    )
    payload["requested_profile_sha256"] = hashlib.sha256(
        payload["requested_profile_json"].encode()
    ).hexdigest()

    with pytest.raises(ValueError, match="unknown fields"):
        ExecutionReceiptSnapshot.from_json(json.dumps(
            payload, sort_keys=True, separators=(",", ":")
        ))


def test_execution_receipt_snapshot_mirrors_scoped_dataset_attestation() -> None:
    profile = _profile()
    window_sha256 = "f" * 64
    receipt = dataclasses.replace(
        _receipt(),
        dataset=DatasetAttestation(
            pinned_sha256=profile.dataset_sha256,
            pre_run_sha256=window_sha256,
            consumed_sha256=window_sha256,
            post_run_sha256=window_sha256,
            window_from_utc="2025-01-01T00:00:00Z",
            window_to_utc="2025-02-01T00:00:00Z",
            pinned_window_sha256=window_sha256,
            pinned_count=100,
            pre_run_count=100,
            consumed_count=100,
            post_run_count=100,
        ),
    )

    assert receipt.dataset.conclusive
    ExecutionReceiptSnapshot.from_json(receipt.canonical_json())

    manifest_drifted = dataclasses.replace(
        receipt,
        dataset=dataclasses.replace(receipt.dataset, pinned_sha256="a" * 64),
    )
    assert manifest_drifted.dataset.conclusive
    with pytest.raises(ValueError, match="profile dataset"):
        ExecutionReceiptSnapshot.from_json(manifest_drifted.canonical_json())

    window_drifted = dataclasses.replace(
        receipt,
        dataset=dataclasses.replace(receipt.dataset, pre_run_sha256="b" * 64),
    )
    assert not window_drifted.dataset.conclusive
    with pytest.raises(ValueError, match="dataset identity drifted"):
        ExecutionReceiptSnapshot.from_json(window_drifted.canonical_json())


def _identity(**changes: object) -> ReservationIdentity:
    return dataclasses.replace(_DEFAULT_RESERVATION, **changes)


def _post_run(**changes: object) -> PostRunEvidence:
    return dataclasses.replace(_DEFAULT_POST_RUN_EVIDENCE, **changes)


def _claim(repo: ProfessionalAttemptRepository, attempt_id: str, token: str) -> None:
    repo.claim_execution_durable(
        attempt_id, claim_token=token * 64, claimed_at_utc="2026-08-14T00:00:01Z"
    )


def _database():
    conn = connect(":memory:")
    apply_migrations(conn)
    limits_json = json.dumps(
        {
            "max_campaign_runtime_seconds": 1000,
            "max_candidates": 10,
            "max_generations": 10,
            "max_optimization_passes": 10,
            "max_parameter_count": 10,
            "max_strategy_complexity_score": 10.0,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'c-1','{}',?,"
        "'2024-01-01','2024-02-01',"
        "'2024-02-01','2024-03-01','2024-03-01','2024-04-01','ACTIVE','now')",
        (limits_json,),
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{\"period\":14}',1,0,1,1.0,'now')"
    )
    return conn


def _causal_authority() -> CandidateCausalAuthority:
    return CandidateCausalAuthority(
        campaign_id=1,
        candidate_id=1,
        candidate_key="cand-1",
        design_sha256="c" * 64,
        code_sha256="b" * 64,
        campaign_profile_sha256="d" * 64,
        runtime_profile_sha256=_DEFAULT_RESERVATION.requested_profile_sha256,
        server_timezone="UTC",
        manifest=(("trend", "H4", 1),),
        recorded_at_utc="2026-08-14T00:00:00Z",
    )


def _run_diagnostic(
    conn,
    spawn,
    reservation_changes: dict[str, object] | None = None,
    authority: CandidateCausalAuthority | None = None,
    completed_at_fn=None,
    stage: str = "causality",
    ordinal: int = 1,
    shortlist_position: int | None = None,
    retry_ordinal: int | None = None,
    candidate_db_id: int = 1,
    campaign_key: str = "c-1",
    claimed_at_utc: str = "2026-08-14T00:00:01Z",
    accept_fn=None,
):
    authority = authority or _causal_authority()
    CandidateCausalAuthorityRepository(conn).put_once(authority)
    values = {"causal_authority_sha256": authority.authority_sha256}
    values.update(reservation_changes or {})
    reservation = dataclasses.replace(_DEFAULT_RESERVATION, **values)
    key = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    return run_attested_diagnostic(
        attempts=ProfessionalAttemptRepository(conn, key),
        coordinator=ProfessionalEvidenceCoordinator(CausalityEvidenceRepository(conn, key), key),
        candidate_db_id=candidate_db_id,
        campaign_key=campaign_key,
        authority=authority,
        reservation=reservation,
        ordinal=ordinal,
        spawn=spawn,
        dispatched_at_utc="2026-08-14T00:00:00Z",
        claimed_at_utc=claimed_at_utc,
        committed_at_utc="2026-08-14T00:00:03Z",
        recorded_at_utc="2026-08-14T00:00:04Z",
        completed_at_fn=completed_at_fn,
        shortlist_position=shortlist_position,
        retry_ordinal=retry_ordinal,
        stage=stage,
        accept_fn=accept_fn,
    )


def _optimized_candidate(conn):
    campaign = CampaignRepository(conn).get("c-1")
    candidate = CandidateRepository(conn).get("cand-1")
    usage = CampaignUsage(1, 1, 1, 1.0, 1, 1.0)
    for state in (
        CandidateState.GENERATED,
        CandidateState.COMPILED,
        CandidateState.SMOKE_TEST_PASSED,
        CandidateState.BACKTESTED,
    ):
        candidate = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=state,
            now_utc="2026-08-14T00:00:00Z",
            usage=usage,
        )
    config = OptimizationConfig(axes=(OptimizationAxis("period", 1, 1),))
    grid = generate_optimization_grid({"period": 14}, config)
    result = build_optimization_result(
        {"period": 14},
        grid,
        tuple(
            OptimizationPointResult(point.index, point.offsets, 100.0, 10.0, 30)
            for point in grid
        ),
        objective=objective_from_config(config),
        objective_name="net_profit_over_max_drawdown",
    )
    candidate = evaluate_optimization_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        config=config,
        evaluation_from_utc="2024-01-01",
        evaluation_to_utc="2024-02-01",
        usage=usage,
        now_utc="2026-08-14T00:00:00Z",
    )
    return campaign, candidate, usage


def _execution(
    _attempt_id: str,
    reservation: ReservationIdentity,
    *,
    schema_version: int = 5,
    recorded_at_utc: str | None = None,
) -> DiagnosticExecution:
    post = dataclasses.replace(
        _DEFAULT_POST_RUN_EVIDENCE,
        reservation_sha256=reservation.canonical_sha256(),
        causal_authority_sha256=reservation.causal_authority_sha256,
    )
    if schema_version == 6:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            journal, report = root / "journal.log", root / "report.htm"
            journal.write_bytes(b"before")
            report.write_bytes(b"report")
            origin = snapshot_spawn_origin(
                owner_name="Global\\attempt",
                metadata=OwnedProcessMetadata(
                    7,
                    "2026-08-14T00:00:01Z",
                    "terminal64.exe",
                    "terminal64.exe /portable",
                ),
                terminal_data_dir=root,
                lease_sha256="7" * 64,
                journal_path=journal,
                report_path=report,
            )
            journal.write_bytes(b"before\nsealed")
            artifacts = seal_post_run_artifacts(
                origin,
                owner_name="Global\\attempt",
                journal_path=journal,
                report_path=report,
            )
        post = dataclasses.replace(
            post,
            report_sha256=artifacts.report_sha256,
            spawn_origin_json=origin.canonical_json(),
            artifact_evidence_json=artifacts.canonical_json(),
            owned_composite_sha256=owned_artifact_composite_sha256(origin, artifacts),
        )
    receipt = dataclasses.replace(
        _receipt(reservation_identity=reservation, post_run_evidence=post),
        schema_version=schema_version,
        report_sha256=post.report_sha256,
        **({"recorded_at_utc": recorded_at_utc} if recorded_at_utc else {}),
    )
    metadata = StrategyCausalityMetadata(
        1,
        2,
        (
            CausalObservation(
                "trend",
                "H4",
                "2025-01-02T16:00:00Z",
                "2025-01-02T20:00:00Z",
                "2025-01-02T20:00:00Z",
                "2025-01-02T20:00:00Z",
                2,
            ),
        ),
    )
    bundle = json.dumps(
        {
            "schema": "rtb.attested-diagnostic/v1",
            "attempt_id": _attempt_id,
            "reservation_sha256": reservation.canonical_sha256(),
            "receipt_sha256": receipt.canonical_sha256(),
            "metadata": json.loads(metadata.canonical_json()),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return DiagnosticExecution(receipt, bundle)


def test_revalidation_combines_acceptance_and_causality_in_one_execution() -> None:
    conn = _database()
    authority = _causal_authority()
    CandidateCausalAuthorityRepository(conn).put_once(authority)
    key = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    attempts = ProfessionalAttemptRepository(conn, key)
    causal = CausalityEvidenceRepository(conn, key)
    coordinator = ProfessionalEvidenceCoordinator(causal, key)

    def run(ordinal: int, net_profit: float, minute: int):
        reservation = dataclasses.replace(
            _DEFAULT_RESERVATION,
            causal_authority_sha256=authority.authority_sha256,
            attempt_nonce=f"{ordinal}" * 32,
        )

        def spawn(attempt_id: str, identity: ReservationIdentity) -> DiagnosticExecution:
            return dataclasses.replace(
                _execution(attempt_id, identity, recorded_at_utc=prefix + "02Z"),
                net_profit=net_profit,
                total_trades=30,
                max_drawdown=10.0,
            )

        prefix = f"2026-08-14T00:{minute:02d}:"
        return run_attested_diagnostic(
            attempts=attempts,
            coordinator=coordinator,
            candidate_db_id=1,
            campaign_key="c-1",
            authority=authority,
            reservation=reservation,
            ordinal=ordinal,
            spawn=spawn,
            dispatched_at_utc=prefix + "00Z",
            claimed_at_utc=prefix + "01Z",
            committed_at_utc=prefix + "03Z",
            recorded_at_utc=prefix + "04Z",
            stage="winner-revalidation",
            accept_fn=lambda execution: (execution.net_profit or 0.0) > 0.0,
        )

    assert run(1, -1.0, 0) is None
    assert causal.get(1) is None
    first = conn.execute(
        "SELECT state, verdict, outcome_json FROM professional_stage_attempts "
        "WHERE candidate_id = 1 AND stage = 'winner-revalidation' AND ordinal = 1"
    ).fetchone()
    assert first[0:2] == ("COMMITTED", "PASS")
    first_outcome = json.loads(first[2])
    assert first_outcome["accepted"] is False
    assert first_outcome["causal_verdict"] == "PASS"

    evidence = run(2, 10.0, 1)
    assert evidence is not None
    assert causal.get(1).verdict == "PASS"


@pytest.mark.parametrize("expected_verdict", ["REJECT", "INCONCLUSIVE"])
def test_nonpassing_causal_replay_uses_authenticated_attempt_outcome_without_redispatch(
    expected_verdict: str,
) -> None:
    conn = _database()

    def rejected(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        execution = _execution(attempt_id, reservation)
        payload = json.loads(execution.diagnostic_log)
        if expected_verdict == "REJECT":
            payload["metadata"]["observations"][0]["decision_at_utc"] = (
                "2025-01-02T19:00:00Z"
            )
        else:
            payload["metadata"]["observations"] = []
        return dataclasses.replace(
            execution,
            diagnostic_log=json.dumps(
                payload, sort_keys=True, separators=(",", ":")
            ).encode(),
            net_profit=10.0,
            total_trades=30,
            max_drawdown=10.0,
        )

    assert _run_diagnostic(conn, rejected, accept_fn=lambda _execution: True) is None
    attempt = ProfessionalAttemptRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).ledger(candidate_id=1, stage="causality").attempts[0]
    assert json.loads(attempt.outcome_json or "{}")["causal_verdict"] == expected_verdict
    assert CausalityEvidenceRepository(conn).get(1) is None
    per_attempt = AttemptCausalityEvidenceRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).get(attempt.attempt_id)
    assert per_attempt is not None
    assert per_attempt.verdict == expected_verdict
    assert per_attempt.evidence_sha256 == hashlib.sha256(per_attempt.evidence_json.encode()).hexdigest()

    assert _run_diagnostic(
        conn,
        lambda *_args: pytest.fail("nonpassing causal replay spawned tester"),
        accept_fn=lambda _execution: True,
    ) is None
    assert CausalityEvidenceRepository(conn).get(1) is None
    assert AttemptCausalityEvidenceRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).get(attempt.attempt_id) == per_attempt


def _owned_evidence(root: Path, *, report_bytes: bytes):
    root.mkdir()
    journal, report = root / "journal.log", root / "report.htm"
    journal.write_bytes(b"before")
    report.write_bytes(report_bytes)
    origin = snapshot_spawn_origin(
        owner_name="Global\\attempt",
        metadata=OwnedProcessMetadata(
            7, "2026-08-14T00:00:01Z", "terminal64.exe", "terminal64.exe /portable"
        ),
        terminal_data_dir=root,
        lease_sha256="7" * 64,
        journal_path=journal,
        report_path=report,
    )
    journal.write_bytes(b"before\nsealed")
    artifacts = seal_post_run_artifacts(
        origin,
        owner_name="Global\\attempt",
        journal_path=journal,
        report_path=report,
    )
    return origin, artifacts


def test_diagnostic_samples_completion_clock_after_real_spawn() -> None:
    conn = _database()

    result = _run_diagnostic(
        conn,
        lambda attempt_id, reservation: _execution(
            attempt_id,
            reservation,
            recorded_at_utc="2026-08-14T00:00:05Z",
        ),
        completed_at_fn=lambda: "2026-08-14T00:00:06Z",
    )

    assert result.verdict == "PASS"


def test_v6_receipt_rehashes_generation_and_owned_artifact_composite(tmp_path) -> None:
    origin, artifacts = _owned_evidence(tmp_path / "first", report_bytes=b"report-one")
    other_origin, other_artifacts = _owned_evidence(
        tmp_path / "second", report_bytes=b"report-two"
    )
    reservation = dataclasses.replace(
        _DEFAULT_RESERVATION,
        generation_attempt_id="8" * 64,
        generation_seed_sha256="9" * 64,
        attestation_plan_sha256="a" * 64,
    )
    post = dataclasses.replace(
        _DEFAULT_POST_RUN_EVIDENCE,
        reservation_sha256=reservation.canonical_sha256(),
        report_sha256=artifacts.report_sha256,
        spawn_origin_json=origin.canonical_json(),
        artifact_evidence_json=artifacts.canonical_json(),
        owned_composite_sha256=owned_artifact_composite_sha256(origin, artifacts),
    )
    receipt = dataclasses.replace(
        _receipt(reservation_identity=reservation, post_run_evidence=post),
        schema_version=6,
        report_sha256=artifacts.report_sha256,
    )
    receipt.require_decisive()
    with pytest.raises(InconclusiveTesterReceiptError, match="owned report digest"):
        dataclasses.replace(
            receipt,
            post_run_evidence=dataclasses.replace(
                post,
                spawn_origin_json=other_origin.canonical_json(),
                artifact_evidence_json=other_artifacts.canonical_json(),
                owned_composite_sha256=owned_artifact_composite_sha256(
                    other_origin, other_artifacts
                ),
            ),
        ).require_decisive()
    with pytest.raises(InconclusiveTesterReceiptError, match="composite"):
        dataclasses.replace(
            receipt, post_run_evidence=dataclasses.replace(post, owned_composite_sha256="b" * 64)
        ).require_decisive()


def test_schema5_owned_claim_cannot_bypass_owned_gate(tmp_path) -> None:
    origin, artifacts = _owned_evidence(tmp_path / "owned", report_bytes=b"sealed-report")
    post = dataclasses.replace(
        _DEFAULT_POST_RUN_EVIDENCE,
        spawn_origin_json=origin.canonical_json(),
        artifact_evidence_json=artifacts.canonical_json(),
        owned_composite_sha256=owned_artifact_composite_sha256(origin, artifacts),
    )
    receipt = dataclasses.replace(_receipt(post_run_evidence=post), schema_version=5)

    with pytest.raises(InconclusiveTesterReceiptError, match="owned report digest"):
        receipt.require_decisive()


@pytest.mark.parametrize(
    "claim",
    [
        {"spawn_origin_json": "{}"},
        {"artifact_evidence_json": "{}"},
        {"owned_composite_sha256": "a" * 64},
    ],
)
def test_schema5_partial_owned_claim_is_inconclusive(claim: dict[str, str]) -> None:
    post = dataclasses.replace(_DEFAULT_POST_RUN_EVIDENCE, **claim)
    receipt = dataclasses.replace(_receipt(post_run_evidence=post), schema_version=5)

    with pytest.raises(InconclusiveTesterReceiptError, match="owned process"):
        receipt.require_decisive()


def test_schema5_without_owned_claim_remains_valid() -> None:
    dataclasses.replace(_receipt(), schema_version=5).require_decisive()


def test_one_claim_one_spawn_binds_complete_v2_chain_and_exact_replay() -> None:
    conn = _database()
    calls: list[str] = []

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        calls.append(attempt_id)
        return _execution(attempt_id, reservation)

    saved = _run_diagnostic(conn, spawn)
    envelope = AuthenticatedCausalityEnvelope.from_json(saved.evidence_json)
    identity = envelope.identity
    assert len(calls) == 1
    assert all(
        (
            identity.attempt_id,
            identity.reservation_sha256,
            identity.receipt_sha256,
            identity.attempt_outcome_sha256,
            identity.report_sha256,
            identity.diagnostic_run_sha256,
            identity.causal_authority_sha256,
        )
    )
    replay = _run_diagnostic(conn, lambda *_: pytest.fail("replay spawned tester"))
    assert replay == saved


@pytest.mark.parametrize("schema_version", [4, 5, 6])
def test_shared_oos_precondition_requires_complete_v6_produced_chain(
    schema_version: int,
) -> None:
    conn = _database()
    values = json.loads(_profile().canonical_json())
    declared = set(
        "model deposit tester_agent commission_per_lot slippage_points sessions timezone "
        "dataset_snapshot_json dataset_sha256".split()
    )
    payload = {
        name: {
            "value": value,
            "source_kind": "declared" if name in declared else "observed",
            "source_identity": "operator" if name in declared else "research_01",
            "captured_at": "2026-08-14T00:00:00Z",
            "verification": "verified",
        }
        for name, value in values.items()
    }
    profile_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    conn.execute(
        "INSERT INTO tester_execution_profiles"
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (2,4,?,?,'now')",
        (profile_json, hashlib.sha256(profile_json.encode()).hexdigest()),
    )
    profile_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    projection = ExecutionProfileRepository(conn).runtime_projection(profile_id)
    conn.execute(
        "INSERT INTO campaign_execution_profiles(campaign_id,profile_id,recorded_at_utc) "
        "VALUES (1,?,'now')",
        (profile_id,),
    )
    authority = dataclasses.replace(
        _causal_authority(),
        campaign_profile_sha256=projection.campaign_profile_sha256,
        runtime_profile_sha256=projection.runtime_profile_sha256,
    )
    saved = _run_diagnostic(
        conn,
        lambda attempt, reservation: _execution(
            attempt,
            reservation,
            schema_version=schema_version,
        ),
        {
            "campaign_profile_sha256": projection.campaign_profile_sha256,
            "requested_profile_sha256": projection.runtime_profile_sha256,
            **(
                {
                    "generation_attempt_id": "8" * 64,
                    "generation_seed_sha256": "9" * 64,
                    "attestation_plan_sha256": "a" * 64,
                }
                if schema_version == 6
                else {}
            ),
        },
        authority,
    )
    envelope = AuthenticatedCausalityEnvelope.from_json(saved.evidence_json)
    key = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    if schema_version < 6:
        with pytest.raises(CausalityPreconditionError, match="authenticated diagnostic"):
            require_oos_causality_precondition(
                conn,
                campaign_id=1,
                candidate_id=1,
                candidate_key="cand-1",
                expected_identity=envelope.identity,
                expected_manifest=envelope.manifest,
                expected_code_sha256=authority.code_sha256,
                authority=key,
            )
        return
    require_oos_causality_precondition(
        conn,
        campaign_id=1,
        candidate_id=1,
        candidate_key="cand-1",
        expected_identity=envelope.identity,
        expected_manifest=envelope.manifest,
        expected_code_sha256=authority.code_sha256,
        authority=key,
    )
    with pytest.raises(CausalityPreconditionError, match="manifest"):
        require_oos_causality_precondition(
            conn,
            campaign_id=1,
            candidate_id=1,
            candidate_key="cand-1",
            expected_identity=envelope.identity,
            expected_manifest=(CausalDependency("trend", "H4", 2),),
            authority=key,
        )
    original_json, original_sha256 = conn.execute(
        "SELECT receipt_json,receipt_sha256 FROM professional_stage_attempts"
    ).fetchone()
    conn.execute("DROP TRIGGER professional_stage_attempts_commit_once")
    for field, substitute in (
        ("delivered_stream_count", None),
        ("delivered_stream_count", 2),
        ("delivered_stream_sha256", None),
        ("delivered_stream_sha256", "e" * 64),
        ("frame_sha256", None),
        ("frame_sha256", "f" * 64),
    ):
        payload = json.loads(original_json)
        if substitute is None:
            payload["post_run_evidence"].pop(field)
        else:
            payload["post_run_evidence"][field] = substitute
        tampered = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        conn.execute(
            "UPDATE professional_stage_attempts SET receipt_json=?,receipt_sha256=?",
            (tampered, hashlib.sha256(tampered.encode()).hexdigest()),
        )
        with pytest.raises(CausalityPreconditionError, match="authenticated diagnostic"):
            require_oos_causality_precondition(
                conn,
                campaign_id=1,
                candidate_id=1,
                candidate_key="cand-1",
                expected_identity=envelope.identity,
                expected_manifest=envelope.manifest,
                expected_code_sha256=authority.code_sha256,
                authority=key,
            )
        conn.execute(
            "UPDATE professional_stage_attempts SET receipt_json=?,receipt_sha256=?",
            (original_json, original_sha256),
        )


def test_diagnostic_refuses_metadata_not_attributed_by_exact_log() -> None:
    conn = _database()
    with pytest.raises(ValueError, match="diagnostic log"):
        _run_diagnostic(conn, lambda _attempt, reservation: _execution("other", reservation))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("attempt_id", "f" * 64),
        ("reservation_sha256", "f" * 64),
        ("receipt_sha256", "f" * 64),
        ("attempt_outcome_sha256", "f" * 64),
        ("report_sha256", "f" * 64),
        ("diagnostic_run_sha256", "f" * 64),
        ("causal_authority_sha256", "f" * 64),
        ("dataset_sha256", "f" * 64),
        ("parameters_json", '{"period":99}'),
        ("period", "M15"),
    ],
)
def test_exact_replay_rejects_signed_envelope_drift_from_attempt_material(
    field: str,
    value: object,
) -> None:
    conn = _database()
    saved = _run_diagnostic(conn, _execution)
    key = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    coordinator = ProfessionalEvidenceCoordinator(CausalityEvidenceRepository(conn, key), key)
    envelope = AuthenticatedCausalityEnvelope.from_json(saved.evidence_json)
    drifted = dataclasses.replace(
        envelope,
        identity=dataclasses.replace(envelope.identity, **{field: value}),
        signature="",
    )
    drifted = dataclasses.replace(drifted, signature=coordinator.sign(drifted))
    payload = drifted.canonical_json()
    conn.execute("DROP TRIGGER causal_validation_results_no_update")
    conn.execute(
        "UPDATE causal_validation_results SET evidence_json=?,evidence_sha256=?",
        (payload, hashlib.sha256(payload.encode()).hexdigest()),
    )
    with pytest.raises(ValueError, match="attempt material"):
        _run_diagnostic(conn, lambda *_: pytest.fail("drift replay spawned tester"))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("campaign_id", "other"),
        ("candidate_id", "other"),
        ("design_sha256", "0" * 64),
        ("code_sha256", "0" * 64),
        ("campaign_profile_sha256", "0" * 64),
        ("requested_profile_sha256", "0" * 64),
        ("causal_authority_sha256", "0" * 64),
    ],
)
def test_diagnostic_refuses_authority_substitution_before_spawn(field: str, value: str) -> None:
    conn = _database()
    with pytest.raises(ValueError, match="does not match causal authority"):
        _run_diagnostic(
            conn,
            lambda *_: pytest.fail("substitution spawned tester"),
            {field: value},
        )


def test_invalid_claim_timestamp_propagates_without_spawn_or_ownership_relabel() -> None:
    conn = _database()
    spawned = False

    def spawn(*_args):
        nonlocal spawned
        spawned = True
        pytest.fail("invalid claim timestamp spawned tester")

    with pytest.raises(InvalidWindowBoundError, match="sub-second precision") as error:
        _run_diagnostic(
            conn,
            spawn,
            claimed_at_utc="2026-08-14T00:00:01.123456Z",
        )

    assert "diagnostic execution claim is already owned" not in str(error.value)
    assert spawned is False


def test_diagnostic_persists_closed_evidence_error_without_exception_text() -> None:
    conn = _database()

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        return _execution(attempt_id, reservation, recorded_at_utc="2026-08-14T00:00:00Z")

    with pytest.raises(ProfessionalEvidenceValidationError) as raised:
        _run_diagnostic(conn, spawn)

    outcome = json.loads(ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality",
    ).attempts[0].outcome_json or "{}")
    assert outcome["error"] == {
        "code": raised.value.code.value,
        "check": raised.value.check.value,
        "message": str(raised.value),
        "type": "ProfessionalEvidenceValidationError",
    }
    assert raised.value.check is ProfessionalEvidenceValidationCheck.LIFECYCLE_ORDER_FOUR
    assert "untrusted-text" not in json.dumps(outcome, sort_keys=True)


def test_spawn_failure_is_charged_and_claimed_crash_never_redispatches() -> None:
    conn = _database()
    failure = TimeoutError(
        "owned MQL stream differs from CopyTicksRange "
        "(owned_count=355708182, independent_count=355708182, "
        "classification=CONTENT, differing_fields=['ask', 'bid'], "
        "first_divergent_segment=1369, divergent_segment_count=1)"
    )
    with pytest.raises(TimeoutError):
        _run_diagnostic(conn, lambda *_: (_ for _ in ()).throw(failure))
    row = ProfessionalAttemptRepository(conn).ledger(candidate_id=1, stage="causality").attempts[0]
    assert (row.state, row.verdict) == ("COMMITTED", "INCONCLUSIVE")
    assert json.loads(row.outcome_json or "{}") == {
        "error": {"message": str(failure), "type": type(failure).__name__},
        "status": "execution_failed",
    }
    with pytest.raises(ValueError, match="already committed with different evidence|PASS"):
        _run_diagnostic(conn, _execution)

    crashed = _database()
    authority = _causal_authority()
    CandidateCausalAuthorityRepository(crashed).put_once(authority)
    reservation = dataclasses.replace(
        _DEFAULT_RESERVATION,
        causal_authority_sha256=authority.authority_sha256,
    )
    repo = ProfessionalAttemptRepository(crashed)
    attempt = repo.reserve_durable(
        candidate_id=1,
        stage="causality",
        ordinal=1,
        identity=reservation,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    repo.claim_execution_durable(
        attempt.attempt_id,
        claim_token="f" * 64,
        claimed_at_utc="2026-08-14T00:00:01Z",
    )
    with pytest.raises(ValueError, match="claim is already owned"):
        _run_diagnostic(crashed, lambda *_: pytest.fail("crash recovery redispatched"))


def test_driver_resume_makes_committed_revalidation_inconclusive_terminal_without_spawn() -> None:
    conn = _database()
    campaign, candidate, usage = _optimized_candidate(conn)
    failure = RuntimeError("owned MQL stream differs from CopyTicksRange")
    with pytest.raises(RuntimeError):
        _run_diagnostic(
            conn,
            lambda *_: (_ for _ in ()).throw(failure),
            stage="winner-revalidation",
        )
    launched: list[bool] = []

    outcome = _produce_revalidation_or_reject_inconclusive(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=usage,
        now_fn=lambda: "2026-08-14T00:00:05Z",
        produce=lambda: launched.append(True),
    )

    assert outcome is None
    assert launched == [True]
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"
    assert conn.execute("SELECT COUNT(*) FROM decisive_revalidation_attempts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0


def test_driver_first_revalidation_inconclusive_becomes_terminal_after_durable_commit() -> None:
    conn = _database()
    campaign, candidate, usage = _optimized_candidate(conn)
    failure = RuntimeError("attested measurement could not complete")

    with pytest.raises(RuntimeError, match="attested measurement could not complete"):
        _produce_revalidation_or_reject_inconclusive(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            now_fn=lambda: "2026-08-14T00:00:05Z",
            produce=lambda: _run_diagnostic(
                conn,
                lambda *_: (_ for _ in ()).throw(failure),
                stage="winner-revalidation",
            ),
        )

    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"
    attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=candidate.id,
        stage="winner-revalidation",
    ).attempts[0]
    assert (attempt.state, attempt.verdict, attempt.receipt_json) == (
        "COMMITTED",
        "INCONCLUSIVE",
        None,
    )


def test_driver_exhausted_revalidation_retry_rejects_without_relaunch() -> None:
    conn = _database()
    campaign, candidate, usage = _optimized_candidate(conn)
    failure = RuntimeError("attested measurement could not complete")
    for ordinal, retry_ordinal in ((1, 1), (2, 2)):
        with pytest.raises(RuntimeError, match="attested measurement could not complete"):
            _run_diagnostic(
                conn,
                lambda *_: (_ for _ in ()).throw(failure),
                stage="winner-revalidation",
                ordinal=ordinal,
                shortlist_position=1,
                retry_ordinal=retry_ordinal,
            )

    launched: list[bool] = []
    outcome = _produce_revalidation_or_reject_inconclusive(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=usage,
        now_fn=lambda: "2026-08-14T00:00:05Z",
        produce=lambda: launched.append(True),
    )

    assert outcome is None
    assert launched == []
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "CANDIDATE_REJECTED"
    assert TransitionLogRepository(conn).list_for_candidate(candidate.id)[-1].reason == (
        "winner-revalidation:inconclusive:retries-exhausted:position=1:"
        "error=RuntimeError:attested measurement could not complete"
    )
    assert conn.execute("SELECT COUNT(*) FROM decisive_revalidation_attempts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0


def test_driver_revalidation_invariant_without_committed_inconclusive_still_propagates() -> None:
    conn = _database()
    campaign, candidate, usage = _optimized_candidate(conn)

    with pytest.raises(ValueError, match="unrelated invariant"):
        _produce_revalidation_or_reject_inconclusive(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            now_fn=lambda: "2026-08-14T00:00:05Z",
            produce=lambda: (_ for _ in ()).throw(ValueError("unrelated invariant")),
        )

    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"


def test_spawn_failure_diagnostic_is_bounded_and_scrubs_private_material() -> None:
    conn = _database()
    failure = RuntimeError(
        "tester failed at C:\\Users\\private\\terminal64.exe "
        "password=hunter2 api_key='private-key' authorization=Bearer bearer-secret "
        + "x" * 4000
    )

    with pytest.raises(RuntimeError):
        _run_diagnostic(conn, lambda *_: (_ for _ in ()).throw(failure))

    row = ProfessionalAttemptRepository(conn).ledger(candidate_id=1, stage="causality").attempts[0]
    error = json.loads(row.outcome_json or "{}")["error"]
    assert error["type"] == type(failure).__name__
    assert len(error["message"]) == 3072
    assert error["message"].endswith("...")
    assert "[path]" in error["message"]
    assert "password=[redacted]" in error["message"]
    assert "api_key=[redacted]" in error["message"]
    assert "authorization=[redacted]" in error["message"]
    assert all(
        value not in error["message"]
        for value in ("private", "hunter2", "private-key", "bearer-secret")
    )


def test_decisive_receipt_rejects_incomplete_two_stage_identity() -> None:
    with pytest.raises(InconclusiveTesterReceiptError):
        _receipt(reservation_identity=None, post_run_evidence=None).require_decisive()


def test_attempt_ledger_charges_dispatches_and_commits_outcome_atomically() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)
    first = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_identity(),
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    second = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=2,
        identity=_identity(requested_parameters_json='{"period":21}'),
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    assert not repo.ledger(candidate_id=1, stage="optimization").complete
    _claim(repo, first.attempt_id, "1")
    _claim(repo, second.attempt_id, "2")
    repo.commit(
        first.attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="PASS",
        receipt=_receipt(),
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token="1" * 64,
    )
    repo.commit(
        second.attempt_id,
        outcome_json='{"error":"tester failed"}',
        verdict="FAIL",
        receipt=None,
        committed_at_utc="2026-08-14T00:00:04Z",
        execution_claim_token="2" * 64,
    )
    ledger = repo.ledger(candidate_id=1, stage="optimization")
    assert (ledger.complete, ledger.total_search_cost) == (True, 2)
    assert [row.verdict for row in ledger.attempts] == ["PASS", "FAIL"]


def test_technical_revalidation_without_receipt_mutates_no_decisive_or_calibration_evidence() -> None:
    conn = _database()
    campaign, candidate, usage = _optimized_candidate(conn)
    from rtb.storage.attempt_memory import AttemptMemoryRepository

    before = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
    configurations_before = AttemptMemoryRepository(conn).family_memory("unrelated").configuration_count

    with pytest.raises(RuntimeError, match="technical seal miss"):
        _produce_revalidation_or_reject_inconclusive(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            now_fn=lambda: "2026-08-14T00:00:05Z",
            produce=lambda: _run_diagnostic(
                conn,
                lambda *_: (_ for _ in ()).throw(RuntimeError("technical seal miss")),
                stage="winner-revalidation",
            ),
        )

    assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == before
    assert AttemptMemoryRepository(conn).family_memory("unrelated").configuration_count == configurations_before
    assert conn.execute("SELECT COUNT(*) FROM decisive_revalidation_attempts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM funnel_calibration_results").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM final_oos_bindings").fetchone()[0] == 0


def test_migration_062_defaults_two_wfo_reservations_without_partial_index_collision() -> None:
    conn = _database()
    attempts = ProfessionalAttemptRepository(conn)

    first = attempts.reserve(
        candidate_id=1, stage="wfo-train-0", ordinal=1, identity=_identity(),
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    second = attempts.reserve(
        candidate_id=1, stage="wfo-train-1", ordinal=2, identity=_identity(),
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )

    assert (first.ordinal, first.shortlist_position, first.retry_ordinal) == (1, 1, 1)
    assert (second.ordinal, second.shortlist_position, second.retry_ordinal) == (2, 2, 1)


def test_ledger_rejects_fully_canonical_raw_sql_pass_without_external_authority() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)
    attempt = repo.reserve(
        candidate_id=1,
        stage="oos",
        ordinal=1,
        identity=_identity(),
        dispatched_at_utc="2026-08-17T00:00:00Z",
    )
    receipt = dataclasses.replace(_receipt(), recorded_at_utc="2026-08-17T00:00:02Z")
    conn.execute(
        "UPDATE professional_stage_attempts SET execution_claim_token=?,"
        "execution_claimed_at_utc=? WHERE attempt_id=?",
        ("e" * 64, "2026-08-17T00:00:01Z", attempt.attempt_id),
    )
    conn.execute(
        "UPDATE professional_stage_attempts SET state='COMMITTED',outcome_json=?,"
        "receipt_json=?,receipt_sha256=?,verdict='PASS',committed_at_utc=? WHERE attempt_id=?",
        (
            '{"status":"completed"}',
            receipt.canonical_json(),
            receipt.canonical_sha256(),
            "2026-08-17T00:00:03Z",
            attempt.attempt_id,
        ),
    )
    forged = repo.ledger(candidate_id=1, stage="oos").attempts[0]
    assert (forged.evidence_valid, forged.verdict) == (False, "INCONCLUSIVE")


def test_attempt_commit_rejects_receipt_for_different_reserved_identity_before_mutation() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)
    reserved = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_identity(),
        dispatched_at_utc="t1",
    )
    _claim(repo, reserved.attempt_id, "1")
    other_identity = _identity(requested_parameters_json='{"period":21}')
    with pytest.raises(ValueError, match="does not match reserved"):
        repo.commit(
            reserved.attempt_id,
            outcome_json='{"net":1}',
            verdict="PASS",
            receipt=_receipt(
                reservation_identity=other_identity,
                post_run_evidence=_post_run(
                    reservation_sha256=other_identity.canonical_sha256(),
                    effective_parameters_json='{"period":21}',
                ),
            ),
            committed_at_utc="t2",
            execution_claim_token="1" * 64,
        )
    assert repo.get(reserved.attempt_id).state == "DISPATCHED"  # type: ignore[union-attr]


def test_attempt_commit_replay_verifies_and_reuses_exact_committed_evidence() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)
    reserved = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_identity(),
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    _claim(repo, reserved.attempt_id, "1")
    receipt = _receipt()
    first = repo.commit(
        reserved.attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token="1" * 64,
    )
    replay = repo.commit(
        reserved.attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="later",
        execution_claim_token="1" * 64,
    )
    assert replay == first


@pytest.mark.parametrize(
    "replay_authority",
    [None, HmacEvidenceAuthority(b"wrong-authority-key" * 2)],
)
def test_attempt_commit_replay_rejects_untrusted_pass_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
    replay_authority,
) -> None:
    conn = _database()
    writer = ProfessionalAttemptRepository(conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32)))
    reserved = writer.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_identity(),
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    _claim(writer, reserved.attempt_id, "1")
    receipt = _receipt()
    writer.commit(
        reserved.attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token="1" * 64,
    )
    before = tuple(
        conn.execute(
            "SELECT * FROM professional_stage_attempts WHERE attempt_id=?",
            (reserved.attempt_id,),
        ).fetchone()
    )

    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    replay = ProfessionalAttemptRepository(conn, replay_authority)
    with pytest.raises(ValueError, match="code=authority"):
        replay.commit(
            reserved.attempt_id,
            outcome_json='{"status":"completed"}',
            verdict="PASS",
            receipt=receipt,
            committed_at_utc="later",
            execution_claim_token="1" * 64,
        )

    after = tuple(
        conn.execute(
            "SELECT * FROM professional_stage_attempts WHERE attempt_id=?",
            (reserved.attempt_id,),
        ).fetchone()
    )
    projected = replay.ledger(candidate_id=1, stage="optimization").attempts[0]
    assert after == before
    assert (projected.verdict, projected.evidence_valid) == ("INCONCLUSIVE", False)


def test_attempt_commit_rejects_noncanonical_reserved_identity_before_mutation() -> None:
    conn = _database()
    identity = _identity()
    conn.execute(
        "INSERT INTO professional_stage_attempts "
        "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,state,"
        "identity_json,dispatched_at_utc) VALUES (?,?,?,?,?,?,'DISPATCHED',?,?)",
        ("f" * 64, 1, "optimization", 1, 1, 1, identity.canonical_json() + " ", "t1"),
    )
    repo = ProfessionalAttemptRepository(conn)
    _claim(repo, "f" * 64, "1")
    with pytest.raises(ValueError, match="not canonical"):
        repo.commit(
            "f" * 64,
            outcome_json='{"net":1}',
            verdict="PASS",
            receipt=_receipt(reservation_identity=identity),
            committed_at_utc="t2",
            execution_claim_token="1" * 64,
        )
    assert repo.get("f" * 64).state == "DISPATCHED"  # type: ignore[union-attr]


def test_attempt_commit_rejects_post_run_reservation_digest_mismatch() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)
    reserved = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_identity(),
        dispatched_at_utc="t1",
    )
    _claim(repo, reserved.attempt_id, "1")
    with pytest.raises(InconclusiveTesterReceiptError, match="reservation digest"):
        repo.commit(
            reserved.attempt_id,
            outcome_json='{"net":1}',
            verdict="PASS",
            receipt=_receipt(post_run_evidence=_post_run(reservation_sha256="f" * 64)),
            committed_at_utc="t2",
            execution_claim_token="1" * 64,
        )
    assert repo.get(reserved.attempt_id).state == "DISPATCHED"  # type: ignore[union-attr]


def test_attempt_commit_rejects_report_digest_mismatch_before_mutation() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)
    reserved = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=_identity(),
        dispatched_at_utc="t1",
    )
    _claim(repo, reserved.attempt_id, "1")
    with pytest.raises(InconclusiveTesterReceiptError, match="report digest"):
        repo.commit(
            reserved.attempt_id,
            outcome_json='{"net":1}',
            verdict="PASS",
            receipt=_receipt(post_run_evidence=_post_run(report_sha256="f" * 64)),
            committed_at_utc="t2",
            execution_claim_token="1" * 64,
        )
    assert repo.get(reserved.attempt_id).state == "DISPATCHED"  # type: ignore[union-attr]


def test_reservation_nonce_distinguishes_real_executions_but_replace_is_stable() -> None:
    first = ReservationIdentity(
        candidate_id="cand-1",
        campaign_id="c-1",
        design_sha256="c" * 64,
        code_sha256="b" * 64,
        campaign_profile_sha256="d" * 64,
        requested_profile_sha256=_DEFAULT_RESERVATION.requested_profile_sha256,
        causal_authority_sha256="e" * 64,
        terminal_id="research_01",
        terminal_build=6000,
        dataset_sha256=_DEFAULT_RESERVATION.dataset_sha256,
        model=4,
        requested_period="H1",
        requested_parameters_json='{"period":20}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
    )
    second = dataclasses.replace(first, attempt_nonce="2" * 32)

    assert first.attempt_nonce != second.attempt_nonce
    assert first.canonical_sha256() != second.canonical_sha256()
    assert dataclasses.replace(first).canonical_sha256() == first.canonical_sha256()


def test_reserve_rejects_candidate_domain_mismatch_without_mutation() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)

    with pytest.raises(ValueError, match="candidate identity does not match"):
        repo.reserve(
            candidate_id=1,
            stage="optimization",
            ordinal=1,
            identity=_identity(candidate_id="cand-other"),
            dispatched_at_utc="t1",
        )

    assert conn.execute("SELECT COUNT(*) FROM professional_stage_attempts").fetchone()[0] == 0


def test_reserve_rejects_absent_numeric_candidate_without_mutation() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)

    with pytest.raises(ValueError, match="candidate is absent"):
        repo.reserve(
            candidate_id=999,
            stage="optimization",
            ordinal=1,
            identity=_identity(),
            dispatched_at_utc="t1",
        )

    assert conn.execute("SELECT COUNT(*) FROM professional_stage_attempts").fetchone()[0] == 0


def test_one_receipt_can_be_claimed_by_only_one_attempt_globally() -> None:
    conn = _database()
    repo = ProfessionalAttemptRepository(conn)
    identity = _identity()
    first = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=identity,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    second = repo.reserve(
        candidate_id=1,
        stage="optimization",
        ordinal=2,
        identity=identity,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    _claim(repo, first.attempt_id, "1")
    _claim(repo, second.attempt_id, "2")
    receipt = _receipt(reservation_identity=identity)
    committed = repo.commit(
        first.attempt_id,
        outcome_json='{"net":1,"status":"completed"}',
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token="1" * 64,
    )

    with pytest.raises(ValueError, match="already claimed"):
        repo.commit(
            second.attempt_id,
            outcome_json='{"net":1,"status":"completed"}',
            verdict="PASS",
            receipt=receipt,
            committed_at_utc="2026-08-14T00:00:04Z",
            execution_claim_token="2" * 64,
        )

    assert repo.get(first.attempt_id) == committed
    assert repo.get(second.attempt_id).state == "DISPATCHED"  # type: ignore[union-attr]


def test_concurrent_receipt_claim_has_one_winner_and_exact_replay_is_idempotent(
    tmp_path: Path,
) -> None:
    database = tmp_path / "attempts.db"
    conn = connect(database)
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'c-1','{}','{\"max_candidates\":10}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01',"
        "'2024-03-01','2024-04-01','ACTIVE','now')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{}',1,0,1,1.0,'now')"
    )
    repo = ProfessionalAttemptRepository(conn)
    identity = _identity()
    attempts = tuple(
        repo.reserve(
            candidate_id=1,
            stage="optimization",
            ordinal=ordinal,
            identity=identity,
            dispatched_at_utc="2026-08-14T00:00:00Z",
        )
        for ordinal in (1, 2)
    )
    tokens = {attempts[0].attempt_id: "1" * 64, attempts[1].attempt_id: "2" * 64}
    _claim(repo, attempts[0].attempt_id, "1")
    _claim(repo, attempts[1].attempt_id, "2")
    conn.close()
    receipt = _receipt(reservation_identity=identity)

    def claim(attempt_id: str) -> str:
        worker = connect(database)
        try:
            ProfessionalAttemptRepository(worker).commit(
                attempt_id,
                outcome_json='{"status":"completed"}',
                verdict="PASS",
                receipt=receipt,
                committed_at_utc="2026-08-14T00:00:03Z",
                execution_claim_token=tokens[attempt_id],
            )
            return "committed"
        except ValueError as exc:
            assert "already claimed" in str(exc)
            return "rejected"
        finally:
            worker.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, (row.attempt_id for row in attempts)))

    assert sorted(results) == ["committed", "rejected"]
    verify = connect(database)
    winner = verify.execute(
        "SELECT attempt_id FROM professional_stage_attempts WHERE state='COMMITTED'"
    ).fetchone()[0]
    replay = ProfessionalAttemptRepository(verify).commit(
        winner,
        outcome_json='{"status":"completed"}',
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="later",
        execution_claim_token=tokens[winner],
    )
    assert replay.attempt_id == winner
    assert (
        verify.execute(
            "SELECT COUNT(*) FROM professional_stage_attempts WHERE state='COMMITTED'"
        ).fetchone()[0]
        == 1
    )
    verify.close()


def test_replay_repairs_attempt_evidence_after_commit_without_redispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _database()
    calls = 0
    original = ProfessionalEvidenceCoordinator.append_attempt_causality
    interrupted = False

    def interrupt_once(self, **kwargs):
        nonlocal interrupted
        if not interrupted:
            interrupted = True
            raise RuntimeError("interrupted before per-attempt evidence")
        return original(self, **kwargs)

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        nonlocal calls
        calls += 1
        return _execution(attempt_id, reservation)

    monkeypatch.setattr(ProfessionalEvidenceCoordinator, "append_attempt_causality", interrupt_once)
    with pytest.raises(RuntimeError, match="before per-attempt evidence"):
        _run_diagnostic(conn, spawn)
    assert calls == 1
    assert conn.execute("SELECT COUNT(*) FROM professional_attempt_causal_evidence").fetchone()[0] == 0
    assert CausalityEvidenceRepository(conn).get(1) is None

    replay = _run_diagnostic(conn, lambda *_: pytest.fail("replay dispatched Model4"))
    assert replay is not None and replay.verdict == "PASS"
    assert calls == 1
    assert conn.execute("SELECT COUNT(*) FROM professional_attempt_causal_evidence").fetchone()[0] == 1
    assert CausalityEvidenceRepository(conn).get(1).verdict == "PASS"


def test_replay_repairs_candidate_pass_after_attempt_evidence_without_redispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _database()
    calls = 0
    original = CausalityEvidenceRepository.append

    def interrupt_candidate_projection(self, **kwargs):
        raise RuntimeError("interrupted before candidate PASS projection")

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        nonlocal calls
        calls += 1
        return _execution(attempt_id, reservation)

    monkeypatch.setattr(CausalityEvidenceRepository, "append", interrupt_candidate_projection)
    with pytest.raises(RuntimeError, match="before candidate PASS projection"):
        _run_diagnostic(conn, spawn)
    assert calls == 1
    assert conn.execute("SELECT COUNT(*) FROM professional_attempt_causal_evidence").fetchone()[0] == 1
    assert CausalityEvidenceRepository(conn).get(1) is None

    monkeypatch.setattr(CausalityEvidenceRepository, "append", original)
    replay = _run_diagnostic(conn, lambda *_: pytest.fail("replay dispatched Model4"))
    assert replay is not None and replay.verdict == "PASS"
    assert calls == 1
    assert CausalityEvidenceRepository(conn).get(1).verdict == "PASS"


def test_divergence_incident_append_failure_rolls_back_pass_and_incident(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _database()
    calls = 0
    original = DivergenceDecisionRepository.record_incident
    divergence = {
        "source_evidence": {"source": "independent"},
        "divergence": {"net_profit_upper_bound": 1.0},
        "exposure": [{"no_exposure": False, "potentially_exposed_ids": ["1"]}],
    }

    def interrupt_after_persist(self, **kwargs):
        original(self, **kwargs)
        raise RuntimeError("crashed after divergence incident persistence")

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        nonlocal calls
        calls += 1
        return dataclasses.replace(_execution(attempt_id, reservation), divergence=divergence)

    monkeypatch.setattr(DivergenceDecisionRepository, "record_incident", interrupt_after_persist)
    with pytest.raises(RuntimeError, match="after divergence incident persistence"):
        _run_diagnostic(conn, spawn)
    assert calls == 1
    attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality"
    ).attempts[0]
    assert attempt.verdict == "INCONCLUSIVE"
    assert attempt.receipt_json is None
    assert conn.execute("SELECT COUNT(*) FROM divergence_incidents").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM professional_attempt_causal_evidence").fetchone()[0] == 0
    assert CausalityEvidenceRepository(conn).get(1) is None


def test_exact_supported_divergence_bound_commits_and_replays_after_disposition() -> None:
    conn = _database()
    calls = 0
    divergence = {
        "source_evidence": {"source": "independent"},
        "divergence": {"items": list(range(2048))},
        "exposure": [{"no_exposure": False, "potentially_exposed_ids": ["1"]}],
    }

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        nonlocal calls
        calls += 1
        return dataclasses.replace(_execution(attempt_id, reservation), divergence=divergence)

    with pytest.raises(OperatorDecisionRequiredError) as required:
        _run_diagnostic(conn, spawn)
    attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality"
    ).attempts[0]
    incident = DivergenceDecisionRepository(conn).get_incident(attempt.attempt_id)
    assert incident is not None and incident.id == required.value.incident_id
    assert json.loads(attempt.outcome_json or "{}")['market_divergence'] == divergence
    pending_evidence = AttemptCausalityEvidenceRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).get(attempt.attempt_id)
    assert pending_evidence is not None and pending_evidence.verdict == "PASS"

    DivergenceDecisionRepository(conn).record_decision(
        incident_id=incident.id,
        decision="continue",
        actor="operator",
        justification="reviewed",
        request_identity="request-exact-bound",
        recorded_at_utc="2026-08-14T00:00:05Z",
    )
    replay = _run_diagnostic(conn, lambda *_: pytest.fail("replay dispatched Model4"))
    assert replay is not None and replay.verdict == "PASS"
    assert calls == 1
    assert AttemptCausalityEvidenceRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).get(attempt.attempt_id) == pending_evidence


def test_rejected_divergence_retains_signed_attempt_causality_without_redispatch() -> None:
    conn = _database()
    calls = 0
    divergence = {
        "source_evidence": {"source": "independent"},
        "divergence": {"classification": "FIELD_VALUE"},
        "exposure": [{"no_exposure": False, "potentially_exposed_ids": ["1"]}],
    }

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        nonlocal calls
        calls += 1
        return dataclasses.replace(_execution(attempt_id, reservation), divergence=divergence)

    with pytest.raises(OperatorDecisionRequiredError):
        _run_diagnostic(conn, spawn)
    attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality"
    ).attempts[0]
    incident = DivergenceDecisionRepository(conn).get_incident(attempt.attempt_id)
    assert incident is not None
    evidence = AttemptCausalityEvidenceRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).get(attempt.attempt_id)
    assert evidence is not None and evidence.verdict == "PASS"
    DivergenceDecisionRepository(conn).record_decision(
        incident_id=incident.id,
        decision="reject",
        actor="operator",
        justification="reviewed",
        request_identity="request-reject",
        recorded_at_utc="2026-08-14T00:00:05Z",
    )

    with pytest.raises(ValueError, match="was not continued"):
        _run_diagnostic(conn, lambda *_: pytest.fail("replay dispatched Model4"))
    assert calls == 1
    assert AttemptCausalityEvidenceRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).get(attempt.attempt_id) == evidence


def test_over_bound_divergence_allows_one_valid_new_ordinal_retry() -> None:
    conn = _database()
    calls = 0
    divergence = {
        "source_evidence": {"padding": "x" * (17 * 1024 * 1024)},
        "divergence": {"classification": "FIELD_VALUE"},
        "exposure": [{"no_exposure": False, "potentially_exposed_ids": ["1"]}],
    }

    def spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        nonlocal calls
        calls += 1
        return dataclasses.replace(_execution(attempt_id, reservation), divergence=divergence)

    with pytest.raises(ValueError, match="total canonical byte budget"):
        _run_diagnostic(conn, spawn)
    attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality"
    ).attempts[0]
    assert attempt.verdict == "INCONCLUSIVE"
    assert json.loads(attempt.outcome_json or "{}")["status"] == "execution_failed"
    assert conn.execute("SELECT COUNT(*) FROM divergence_incidents").fetchone()[0] == 0

    valid = {
        "source_evidence": {"source": "independent"},
        "divergence": {"classification": "FIELD_VALUE"},
        "exposure": [{"no_exposure": True, "potentially_exposed_ids": []}],
    }

    def retry_spawn(attempt_id: str, reservation: ReservationIdentity) -> DiagnosticExecution:
        nonlocal calls
        calls += 1
        return dataclasses.replace(_execution(attempt_id, reservation), divergence=valid)

    retry = _run_diagnostic(
        conn, retry_spawn, ordinal=2, shortlist_position=1, retry_ordinal=2,
    )
    assert retry is not None and retry.verdict == "PASS"
    assert calls == 2
    attempts = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality"
    ).attempts
    assert [(row.ordinal, row.retry_ordinal, row.verdict) for row in attempts] == [
        (1, 1, "INCONCLUSIVE"),
        (2, 2, "PASS"),
    ]
    replay = _run_diagnostic(
        conn, lambda *_: pytest.fail("valid retry replay dispatched Model4"),
        ordinal=2, shortlist_position=1, retry_ordinal=2,
    )
    assert replay == retry
    assert calls == 2


def _authentic_pre_065_attempt(*, ordinal: int = 1):
    conn = sqlite3.connect(":memory:", isolation_level=None)
    apply_migrations(conn, target_version=64)
    limits_json = json.dumps({
        "max_campaign_runtime_seconds": 1000, "max_candidates": 10,
        "max_generations": 10, "max_optimization_passes": 10,
        "max_parameter_count": 10, "max_strategy_complexity_score": 10.0,
    }, sort_keys=True, separators=(",", ":"))
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'c-1','{}',?,"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01','2024-03-01',"
        "'2024-04-01','ACTIVE','now')", (limits_json,),
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{\"period\":14}',1,0,1,1.0,'now')"
    )
    authority = _causal_authority()
    CandidateCausalAuthorityRepository(conn).put_once(authority)
    reservation = dataclasses.replace(
        _DEFAULT_RESERVATION, causal_authority_sha256=authority.authority_sha256
    )
    key = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    attempts = ProfessionalAttemptRepository(conn, key)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="causality", ordinal=ordinal, identity=reservation,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    claim = f"{ordinal:x}" * 64
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token=claim, claimed_at_utc="2026-08-14T00:00:01Z"
    )
    execution = _execution(attempt.attempt_id, reservation)
    receipt = execution.receipt
    metadata = _metadata_from_log(
        execution.diagnostic_log, attempt_id=attempt.attempt_id,
        reservation=reservation, receipt=receipt,
    )
    outcome = {
        "accepted": True,
        "attempt_id": attempt.attempt_id,
        "causal_authority_sha256": authority.authority_sha256,
        "diagnostic_log_sha256": hashlib.sha256(execution.diagnostic_log).hexdigest(),
        "receipt_sha256": receipt.canonical_sha256(),
        "report_sha256": receipt.report_sha256,
        "reservation_sha256": reservation.canonical_sha256(),
        "status": "completed",
    }
    provisional = dataclasses.replace(
        attempt, outcome_json=json.dumps(outcome, sort_keys=True, separators=(",", ":")),
        receipt_json=receipt.canonical_json(),
    )
    coordinator = ProfessionalEvidenceCoordinator(CausalityEvidenceRepository(conn, key), key)
    identity = _identity_from_attempt(
        provisional, campaign_key="c-1", authority=authority, reservation=reservation,
    )
    outcome["causal_verdict"] = coordinator.envelope(
        identity=identity, expected_identity=identity,
        manifest=(CausalDependency("trend", "H4", 1),), metadata=metadata,
    ).result.verdict.value
    unsigned_attempt = dataclasses.replace(
        attempt, outcome_json=json.dumps(outcome, sort_keys=True, separators=(",", ":")),
        receipt_json=receipt.canonical_json(),
    )
    identity = _identity_from_attempt(
        unsigned_attempt, campaign_key="c-1", authority=authority, reservation=reservation,
    )
    envelope = coordinator.envelope(
        identity=identity, expected_identity=identity,
        manifest=(CausalDependency("trend", "H4", 1),), metadata=metadata,
    )
    committed = attempts.commit(
        attempt.attempt_id,
        outcome_json=json.dumps(outcome, sort_keys=True, separators=(",", ":")),
        verdict="PASS", receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim,
    )
    coordinator.repository.append(
        candidate_id=1, envelope=envelope, recorded_at_utc="2026-08-14T00:00:04Z"
    )
    original_outcome = committed.outcome_json
    apply_migrations(conn)
    return conn, committed.attempt_id, original_outcome


@pytest.mark.parametrize("decision", ["continue", "reject"])
def test_authentic_pre_065_replay_requires_decision_and_never_redispatches(decision: str) -> None:
    conn, attempt_id, original_outcome = _authentic_pre_065_attempt()
    calls = 0

    def forbidden(*_):
        nonlocal calls
        calls += 1
        pytest.fail("legacy replay dispatched Model4")

    with pytest.raises(OperatorDecisionRequiredError):
        _run_diagnostic(conn, forbidden)
    incident = DivergenceDecisionRepository(conn).get_incident(attempt_id)
    assert incident is not None
    assert json.loads(incident.source_evidence_json)["classification"] == "legacy_absent"
    assert json.loads(incident.divergence_json) == {
        "classification": "legacy_absent", "status": "unverifiable"
    }
    projected = divergence_incident(incident, None).model_dump()
    assert projected["source_evidence"]["classification"] == "legacy_absent"
    assert projected["source_evidence"]["status"] == "unverifiable"
    assert projected["active_facts"] == [{
        "classification": "legacy_absent", "no_exposure": False,
        "status": "unverifiable",
    }]
    assert conn.execute(
        "SELECT COUNT(*) FROM professional_attempt_causal_evidence WHERE attempt_id=?",
        (attempt_id,),
    ).fetchone()[0] == 0
    DivergenceDecisionRepository(conn).record_decision(
        incident_id=incident.id, decision=decision, actor="operator",
        justification="reviewed historical absence",
        request_identity=f"legacy-{decision}", recorded_at_utc="2026-08-14T00:00:05Z",
    )

    if decision == "continue":
        resumed = _run_diagnostic(conn, forbidden)
        assert resumed is not None and resumed.verdict == "PASS"
    else:
        with pytest.raises(ValueError, match="was not continued"):
            _run_diagnostic(conn, forbidden)
    assert calls == 0
    repaired = AttemptCausalityEvidenceRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    ).get(attempt_id)
    assert repaired is not None and repaired.verdict == "PASS"
    assert conn.execute(
        "SELECT outcome_json FROM professional_stage_attempts WHERE attempt_id=?", (attempt_id,)
    ).fetchone()[0] == original_outcome
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM funnel_calibration_results").fetchone()[0] == 0


def test_legacy_replay_without_signed_candidate_envelope_fails_before_incident() -> None:
    conn, attempt_id, _ = _authentic_pre_065_attempt()
    conn.execute("DROP TRIGGER causal_validation_results_no_delete")
    conn.execute("DELETE FROM causal_validation_results")

    with pytest.raises(ValueError, match="authenticated causal envelope"):
        _run_diagnostic(conn, lambda *_: pytest.fail("missing evidence dispatched Model4"))

    assert DivergenceDecisionRepository(conn).get_incident(attempt_id) is None
    assert conn.execute("SELECT COUNT(*) FROM professional_attempt_causal_evidence").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM funnel_calibration_results").fetchone()[0] == 0


def test_legacy_sentinel_tamper_is_rejected_before_operator_decision() -> None:
    conn, attempt_id, _ = _authentic_pre_065_attempt()
    with pytest.raises(OperatorDecisionRequiredError):
        _run_diagnostic(conn, lambda *_: pytest.fail("legacy replay dispatched Model4"))
    incident = DivergenceDecisionRepository(conn).get_incident(attempt_id)
    assert incident is not None
    conn.execute("DROP TRIGGER divergence_incidents_no_update")
    conn.execute(
        "UPDATE divergence_incidents SET source_evidence_json=? WHERE id=?",
        ('{"classification":"legacy_absent","status":"unverifiable"}', incident.id),
    )

    with pytest.raises(ValueError, match="authenticated attempt material"):
        DivergenceDecisionRepository(conn).record_decision(
            incident_id=incident.id, decision="continue", actor="operator",
            justification="must not admit tamper", request_identity="legacy-tamper",
            recorded_at_utc="2026-08-14T00:00:05Z",
        )
    assert conn.execute("SELECT COUNT(*) FROM divergence_decisions").fetchone()[0] == 0


def test_legacy_sentinel_rejects_new_attempt_and_signed_envelope_transplant() -> None:
    current = _database()
    assert _run_diagnostic(current, _execution) is not None
    current_attempt = ProfessionalAttemptRepository(current).ledger(
        candidate_id=1, stage="causality"
    ).attempts[0]
    with pytest.raises(ValueError, match="not admissible"):
        DivergenceDecisionRepository(current).record_legacy_absent_incident(
            candidate_id=1, attempt_id=current_attempt.attempt_id, stage="causality", ordinal=1,
            recorded_at_utc="2026-08-14T00:00:05Z",
        )

    target, target_attempt, _ = _authentic_pre_065_attempt(ordinal=1)
    donor, _, _ = _authentic_pre_065_attempt(ordinal=2)
    transplanted = donor.execute(
        "SELECT evidence_json FROM causal_validation_results WHERE candidate_id=1"
    ).fetchone()[0]
    target.execute("DROP TRIGGER causal_validation_results_no_update")
    target.execute(
        "UPDATE causal_validation_results SET evidence_json=?,evidence_sha256=? WHERE candidate_id=1",
        (transplanted, hashlib.sha256(transplanted.encode()).hexdigest()),
    )
    with pytest.raises(ValueError, match="authenticated causal envelope"):
        _run_diagnostic(target, lambda *_: pytest.fail("transplant dispatched Model4"))
    assert DivergenceDecisionRepository(target).get_incident(target_attempt) is None
