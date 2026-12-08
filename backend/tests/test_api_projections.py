from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.models import PersistedEvidenceReference, ThresholdProjection
from rtb.api.projections import candidate_dossier, design_dossier
from rtb.api.routes.campaigns import _require_passing_causal_reference
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.machine import transition
from rtb.causality.models import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalObservation,
    CausalRunIdentity,
    StrategyCausalityMetadata,
)
from rtb.causality.validator import validate_professional_causality
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateRepository,
    MonteCarloResultRecord,
    OptimizationResultRecord,
    SensitivityResultRecord,
    TransitionLog,
    TransitionLogRepository,
    WalkForwardResultRecord,
)
from rtb.storage.evidence import HmacEvidenceAuthority, ProfessionalAttemptRepository
from rtb.storage.funnel import CalibrationSummary, ExecutionFidelityRepository
from rtb.storage.repositories import Backtest
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository
from rtb.tester.profile import TesterExecutionProfile
from rtb.tester.receipt import (
    DatasetAttestation,
    EffectiveTesterConfiguration,
    PostRunEvidence,
    ReservationIdentity,
    TesterExecutionReceipt,
)
from rtb.walkforward.professional import (
    ForwardMetrics,
    ForwardValidationOutcome,
    FrozenSelection,
    ProfessionalWalkForwardConfig,
    TrainingTrialOutcome,
    WalkForwardMode,
    build_forward_windows,
    run_resumable_true_walk_forward,
)

_LIMITS = {
    "max_candidates": 20,
    "max_generations": 20,
    "max_optimization_passes": 20,
    "max_campaign_runtime_seconds": 1000,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 20.0,
}


def _client(tmp_path: Path) -> tuple[TestClient, Path]:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    campaign = CampaignRepository(conn).create(
        campaign_id="camp-one",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-02T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-02T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json="{}",
        sensitivity_json="{}",
        monte_carlo_json='{"risk_of_ruin_ceiling":0.02}',
        optimization_json="{}",
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id="cand-one",
        params_json='{"period":14}',
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
    )
    designs = StrategyDesignRepository(conn)
    designs.draft(
        campaign_id=campaign.id,
        design_id="design-one",
        design_json="{}",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    candidate = transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state="GENERATED",
        now_utc="2020-01-02T00:00:00Z",
        usage=CampaignUsage(1, 1, 0, 0.0, 1, 1.0),
        reason="generation:minted",
    )
    designs.finalize_generated(
        design_id="design-one",
        candidate_id=candidate.id,
        code_sha256="a" * 64,
        finalized_at_utc="2020-01-02T00:00:00Z",
    )
    designs.draft(
        campaign_id=campaign.id,
        design_id="design-failed",
        design_json="{}",
        created_at_utc="2020-01-03T00:00:00Z",
    )
    designs.finalize_failed(
        design_id="design-failed",
        failure_stage="compile",
        finalized_at_utc="2020-01-03T00:00:01Z",
    )
    conn.close()
    return (
        TestClient(
            create_app(ApiSettings(db_path=path, registry_path=tmp_path / "registry.yaml")),
            base_url="http://127.0.0.1",
        ),
        path,
    )


def test_dossier_routes_are_read_only_and_link_exact_slugs(tmp_path: Path) -> None:
    client, path = _client(tmp_path)
    before = path.read_bytes()
    candidate = client.get("/candidates/cand-one/dossier")
    design = client.get("/designs/design-failed/dossier")
    comparison = client.get("/campaigns/camp-one/comparison")
    assert candidate.status_code == design.status_code == comparison.status_code == 200
    assert candidate.json()["report_slugs"] == ["design-one", "cand-one"]
    assert (
        next(stage for stage in candidate.json()["timeline"] if stage["key"] == "monte_carlo")[
            "thresholds"
        ]
        == []
    )
    assert design.json()["outcome_reason"] == "Generation stopped at compile."
    assert [row["design_id"] for row in comparison.json()["rows"]] == [
        "design-one",
        "design-failed",
    ]
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "reference",
    (
        None,
        PersistedEvidenceReference(
            record_id=1, status="INCONCLUSIVE", sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        ),
        # This simulates a matching lineage digest whose evidence authentication
        # failed: its reference must remain non-passing and cannot be dereferenced.
        PersistedEvidenceReference(
            record_id=1, status="INCONCLUSIVE", sha256="b" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        ),
    ),
)
def test_schema3_causal_reference_requires_authenticated_pass_before_digest_use(reference) -> None:
    with pytest.raises(ValueError, match="causal evidence"):
        _require_passing_causal_reference(reference)


def test_professional_dossier_is_select_only_and_never_infers_pass_from_incomplete_lineage(
    tmp_path: Path,
) -> None:
    client, path = _client(tmp_path)
    conn = db.connect(path)
    candidate = CandidateRepository(conn).get("cand-one")
    lineage_json = json.dumps(
        {"attempts": [], "candidate_id": candidate.id},
        sort_keys=True,
        separators=(",", ":"),
    )
    conn.execute(
        "INSERT INTO professional_approval_evidence "
        "(candidate_id,policy_json,lineage_json,lineage_sha256,tester_profile_status,"
        "statistical_status,causality_status,walk_forward_status,recorded_at_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            candidate.id,
            "{}",
            lineage_json,
            hashlib.sha256(lineage_json.encode()).hexdigest(),
            "PASS",
            "PASS",
            "PASS",
            "PASS",
            "2020-01-03T00:00:00Z",
        ),
    )
    conn.close()
    before = path.read_bytes()

    response = client.get("/candidates/cand-one/dossier")

    assert response.status_code == 200
    payload = response.json()
    assert payload["professional_summary"]["status"] == "INCONCLUSIVE"
    assert payload["professional_evidence"] == {
        "integrity": "INCONCLUSIVE",
        "next_action": "Resolve professional evidence blockers, then resume the standard driver.",
        "oos_status": "NOT_SPENT",
        "profile": None,
        "causality": None,
        "true_walk_forward": None,
        "funnel_search_cost": {
            "source": "funnel-grid", "status": "unavailable",
            "reason": "funnel plan is unavailable", "trial_count": None,
            "selection_counts": {}, "validation_counts": {},
        },
            "total_search_cost": 0,
            "staged_search": {
                "integrity": "LEGACY",
                "selection_total": None,
                "categories": {},
                "validation_counts": {},
                "roots": {},
                "policy": None,
                "shortlist": None,
                "attempts": [],
            },
        "attempts": [],
        "walk_forward_checkpoints": [],
        "summary_lineage_sha256": hashlib.sha256(lineage_json.encode()).hexdigest(),
    }
    assert path.read_bytes() == before


