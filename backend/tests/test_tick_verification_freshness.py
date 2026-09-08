"""Synthetic native observer proofs; no terminal, historical authentication, or DB."""

import dataclasses
import json
from datetime import UTC, datetime, timedelta

import pytest

from rtb.tester import attestation
from rtb.tester.receipt import DatasetAttestation, EffectiveRunInputs
from rtb.tester.tick_divergence import build_tick_segment_evidence
from tests.test_tick_attestation import _frame, _tick_at


class MemoryJournal:
    def __init__(self, raw):
        self.raw = raw

    def read_bytes(self):
        return self.raw


def _setup():
    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    ticks = tuple(dataclasses.replace(_tick_at(start), bid=p, ask=p + 0.1) for p in (1.0, 1.5, 2.0))
    source = attestation.canonical_tick_stream(ticks)
    segments = build_tick_segment_evidence(
        ticks, symbol="EURUSD", timeframe="H1", start_utc=start, end_utc=end
    )
    common = {
        "schema": "rtb.tick-segment-frame/v2",
        "attempt_id": "attempt-1",
        "reservation_sha256": "a" * 64,
    }
    segment = segments.segments[0]
    frames = [
        dict(
            common,
            event="START",
            symbol="EURUSD",
            period=16385,
            start_msc=int(start.timestamp() * 1000),
            end_msc=int(end.timestamp() * 1000),
        ),
        dict(
            common,
            event="SEGMENT",
            index=0,
            start_msc=int(start.timestamp() * 1000),
            end_msc=int(end.timestamp() * 1000),
            count=segment.count,
            ordered_digest=segment.ordered_digest,
            multiset_digest=segment.multiset_digest,
            fields=segment.fields,
        ),
        dict(common, event="END", segments=1),
    ]
    journal = MemoryJournal(
        (
            _frame("START", actual={"inputs": {}, "period": 16385})
            + "\n"
            + _frame(
                "END",
                count=source.count,
                digest=source.digest,
                observations=[],
                daily_bid_extrema=[dataclasses.asdict(x) for x in source.daily_bid_extrema],
            )
            + "\n"
            + "\n".join("RTB_TICK_SEGMENT|" + json.dumps(f) for f in frames)
        ).encode()
    )
    calls = []
    state = {"ticks": ticks, "recapture": "match"}

    def reader(symbol, lower, upper, flags, timeframe=None):
        assert (symbol, lower, upper, flags) == (
            "EURUSD",
            start,
            end - timedelta(milliseconds=1),
            -1,
        )
        calls.append(timeframe)
        rows = state["ticks"]
        if len(calls) == 3:
            if state["recapture"] == "failure":
                raise RuntimeError("synthetic diagnostic transport failure")
            if state["recapture"] == "mismatch":
                rows = ticks
        evidence = attestation.canonical_tick_stream(rows)
        if timeframe is not None and not (len(calls) == 3 and state["recapture"] == "missing"):
            evidence = dataclasses.replace(
                evidence,
                segment_evidence_json=build_tick_segment_evidence(
                    rows, symbol=symbol, timeframe=timeframe, start_utc=start, end_utc=end
                ).canonical_json(),
            )
        return evidence

    observer = attestation.IndependentRunObserver(
        journal,
        attestation.IndependentTickEvidenceReader(reader),
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
        expected_inputs=EffectiveRunInputs("H1", "{}", start.isoformat(), end.isoformat()),
    )
    observer.begin()
    return observer, source, state, calls


def test_final_success_keeps_fresh_aggregate_without_duplicate_rich_capture():
    observer, source, state, calls = _setup()
    expected = observer.effective_inputs()
    evidence, observations = observer.verify()
    assert calls == ["H1", None]
    assert expected == observer.expected_inputs
    assert (evidence.count, evidence.digest) == (source.count, source.digest)
    assert evidence.segment_evidence_json is not None
    assert observations == ()


