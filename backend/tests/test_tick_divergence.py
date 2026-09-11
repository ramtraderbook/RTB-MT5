import hashlib
import json
import math
import sqlite3
from collections import UserDict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rtb.orchestrator.models import OperatorDecisionRequiredError
from rtb.storage.divergence_decisions import (
    DIVERGENCE_CANONICAL_BUDGET_BYTES,
    DIVERGENCE_MAX_COLLECTION_ITEMS,
    DIVERGENCE_MAX_NODES,
    DivergenceDecisionRepository,
    canonical_divergence_material,
)
from rtb.storage.evidence import HmacEvidenceAuthority, ProfessionalAttemptRepository
from rtb.tester.attestation import TickRecord
from rtb.tester.tick_divergence import (
    DailyReachability,
    ExposureOperation,
    TickSegmentError,
    _CommutativeDigest,
    analyze_exposure,
    build_tick_segment_evidence,
    calculate_divergence_weights,
    compare_tick_segment_evidence,
    parse_tick_segment_evidence_json,
)
from tests.test_professional_receipts import _database, _execution, _run_diagnostic


def _divergence_material(*, exposed: bool = True) -> dict[str, object]:
    return {
        "source_evidence": {
            "baseline": {"digest": "a" * 64, "count": 12},
            "independent": {"digest": "b" * 64, "count": 12},
        },
        "divergence": {"classification": "FIELD_VALUE", "net_profit_upper_bound": 1.25},
        "exposure": [{"no_exposure": not exposed, "potentially_exposed_ids": ["order-1"]}],
    }


def _divergence_repository() -> tuple[
    sqlite3.Connection, DivergenceDecisionRepository, dict[str, object]
]:
    conn = _database()
    material = _divergence_material()

    def spawn(attempt_id, reservation):
        return replace(_execution(attempt_id, reservation), divergence=material)

    with pytest.raises(OperatorDecisionRequiredError):
        _run_diagnostic(conn, spawn)
    authority = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    return conn, DivergenceDecisionRepository(conn, authority), material


def _bind_attempt_material(conn: sqlite3.Connection, material: dict[str, object]) -> None:
    attempt_id = conn.execute(
        "SELECT attempt_id FROM professional_stage_attempts ORDER BY ordinal LIMIT 1"
    ).fetchone()[0]
    outcome = json.loads(conn.execute(
        "SELECT outcome_json FROM professional_stage_attempts WHERE attempt_id=?", (attempt_id,)
    ).fetchone()[0])
    outcome["market_divergence"] = material
    conn.execute(
        "UPDATE professional_stage_attempts SET outcome_json=? WHERE attempt_id=?",
        (json.dumps(outcome, sort_keys=True, separators=(",", ":")), attempt_id),
    )


def _record_incident(repository: DivergenceDecisionRepository, material: dict[str, object]):
    attempt = repository._conn.execute(
        "SELECT attempt_id,candidate_id,stage,ordinal FROM professional_stage_attempts "
        "ORDER BY ordinal LIMIT 1"
    ).fetchone()
    return repository.record_incident(
        candidate_id=attempt[1], attempt_id=attempt[0], stage=attempt[2], ordinal=attempt[3],
        source_evidence=material["source_evidence"], divergence=material["divergence"],
        exposure=material["exposure"], recorded_at_utc="2026-08-27T00:00:00Z",
    )


def _nested_payload(depth: int) -> dict[str, object]:
    payload: object = "leaf"
    for _ in range(depth):
        payload = {"nested": payload}
    assert isinstance(payload, dict)
    return payload


def _material_at_total_budget(delta: int) -> dict[str, object]:
    material = {
        "source_evidence": {"padding": ""},
        "divergence": {"classification": "FIELD_VALUE"},
        "exposure": [{"no_exposure": True}],
    }
    compact = json.dumps(material, sort_keys=True, separators=(",", ":"))
    material["source_evidence"]["padding"] = "x" * (
        DIVERGENCE_CANONICAL_BUDGET_BYTES - len(compact.encode("utf-8")) + delta
    )
    return material