def _signed_attempt_envelope(
    *, attempt_id: str, campaign_id: str, candidate_id: str, receipt_json: str,
    outcome_json: str, verdict: str,
) -> str:
    observation = CausalObservation(
        "trend", "H4", "2025-01-02T16:00:00Z", "2025-01-02T20:00:00Z",
        "2025-01-02T20:00:00Z", "2025-01-02T19:00:00Z" if verdict == "REJECT"
        else "2025-01-02T20:00:00Z", 2,
    )
    metadata = StrategyCausalityMetadata(
        required_warmup_bars=None if verdict == "INCONCLUSIVE" else 1,
        available_warmup_bars=None if verdict == "INCONCLUSIVE" else 2,
        observations=(observation,),
    )
    identity = CausalRunIdentity(
        campaign_id=campaign_id,
        campaign_profile_sha256="a" * 64,
        profile_sha256="b" * 64,
        candidate_id=candidate_id,
        design_sha256="c" * 64,
        code_sha256="d" * 64,
        causal_authority_sha256="e" * 64,
        attempt_id=attempt_id,
        reservation_sha256="f" * 64,
        receipt_sha256=TesterExecutionReceipt.from_json(receipt_json).canonical_sha256(),
        attempt_outcome_sha256=hashlib.sha256(outcome_json.encode()).hexdigest(),
        report_sha256="1" * 64,
        diagnostic_run_sha256="2" * 64,
        terminal_id="research_01",
        terminal_build=6000,
        dataset_sha256="3" * 64,
        model=4,
        parameters_json="{}",
        period="H1",
        window_from_utc="2025-01-01T00:00:00Z",
        window_to_utc="2025-01-03T00:00:00Z",
    )
    manifest = (CausalDependency("trend", "H4", 1),)
    result = validate_professional_causality(
        metadata, identity=identity, manifest=manifest, expected_identity=identity
    )
    assert result.verdict.value == verdict
    unsigned = AuthenticatedCausalityEnvelope(identity, manifest, metadata, result)
    authority = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    return dataclasses.replace(
        unsigned, signature=authority.sign(unsigned.payload_json().encode())
    ).canonical_json()


