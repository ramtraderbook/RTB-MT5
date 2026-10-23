"""Broker calendar alignment is distinct from UTC availability and lookahead."""
from __future__ import annotations

import dataclasses
import json

import pytest

from rtb.broker_clock import BrokerClock
from rtb.causality import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalityVerdict,
    CausalObservation,
    StrategyCausalityMetadata,
    validate_causality,
    validate_professional_causality,
)
from tests.test_causality import _identity

CLOCK = BrokerClock(
    "dst_schedule", standard_utc_offset_minutes=120,
    daylight_utc_offset_minutes=180, daylight_schedule_timezone="America/New_York",
)


def metadata(opened: str, closed: str, timeframe: str = "H4") -> StrategyCausalityMetadata:
    return StrategyCausalityMetadata(
        20, 100, (CausalObservation("trend", timeframe, opened, closed, closed, closed, 100),),
        broker_clock=CLOCK,
    )


@pytest.mark.parametrize(("opened", "closed", "timeframe"), [
    ("2022-01-02T22:00:00Z", "2022-01-03T02:00:00Z", "H4"),
    ("2022-01-02T22:00:00Z", "2022-01-03T22:00:00Z", "D1"),
    ("2022-07-03T21:00:00Z", "2022-07-04T01:00:00Z", "H4"),
    ("2022-07-03T21:00:00Z", "2022-07-04T21:00:00Z", "D1"),
    # The broker calendar day spans 23 UTC hours across its declared DST transition.
    ("2022-03-12T22:00:00Z", "2022-03-13T21:00:00Z", "D1"),
])
def test_explicit_broker_calendar_accepts_closed_bars(opened, closed, timeframe):
    m = metadata(opened, closed, timeframe)
    identity = _identity(
        window_from_utc="2022-01-01T00:00:00Z", window_to_utc="2023-01-01T00:00:00Z",
    )
    result = validate_professional_causality(
        m, identity=identity, expected_identity=identity,
        manifest=(CausalDependency("trend", timeframe, 20),), semantics_version=4,
    )
    assert result.verdict is CausalityVerdict.PASS
    assert result.issues == ()
    envelope = AuthenticatedCausalityEnvelope(
        identity, (CausalDependency("trend", timeframe, 20),), m, result, schema_version=4,
    )
    assert AuthenticatedCausalityEnvelope.from_json(envelope.canonical_json()) == envelope


@pytest.mark.parametrize(("field", "value", "rule"), [
    ("source_open_utc", "2022-01-02T23:00:00Z", "TIMEFRAME_ALIGNMENT"),
    ("source_close_utc", "2022-01-03T01:00:00Z", "TIMEFRAME_ALIGNMENT"),
    ("available_at_utc", "2022-01-03T01:59:59Z", "TIMEFRAME_ALIGNMENT"),
    ("decision_at_utc", "2022-01-03T01:59:59Z", "LOOKAHEAD"),
])
def test_broker_clock_never_removes_alignment_or_availability_checks(field, value, rule):
    m = metadata("2022-01-02T22:00:00Z", "2022-01-03T02:00:00Z")
    changed = dataclasses.replace(m.observations[0], **{field: value})
    m = dataclasses.replace(m, observations=(changed,))
    result = validate_causality(m)
    assert result.verdict is CausalityVerdict.REJECT
    assert rule in {issue.rule for issue in result.issues}


def test_legacy_metadata_bytes_and_utc_alignment_are_unchanged():
    m = StrategyCausalityMetadata(20, 100, (CausalObservation(
        "trend", "H4", "2022-01-02T22:00:00Z", "2022-01-03T02:00:00Z",
        "2022-01-03T02:00:00Z", "2022-01-03T02:00:00Z", 100,
    ),))
    legacy = {"required_warmup_bars": 20, "available_warmup_bars": 100,
              "observations": [dataclasses.asdict(m.observations[0])]}
    assert m.canonical_json() == json.dumps(legacy, sort_keys=True, separators=(",", ":"))
    assert "broker_clock" not in json.loads(m.canonical_json())
    assert validate_causality(m).verdict is CausalityVerdict.REJECT
    utc = dataclasses.replace(m, observations=(dataclasses.replace(
        m.observations[0], source_open_utc="2022-01-03T00:00:00Z",
        source_close_utc="2022-01-03T04:00:00Z", available_at_utc="2022-01-03T04:00:00Z",
        decision_at_utc="2022-01-03T04:00:00Z",
    ),))
    assert validate_causality(utc).verdict is CausalityVerdict.PASS


def test_v4_requires_clock_and_legacy_envelope_cannot_smuggle_one():
    m = metadata("2022-01-02T22:00:00Z", "2022-01-03T02:00:00Z")
    identity = _identity(
        window_from_utc="2022-01-01T00:00:00Z", window_to_utc="2023-01-01T00:00:00Z",
    )
    result = validate_professional_causality(
        dataclasses.replace(m, broker_clock=None), identity=identity, expected_identity=identity,
        manifest=(CausalDependency("trend", "H4", 20),), semantics_version=4,
    )
    assert result.verdict is not CausalityVerdict.PASS
    assert "BROKER_CLOCK_METADATA_MISSING" in {issue.rule for issue in result.issues}
    with pytest.raises(ValueError, match="broker clock"):
        AuthenticatedCausalityEnvelope(identity, (), m, result, schema_version=3).canonical_json()