def test_divergence_payload_accepts_exact_total_canonical_budget() -> None:
    material = _material_at_total_budget(0)
    assert len(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ) == DIVERGENCE_CANONICAL_BUDGET_BYTES
    assert canonical_divergence_material(material) == material


def test_divergence_payload_rejects_one_byte_over_total_canonical_budget() -> None:
    with pytest.raises(ValueError, match="total canonical byte budget"):
        canonical_divergence_material(_material_at_total_budget(1))


def test_divergence_normalization_aborts_before_over_byte_tail_is_consumed() -> None:
    class TailList(list[object]):
        consumed = 0

        def __iter__(self):
            for item in super().__iter__():
                self.consumed += 1
                yield item

    tail = TailList(["x" * DIVERGENCE_CANONICAL_BUDGET_BYTES, "must-not-be-read"])
    material = _divergence_material()
    material["exposure"] = tail

    with pytest.raises(ValueError, match="total canonical byte budget"):
        canonical_divergence_material(material)
    assert tail.consumed == 1


@pytest.mark.parametrize(("count", "accepted"), [
    (DIVERGENCE_MAX_COLLECTION_ITEMS, True),
    (DIVERGENCE_MAX_COLLECTION_ITEMS + 1, False),
])
def test_divergence_collection_limit_is_exact(count: int, accepted: bool) -> None:
    exposure = [{"no_exposure": True}] * count
    material = _divergence_material()
    material["exposure"] = exposure
    if accepted:
        assert canonical_divergence_material(material)["exposure"] == exposure
    else:
        with pytest.raises(ValueError, match="collection exceeds"):
            canonical_divergence_material(material)


@pytest.mark.parametrize(("count", "accepted"), [
    (DIVERGENCE_MAX_NODES - 12, True),
    (DIVERGENCE_MAX_NODES - 11, False),
])
def test_divergence_node_limit_is_exact(count: int, accepted: bool) -> None:
    groups = [list(range(start, min(start + 16_384, count))) for start in range(0, count, 16_384)]
    material = {
        "source_evidence": {"items": {str(index): group for index, group in enumerate(groups)}},
        "divergence": {"classification": "FIELD_VALUE"},
        "exposure": [{"no_exposure": True}],
    }
    if accepted:
        assert canonical_divergence_material(material)["source_evidence"]["items"] == {
            str(index): group for index, group in enumerate(groups)
        }
    else:
        with pytest.raises(ValueError, match="node count exceeds"):
            canonical_divergence_material(material)


def test_divergence_storage_source_has_no_tester_dependency_or_deferred_import() -> None:
    path = Path(__file__).parents[1] / "src" / "rtb" / "storage" / "divergence_decisions.py"
    source = path.read_text(encoding="utf-8")
    assert "rtb.tester" not in source
    assert "__import__" not in source
    assert "import_module" not in source


@pytest.mark.parametrize(("depth", "accepted"), [(11, True), (12, False)])
def test_divergence_nesting_limit_is_exact(depth: int, accepted: bool) -> None:
    material = _divergence_material()
    material["divergence"] = _nested_payload(depth)
    if accepted:
        assert canonical_divergence_material(material)["divergence"] == _nested_payload(depth)
    else:
        with pytest.raises(ValueError, match="nesting exceeds"):
            canonical_divergence_material(material)


def test_divergence_payload_rejects_excessive_nesting_before_persistence() -> None:
    conn, repository, material = _divergence_repository()
    try:
        before = conn.execute("SELECT COUNT(*) FROM divergence_incidents").fetchone()[0]
        material["divergence"] = _nested_payload(12)
        with pytest.raises(ValueError, match="nesting exceeds"):
            _record_incident(repository, material)
        assert conn.execute("SELECT COUNT(*) FROM divergence_incidents").fetchone()[0] == before
    finally:
        conn.close()


