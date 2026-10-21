"""Temporary native publication chains with fake compiler/tester boundaries only."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from rtb.flow.verification import SmokeEvidenceClaim, SmokeEvidenceRequest
from rtb.mission import MissionExecutionBudgetKind, MissionExecutionBudgetLimits
from rtb.storage.campaigns import CampaignRepository, ExecutionProfileRepository
from rtb.storage.missions import MissionRepository
from rtb.storage.strategy_library import StrategyLibraryArtifactIntegrityError
from rtb.strategy_library.models import PublicationError
from rtb.strategy_library.post_mint_validation import (
    PostMintValidationContext,
    PostMintValidationService,
)
from tests import test_strategy_library_publication as native
from tests.test_storage_post_mint_validation import old_history
from tests.test_tester_profile import (
    ExecutionProfile,
    _professional_v2_profile,
    _v2_binding,
)
from tests.test_unattended_mission_budgets import _active_mission, _reserve

NOW = datetime(2026, 10, 19, tzinfo=UTC)


@pytest.fixture(params=[False, True], ids=["authored", "instrumented"])
def subject(tmp_path, monkeypatch, request):
    conn, coordinator, mission = _active_mission(
        tmp_path / "temporary.db",
        limits=MissionExecutionBudgetLimits(model1_dispatches=3, wall_clock_seconds=60),
    )
    for ordinal in range(3):
        assert _reserve(coordinator, mission.mission_id,
                        MissionExecutionBudgetKind.MODEL1, ordinal).reserved
    def campaign(connection):
        # The historical helper omits market metadata. This fixture declares it
        # at creation, rather than rewriting an immutable existing campaign.
        return CampaignRepository(connection).create(
            campaign_id="service-publication", spec_json='{"symbol":"EURUSD","timeframe":"M15"}',
            limits=native._LIMITS, train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z",
            validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z", oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )

    monkeypatch.setattr(native, "_campaign", campaign)
    if request.param:
        original_mint = native._native_mint

        def mint_with_generation(connection, root, **kwargs):
            result = original_mint(connection, root, **kwargs)
            native._install_generation_authority(
                connection, root, design=kwargs["design"], design_id=kwargs["design_id"],
                candidate_id=kwargs["candidate_id"],
            )
            return result

        monkeypatch.setattr(native, "_native_mint", mint_with_generation)
    publication, result = native._published(conn, tmp_path)
    campaign_row = CampaignRepository(conn).get(result.campaign_id).id
    _, profile_fields = _professional_v2_profile()
    manifest = json.loads(profile_fields["dataset_snapshot_json"]["value"])
    manifest["period"] = "M15"
    dataset = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    profile_fields["dataset_snapshot_json"]["value"] = dataset
    profile_fields["dataset_sha256"]["value"] = hashlib.sha256(dataset.encode()).hexdigest()
    profiles = ExecutionProfileRepository(conn)
    projection = profiles.bind_once(
        campaign_row, profile=_v2_binding(profile_fields), recorded_at_utc="2020-01-01T00:00:00Z",
    )
    # Persist the same field-level capture authority the native capture writer
    # records, using synthetic observed facts inside this temporary database.
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        [(projection.profile_id, name, json.dumps(field["value"], separators=(",", ":")),
          field["source_kind"], field["source_identity"], field["captured_at"],
          field["verification"]) for name, field in profile_fields.items()],
    )
    conn.commit()
    projection = profiles.project_for_campaign(campaign_row)
    assert projection.provenance_status == "CURRENT"
    request = conn.execute(
        "INSERT INTO research_requests(request_id,campaign_id,original_instruction,"
        "instruction_sha256,normalized_request_json,assumptions_json,ambiguities_json,"
        "provider_metadata_json,execution_mode,stage,created_at_utc,updated_at_utc) "
        "VALUES('service-request',?,'fixture',?,'{}','[]','[]','{}','AUTOMATIC',"
        "'REQUEST_VALIDATED','2020-01-01T00:00:00Z','2020-01-01T00:00:00Z') RETURNING id",
        (campaign_row, "a" * 64),
    ).fetchone()[0]
    MissionRepository(conn).bind_authorization(mission.mission_id, campaign_row, request)
    current = [PostMintValidationContext(result.campaign_id, "EURUSD", "M15",
                                         "2020-01-01", "2020-02-01", 1)]
    clock = [NOW]
    service = PostMintValidationService(publication=publication, context=lambda: current[0],
                                        now_utc=lambda: clock[0])
    yield conn, service, result, current, clock, projection, mission
    conn.close()


def issue(subject, **changes):
    _, service, result, *_ = subject
    terms = dict(version_id=result.version_id, actor="operator", idempotency_key="intent-1",
                 expires_at_utc=NOW + timedelta(minutes=10), total_wall_seconds=120,
                 runtime_seconds=60, capture_bytes=1024)
    terms.update(changes)
    return service.issue_grant(**terms)


@pytest.mark.parametrize('remaining', [-1, 59, 60])
def test_final_resolution_deadline_is_checked_after_native_request_preparation(
    subject, monkeypatch, remaining,
):
    conn, service, result, _, clock, *_ = subject
    grant = issue(subject)
    pins = grant.subject
    native = service.publication.resolve_provenance(
        design_id=result.design_id, campaign_id=result.campaign_id,
        candidate_id=result.candidate_id,
    )
    request = SmokeEvidenceRequest(
        design_id=pins.design_id, campaign_id=pins.campaign_id,
        campaign_row_id=pins.campaign_row_id, strategy_id=native.strategy_id,
        run_identity=uuid4().hex, evidence=SmokeEvidenceClaim(
            subject_source_sha256=pins.instrumented_source_sha256,
            subject_ex5_sha256=pins.ex5_sha256,
            receipt_source_sha256=pins.instrumented_source_sha256,
            receipt_ex5_sha256=pins.ex5_sha256, generation_attempt_id=pins.generation_attempt_id,
            symbol=native.symbol, timeframe=native.timeframe, kernel_version=native.kernel_version,
        ),
    )
    original = service.publication.resolve_provenance
    calls = []
    def delayed(*args, **kwargs):
        resolved = original(*args, **kwargs)
        calls.append(resolved)
        if len(calls) == 2:
            clock[0] = grant.deadline_utc - timedelta(seconds=remaining)
        return resolved
    monkeypatch.setattr(service.publication, 'resolve_provenance', delayed)
    before = conn.serialize()
    if remaining < grant.runtime_seconds:
        with pytest.raises(ValueError, match='expired or insufficient remaining runtime'):
            service.validate_native_request(grant, request)
    else:
        service.validate_native_request(grant, request)
    assert len(calls) == 2
    assert calls[0] == calls[1] == native
    assert conn.serialize() == before


@pytest.mark.parametrize('remaining', [-1, 59, 60])
def test_dispatch_deadline_helper_is_clock_only_and_late_cleanup_remains_allowed(
    subject, monkeypatch, remaining,
):
    conn, service, _, _, clock, *_ = subject
    grant = issue(subject)
    before = conn.serialize()
    clock[0] = grant.deadline_utc - timedelta(seconds=remaining)
    def forbid(*args, **kwargs):
        pytest.fail('final clock guard must not restart expensive preparation')
    monkeypatch.setattr(service, 'resolve_subject', forbid)
    monkeypatch.setattr(service.publication, 'resolve_provenance', forbid)
    if remaining < grant.runtime_seconds:
        with pytest.raises(ValueError, match='expired or insufficient remaining runtime'):
            service.check_dispatch_deadline(grant)
    else:
        service.check_dispatch_deadline(grant)
    service.check_dispatch_deadline(grant, allow_expired=True)
    assert conn.serialize() == before


def test_real_native_resolution_and_independent_creation_preserve_history(subject):
    conn, service, result, current, _, profile, mission = subject
    before = old_history(conn)
    claims = conn.execute("SELECT count(*) FROM strategy_library_native_smoke_receipts").fetchone()
    snapshot = service.resolve_subject(result.version_id)
    provenance = service.publication.resolve_provenance(
        design_id=result.design_id, campaign_id=result.campaign_id,
        candidate_id=result.candidate_id,
    )
    version = service.publication.library.repository.get_version(result.version_id)
    receipt = service.publication.workspace_root / result.design_id / ".rtb-verification" / (
        "compile-receipt.json")
    assert snapshot.version_id == result.version_id
    assert snapshot.provenance_sha256 == provenance.provenance_sha256
    assert snapshot.mission_id == mission.mission_id
    assert snapshot.campaign_row_id == provenance.campaign_row_id
    assert snapshot.campaign_id == result.campaign_id
    assert snapshot.design_id == result.design_id
    assert snapshot.candidate_row_id == provenance.candidate_row_id
    assert snapshot.candidate_id == result.candidate_id
    assert snapshot.profile_id == profile.profile_id
    assert snapshot.profile_sha256 == profile.profile_sha256
    assert (snapshot.from_date, snapshot.to_date, snapshot.smoke_minimum) == (
        current[0].from_date, current[0].to_date, 1)
    assert snapshot.authored_source_sha256 == version.source_sha256
    assert snapshot.instrumented_source_sha256 == provenance.instrumented_source_sha256
    assert snapshot.ex5_sha256 == provenance.ex5_sha256
    assert snapshot.compile_receipt_sha256 == hashlib.sha256(receipt.read_bytes()).hexdigest()
    assert snapshot.kernel_sha256 == version.dependencies_sha256
    assert snapshot.generation_attempt_id == provenance.generation_attempt_id
    grant = issue(subject)
    assert grant.subject == snapshot
    assert grant.deadline_utc == NOW + timedelta(seconds=120)
    assert old_history(conn) == before
    assert len(before["unattended_mission_budget_reservations"]) == 3
    after_claims = conn.execute(
        "SELECT count(*) FROM strategy_library_native_smoke_receipts").fetchone()
    assert after_claims == claims
    assert conn.execute("SELECT count(*) FROM post_mint_validation_reservations").fetchone() == (0,)


def test_replay_preserves_original_grant_even_after_expiry(subject):
    first = issue(subject)
    subject[4][0] += timedelta(days=1)
    assert issue(subject) == first


@pytest.mark.parametrize("change", [
    {"actor": "other"}, {"expires_at_utc": NOW + timedelta(minutes=9)},
    {"total_wall_seconds": 121}, {"runtime_seconds": 59}, {"capture_bytes": 2048},
])
def test_conflicting_intent_does_not_write(subject, change):
    issue(subject)
    before = subject[0].serialize()
    with pytest.raises(ValueError):
        issue(subject, **change)
    assert subject[0].serialize() == before


@pytest.mark.parametrize("change", [
    {"mode": "audit_readonly"}, {"campaign_id": "foreign"}, {"symbol": "GBPUSD"},
    {"period": "H1"}, {"from_date": "2021-06-01", "to_date": "2021-06-02"},
    {"from_date": "2021-05-01", "to_date": "2021-06-01"},
    {"smoke_minimum": True}, {"smoke_minimum": 0}, {"from_date": "invalid"},
])
def test_invalid_live_binding_refuses_without_writes(subject, change):
    conn, _, _, context, *_ = subject
    context[0] = replace(context[0], **change)
    before = conn.serialize()
    with pytest.raises(ValueError):
        issue(subject)
    assert conn.serialize() == before


@pytest.mark.parametrize("window", [("2019-01-01", "2019-02-01"),
                                     ("2022-01-02", "2022-02-01")])
def test_disjoint_evidence_outside_training_is_permitted(subject, window):
    subject[3][0] = replace(subject[3][0], from_date=window[0], to_date=window[1], smoke_minimum=30)
    assert issue(subject).subject.smoke_minimum == 30


@pytest.mark.parametrize("artifact", ["source", "binary", "receipt", "kernel", "retained"])
def test_drift_is_refused_before_grant_write(subject, artifact):
    conn, service, result, *_ = subject
    root = service.publication.workspace_root / result.design_id
    paths = {"source": root / "Experts/lib-pub-01.mq5",
             "binary": root / "Experts/lib-pub-01.ex5",
             "receipt": root / ".rtb-verification/compile-receipt.json",
             "kernel": root / "Include/RTB/StrategyContext.mqh"}
    if artifact == "retained":
        version = service.publication.library.repository.get_version(result.version_id)
        path = service.publication.artifact_root / "sources" / version.source_sha256
    else:
        path = paths[artifact]
    path.write_bytes(b"drift")
    before = conn.serialize()
    with pytest.raises((ValueError, PublicationError, StrategyLibraryArtifactIntegrityError)):
        issue(subject)
    assert conn.serialize() == before


def test_unbound_context_refuses(subject):
    subject[3][0] = None
    with pytest.raises(ValueError):
        issue(subject)
    assert subject[0].execute("SELECT count(*) FROM post_mint_validation_grants").fetchone() == (0,)


@pytest.mark.parametrize("terms", [
    {"actor": ""}, {"actor": None}, {"idempotency_key": "../intent"},
    {"expires_at_utc": NOW}, {"expires_at_utc": NOW.replace(tzinfo=None)},
    {"runtime_seconds": True}, {"runtime_seconds": 3601},
    {"runtime_seconds": float("nan")}, {"total_wall_seconds": float("inf")},
    {"total_wall_seconds": 59}, {"capture_bytes": True}, {"capture_bytes": 134217729},
    {"version_id": "pending-absent"},
])
def test_invalid_terms_refuse_without_effects(subject, terms):
    before = subject[0].serialize()
    with pytest.raises((ValueError, TypeError)):
        issue(subject, **terms)
    assert subject[0].serialize() == before


@pytest.mark.parametrize("forged", ["source_sha256", "path", "model", "mission_id",
                                    "profile_id", "from_date", "verdict"])
def test_request_cannot_supply_subject_authority(subject, forged):
    before = subject[0].serialize()
    with pytest.raises(TypeError):
        issue(subject, **{forged: "forged"})
    assert subject[0].serialize() == before


def test_rebinding_uses_current_provider_not_captured_context(subject):
    first = issue(subject)
    subject[3][0] = replace(subject[3][0], campaign_id="foreign")
    with pytest.raises(ValueError):
        issue(subject)
    subject[3][0] = replace(subject[3][0], campaign_id=first.subject.campaign_id,
                            smoke_minimum=30)
    with pytest.raises(ValueError, match="different authority"):
        issue(subject)
    assert issue(subject, idempotency_key="intent-2").subject.smoke_minimum == 30


def test_missing_profile_refuses_without_effects(subject, monkeypatch):
    from rtb.storage.campaigns import CampaignExecutionProfileProjection

    monkeypatch.setattr(ExecutionProfileRepository, "project_for_campaign", lambda self, key:
                        CampaignExecutionProfileProjection(key, None, None, None,
                                                           "LEGACY", "INCONCLUSIVE"))
    before = subject[0].serialize()
    with pytest.raises(ValueError, match="profile"):
        issue(subject)
    assert subject[0].serialize() == before


def test_native_profile_timeframe_mismatch_refuses(subject, monkeypatch):
    values, _ = _professional_v2_profile()  # This canonical profile pins H1, not M15.
    runtime = ExecutionProfile.from_json(json.dumps(values))
    original = ExecutionProfileRepository.runtime_projection

    def wrong_period(repository, profile_id):
        return replace(original(repository, profile_id), runtime_profile=runtime)

    monkeypatch.setattr(ExecutionProfileRepository, "runtime_projection", wrong_period)
    before = subject[0].serialize()
    with pytest.raises(ValueError, match="period"):
        issue(subject)
    assert subject[0].serialize() == before


@pytest.mark.parametrize("subject", [True], indirect=True)
def test_generation_code_authority_mismatch_refuses(subject, monkeypatch):
    from rtb.storage.generation_attempts import GenerationAttemptRepository

    monkeypatch.setattr(GenerationAttemptRepository, "code_sha256", lambda self, key: "0" * 64)
    before = subject[0].serialize()
    with pytest.raises(PublicationError, match="generation attempt"):
        issue(subject)
    assert subject[0].serialize() == before


@pytest.mark.parametrize("field", ["candidate_id", "design_id", "generation_attempt_id"])
def test_resolved_native_identity_must_match_published_provenance(subject, monkeypatch, field):
    original = subject[1].publication.resolve_provenance

    def foreign(**kwargs):
        value = original(**kwargs)
        replacement = "0" * 64 if field == "generation_attempt_id" else "foreign"
        return replace(value, **{field: replacement})

    monkeypatch.setattr(subject[1].publication, "resolve_provenance", foreign)
    before = subject[0].serialize()
    with pytest.raises(ValueError, match="provenance"):
        issue(subject)
    assert subject[0].serialize() == before


def test_preparation_time_counts_against_original_deadline(subject, monkeypatch):
    service = subject[1]
    original = service.resolve_subject

    def slow(version_id):
        value = original(version_id)
        subject[4][0] += timedelta(seconds=61)
        return value

    monkeypatch.setattr(service, "resolve_subject", slow)
    with pytest.raises(ValueError, match="runtime"):
        issue(subject)
    assert subject[0].execute("SELECT count(*) FROM post_mint_validation_grants").fetchone() == (0,)