def _insert_projected_attempt(
    conn, *, candidate: Candidate, campaign_id: str, attempt_id: str, verdict: str,
) -> tuple[str, str, str]:
    from tests.test_professional_evidence import (
        _DEFAULT_POST_RUN_EVIDENCE,
        _DEFAULT_RESERVATION,
        _receipt,
    )

    identity = dataclasses.replace(
        _DEFAULT_RESERVATION,
        candidate_id=candidate.candidate_id,
        campaign_id=campaign_id,
    )
    post_run = dataclasses.replace(
        _DEFAULT_POST_RUN_EVIDENCE,
        reservation_sha256=identity.canonical_sha256(),
    )
    receipt = _receipt(reservation_identity=identity, post_run_evidence=post_run)
    receipt_json = receipt.canonical_json()
    authority = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    attempts = ProfessionalAttemptRepository(conn, authority)
    attempt = attempts.reserve_durable(
        candidate_id=candidate.id,
        stage="causality",
        ordinal=1,
        identity=identity,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    attempt_id = attempt.attempt_id
    plain_outcome = json.dumps(
        {"causal_verdict": verdict, "status": "completed"},
        sort_keys=True, separators=(",", ":"),
    )
    evidence = _signed_attempt_envelope(
        attempt_id=attempt_id,
        campaign_id=campaign_id,
        candidate_id=candidate.candidate_id,
        receipt_json=receipt_json,
        outcome_json=plain_outcome,
        verdict=verdict,
    )
    outcome = json.dumps(
        {
            "causal_envelope": json.loads(evidence),
            "causal_verdict": verdict,
            "status": "completed",
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    claim_token = attempt_id
    attempts.claim_execution_durable(
        attempt_id,
        claim_token=claim_token,
        claimed_at_utc="2026-08-14T00:00:01Z",
    )
    committed = attempts.commit(
        attempt_id,
        outcome_json=outcome,
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim_token,
    )
    outcome_json = committed.outcome_json or ""
    conn.execute(
        "INSERT INTO professional_attempt_causal_evidence "
        "(attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,"
        "evidence_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?)",
        (attempt_id, candidate.id, verdict, evidence, receipt_json, outcome_json,
         hashlib.sha256(evidence.encode()).hexdigest(), "2020-01-03T00:00:02Z"),
    )
    return evidence, outcome_json, attempt_id


@pytest.mark.parametrize("tamper", (None, "receipt", "outcome", "hmac"))
def test_candidate_dossier_projects_signed_attempt_causality_without_tester_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str | None,
) -> None:
    """A fresh API process reaches the receipt leaf without loading tester code."""
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    case_path = tmp_path / (tamper or "valid")
    case_path.mkdir()
    _client(case_path)
    database = case_path / "rtb.db"
    conn = db.connect(database)
    campaign = CampaignRepository(conn).get("camp-one")
    candidate = CandidateRepository(conn).get("cand-one")
    _, _, attempt_id = _insert_projected_attempt(
        conn, candidate=candidate, campaign_id=campaign.campaign_id,
        attempt_id="e" * 64, verdict="PASS",
    )
    if tamper is not None:
        conn.execute("DROP TRIGGER professional_stage_attempts_commit_once")
        conn.execute("DROP TRIGGER professional_attempt_causal_evidence_no_update")
        if tamper == "receipt":
            receipt = json.loads(conn.execute(
                "SELECT receipt_json FROM professional_stage_attempts WHERE attempt_id=?",
                (attempt_id,)
            ).fetchone()[0])
            receipt["recorded_at_utc"] = "2026-08-14T00:00:04Z"
            receipt_json = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
            conn.execute(
                "UPDATE professional_stage_attempts "
                "SET receipt_json=?,receipt_sha256=? WHERE attempt_id=?",
                (receipt_json, hashlib.sha256(receipt_json.encode()).hexdigest(), attempt_id),
            )
            conn.execute(
                "UPDATE professional_attempt_causal_evidence SET receipt_json=? WHERE attempt_id=?",
                (receipt_json, attempt_id),
            )
        else:
            outcome = json.loads(conn.execute(
                "SELECT outcome_json FROM professional_stage_attempts WHERE attempt_id=?",
                (attempt_id,)
            ).fetchone()[0])
            if tamper == "outcome":
                outcome["status"] = "rewritten"
            else:
                outcome["_pass_authority"] = "0" * 64
            outcome_json = json.dumps(outcome, sort_keys=True, separators=(",", ":"))
            conn.execute(
                "UPDATE professional_stage_attempts SET outcome_json=? WHERE attempt_id=?",
                (outcome_json, attempt_id),
            )
            conn.execute(
                "UPDATE professional_attempt_causal_evidence SET outcome_json=? WHERE attempt_id=?",
                (outcome_json, attempt_id),
            )
    conn.close()

    source_root = Path(__file__).resolve().parents[2]
    pythonpath = os.pathsep.join(
        (
            str(source_root / "backend" / "src"),
            str(source_root / "backend"),
            os.environ.get("PYTHONPATH", ""),
        )
    )
    script = textwrap.dedent("""
        import builtins
        import sys

        original_import = builtins.__import__
        def deny_tester(name, *args, **kwargs):
            if name == "rtb.tester" or name.startswith("rtb.tester."):
                raise AssertionError(f"tester import escaped receipt leaf: {name}")
            return original_import(name, *args, **kwargs)
        builtins.__import__ = deny_tester

        from rtb.api.routes.campaigns import _candidate_dossier
        from rtb.storage import db
        from rtb.storage.campaigns import CampaignRepository, CandidateRepository

        assert not any(
            name == "rtb.tester" or name.startswith("rtb.tester.") for name in sys.modules
        )
        conn = db.connect(sys.argv[1])
        candidate = CandidateRepository(conn).get("cand-one")
        campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
        dossier = _candidate_dossier(conn, candidate, campaign)
        causality = dossier.professional_evidence.attempts[0].causality
        assert (causality is not None) is (sys.argv[2] == "valid")
        assert not any(
            name == "rtb.tester" or name.startswith("rtb.tester.") for name in sys.modules
        )
    """)
    environment = {
        **os.environ,
        "PYTHONPATH": pythonpath,
        "RTB_PROFESSIONAL_EVIDENCE_KEY": "ab" * 32,
    }
    result = subprocess.run(
        [sys.executable, "-c", script, str(database), "valid" if tamper is None else "tampered"],
        capture_output=True,
        check=False,
        encoding="utf-8",
        env=environment,
    )

    assert result.returncode == 0, result.stderr


def test_professional_dossier_omits_transplanted_attempt_causality_and_candidate_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    client, path = _client(tmp_path)
    conn = db.connect(path)
    campaign = CampaignRepository(conn).get("camp-one")
    candidate_a = CandidateRepository(conn).get("cand-one")
    candidate_b = CandidateRepository(conn).create(
        campaign_id=campaign.id, candidate_id="cand-two", params_json="{}", generation=2,
        parameter_count=1, complexity_score=1.0, created_at_utc="2020-01-03T00:00:00Z",
    )
    evidence_a, _, attempt_a = _insert_projected_attempt(
        conn, candidate=candidate_a, campaign_id=campaign.campaign_id, attempt_id="a" * 64,
        verdict="PASS",
    )
    _, _, attempt_b = _insert_projected_attempt(
        conn, candidate=candidate_b, campaign_id=campaign.campaign_id, attempt_id="b" * 64,
        verdict="PASS",
    )
    conn.execute("DROP TRIGGER professional_attempt_causal_evidence_authenticates_attempt")
    conn.execute("DROP TRIGGER professional_attempt_causal_evidence_no_delete")
    conn.execute("DROP TRIGGER professional_attempt_causal_evidence_no_reinsert")
    conn.execute(
        "DELETE FROM professional_attempt_causal_evidence WHERE attempt_id IN (?,?)",
        (attempt_a, attempt_b),
    )
    receipt_b, outcome_b = conn.execute(
        "SELECT receipt_json,outcome_json FROM professional_stage_attempts WHERE attempt_id=?",
        (attempt_b,),
    ).fetchone()
    conn.execute(
        "INSERT INTO professional_attempt_causal_evidence "
        "(attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,"
        "evidence_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?)",
        (attempt_b, candidate_b.id, "PASS", evidence_a, receipt_b, outcome_b,
         hashlib.sha256(evidence_a.encode()).hexdigest(), "2020-01-03T00:00:02Z"),
    )
    conn.close()

    response_a = client.get("/candidates/cand-one/dossier")
    response_b = client.get("/candidates/cand-two/dossier")

    assert response_a.status_code == response_b.status_code == 200
    assert response_b.json()["professional_evidence"]["attempts"][0]["causality"] is None


@pytest.mark.parametrize("verdict", ("REJECT", "INCONCLUSIVE"))
def test_professional_dossier_projects_valid_nonpassing_attempt_causality(
    tmp_path: Path, verdict: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    client, path = _client(tmp_path)
    conn = db.connect(path)
    campaign = CampaignRepository(conn).get("camp-one")
    candidate = CandidateRepository(conn).get("cand-one")
    _insert_projected_attempt(
        conn, candidate=candidate, campaign_id=campaign.campaign_id,
        attempt_id=("c" if verdict == "REJECT" else "d") * 64, verdict=verdict,
    )
    conn.close()

    response = client.get("/candidates/cand-one/dossier")

    assert response.status_code == 200
    assert response.json()["professional_evidence"]["attempts"][0]["causality"]["status"] == verdict


@pytest.mark.parametrize(
    "mutation", ("identity_json", "stage", "verdict", "outcome", "receipt", "hmac")
)
def test_professional_dossier_rejects_tampered_attempt_snapshot_for_causality(
    tmp_path: Path, mutation: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    client, path = _client(tmp_path)
    conn = db.connect(path)
    campaign = CampaignRepository(conn).get("camp-one")
    candidate = CandidateRepository(conn).get("cand-one")
    _, _, attempt_id = _insert_projected_attempt(
        conn, candidate=candidate, campaign_id=campaign.campaign_id,
        attempt_id="e" * 64, verdict="PASS",
    )
    conn.execute("DROP TRIGGER professional_stage_attempts_commit_once")
    conn.execute("DROP TRIGGER professional_attempt_causal_evidence_no_update")
    if mutation == "identity_json":
        conn.execute(
            "UPDATE professional_stage_attempts SET identity_json=? WHERE attempt_id=?",
            ('{"rewritten":true}', attempt_id),
        )
    elif mutation == "stage":
        conn.execute(
            "UPDATE professional_stage_attempts SET stage='final-oos' WHERE attempt_id=?",
            (attempt_id,),
        )
    elif mutation == "verdict":
        conn.execute(
            "UPDATE professional_stage_attempts SET verdict='FAIL' WHERE attempt_id=?",
            (attempt_id,),
        )
    elif mutation == "receipt":
        receipt = json.loads(conn.execute(
            "SELECT receipt_json FROM professional_stage_attempts WHERE attempt_id=?", (attempt_id,)
        ).fetchone()[0])
        receipt["recorded_at_utc"] = "2026-08-14T00:00:04Z"
        receipt_json = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
        receipt_sha256 = hashlib.sha256(receipt_json.encode()).hexdigest()
        conn.execute(
            "UPDATE professional_stage_attempts SET receipt_json=?,receipt_sha256=? "
            "WHERE attempt_id=?", (receipt_json, receipt_sha256, attempt_id),
        )
        conn.execute(
            "UPDATE professional_attempt_causal_evidence SET receipt_json=? WHERE attempt_id=?",
            (receipt_json, attempt_id),
        )
    else:
        outcome = json.loads(conn.execute(
            "SELECT outcome_json FROM professional_stage_attempts WHERE attempt_id=?", (attempt_id,)
        ).fetchone()[0])
        if mutation == "hmac":
            outcome["_pass_authority"] = "0" * 64
        else:
            outcome["status"] = "rewritten"
        outcome_json = json.dumps(outcome, sort_keys=True, separators=(",", ":"))
        conn.execute(
            "UPDATE professional_stage_attempts SET outcome_json=? WHERE attempt_id=?",
            (outcome_json, attempt_id),
        )
        conn.execute(
            "UPDATE professional_attempt_causal_evidence SET outcome_json=? WHERE attempt_id=?",
            (outcome_json, attempt_id),
        )
    conn.close()

    response = client.get("/candidates/cand-one/dossier")

    assert response.status_code == 200
    assert response.json()["professional_evidence"]["attempts"][0]["causality"] is None


def test_professional_dossier_projects_an_authenticated_persisted_true_wfo_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, path = _client(tmp_path)
    conn = db.connect(path)
    campaign = CampaignRepository(conn).get("camp-one")
    candidate = CandidateRepository(conn).get("cand-one")
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    dataset_json = '{"entries":[],"snapshot_version":1,"symbol":"eurusd"}'
    profile = TesterExecutionProfile(
        1, 4, 10_000.0, "USD", 100, "research_01", 6000, "local", "Broker",
        "Broker-Demo", "hedging", "EURUSD", "", 5, 0.00001, 100_000.0, 0.01,
        100.0, 0.01, 0, 0, 10.0, 7.0, -1.0, 0.5, 2.0, ("00:00-23:59",), "UTC",
        dataset_json, hashlib.sha256(dataset_json.encode()).hexdigest(),
    )
    attempts = ProfessionalAttemptRepository(
        conn, HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    )

    def authenticated_attempt(
        stage: str, parameters: dict[str, object], metrics: ForwardMetrics,
    ) -> tuple[str, str]:
        identity = ReservationIdentity(
            candidate_id=candidate.candidate_id,
            campaign_id=campaign.campaign_id,
            design_sha256="c" * 64,
            code_sha256="b" * 64,
            campaign_profile_sha256="d" * 64,
            requested_profile_sha256=profile.canonical_sha256(),
            causal_authority_sha256="e" * 64,
            terminal_id="research_01",
            terminal_build=6000,
            dataset_sha256=profile.dataset_sha256,
            model=4,
            requested_period="H1",
            requested_parameters_json=json.dumps(parameters, sort_keys=True, separators=(",", ":")),
            requested_window_from_utc="2020-01-01T00:00:00Z",
            requested_window_to_utc="2020-02-01T00:00:00Z",
            attempt_nonce=hashlib.sha256(stage.encode()).hexdigest()[:32],
        )
        attempt = attempts.reserve(
            candidate_id=candidate.id, stage=stage, ordinal=1, identity=identity,
            dispatched_at_utc="2020-01-01T00:00:00Z",
        )
        claim_token = hashlib.sha256(f"claim:{stage}".encode()).hexdigest()
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token=claim_token, claimed_at_utc="2020-01-01T00:00:01Z",
        )
        receipt = TesterExecutionReceipt.create(
            requested_profile=profile,
            effective=EffectiveTesterConfiguration.from_profile(profile),
            dataset=DatasetAttestation(*([profile.dataset_sha256] * 4)),
            report_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:02Z",
            reservation_identity=identity,
            post_run_evidence=PostRunEvidence(
                reservation_sha256=identity.canonical_sha256(),
                causal_authority_sha256=identity.causal_authority_sha256,
                terminal_id="research_01", terminal_build=6000,
                dataset_sha256=profile.dataset_sha256, model=4, actual_period="H1",
                effective_parameters_json=identity.requested_parameters_json,
                actual_window_from_utc=identity.requested_window_from_utc,
                actual_window_to_utc=identity.requested_window_to_utc,
                report_sha256="a" * 64, delivered_stream_count=1,
                delivered_stream_sha256="b" * 64, frame_sha256="c" * 64,
            ),
        )
        committed = attempts.commit(
            attempt.attempt_id,
            outcome_json=json.dumps(
                {"status": "completed", **metrics.to_dict()},
                sort_keys=True,
                separators=(",", ":"),
            ),
            verdict="PASS", receipt=receipt, committed_at_utc="2020-01-01T00:00:03Z",
            execution_claim_token=claim_token,
        )
        assert committed.receipt_sha256 is not None
        return committed.attempt_id, committed.receipt_sha256

    def training_outcome(window, parameters: dict[str, object]) -> TrainingTrialOutcome:
        metrics = ForwardMetrics(-1.0, 10)
        attempt_id, receipt_sha256 = authenticated_attempt(
            f"wfo-train-{window.index}", parameters, metrics
        )
        return TrainingTrialOutcome(metrics, receipt_sha256, attempt_id)

    def validation_outcome(window, parameters: dict[str, object]) -> ForwardValidationOutcome:
        metrics = ForwardMetrics(-1.0, 10)
        attempt_id, receipt_sha256 = authenticated_attempt(
            f"wfo-validate-{window.index}", parameters, metrics
        )
        return ForwardValidationOutcome(metrics, receipt_sha256, attempt_id)

    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 2, 20, 5, 5)
    run_resumable_true_walk_forward(
        conn,
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        config=config,
        windows=build_forward_windows("2020-01-01", "2021-06-02", config),
        trial_plan_fn=lambda _window: ({},),
        train_trial_fn=training_outcome,
        select_fn=lambda window, trials: FrozenSelection(
            trials[0].parameters, window.train_from, window.train_to, "a" * 64
        ),
        evaluate_fn=validation_outcome,
        now_fn=lambda: "2020-01-03T00:00:00Z",
        attempt_repository=attempts,
    )
    stored = conn.execute(
        "SELECT id,result_sha256 FROM true_walk_forward_results WHERE candidate_id=?",
        (candidate.id,),
    ).fetchone()
    assert stored is not None
    conn.close()

    monkeypatch.setattr(
        ProfessionalAttemptRepository,
        "require_passing_attempt",
        lambda *_args, **_kwargs: pytest.fail(
            "API dossier selected tester-backed attempt validation"
        ),
    )
    response = client.get("/candidates/cand-one/dossier")

    assert response.status_code == 200
    reference = response.json()["professional_evidence"]["true_walk_forward"]
    assert reference == {
        "record_id": stored[0],
        "status": "FAIL",
        "sha256": stored[1],
        "recorded_at_utc": "2020-01-03T00:00:00Z",
    }

    source_root = Path(__file__).resolve().parents[2]
    probe = textwrap.dedent("""
        import builtins
        import sys

        original_import = builtins.__import__
        def deny_tester(name, *args, **kwargs):
            if name == "rtb.tester" or name.startswith("rtb.tester."):
                raise AssertionError(f"tester import escaped WFO dossier: {name}")
            return original_import(name, *args, **kwargs)
        builtins.__import__ = deny_tester

        from rtb.api.routes.campaigns import _candidate_dossier
        from rtb.storage import db
        from rtb.storage.campaigns import CampaignRepository, CandidateRepository

        conn = db.connect(sys.argv[1])
        candidate = CandidateRepository(conn).get("cand-one")
        campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
        dossier = _candidate_dossier(conn, candidate, campaign)
        assert dossier.professional_evidence.true_walk_forward.status == "FAIL"
        assert not any(
            name == "rtb.tester" or name.startswith("rtb.tester.") for name in sys.modules
        )
    """)
    result = subprocess.run(
        [sys.executable, "-c", probe, str(path)],
        capture_output=True,
        check=False,
        encoding="utf-8",
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join((
                str(source_root / "backend" / "src"), str(source_root / "backend"),
                os.environ.get("PYTHONPATH", ""),
            )),
            "RTB_PROFESSIONAL_EVIDENCE_KEY": "ab" * 32,
        },
    )
    assert result.returncode == 0, result.stderr


def test_dossier_projects_global_policy_calibration_counts_rates_and_disclosures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, path = _client(tmp_path)
    policy = ExecutionFidelityPolicy()
    with db.connect(path) as conn:
        campaign = CampaignRepository(conn).get("camp-one")
        ExecutionFidelityRepository(conn).pin(
            campaign_id=campaign.id, policy=policy, recorded_at_utc="2020-01-03T00:00:00Z"
        )
    summary = CalibrationSummary(1, 0, 0, 1, None, None, None, "CALIBRATING")
    seen: list[ExecutionFidelityPolicy] = []

    def project_summary(
        _repository: object, supplied_policy: ExecutionFidelityPolicy
    ) -> CalibrationSummary:
        seen.append(supplied_policy)
        return summary

    monkeypatch.setattr(
        "rtb.api.routes.campaigns.FunnelCalibrationRepository.summary", project_summary
    )
    calibrating = client.get("/candidates/cand-one/dossier").json()["funnel_calibration"]
    assert seen == [policy]
    assert calibrating == {
        "scope": "global_by_policy", "observations": 1, "first_passes": 0,
        "second_passes": 0, "failures": 1, "first_choice_pass_rate": None,
        "second_choice_pass_rate": None, "no_pass_rate": None, "status": "CALIBRATING",
    }

    summary = CalibrationSummary(10, 0, 0, 10, 0.0, 0.0, 1.0, "REVIEW_REQUIRED")
    payload = client.get("/candidates/cand-one/dossier").json()
    calibration = payload["funnel_calibration"]
    assert calibration["scope"] == "global_by_policy"
    assert calibration["observations"] == calibration["failures"] == 10
    assert calibration["first_choice_pass_rate"] == calibration["second_choice_pass_rate"] == 0.0
    assert calibration["no_pass_rate"] == 1.0 and calibration["status"] == "REVIEW_REQUIRED"
    assert {item["key"] for item in payload["limitations"]} >= {
        "funnel_global_scope", "selection_bias", "swap_drift", "discard_has_no_calibration",
        "m1_never_approves",
    }
    # The keys above pin only that each caveat is PRESENT, never what it says --
    # which is how `selection_bias` shipped restating its `m1_never_approves`
    # neighbour instead of stating the bias. Asserting exact prose would be
    # brittle; asserting DISTINCTNESS is derived from the list itself, so it
    # keeps catching that same substitution for every caveat added later.
    explanations = [item["explanation"] for item in payload["limitations"]]
    assert len(set(explanations)) == len(explanations)


def test_unknown_and_encoded_identifiers_do_not_cross_campaigns(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    assert client.get("/designs/missing%20design/dossier").status_code == 404
    assert client.get("/campaigns/missing%20campaign/comparison").status_code == 404


def test_failed_optimization_history_is_complete_and_later_stages_are_not_reached() -> None:
    candidate = Candidate(1, 1, "cand", "CANDIDATE_REJECTED", "{}", None, 1, 2, 1, 1.0, "t0")
    transitions = (
        TransitionLog(1, 1, 1, "BACKTESTED", "CANDIDATE_REJECTED", "no selectable point", "t3"),
    )
    attempts = tuple(
        OptimizationResultRecord(
            index,
            1,
            index,
            "{}",
            "[{}]",
            "[{}]",
            "[0]",
            "objective",
            0,
            json.dumps({"period": index}),
            -float(index),
            "2020",
            "2021",
            False,
            f"t{index}",
        )
        for index in (1, 2)
    )
    dossier = candidate_dossier(
        candidate=candidate,
        campaign_public_id="camp",
        design=None,
        transitions=transitions,
        optimization=attempts,
        oos=None,
        walk_forward=None,
        sensitivity=None,
        monte_carlo=None,
        thresholds_by_stage={
            "optimization": [ThresholdProjection(label="Minimum trades", value=30, unit="trades")]
        },
    )
    assert [attempt.pass_number for attempt in dossier.optimization_attempts] == [1, 2]
    stages = {stage.key: stage for stage in dossier.timeline}
    assert stages["optimization"].status == "failed"
    assert stages["optimization"].reason == "no selectable point"
    assert stages["optimization"].thresholds[0].value == 30
    assert all(
        stages[key].status == "not_reached"
        for key in ("oos", "walk_forward", "sensitivity", "monte_carlo", "approval")
    )


def test_transition_only_unselectable_optimization_fails_without_result_row() -> None:
    candidate = Candidate(1, 1, "cand", "CANDIDATE_REJECTED", "{}", None, 1, 0, 1, 1.0, "t0")
    transitions = tuple(
        TransitionLog(index, 1, 1, source, target, reason, f"t{index}")
        for index, (source, target, reason) in enumerate(
            (
                ("IDEA", "GENERATED", "generation:minted"),
                ("GENERATED", "COMPILED", "compile:passed"),
                ("COMPILED", "SMOKE_TEST_PASSED", "smoke:passed"),
                ("SMOKE_TEST_PASSED", "BACKTESTED", "in_sample:passed"),
                (
                    "BACKTESTED",
                    "CANDIDATE_REJECTED",
                    "optimization:rejected:all_points_unprofitable",
                ),
            ),
            1,
        )
    )
    dossier = candidate_dossier(
        candidate=candidate,
        campaign_public_id="camp",
        design=None,
        transitions=transitions,
        optimization=(),
        oos=None,
        walk_forward=None,
        sensitivity=None,
        monte_carlo=None,
    )
    stages = {stage.key: stage for stage in dossier.timeline}
    assert [stages[key].status for key in ("generation", "compilation", "smoke", "in_sample")] == [
        "passed"
    ] * 4
    assert stages["optimization"].status == "failed"
    assert stages["optimization"].reason == "optimization:rejected:all_points_unprofitable"
    assert dossier.optimization_attempts == []
    assert all(
        stages[key].status == "not_reached"
        for key in ("oos", "walk_forward", "sensitivity", "monte_carlo", "approval")
    )


def test_idea_rejection_is_failed_generation_not_an_inferred_pass() -> None:
    candidate = Candidate(1, 1, "cand", "CANDIDATE_REJECTED", "{}", None, 1, 0, 1, 1.0, "t0")
    dossier = candidate_dossier(
        candidate=candidate,
        campaign_public_id="camp",
        design=None,
        transitions=(
            TransitionLog(1, 1, 1, "IDEA", "CANDIDATE_REJECTED", "generation:rejected", "t1"),
        ),
        optimization=(),
        oos=None,
        walk_forward=None,
        sensitivity=None,
        monte_carlo=None,
    )
    assert dossier.timeline[0].key == "generation"
    assert dossier.timeline[0].status == "failed"
    assert dossier.timeline[0].reason == "generation:rejected"
    assert all(stage.status == "not_reached" for stage in dossier.timeline[1:])


def test_gate_projection_preserves_decision_operands_without_inert_mc_threshold() -> None:
    candidate = Candidate(1, 1, "cand", "MONTE_CARLO_PASSED", "{}", None, 1, 1, 1, 1.0, "t0")
    dossier = candidate_dossier(
        candidate=candidate,
        campaign_public_id="camp",
        design=None,
        transitions=(),
        optimization=(
            OptimizationResultRecord(
                1,
                1,
                1,
                '{"period":14}',
                '[{"period":10},{"period":14}]',
                '[{"net_profit":20.0},{"net_profit":40.0}]',
                "[0.5,1.5]",
                "profit_over_drawdown",
                1,
                '{"period":14}',
                1.5,
                "2020",
                "2021",
                True,
                "t1",
            ),
        ),
        in_sample=Backtest(
            1,
            "hash",
            "ea",
            1,
            1,
            "EURUSD",
            "H1",
            "t1",
            120.0,
            220.0,
            -100.0,
            2.2,
            12.0,
            10,
            18.0,
            1.8,
        ),
        oos=None,
        walk_forward=WalkForwardResultRecord(
            1,
            1,
            '[{"start":"2020","end":"2021"}]',
            '[{"net_profit":40.0},{"net_profit":-5.0}]',
            0.5,
            0.8,
            True,
            "{}",
            hashlib.sha256(b"{}").hexdigest(),
            "t2",
        ),
        sensitivity=SensitivityResultRecord(
            1,
            1,
            '{"period":14}',
            '[{"period":12},{"period":16}]',
            '[{"net_profit":90.0},{"net_profit":100.0}]',
            0.7,
            120.0,
            "a",
            "b",
            True,
            "t3",
        ),
        monte_carlo=MonteCarloResultRecord(
            1, 1, 1, True, 18.0, '{"dd_p90":25.0,"risk_of_ruin":0.01}', "t4"
        ),
    )
    stages = {stage.key: stage for stage in dossier.timeline}
    values = {
        stage: {metric.provenance: metric.value for metric in stages[stage].metrics}
        for stage in ("in_sample", "optimization", "walk_forward", "sensitivity", "monte_carlo")
    }
    assert values["optimization"]["optimization_results.pass[1].base_params_json.period"] == 14
    assert values["optimization"]["optimization_results.pass[1].grid_points_json[0].period"] == 10
    assert (
        values["optimization"]["optimization_results.pass[1].grid_metrics_json[1].net_profit"]
        == 40.0
    )
    assert values["optimization"]["optimization_results.pass[1].scores_json[1]"] == 1.5
    assert values["optimization"]["optimization_results.pass[1].evaluation_from_utc"] == "2020"
    assert values["walk_forward"]["walk_forward_results.total_net_profit"] == 35.0
    assert values["walk_forward"]["walk_forward_results.fold_windows_json[0].start"] == "2020"
    assert values["walk_forward"]["walk_forward_results.fold_metrics_json[1].net_profit"] == -5.0
    assert values["sensitivity"]["sensitivity_results.baseline_net_profit"] == 120.0
    assert values["sensitivity"]["sensitivity_results.base_params_json.period"] == 14
    assert values["sensitivity"]["sensitivity_results.grid_points_json[1].period"] == 16
    assert values["sensitivity"]["sensitivity_results.grid_metrics_json[0].net_profit"] == 90.0
    assert values["sensitivity"]["sensitivity_results.evaluation_to_utc"] == "b"
    assert values["monte_carlo"]["monte_carlo_results.real_max_drawdown"] == 18.0
    assert values["monte_carlo"]["monte_carlo_results.result_json.dd_p90"] == 25.0
    assert values["monte_carlo"]["monte_carlo_results.result_json.risk_of_ruin"] == 0.01
    assert [(item.label, item.value) for item in stages["monte_carlo"].thresholds] == [
        ("Enforced: observed maximum drawdown ≤ simulated dd_p90", 25.0)
    ]


@pytest.mark.parametrize("legacy_rule", [True, False])
def test_monte_carlo_legacy_rule_claim_is_only_projected_for_the_legacy_rule(
    legacy_rule: bool,
) -> None:
    """T8: the route says which rule decided; without the legacy rule the projection
    never adds the observed-DD/P90 claim, and caller thresholds pass unchanged."""
    candidate = Candidate(1, 1, "cand", "MONTE_CARLO_PASSED", "{}", None, 1, 2, 1, 1.0, "t0")
    supplied = [ThresholdProjection(label="caller supplied", value=35.0, unit="percent")]
    dossier = candidate_dossier(
        candidate=candidate,
        campaign_public_id="camp",
        design=None,
        transitions=(),
        optimization=(),
        oos=None,
        walk_forward=None,
        sensitivity=None,
        monte_carlo=MonteCarloResultRecord(
            1, 1, 1, True, 18.0, '{"dd_p90":25.0,"risk_of_ruin":0.01}', "t4"
        ),
        thresholds_by_stage={"monte_carlo": list(supplied)},
        monte_carlo_legacy_rule=legacy_rule,
    )
    stage = {item.key: item for item in dossier.timeline}["monte_carlo"]
    legacy = [("Enforced: observed maximum drawdown ≤ simulated dd_p90", 25.0)]
    assert [(item.label, item.value) for item in stage.thresholds] == (
        [("caller supplied", 35.0)] + (legacy if legacy_rule else [])
    )
    assert {metric.provenance: metric.value for metric in stage.metrics}[
        "monte_carlo_results.result_json.dd_p90"
    ] == 25.0


def test_design_timeline_uses_exact_phases_and_does_not_infer_prior_passes() -> None:
    failed = StrategyDesignRecord(
        1, "d1", 1, "{}", "GENERATION_FAILED", None, None, "compile", "t0", "t1", None
    )
    generated = StrategyDesignRecord(
        2, "d2", 1, "{}", "GENERATED", 1, "a" * 64, None, "t0", "t1", None
    )
    failed_dossier = design_dossier(
        design=failed, campaign_public_id="camp", candidate_public_id=None
    )
    assert [stage.key for stage in failed_dossier.timeline] == [
        "structural",
        "compile",
        "static",
        "smoke",
        "semantic",
        "minting",
    ]
    assert failed_dossier.timeline[0].status == "unavailable"
    assert failed_dossier.timeline[1].status == "failed"
    assert all(stage.status == "not_reached" for stage in failed_dossier.timeline[2:])
    generated_dossier = design_dossier(
        design=generated, campaign_public_id="camp", candidate_public_id="cand"
    )
    assert all(stage.status == "unavailable" for stage in generated_dossier.timeline[:-1])
    assert generated_dossier.timeline[-1].status == "passed"


def test_repository_candidate_transitions_are_deterministic(tmp_path: Path) -> None:
    _, path = _client(tmp_path)
    conn = db.connect(path)
    repository = TransitionLogRepository(conn)
    repository.append(
        campaign_id=1,
        candidate_id=1,
        from_state="IDEA",
        to_state="GENERATED",
        reason="minted",
        occurred_at_utc="t1",
    )
    repository.append(
        campaign_id=1,
        candidate_id=1,
        from_state="GENERATED",
        to_state="BACKTESTED",
        reason="tested",
        occurred_at_utc="t2",
    )
    assert [row.reason for row in repository.list_for_candidate(1)] == [
        "generation:minted",
        "minted",
        "tested",
    ]
    conn.close()


def test_legacy_idea_candidate_does_not_infer_generation_or_gate_success() -> None:
    candidate = Candidate(1, 1, "legacy", "IDEA", "{}", None, 1, 0, 1, 1.0, "t0")
    dossier = candidate_dossier(
        candidate=candidate,
        campaign_public_id="camp",
        design=None,
        transitions=(),
        optimization=(),
        oos=None,
        walk_forward=None,
        sensitivity=None,
        monte_carlo=None,
    )
    assert dossier.timeline[0].status == "inconclusive"
    assert all(stage.status == "unavailable" for stage in dossier.timeline[1:])


def test_divergence_projection_keeps_pending_oos_result_facts_absent() -> None:
    from rtb.api.projections import divergence_incident
    from rtb.storage.divergence_decisions import DivergenceIncident

    incident = DivergenceIncident(
        1, 1, "a" * 64, "final-oos", 1,
        json.dumps({"nested": {"aggregate_performance": "must not escape"}}), "b" * 64,
        json.dumps({
            "net_profit_fraction": 0.5,
            "gross_profit_fraction": 0.5,
            "gross_loss_fraction": None,
            "nested": {"result": "must not escape"},
        }, separators=(",", ":")),
        json.dumps([{
            "divergent_day": "2026-08-20",
            "owned_extrema": {
                "bid_min": 1.0, "bid_max": 2.0, "ask_min": 1.1, "ask_max": 2.1,
                "nested": {"trade_count": 99},
            },
            "independent_extrema": {"bid_min": 1.0, "bid_max": 2.0, "ask_min": 1.1, "ask_max": 2.1},
            "operations": [{
                "operation_id": "1", "reachability": "potentially_exposed",
                "active_levels": {"entry": 1.0, "exit": None, "stop_loss": 0.9, "take_profit": 1.1,
                                  "nested": {"verdict": "must not escape"}},
                "nested": {"deal_count": 4},
            }],
            "potentially_exposed_ids": ["1"],
            "no_exposure": False,
            "nested": {"outcome": "must not escape"},
        }], separators=(",", ":")),
        True, "pending", "c" * 64, "2026-08-20T00:00:00Z",
    )

    projected = divergence_incident(incident, None).model_dump()
    encoded = json.dumps(projected, sort_keys=True)

    assert projected["projection_kind"] == "oos"
    assert projected["actionable"] is True
    assert "weights" not in projected
    assert not any(
        token in encoded for token in (
            "net_profit", "gross_profit", "gross_loss", "weight", "aggregate_performance",
            "trade_count", "deal_count", "outcome", "verdict", "result",
        )
    )


@pytest.mark.parametrize("localized", (False, True))
def test_divergence_localization_survives_incident_storage_and_projection(localized) -> None:
    import sqlite3

    from rtb.api.projections import divergence_incident
    from rtb.storage.divergence_decisions import DivergenceDecisionRepository

    # Isolated persistence contract: attempt identity is pre-bound, not authenticated here.
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.executescript("""
        CREATE TABLE professional_stage_attempts (
            attempt_id TEXT, candidate_id INTEGER, stage TEXT, ordinal INTEGER,
            receipt_sha256 TEXT, state TEXT, outcome_json TEXT);
        CREATE TABLE divergence_decisions (
            id INTEGER, incident_id INTEGER, decision TEXT, actor TEXT, justification TEXT,
            request_identity TEXT, decision_sha256 TEXT, recorded_at_utc TEXT);
        CREATE TABLE divergence_incidents (
            id INTEGER PRIMARY KEY, candidate_id INTEGER, professional_attempt_id TEXT,
            stage TEXT, ordinal INTEGER, source_evidence_json TEXT, receipt_sha256 TEXT,
            divergence_json TEXT, exposure_json TEXT, is_oos INTEGER, status TEXT,
            payload_sha256 TEXT, recorded_at_utc TEXT);
    """)
    conn.execute("INSERT INTO professional_stage_attempts VALUES (?,?,?,?,?,?,?)",
                 ("a" * 64, 1, "optimization", 1, "b" * 64, "COMMITTED", "{}"))
    localization = {"status": "localized", "classification": "FIELD_VALUE", "segments": [{
        "start_utc": "2025-01-01T00:00:00Z", "end_utc": "2025-01-02T00:00:00Z",
        "classification": "FIELD_VALUE", "differing_fields": ["last"],
    }]}
    source = {"source": {"digest": "c" * 64}, "independent": {"digest": "d" * 64}}
    if localized:
        source["localization"] = localization
    outcome = json.dumps({"market_divergence": {
        "source_evidence": source, "divergence": {}, "exposure": [{"no_exposure": False}],
    }}, sort_keys=True, separators=(",", ":"))
    conn.execute("UPDATE professional_stage_attempts SET outcome_json=?", (outcome,))
    repository = DivergenceDecisionRepository(conn)
    try:
        incident = repository.record_incident(
            candidate_id=1, attempt_id="a" * 64, stage="optimization", ordinal=1,
            source_evidence=source, divergence={}, exposure=[{"no_exposure": False}],
            recorded_at_utc="2025-01-01T00:00:00Z")
        stored = repository.get_incident("a" * 64)
        assert stored == incident
        before = stored.source_evidence_json
        projected = divergence_incident(stored, None).model_dump()["source_evidence"]
        if localized:
            assert json.loads(before)["localization"] == localization
            assert projected["localization"] == localization
        else:
            assert projected["localization"] == {
                "status": "unavailable", "reason": "segment_evidence_unavailable", "segments": []}
            assert "localization" not in json.loads(before)
        assert repository.get_incident("a" * 64).source_evidence_json == before
    finally:
        conn.close()


def test_candidate_dossier_unwraps_validated_enriched_oos_metrics() -> None:
    from rtb.campaign.professional_gates import (
        EvidenceVerdict,
        OOSPromotionPolicy,
        OOSPromotionResult,
        OOSSignificanceEvidence,
        oos_decision_metrics_json,
    )
    from rtb.storage.campaigns import OOSResult

    envelope = oos_decision_metrics_json(
        '{"profit_factor":1.5,"total_net_profit":42.0}',
        result=OOSPromotionResult(
            EvidenceVerdict.PASS, (),
            OOSSignificanceEvidence(10, 8, 2.0, 80.0, 50.0, 60.0, 90.0, True, "above"),
        ),
        policy=OOSPromotionPolicy.calibrated_defaults(),
        search_cost=1,
    )
    dossier = candidate_dossier(
        candidate=Candidate(1, 1, "cand", "OUT_OF_SAMPLE_PASSED", "{}", None, 1, 1, 1, 1.0, "t0"),
        campaign_public_id="camp", design=None, transitions=(), optimization=(),
        oos=OOSResult(1, 1, 1, 1, True, envelope, "t1"), walk_forward=None,
        sensitivity=None, monte_carlo=None,
    )
    metrics = {metric.provenance: metric.value for metric in dossier.timeline[8].metrics}
    assert metrics == {
        "oos_results.metrics_json.profit_factor": 1.5,
        "oos_results.metrics_json.total_net_profit": 42.0,
    }