@pytest.mark.parametrize("payload", [
    {"nested": ("tuple",)},
    {"nested": UserDict({"mapping": "not-a-dict"})},
    {"price": math.nan},
    {"price": math.inf},
    {"price": -math.inf},
])
def test_divergence_payload_rejects_noncanonical_values_before_persistence(payload: object) -> None:
    conn, repository, material = _divergence_repository()
    try:
        before = conn.execute("SELECT COUNT(*) FROM divergence_incidents").fetchone()[0]
        material["divergence"] = payload
        with pytest.raises(ValueError, match="canonical JSON|unsupported JSON"):
            _record_incident(repository, material)
        assert conn.execute("SELECT COUNT(*) FROM divergence_incidents").fetchone()[0] == before
    finally:
        conn.close()


@pytest.mark.parametrize(("column", "value"), [
    ("source_evidence_json", '{"altered":true}'),
    ("divergence_json", '{"altered":true}'),
    ("exposure_json", '[{"no_exposure":true}]'),
    ("stage", "final-oos"),
    ("ordinal", 2),
    ("payload_sha256", "0" * 64),
])
def test_incident_replay_rejects_tampering_against_authenticated_attempt_material(
    column: str, value: object,
) -> None:
    conn, repository, material = _divergence_repository()
    try:
        _record_incident(repository, material)
        conn.execute("DROP TRIGGER divergence_incidents_no_update")
        conn.execute(f"UPDATE divergence_incidents SET {column}=?", (value,))
        with pytest.raises(ValueError, match="authenticated.*material"):
            repository.record_decision(
                incident_id=1, decision="continue", actor="operator", justification="reviewed",
                request_identity="request-001", recorded_at_utc="2026-08-27T00:01:00Z",
            )
    finally:
        conn.close()