@pytest.mark.parametrize("mutation", [
    "foreign-clock", "missing-clock", "legacy-schema", "profile-digest", "effective-clock",
])
def test_attributed_calendar_rejects_clock_authority_drift(mutation):
    from rtb.orchestrator.producers import _causal_diagnostic_bundle
    from rtb.orchestrator.professional import _metadata_from_log
    from rtb.tester.attestation import DependencyObservation
    from tests.test_professional_receipts import _receipt_with_broker_clock

    receipt = _receipt_with_broker_clock(CLOCK)
    receipt.require_decisive()
    reservation = receipt.reservation_identity
    payload = json.loads(_causal_diagnostic_bundle(
        attempt_id="c" * 64, reservation=reservation, receipt=receipt,
        manifest=(("trend", "H4", 20),), observations=(DependencyObservation(
            "trend", "H4", "2022-01-03T00:00:00", "2022-01-03T04:00:00",
            True, "2022-01-03T04:00:00", 100,
        ),),
    ))
    if mutation == "foreign-clock":
        payload["metadata"]["broker_clock"] = {"kind": "iana", "timezone": "UTC"}
    elif mutation == "missing-clock":
        payload["metadata"].pop("broker_clock")
    elif mutation == "legacy-schema":
        payload["schema"] = "rtb.attested-diagnostic/v2"
    elif mutation == "profile-digest":
        receipt = dataclasses.replace(receipt, requested_profile_sha256="f" * 64)
    else:
        receipt = dataclasses.replace(
            receipt, effective=dataclasses.replace(receipt.effective, timezone="UTC"),
        )
    with pytest.raises(ValueError, match="^diagnostic log is not a canonical attributed bundle$"):
        _metadata_from_log(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(),
            attempt_id="c" * 64, reservation=reservation, receipt=receipt,
        )


def test_v4_native_bundle_is_signed_persisted_and_replayed_without_dispatch():
    import hashlib

    from rtb.causality import CausalityEvidenceRepository
    from rtb.orchestrator.producers import _causal_diagnostic_bundle
    from rtb.tester.attestation import DependencyObservation
    from rtb.tester.receipt import EffectiveTesterConfiguration
    from tests.test_professional_evidence import _profile
    from tests.test_professional_receipts import (
        _causal_authority,
        _database,
        _execution,
        _run_diagnostic,
    )

    profile = dataclasses.replace(_profile(), timezone=None, broker_clock=CLOCK)
    authority = dataclasses.replace(
        _causal_authority(), runtime_profile_sha256=profile.canonical_sha256(),
        server_timezone=CLOCK.reference(),
    )
    conn = _database()
    calls = []

    def spawn(attempt_id, reservation):
        calls.append(attempt_id)
        execution = _execution(attempt_id, reservation)
        receipt = dataclasses.replace(
            execution.receipt, requested_profile_json=profile.canonical_json(),
            requested_profile_sha256=profile.canonical_sha256(),
            effective=EffectiveTesterConfiguration.from_profile(profile),
            post_run_evidence=dataclasses.replace(
                execution.receipt.post_run_evidence,
                actual_window_from_utc=reservation.requested_window_from_utc,
                actual_window_to_utc=reservation.requested_window_to_utc,
            ),
        )
        receipt.require_decisive()
        bundle = _causal_diagnostic_bundle(
            attempt_id=attempt_id, reservation=reservation, receipt=receipt,
            manifest=authority.manifest, observations=(DependencyObservation(
                "trend", "H4", "2022-01-03T00:00:00", "2022-01-03T04:00:00",
                True, "2022-01-03T04:00:00", 2,
            ),),
        )
        return dataclasses.replace(execution, receipt=receipt, diagnostic_log=bundle)

    changes = {
        "requested_profile_sha256": profile.canonical_sha256(),
        "requested_window_from_utc": "2022-01-01T00:00:00Z",
        "requested_window_to_utc": "2023-01-01T00:00:00Z",
    }
    saved = _run_diagnostic(conn, spawn, authority=authority, reservation_changes=changes)
    assert saved is not None and saved.verdict == "PASS"
    envelope = AuthenticatedCausalityEnvelope.from_json(saved.evidence_json)
    assert envelope.schema_version == 4
    assert envelope.metadata.broker_clock == CLOCK
    before = hashlib.sha256(conn.serialize()).hexdigest()

    def forbidden(*_args):
        pytest.fail("committed v4 replay dispatched tester")

    replay = _run_diagnostic(conn, forbidden, authority=authority, reservation_changes=changes)
    assert replay == saved and len(calls) == 1
    assert hashlib.sha256(conn.serialize()).hexdigest() == before
    count = conn.execute("SELECT count(*) FROM professional_attempt_causal_evidence").fetchone()
    assert count == (1,)
    assert conn.execute("SELECT count(*) FROM oos_results").fetchone() == (0,)
    assert CausalityEvidenceRepository(conn).get(1) == saved
    conn.close()