@pytest.mark.parametrize("field", attestation.CANONICAL_TICK_FIELDS)
def test_final_after_post_mutation_is_frozen_and_localized(field):
    observer, source, state, calls = _setup()
    observer.effective_inputs()
    dataset = DatasetAttestation(source.digest, source.digest, source.digest, source.digest)
    assert dataset.conclusive
    rows = list(state["ticks"])
    changes = {
        field: getattr(rows[1], field) + (1 if field in {"time", "time_msc", "volume"} else 0.01)
    }
    if field == "time":
        changes["time_msc"] = rows[1].time_msc + 1000
    rows[1] = dataclasses.replace(rows[1], **changes)
    state["ticks"] = tuple(rows)
    final = attestation.canonical_tick_stream(rows)
    with pytest.raises(attestation.ValidMarketDivergence) as raised:
        observer.verify()
    assert calls == ["H1", None, "H1"]
    assert raised.value.evidence.independent.digest == final.digest
    assert raised.value.evidence.localization["status"] == "localized"
    assert raised.value.evidence.localization["segments"][0]["differing_fields"] == (
        ["time", "time_msc"] if field == "time" else [field]
    )


@pytest.mark.parametrize(
    "recapture,reason",
    [
        ("failure", "rich_recapture_failed:RuntimeError"),
        ("mismatch", "rich_recapture_identity_mismatch"),
        ("missing", "rich_recapture_segments_unavailable"),
    ],
)
def test_failed_rich_recapture_never_replaces_final_sample_or_emits_localization(recapture, reason):
    observer, source, state, calls = _setup()
    observer.effective_inputs()
    state["ticks"] = tuple(dataclasses.replace(t, last=3.0) for t in state["ticks"])
    state["recapture"] = recapture
    frozen = attestation.canonical_tick_stream(state["ticks"])
    with pytest.raises(attestation.ValidMarketDivergence) as raised:
        observer.verify()
    evidence = raised.value.evidence
    assert calls == ["H1", None, "H1"]
    assert evidence.independent.digest == frozen.digest != source.digest
    assert evidence.independent.segment_evidence_json is None
    assert evidence.source.segment_evidence_json is None
    assert evidence.localization == {"status": "unavailable", "reason": reason, "segments": []}


@pytest.mark.parametrize("field", [f.name for f in dataclasses.fields(EffectiveRunInputs)])
def test_final_scope_rejects_changed_effective_inputs(field):
    observer, _, _, calls = _setup()
    observer.effective_inputs()
    observer.expected_inputs = dataclasses.replace(
        observer.expected_inputs,
        **{
            field: {
                "period": "M15",
                "parameters_json": '{"changed":1}',
                "window_from_utc": "2025-01-01T01:00:00+00:00",
                "window_to_utc": "2025-01-02T01:00:00+00:00",
            }[field]
        },
    )
    with pytest.raises(attestation.TickAttestationError, match="verification scope changed"):
        observer.verify()
    assert calls == ["H1"]


@pytest.mark.parametrize("field", ["attempt_id", "reservation_sha256", "journal"])
def test_final_scope_rejects_changed_identity_or_journal(field):
    observer, _, _, calls = _setup()
    observer.effective_inputs()
    if field == "journal":
        observer.journal_path.raw += b"\nchanged journal"
    else:
        setattr(observer, field, "changed")
    with pytest.raises(attestation.TickAttestationError, match="verification scope changed"):
        observer.verify()
    assert calls == ["H1"]


def test_begin_discards_prior_attempt_proof():
    observer, _, _, calls = _setup()
    observer.effective_inputs()
    observer.begin()
    observer.effective_inputs()
    assert calls == ["H1", "H1"]


@pytest.mark.parametrize("recapture", ["match", "failure", "mismatch"])
def test_count_drift_retains_primary_refusal_with_bounded_diagnostics(recapture):
    observer, _, state, calls = _setup()
    observer.effective_inputs()
    state["ticks"] = (*state["ticks"], state["ticks"][-1])
    state["recapture"] = recapture
    with pytest.raises(
        attestation.TickAttestationError, match="owned_count=3, independent_count=4"
    ) as raised:
        observer.verify()
    assert not isinstance(raised.value, attestation.ValidMarketDivergence)
    assert calls == ["H1", None, "H1"]
    if recapture != "match":
        assert "localization=unavailable reason=rich_recapture_" in str(raised.value)


def test_journal_mutation_during_final_capture_rejects_without_reusing_proof():
    observer, _, _, calls = _setup()
    observer.effective_inputs()
    # Keep the existing boundary identity; change behavior inside its closure instead.
    original_journal = observer.journal_path.read_bytes
    reads = []

    def read_bytes():
        reads.append(1)
        if len(calls) == 2:
            observer.journal_path.raw += b"\nchanged during final capture"
        return original_journal()

    observer.journal_path.read_bytes = read_bytes
    with pytest.raises(attestation.TickAttestationError, match="verification scope changed"):
        observer.verify()
    assert calls == ["H1", None]