def _real_incident(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = _database()
    material = _divergence_material()

    def spawn(attempt_id, reservation):
        return replace(_execution(attempt_id, reservation), divergence=material)

    with pytest.raises(OperatorDecisionRequiredError):
        _run_diagnostic(conn, spawn)
    attempt = ProfessionalAttemptRepository(conn).ledger(
        candidate_id=1, stage="causality"
    ).attempts[0]
    incident = DivergenceDecisionRepository(conn).get_incident(attempt.attempt_id)
    assert incident is not None
    return conn, attempt, incident, material


def _incident_payload_sha256(incident, material: dict[str, object]) -> str:
    payload = {
        "attempt_id": incident.professional_attempt_id,
        "candidate_id": incident.candidate_id,
        "divergence": material["divergence"],
        "exposure": material["exposure"],
        "source_evidence": material["source_evidence"],
        "stage": incident.stage,
        "ordinal": incident.ordinal,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def test_real_incident_projection_rejects_material_not_in_signed_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn, _, incident, material = _real_incident(monkeypatch)
    altered = {**material, "source_evidence": {"source": "rewritten"}}
    conn.execute("DROP TRIGGER divergence_incidents_no_update")
    conn.execute(
        "UPDATE divergence_incidents SET source_evidence_json=?,payload_sha256=? WHERE id=?",
        (
            json.dumps(altered["source_evidence"], sort_keys=True, separators=(",", ":")),
            _incident_payload_sha256(incident, altered),
            incident.id,
        ),
    )

    with pytest.raises(ValueError, match="cannot be safely projected"):
        DivergenceDecisionRepository(conn).list_for_candidate(incident.candidate_id)


def test_real_decision_rejects_consistent_marker_and_incident_rewrite_with_invalid_hmac(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn, attempt, incident, material = _real_incident(monkeypatch)
    altered = {**material, "source_evidence": {"source": "rewritten"}}
    outcome = json.loads(attempt.outcome_json or "")
    outcome["market_divergence"] = altered
    conn.execute("DROP TRIGGER professional_stage_attempts_commit_once")
    conn.execute("DROP TRIGGER divergence_incidents_no_update")
    conn.execute(
        "UPDATE professional_stage_attempts SET outcome_json=? WHERE attempt_id=?",
        (
            json.dumps(outcome, sort_keys=True, separators=(",", ":")),
            attempt.attempt_id,
        ),
    )
    conn.execute(
        "UPDATE divergence_incidents SET source_evidence_json=?,payload_sha256=? WHERE id=?",
        (
            json.dumps(altered["source_evidence"], sort_keys=True, separators=(",", ":")),
            _incident_payload_sha256(incident, altered),
            incident.id,
        ),
    )

    with pytest.raises(ValueError, match="authenticated attempt material"):
        DivergenceDecisionRepository(conn).record_decision(
            incident_id=incident.id,
            decision="continue",
            actor="operator",
            justification="reviewed",
            request_identity="request-rewritten",
            recorded_at_utc="2026-08-14T00:00:05Z",
        )


def test_exact_incident_and_continue_decision_replays_are_idempotent() -> None:
    conn, repository, material = _divergence_repository()
    try:
        incident = _record_incident(repository, material)
        assert _record_incident(repository, material) == incident
        decision = repository.record_decision(
            incident_id=incident.id,
            decision="continue",
            actor="operator",
            justification="reviewed",
            request_identity="request-001",
            recorded_at_utc="2026-08-27T00:01:00Z",
        )
        assert repository.record_decision(
            incident_id=incident.id,
            decision="continue",
            actor="operator",
            justification="reviewed",
            request_identity="request-001",
            recorded_at_utc="2026-08-27T00:01:00Z",
        ) == decision
        assert conn.execute("SELECT COUNT(*) FROM divergence_incidents").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM divergence_decisions").fetchone()[0] == 1
    finally:
        conn.close()


@pytest.mark.parametrize(("column", "value"), [
    ("decision", "reject"),
    ("actor", "other-operator"),
    ("request_identity", "request-002"),
    ("decision_sha256", "0" * 64),
])
def test_decision_tampering_is_rejected_before_status_or_continue_is_trusted(
    column: str, value: str,
) -> None:
    conn, repository, material = _divergence_repository()
    try:
        incident = _record_incident(repository, material)
        repository.record_decision(
            incident_id=incident.id,
            decision="continue",
            actor="operator",
            justification="reviewed",
            request_identity="request-001",
            recorded_at_utc="2026-08-27T00:01:00Z",
        )
        conn.execute("DROP TRIGGER divergence_decisions_no_update")
        conn.execute(f"UPDATE divergence_decisions SET {column}=?", (value,))
        with pytest.raises(ValueError, match="decision cannot be safely projected"):
            repository.get_incident_by_id(incident.id)
        with pytest.raises(ValueError, match="decision cannot be safely projected"):
            repository.decision_for(incident.id)
    finally:
        conn.close()

_START = datetime(2024, 2, 28, 23, 59, 59, 123000, tzinfo=UTC)
_END = datetime(2024, 3, 1, 0, 0, 0, 456000, tzinfo=UTC)


def _tick(value: datetime, *, bid=1.0, ask=1.1) -> TickRecord:
    msc = int(value.timestamp() * 1000)
    return TickRecord(msc // 1000, msc, bid, ask, 0.0, 0, 0.0, 2)


def _build(rows, *, symbol="EURUSD", start=_START, end=_END, maximum=8):
    return build_tick_segment_evidence(rows, symbol=symbol, timeframe="H1", start_utc=start, end_utc=end, max_segments=maximum)  # noqa: E501


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_calendar_segments_preserve_partial_millisecond_bounds_and_privacy(symbol):
    start = datetime(2024, 1, 1, 12, 0, 0, 123000, tzinfo=UTC)
    end = datetime(2024, 1, 3, 6, 0, 0, 456000, tzinfo=UTC)
    evidence = _build(  # noqa: E501
        (_tick(start, bid=12345.6789), _tick(end - timedelta(milliseconds=1))), symbol=symbol, start=start, end=end)  # noqa: E501
    bounds = [(item.start_utc, item.end_utc) for item in evidence.segments]
    assert len(bounds) == 3 and bounds[0][0] == "2024-01-01T12:00:00.123000Z"
    assert bounds[-1][1] == "2024-01-03T06:00:00.456000Z"
    assert evidence.symbol == symbol and "12345.6789" not in evidence.canonical_json()


def test_comparison_distinguishes_order_field_multiplicity_and_substitution():
    first, second = _tick(_START), _tick(_START + timedelta(milliseconds=1), ask=1.2)
    baseline = _build((first, second))
    assert compare_tick_segment_evidence(baseline, baseline).classification == "MATCH"
    assert compare_tick_segment_evidence(baseline, _build((second, first))).classification == "REORDER"  # noqa: E501
    changed = compare_tick_segment_evidence(baseline, _build((first, replace(second, bid=9.0))))
    assert changed.classification == "FIELD_VALUE" and changed.segments[0].differing_fields == ("bid",)  # noqa: E501
    correlated = _build((replace(first, ask=second.ask), replace(second, ask=first.ask)))
    assert compare_tick_segment_evidence(baseline, correlated).classification == "SUBSTITUTION"
    assert compare_tick_segment_evidence(baseline, _build((first,))).classification == "SUBSTITUTION"  # noqa: E501
    assert baseline.segments[0].multiset_digest != _build((first, first)).segments[0].multiset_digest  # noqa: E501


def test_scope_and_external_evidence_fail_closed_before_match():
    with pytest.raises(TickSegmentError, match="outside"):
        _build((_tick(_END),))
    with pytest.raises(TickSegmentError, match="segment bound"):
        _build((), maximum=1)
    value = _build((_tick(_START),))
    segment = value.segments[0]
    malformed = [
        replace(value, schema="arbitrary"),
        replace(value, start_utc="2024-02-28T23:59:59.123+00:00"),
        replace(value, segments=(replace(segment, ordered_digest="A" * 64), *value.segments[1:])),
        replace(value, segments=(replace(segment, count=1 << 64), *value.segments[1:])),
        replace(value, segments=tuple(reversed(value.segments))),
    ]
    fields = {**segment.fields, "time": (segment.count + 1, segment.fields["time"][1])}
    malformed.append(replace(value, segments=(replace(segment, fields=fields), *value.segments[1:])))  # noqa: E501
    for item in malformed:
        with pytest.raises(TickSegmentError):
            compare_tick_segment_evidence(item, item)
    segment = replace(value.segments[0], multiset_digest="0" * 64)
    with pytest.raises(TickSegmentError, match="contradictory"):
        compare_tick_segment_evidence(value, replace(value, segments=(segment, *value.segments[1:])))  # noqa: E501
    accumulator = _CommutativeDigest(b"test")
    accumulator.count = (1 << 64) - 1
    with pytest.raises(TickSegmentError, match="uint64"):
        accumulator.update(b"bounded")


def test_segment_consumer_rejects_legacy_v1_schema():
    evidence = _build((_tick(_START),))
    legacy = replace(evidence, schema="rtb.tick-segment-evidence/v1")
    with pytest.raises(TickSegmentError):
        parse_tick_segment_evidence_json(legacy.canonical_json())


def test_exposure_is_an_upper_bound_and_weights_use_absolute_gross_loss():
    day = "2023-11-06"
    reachable = DailyReachability(
        day, 184.643, 185.961, 184.65, 185.97, 184.65, 185.97, 184.66, 185.98,
    )
    safe = ExposureOperation("safe", _START, _END, (181.331, 186.055))
    unknown = ExposureOperation("unknown", _START, _END, (), evidence_complete=False)
    exposed = ExposureOperation("exposed", _START, _END, (185.0,))
    analysis = analyze_exposure(day, reachable, (safe, unknown, exposed))
    assert analysis.no_exposure is False
    assert analysis.potentially_exposed_ids == ("unknown", "exposed")
    weights = calculate_divergence_weights(
        total_net_profit=10.0, total_gross_profit=8.0, total_gross_loss=-4.0,
        overlapping_profits=(3.0, -2.0),
    )
    assert weights.net_profit_fraction == 0.1
    assert weights.gross_profit_fraction == 3 / 8
    assert weights.gross_loss_fraction == 0.5
    assert calculate_divergence_weights(0.0, 0.0, 0.0, ()).net_profit_fraction is None


@pytest.mark.parametrize(("width", "values", "expected_calls"), (
    (8, [0, 0, 1, 1, 1, (1 << 64) - 1], 3),
    (8, [0, 1, 2, 3], 4),
    (8, [], 0),
    (57, [1, 1, 1, 1], 4),
))
def test_fixed_width_hashes_each_unique_field_once_but_preserves_record_work(
    monkeypatch, width, values, expected_calls,
):
    import hashlib

    raw = b"".join(value.to_bytes(width, "big") for value in values)
    expected = _CommutativeDigest(b"exact-field-domain")
    for offset in range(0, len(raw), width):
        expected.update(raw[offset:offset + width])
    calls = []
    original = hashlib.sha256
    def counted(value):
        calls.append(value)
        return original(value)
    monkeypatch.setattr(hashlib, "sha256", counted)
    actual = _CommutativeDigest(b"exact-field-domain")
    actual.update_fixed_width(raw, width)
    assert len(calls) == expected_calls
    assert (actual.count, actual.total) == (expected.count, expected.total)
    assert actual.finish() == expected.finish()


@pytest.mark.parametrize("partition", (1, 3, 99))
@pytest.mark.parametrize("reverse", (False, True))
def test_fixed_width_grouping_preserves_all_bits_multiplicity_and_partitions(partition, reverse):
    # +0, -0, subnormal, uint64 max, and distinct patterns with trailing zero bytes.
    patterns = [0, 1 << 63, 1, (1 << 64) - 1, 0x0100, 0x010000, 0, 1 << 63, 1]
    rows = [bits.to_bytes(8, "big") for bits in patterns]
    if reverse:
        rows.reverse()
    expected = _CommutativeDigest(b"bits")
    actual = _CommutativeDigest(b"bits")
    for row in rows:
        expected.update(row)
    for index in range(0, len(rows), partition):
        actual.update_fixed_width(b"".join(rows[index:index + partition]), 8)
    assert actual.count == len(rows)
    assert actual.finish() == expected.finish()


@pytest.mark.parametrize(("width", "raw", "count"), (
    (0, b"", 0), (True, b"x", 0), (-1, b"x", 0), (8, b"short", 0),
    (8, bytes(8), (1 << 64) - 1),
))
def test_fixed_width_rejects_invalid_input_before_state_mutation(width, raw, count):
    accumulator = _CommutativeDigest(b"invalid")
    accumulator.count, accumulator.total = count, 17
    with pytest.raises(TickSegmentError):
        accumulator.update_fixed_width(raw, width)
    assert (accumulator.count, accumulator.total) == (count, 17)


def test_fixed_width_without_numpy_keeps_scalar_identity(monkeypatch):
    import builtins

    original = builtins.__import__
    def without_numpy(name, *args, **kwargs):
        if name == "numpy":
            raise ImportError("optional NumPy unavailable")
        return original(name, *args, **kwargs)
    expected = _CommutativeDigest(b"fallback")
    for _index in range(3):
        expected.update(bytes(8))
    monkeypatch.setattr(builtins, "__import__", without_numpy)
    actual = _CommutativeDigest(b"fallback")
    actual.update_fixed_width(bytes(24), 8)
    assert actual.finish() == expected.finish()



def test_fixed_width_grouping_has_bounded_batch_local_work(monkeypatch):
    import hashlib

    original = hashlib.sha256
    calls = []
    def counted(value):
        calls.append(value)
        return original(value)
    monkeypatch.setattr(hashlib, "sha256", counted)
    accumulator = _CommutativeDigest(b"bounded")
    accumulator.update_fixed_width(bytes(500_001 * 8), 8)
    assert len(calls) == 2  # One distinct bit pattern in each bounded block.
    assert accumulator.count == 500_001
    single = int.from_bytes(original(b"bounded\0" + bytes(8)).digest())
    assert accumulator.total == single * 500_001 % (1 << 256)