@pytest.mark.parametrize("mutation", [None, "after_post_ticks", "post_dataset"])
def test_native_diagnostic_lifecycle_preserves_all_samples_and_final_barrier(tmp_path, mutation):
    from datetime import date

    from rtb.tester.backtest import execute_attested_diagnostic_backtest
    from rtb.tester.receipt import EffectiveTesterConfiguration, InconclusiveTesterReceiptError
    from rtb.tester.tickdata import TickDatasetSnapshot
    from tests.test_tester_backtest import TestClosedBarEarlyMarketDivergence

    observer, source, state, calls = _setup()
    report, ex5 = tmp_path / "report.htm", tmp_path / "candidate.ex5"
    report.write_text("synthetic report", encoding="utf-8")
    ex5.write_bytes(b"compiled")
    profile = TestClosedBarEarlyMarketDivergence._profile()
    reservation = dataclasses.replace(
        TestClosedBarEarlyMarketDivergence._reservation(ex5),
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-01-02T00:00:00Z",
    )
    observer.expected_inputs = dataclasses.replace(
        observer.expected_inputs,
        window_from_utc=reservation.requested_window_from_utc,
        window_to_utc=reservation.requested_window_to_utc,
    )
    observer.reservation_sha256 = reservation.canonical_sha256()
    observer.journal_path.raw = observer.journal_path.raw.replace(
        ("a" * 64).encode(), observer.reservation_sha256.encode()
    ).replace(
        b'"actual":{"inputs":{},"period":16385}',
        b'"actual":{"inputs":{},"period":16385,"symbol":"EURUSD",'
        b'"terminal_build":6000,"account_margin_mode":2,"sessions":[[1,0,86400]]}',
    )
    observer.expected_configuration = EffectiveTesterConfiguration.from_profile(profile)
    stages = []

    def dataset_probe(stage):
        stages.append(stage)
        if stage == "post" and mutation == "after_post_ticks":
            state["ticks"] = tuple(dataclasses.replace(t, last=3.0) for t in state["ticks"])
        if stage == "post" and mutation == "post_dataset":
            return attestation.TickStreamEvidence(None, 3, "f" * 64)
        return TickDatasetSnapshot(1, "eurusd", ())

    def execute():
        return execute_attested_diagnostic_backtest(
            object(),
            ex5,
            profile=profile,
            period="H1",
            from_date=date(2025, 1, 1),
            to_date=date(2025, 1, 2),
            dataset_probe=dataset_probe,
            reservation_identity=reservation,
            tester_runner=lambda *_a, **_k: report,
            attestation_attempt_id="attempt-1",
            log_probe=observer.journal_path.read_bytes,
            independent_observer=observer,
            evaluation_mode="closed_bar",
        )

    if mutation == "post_dataset":
        with pytest.raises(InconclusiveTesterReceiptError):
            execute()
    else:
        result = execute()
        assert result.receipt.reservation_identity == reservation
        assert result.receipt.post_run_evidence.reservation_sha256 == reservation.canonical_sha256()
        assert result.receipt.dataset.conclusive
        if mutation == "after_post_ticks":
            assert result.market_divergence.localization["status"] == "localized"
            assert result.market_divergence.localization["segments"][0]["differing_fields"] == [
                "last"
            ]
        else:
            assert result.market_divergence is None
            assert result.receipt.post_run_evidence.delivered_stream_sha256 == source.digest
    assert stages == ["pre", "consumed", "post"]
    assert calls == (["H1", None, "H1"] if mutation == "after_post_ticks" else ["H1", None])


def test_legacy_observer_without_rich_timeframe_never_recaptures_final_aggregate():
    observer, _, state, calls = _setup()
    inputs = dataclasses.asdict(observer.expected_inputs)
    observer.expected_inputs = None
    first, rest = observer.journal_path.raw.split(b"\n", 1)
    payload = json.loads(first.removeprefix(b"RTB_ATTEST|"))
    payload["run_inputs"] = inputs
    observer.journal_path.raw = b"RTB_ATTEST|" + json.dumps(payload).encode() + b"\n" + rest
    observer.verify()
    state["ticks"] = tuple(dataclasses.replace(t, last=3.0) for t in state["ticks"])
    with pytest.raises(attestation.ValidMarketDivergence):
        observer.verify()
    assert calls == [None, None]
