from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import sqlite3
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace

import pytest

from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionFailureCode,
    OOSPromotionPolicy,
    OOSSignificanceEvidence,
    evaluate_oos_promotion,
    validate_trial_search,
)
from rtb.reporting.significance import SignificanceVerdict, assess_net_results
from rtb.storage.db import connect, transaction
from rtb.storage.evidence import (
    OptimizationTrialRepository,
    OptimizationTrialWrite,
    ProfessionalAttemptRepository,
    ProfessionalEvidenceException,
    ProfessionalEvidenceFailureCode,
    ProfessionalEvidenceValidationCheck,
    ProfessionalEvidenceValidationError,
    ProfessionalEvidenceValidationResult,
    is_recoverable_attestation_failure,
)
from rtb.storage.schema import apply_migrations
from rtb.tester import backtest as tester_backtest
from rtb.tester.attestation import TickStreamEvidence
from rtb.tester.errors import BacktestError
from rtb.tester.profile import TesterExecutionProfile as ExecutionProfile
from rtb.tester.receipt import (
    DatasetAttestation,
    EffectiveRunInputs,
    EffectiveTesterConfiguration,
    InconclusiveTesterReceiptError,
    PostRunEvidence,
    ReservationIdentity,
)
from rtb.tester.receipt import (
    TesterExecutionReceipt as ExecutionReceipt,
)
from rtb.tester.tickdata import TickDatasetSnapshot


@pytest.fixture(autouse=True)
def _professional_evidence_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep authority state local to each test instead of mutating it at import."""
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ("TickAttestationError('ordered digest mismatch')", True),
        ("ValidMarketDivergence('validated market tick divergence')", True),
        ("ValidMarketDivergence('altered market tick divergence')", False),
        ("ValidMarketDivergenceError('validated market tick divergence')", False),
        (None, False),
    ],
)
def test_recoverable_attestation_failure_is_exact(failure: object, expected: bool) -> None:
    assert is_recoverable_attestation_failure(failure) is expected


def _attestation_frame(event: str, *, reservation_sha256: str = "a" * 64) -> str:
    """Legacy logical-v2 frame used only by compatibility fixtures."""
    return "RTB_ATTEST|" + json.dumps(
        {
            "actual": {"model": 4, "slippage": 5.0},
            "attempt_id": "professional-attempt-1",
            "domain": "rtb.tester.attestation",
            "event": event,
            "reservation_sha256": reservation_sha256,
            "schema_version": 2,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _transport_v3_frames(reservation_sha256: str) -> tuple[tuple[str, ...], tuple[str, str]]:
    """Return raw v3 transport frames and their admissible logical-v2 pair."""
    start = _attestation_frame("START", reservation_sha256=reservation_sha256)
    extrema = (
        ("2026-01-01", 1.0, 2.0, 1.25, 2.25),
        ("2026-01-02", 0.5, 3.0, 0.75, 3.25),
    )
    chunks = tuple(
        "RTB_ATTEST|" + json.dumps(
            {
                "attempt_id": "professional-attempt-1",
                "reservation_sha256": reservation_sha256,
                "event": "DAILY_EXTREMA",
                "schema_version": 3,
                "index": index,
                "day": day,
                "bid_min": struct.pack(">d", bid_min).hex(),
                "bid_max": struct.pack(">d", bid_max).hex(),
                "ask_min": struct.pack(">d", ask_min).hex(),
                "ask_max": struct.pack(">d", ask_max).hex(),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        for index, (day, bid_min, bid_max, ask_min, ask_max) in enumerate(extrema)
    )
    end = "RTB_ATTEST|" + json.dumps(
        {
            "attempt_id": "professional-attempt-1",
            "reservation_sha256": reservation_sha256,
            "domain": "rtb.tester.attestation",
            "event": "END",
            "schema_version": 3,
            "count": 7,
            "digest": "d" * 64,
            "observations": [],
            "daily_extrema_count": len(chunks),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    logical_end = "RTB_ATTEST|" + json.dumps(
        {
            "attempt_id": "professional-attempt-1",
            "reservation_sha256": reservation_sha256,
            "domain": "rtb.tester.attestation",
            "event": "END",
            "schema_version": 2,
            "count": 7,
            "digest": "d" * 64,
            "observations": [],
            "daily_bid_extrema": [
                {
                    "day": day,
                    "bid_min": bid_min,
                    "bid_max": bid_max,
                    "ask_min": ask_min,
                    "ask_max": ask_max,
                }
                for day, bid_min, bid_max, ask_min, ask_max in extrema
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return (start, *chunks, end), (start, logical_end)


def _profile() -> ExecutionProfile:
    snapshot = '{"entries":[],"snapshot_version":1,"symbol":"eurusd"}'
    import hashlib

    return ExecutionProfile(
        schema_version=1, model=4, deposit=10_000.0, currency="USD", leverage=100,
        terminal_id="research_01", terminal_build=6000, tester_agent="local",
        broker="Broker", data_server="Broker-Demo", account_mode="hedging",
        symbol="EURUSD", symbol_suffix="", symbol_digits=5, point=0.00001,
        contract_size=100_000.0, volume_min=0.01, volume_max=100.0,
        volume_step=0.01, stops_level_points=0, freeze_level_points=0,
        spread_points=10.0, commission_per_lot=7.0, swap_long=-1.0,
        swap_short=0.5, slippage_points=2.0, sessions=("00:00-23:59",),
        timezone="UTC", dataset_snapshot_json=snapshot,
        dataset_sha256=hashlib.sha256(snapshot.encode()).hexdigest(),
    )


_DEFAULT_RESERVATION = ReservationIdentity(
    candidate_id="cand-1", campaign_id="c-1", design_sha256="c" * 64,
    code_sha256="b" * 64, campaign_profile_sha256="d" * 64,
    requested_profile_sha256=_profile().canonical_sha256(),
    causal_authority_sha256="e" * 64,
    terminal_id="research_01", terminal_build=6000,
    dataset_sha256=_profile().dataset_sha256, model=4,
    requested_period="H1", requested_parameters_json='{"period":20}',
    requested_window_from_utc="2025-01-01T00:00:00Z",
    requested_window_to_utc="2025-02-01T00:00:00Z",
)


_DEFAULT_POST_RUN_EVIDENCE = PostRunEvidence(
    reservation_sha256=_DEFAULT_RESERVATION.canonical_sha256(),
    causal_authority_sha256=_DEFAULT_RESERVATION.causal_authority_sha256,
    terminal_id="research_01", terminal_build=6000,
    dataset_sha256=_profile().dataset_sha256, model=4,
    actual_period="H1", effective_parameters_json='{"period":20}',
    actual_window_from_utc="2025-01-01T00:00:00Z",
    actual_window_to_utc="2025-02-01T00:00:00Z",
    report_sha256="a" * 64,
    delivered_stream_count=1, delivered_stream_sha256="b" * 64,
    frame_sha256="c" * 64,
)


def _receipt(
    *, digest: str | None = None, model: int = 4,
    reservation_identity: ReservationIdentity | None = _DEFAULT_RESERVATION,
    post_run_evidence: PostRunEvidence | None = _DEFAULT_POST_RUN_EVIDENCE,
) -> ExecutionReceipt:
    profile = _profile()
    actual = digest or profile.dataset_sha256
    return ExecutionReceipt.create(
        requested_profile=profile,
        effective=EffectiveTesterConfiguration.from_profile(profile, model=model),
        dataset=DatasetAttestation(
            pinned_sha256=profile.dataset_sha256,
            pre_run_sha256=actual,
            consumed_sha256=actual,
            post_run_sha256=actual,
        ),
        report_sha256="a" * 64,
        recorded_at_utc="2026-08-14T00:00:02Z",
        reservation_identity=reservation_identity,
        post_run_evidence=post_run_evidence,
    )


def test_receipt_fails_closed_for_mutated_ticks_and_effective_model_mismatch() -> None:
    with pytest.raises(InconclusiveTesterReceiptError, match="dataset"):
        _receipt(digest="b" * 64).require_decisive()
    with pytest.raises(InconclusiveTesterReceiptError, match="model"):
        _receipt(model=1).require_decisive()


def test_receipt_fails_closed_when_report_attestation_is_missing() -> None:
    receipt = dataclasses.replace(_receipt(), report_sha256=None)
    with pytest.raises(InconclusiveTesterReceiptError, match="report"):
        receipt.require_decisive()


def test_receipt_refuses_unrelated_dataset_even_when_attestation_is_self_consistent() -> None:
    receipt = _receipt()
    unrelated = "b" * 64
    receipt = dataclasses.replace(
        receipt,
        dataset=DatasetAttestation(unrelated, unrelated, unrelated, unrelated),
    )
    with pytest.raises(InconclusiveTesterReceiptError, match="requested profile dataset"):
        receipt.require_decisive()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("spread_points", 99.0),
        ("commission_per_lot", 99.0),
        ("sessions", ("09:00-17:00",)),
        ("timezone", "America/New_York"),
        ("contract_size", 1_000.0),
    ],
)
def test_receipt_attests_representative_contract_cost_session_and_timezone_drift(
    field: str, value: object
) -> None:
    receipt = _receipt()
    receipt = dataclasses.replace(
        receipt, effective=dataclasses.replace(receipt.effective, **{field: value})
    )
    with pytest.raises(InconclusiveTesterReceiptError, match=field):
        receipt.require_decisive()


@pytest.mark.parametrize("probe", [None, object()])
def test_attested_backtest_refuses_missing_effective_probe_before_launch(
    monkeypatch: pytest.MonkeyPatch, probe
) -> None:
    launched: list[bool] = []
    monkeypatch.setattr(
        tester_backtest,
        "run_backtest",
        lambda *args, **kwargs: launched.append(True),
    )
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    with pytest.raises(BacktestError, match="effective tester configuration"):
        tester_backtest.run_attested_backtest(
            object(),
            "candidate.ex5",
            profile=_profile(),
            period="H1",
            from_date=date(2026, 1, 1),
            to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=probe,
        )
    assert launched == []


def test_attested_backtest_samples_effective_configuration_after_tester(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    order: list[str] = []
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    monkeypatch.setattr(
        tester_backtest,
        "run_backtest",
        lambda *args, **kwargs: order.append("tester") or report,
    )
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    tester_backtest.run_attested_backtest(
        object(),
        ex5,
        profile=_profile(),
        period="H1",
        from_date=date(2026, 1, 1),
        to_date=date(2026, 1, 2),
        dataset_probe=lambda stage: order.append(stage) or snapshot,
        effective_probe=lambda: order.append("effective")
        or EffectiveTesterConfiguration.from_profile(_profile()),
        effective_inputs_probe=lambda: order.append("inputs")
        or EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        ),
        attempt_repository=_attempt_repository(),
        candidate_db_id=1,
        stage="optimization",
        ordinal=1,
        reservation_identity=_reservation_for(ex5),
    )
    assert order == ["pre", "tester", "effective", "inputs", "consumed", "post"]


def _reservation_for(ex5_path, *, inputs_json: str = "{}") -> ReservationIdentity:
    return ReservationIdentity(
        candidate_id="cand-1",
        campaign_id="c-1", design_sha256="c" * 64,
        code_sha256=tester_backtest.hash_report(str(ex5_path)),
        campaign_profile_sha256="d" * 64,
        requested_profile_sha256=_profile().canonical_sha256(),
        causal_authority_sha256="e" * 64,
        terminal_id="research_01",
        terminal_build=6000,
        dataset_sha256=_profile().dataset_sha256,
        model=4,
        requested_period="H1",
        requested_parameters_json=inputs_json,
        requested_window_from_utc="2026-01-01T00:00:00Z",
        requested_window_to_utc="2026-01-02T00:00:00Z",
    )


def _attempt_repository() -> ProfessionalAttemptRepository:
    conn = connect(":memory:")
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
    return ProfessionalAttemptRepository(conn)


def test_ledger_free_attested_execution_spawns_once_without_attempt_mutation(tmp_path) -> None:
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    repository = _attempt_repository()
    reservation = _reservation_for(ex5)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    spawns: list[str] = []

    def fake_tester(*args, **kwargs):
        assert repository.ledger(candidate_id=1, stage="optimization").attempts == ()
        spawns.append("spawn")
        return report

    result = tester_backtest.execute_attested_backtest(
        object(), ex5, profile=_profile(), period="H1",
        from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
        dataset_probe=lambda _stage: snapshot,
        effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
        effective_inputs_probe=lambda: EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        ),
        reservation_identity=reservation, tester_runner=fake_tester,
    )

    assert spawns == ["spawn"]
    assert result.receipt.reservation_identity == reservation
    assert repository.ledger(candidate_id=1, stage="optimization").attempts == ()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le"])
def test_diagnostic_execution_attributes_one_runner_log_and_binds_stream(
    tmp_path, encoding: str
) -> None:
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    reservation = _reservation_for(ex5)
    reservation_sha256 = reservation.canonical_sha256()
    canonical_start = _attestation_frame("START", reservation_sha256=reservation_sha256)
    end = _attestation_frame("END", reservation_sha256=reservation_sha256)
    start = canonical_start.replace("5.0", "5.0000000000000000")
    logs = iter(
        (
            "prior\n".encode(encoding),
            f"prior\nAA\t0\t12:00:00.000\tCore 01\t{start}\n".encode(encoding),
            f"prior\nAA\t0\t12:00:00.000\tCore 01\t{start}\n"
            f"BB\t0\t12:00:01.000\tCore 01\t{end}\n".encode(encoding),
        )
    )
    calls: list[dict[str, object]] = []

    def runner(*args, **kwargs):
        calls.append(dict(kwargs))
        return report

    result = tester_backtest.execute_attested_diagnostic_backtest(
        object(), ex5, profile=_profile(), period="H1",
        from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
        dataset_probe=lambda _stage: snapshot,
        effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
        effective_inputs_probe=lambda: EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        ),
        reservation_identity=reservation, tester_runner=runner,
        attestation_attempt_id="professional-attempt-1",
        log_probe=lambda: next(logs),
        frame_verifier=lambda frames: (
            TickStreamEvidence(b"stream", 7, "d" * 64)
            if frames == (canonical_start, end) else (_ for _ in ()).throw(ValueError("frames"))
        ),
    )
    observed = result.receipt.post_run_evidence
    assert len(calls) == 1 and result.frames == (start, end)
    assert calls[0]["inputs"] == {
        "InpAttestationAttemptId": "professional-attempt-1",
        "InpAttestationReservationSha256": reservation.canonical_sha256(),
        "InpAttestationWindowEndMsc": 1767312000000,
        "InpAttestationWindowStartMsc": 1767225600000,
    }
    assert result.receipt.reservation_identity.requested_parameters_json == "{}"
    assert result.diagnostic_log.endswith(f"Core 01\t{end}\n".encode(encoding))
    assert observed is not None and (
        observed.delivered_stream_count, observed.delivered_stream_sha256
    ) == (7, "d" * 64)
    assert observed.frame_sha256 == hashlib.sha256(
        f"{canonical_start}\n{end}".encode()
    ).hexdigest()
    assert result.receipt.schema_version == 5


def test_professional_live_backtest_attribution_reconstructs_transport_v3_to_logical_v2(
    tmp_path,
) -> None:
    """The production attribution path binds v3 transport as one logical-v2 proof."""
    report, ex5 = tmp_path / "report.htm", tmp_path / "candidate.ex5"
    report.write_text("report", encoding="utf-8")
    ex5.write_bytes(b"compiled")
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    reservation = _reservation_for(ex5)
    raw_frames, logical_frames = _transport_v3_frames(reservation.canonical_sha256())
    append = ("\n".join(raw_frames) + "\n").encode("utf-16-le")
    logs = iter((b"prior\n", b"prior\n" + append))
    verified: list[tuple[str, ...]] = []

    def verify_logical_pair(frames: tuple[str, ...]) -> TickStreamEvidence:
        verified.append(frames)
        assert frames == logical_frames
        return TickStreamEvidence(b"stream", 7, "d" * 64)

    result = tester_backtest.execute_attested_diagnostic_backtest(
        object(), ex5, profile=_profile(), period="H1",
        from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
        dataset_probe=lambda _stage: snapshot,
        effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
        effective_inputs_probe=lambda: EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        ),
        reservation_identity=reservation,
        tester_runner=lambda *_args, **_kwargs: report,
        attestation_attempt_id="professional-attempt-1",
        log_probe=lambda: next(logs),
        frame_verifier=verify_logical_pair,
    )

    observed = result.receipt.post_run_evidence
    assert result.frames == raw_frames
    assert verified == [logical_frames]
    assert sum('"event":"START"' in frame for frame in result.frames) == 1
    assert sum('"event":"END"' in frame for frame in result.frames) == 1
    assert observed is not None
    assert observed.frame_sha256 == hashlib.sha256(
        "\n".join(logical_frames).encode()
    ).hexdigest()


def test_independent_journal_baseline_is_taken_immediately_before_spawn(tmp_path) -> None:
    report, ex5 = tmp_path / "report.htm", tmp_path / "candidate.ex5"
    report.write_text("report", encoding="utf-8")
    ex5.write_bytes(b"compiled")
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    reservation = _reservation_for(ex5)
    owned_frames = (
        _attestation_frame("START", reservation_sha256=reservation.canonical_sha256()),
        _attestation_frame("END", reservation_sha256=reservation.canonical_sha256()),
    )
    events: list[str] = []

    class Observer:
        journal_mode = "append"

        def begin(self, baseline: bytes) -> None:
            assert baseline == b""
            events.append("begin")

        def effective_configuration(self):
            return EffectiveTesterConfiguration.from_profile(_profile())

        def effective_inputs(self):
            return EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            )

        def frames(self):
            return owned_frames

        def verify(self):
            return TickStreamEvidence(b"stream", 7, "d" * 64), ()

    def dataset_probe(stage: str):
        events.append(stage)
        return snapshot

    def runner(*_args, **_kwargs):
        assert events == ["pre", "begin"]
        events.append("spawn")
        return report

    tester_backtest.execute_attested_diagnostic_backtest(
        object(), ex5, profile=_profile(), period="H1",
        from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
        dataset_probe=dataset_probe,
        reservation_identity=reservation, tester_runner=runner,
        attestation_attempt_id="professional-attempt-1",
        log_probe=lambda: (
            _attestation_frame("START", reservation_sha256="f" * 64).encode()
            + b"\n"
            + ("\n".join(owned_frames) + "\n").encode()
        ) if "spawn" in events else b"",
        independent_observer=Observer(),
    )
    assert events == ["pre", "begin", "spawn", "consumed", "post"]


def test_diagnostic_execution_refuses_log_rewrite_after_single_runner(tmp_path) -> None:
    report, ex5 = tmp_path / "report.htm", tmp_path / "candidate.ex5"
    report.write_text("report", encoding="utf-8")
    ex5.write_bytes(b"compiled")
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    logs = iter((b"original", b"foreign rewrite"))
    calls: list[str] = []
    with pytest.raises(BacktestError, match="rewritten"):
        tester_backtest.execute_attested_diagnostic_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            reservation_identity=_reservation_for(ex5), log_probe=lambda: next(logs),
            frame_verifier=lambda _frames: TickStreamEvidence(b"", 0, "d" * 64),
            tester_runner=lambda *args, **kwargs: calls.append("runner") or report,
        )
    assert calls == ["runner"]


def test_ledger_free_attested_execution_failure_cleans_private_copy(tmp_path) -> None:
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    with pytest.raises(BacktestError, match="spawn failed"):
        tester_backtest.execute_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            reservation_identity=_reservation_for(ex5),
            tester_runner=lambda *args, **kwargs: (_ for _ in ()).throw(
                BacktestError("spawn failed")
            ),
        )
    assert list(tmp_path.glob(".rtb-*.ex5")) == []


def test_authenticated_schema_v3_receipt_remains_loadable_and_verifiable() -> None:
    repo = _attempt_repository()
    conn = repo._conn
    payload = json.loads(_receipt().canonical_json())
    payload["schema_version"] = 3
    for field in ("campaign_id", "design_sha256", "campaign_profile_sha256",
                  "causal_authority_sha256"):
        payload["reservation_identity"].pop(field)
    payload["post_run_evidence"].pop("causal_authority_sha256")
    identity_json = json.dumps(payload["reservation_identity"], sort_keys=True,
                               separators=(",", ":"))
    payload["post_run_evidence"]["reservation_sha256"] = hashlib.sha256(
        identity_json.encode()).hexdigest()
    receipt = ExecutionReceipt.from_json(
        json.dumps(payload, sort_keys=True, separators=(",", ":")))
    basis = json.dumps({"candidate_id": 1, "stage": "causality", "ordinal": 1,
                        "identity": payload["reservation_identity"]},
                       sort_keys=True, separators=(",", ":"))
    attempt_id = hashlib.sha256(basis.encode()).hexdigest()
    conn.execute("INSERT INTO professional_stage_attempts "
                 "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
                 "state,identity_json,dispatched_at_utc) "
                 "VALUES (?,1,'causality',1,1,1,'DISPATCHED',?,'2026-08-14T00:00:00Z')",
                 (attempt_id, identity_json))
    repo.claim_execution_durable(attempt_id, claim_token="a" * 64,
                                 claimed_at_utc="2026-08-14T00:00:01Z")
    repo.commit(attempt_id, outcome_json='{"status":"completed"}', verdict="PASS",
                receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
                execution_claim_token="a" * 64)
    assert repo.require_passing_attempt(
        attempt_id=attempt_id, candidate_id=1, stage="causality").evidence_valid


def test_schema_v4_receipt_round_trip_preserves_historical_canonical_bytes() -> None:
    payload = json.loads(_receipt().canonical_json())
    payload["schema_version"] = 4
    for field in ("delivered_stream_count", "delivered_stream_sha256", "frame_sha256"):
        payload["post_run_evidence"].pop(field)
    historical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    receipt = ExecutionReceipt.from_json(historical)
    assert receipt.canonical_json() == historical
    assert receipt.canonical_sha256() == hashlib.sha256(historical.encode()).hexdigest()


def _file_attempt_repository(db_path) -> ProfessionalAttemptRepository:
    conn = connect(db_path)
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
    return ProfessionalAttemptRepository(conn)


def _claimed_attempt(repository: ProfessionalAttemptRepository) -> tuple[str, str]:
    attempt = repository.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1,
        identity=_DEFAULT_RESERVATION, dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    claim_token = "c" * 64
    repository.claim_execution_durable(
        attempt.attempt_id, claim_token=claim_token,
        claimed_at_utc="2026-08-14T00:00:01Z",
    )
    return attempt.attempt_id, claim_token


def test_snapshot_authority_returns_only_authenticated_exact_passing_attempt_without_tester_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = _attempt_repository()
    attempt_id, claim_token = _claimed_attempt(repository)
    committed = repository.commit(
        attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="PASS",
        receipt=_receipt(),
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim_token,
    )
    snapshot = repository.snapshot_authority()
    monkeypatch.setattr(
        repository,
        "_evidence_is_valid",
        lambda *_args, **_kwargs: pytest.fail("snapshot authority imported tester validation"),
    )

    assert snapshot.require_passing_attempt_snapshot(
        attempt_id=committed.attempt_id, candidate_id=1, stage="optimization"
    ) == committed
    for tampered in (
        dataclasses.replace(committed, receipt_sha256="0" * 64),
        dataclasses.replace(committed, outcome_json='{"status":"rewritten"}'),
        dataclasses.replace(
            committed,
            outcome_json=json.dumps(
                {**json.loads(committed.outcome_json or "{}"), "_pass_authority": "0" * 64},
                sort_keys=True,
                separators=(",", ":"),
            ),
        ),
        dataclasses.replace(committed, candidate_id=2),
    ):
        monkeypatch.setattr(snapshot, "get", lambda _attempt_id, row=tampered: row)
        with pytest.raises(ValueError, match="authenticated committed PASS snapshot"):
            snapshot.require_passing_attempt_snapshot(
                attempt_id=committed.attempt_id, candidate_id=1, stage="optimization"
            )


def test_evidence_validation_returns_closed_reason_for_identity_and_caught_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = _attempt_repository()
    reserved = repository.reserve(
        candidate_id=1, stage="causality", ordinal=1, identity=_DEFAULT_RESERVATION,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )

    result = repository._evidence_is_valid(dataclasses.replace(reserved, identity_json="[]"))
    assert not result
    assert result.code is ProfessionalEvidenceFailureCode.IDENTITY
    assert result.check is ProfessionalEvidenceValidationCheck.IDENTITY_OBJECT
    assert result.exception is None

    monkeypatch.setattr(
        "rtb.storage.evidence.json.loads",
        lambda _value: (_ for _ in ()).throw(AttributeError()),
    )
    exception_result = repository._evidence_is_valid(reserved)
    assert not exception_result
    assert exception_result.code is ProfessionalEvidenceFailureCode.IDENTITY
    assert exception_result.check is ProfessionalEvidenceValidationCheck.IDENTITY_PARSE
    assert exception_result.exception is ProfessionalEvidenceException.ATTRIBUTE_ERROR
    assert str(ProfessionalEvidenceValidationError(exception_result)) == (
        "professional attempt evidence validation failed: "
        "code=identity; check=identity_parse; exception=attribute_error"
    )


def test_evidence_validation_closed_enums_round_trip_without_hand_kept_counts() -> None:
    for enum in (
        ProfessionalEvidenceFailureCode,
        ProfessionalEvidenceValidationCheck,
        ProfessionalEvidenceException,
    ):
        values = {member.value for member in enum}
        assert {enum(value) for value in values} == set(enum)
    annotations = ProfessionalEvidenceValidationResult.__annotations__
    assert annotations["code"] == "ProfessionalEvidenceFailureCode | None"
    assert annotations["check"] == "ProfessionalEvidenceValidationCheck | None"
    assert annotations["exception"] == "ProfessionalEvidenceException | None"


def test_evidence_validation_reports_distinct_outcome_object_check() -> None:
    repository = _attempt_repository()
    attempt_id, claim_token = _claimed_attempt(repository)
    committed = repository.commit(
        attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="FAIL",
        receipt=None,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim_token,
    )
    result = repository._evidence_is_valid(dataclasses.replace(committed, outcome_json="[]"))
    assert not result
    assert result.code is ProfessionalEvidenceFailureCode.OUTCOME
    assert result.check is ProfessionalEvidenceValidationCheck.OUTCOME_OBJECT
    assert result.exception is None


def test_evidence_validation_classifies_value_error_subclasses_at_current_check() -> None:
    repository = _attempt_repository()
    attempt_id, claim_token = _claimed_attempt(repository)
    committed = repository.commit(
        attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="FAIL",
        receipt=None,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim_token,
    )

    result = repository._evidence_is_valid(
        dataclasses.replace(committed, committed_at_utc="2026-08-14T00:00:03.1Z")
    )

    assert not result
    assert result.code is ProfessionalEvidenceFailureCode.LIFECYCLE
    assert result.check is ProfessionalEvidenceValidationCheck.LIFECYCLE_CANONICAL
    assert result.exception is ProfessionalEvidenceException.VALUE_ERROR


def test_evidence_validation_reports_receipt_digest_separately_from_signature() -> None:
    repository = _attempt_repository()
    attempt_id, claim_token = _claimed_attempt(repository)
    committed = repository.commit(
        attempt_id,
        outcome_json='{"status":"completed"}',
        verdict="PASS",
        receipt=_receipt(),
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim_token,
    )

    # Isolate the receipt-digest branch: changing a signed row's digest also
    # invalidates its authority basis, which is checked first by design.
    repository._authority = SimpleNamespace(verify=lambda *_args: True)
    result = repository._evidence_is_valid(
        dataclasses.replace(committed, receipt_sha256="0" * 64)
    )

    assert not result
    assert result.code is ProfessionalEvidenceFailureCode.RECEIPT
    assert result.check is ProfessionalEvidenceValidationCheck.RECEIPT_DIGEST
    assert result.exception is None


@pytest.mark.parametrize(
    ("outcome_json", "committed_at_utc"),
    [
        ('{"status":"running"}', "2026-08-14T00:00:03Z"),
        ('{"status":"completed"}', "2026-08-14T00:00:00Z"),
    ],
)
def test_pass_commit_rejects_invalid_lifecycle_before_mutation(
    outcome_json: str, committed_at_utc: str,
) -> None:
    repository = _attempt_repository()
    attempt_id, claim_token = _claimed_attempt(repository)
    before = repository.get(attempt_id)

    with pytest.raises(ProfessionalEvidenceValidationError) as error:
        repository.commit(
            attempt_id, outcome_json=outcome_json, verdict="PASS", receipt=_receipt(),
            committed_at_utc=committed_at_utc, execution_claim_token=claim_token,
        )

    expected = (
        (
            ProfessionalEvidenceFailureCode.OUTCOME,
            ProfessionalEvidenceValidationCheck.OUTCOME_COMPLETED_STATUS,
        )
        if outcome_json == '{"status":"running"}'
        else (
            ProfessionalEvidenceFailureCode.LIFECYCLE,
            ProfessionalEvidenceValidationCheck.LIFECYCLE_ORDER_THREE,
        )
    )
    assert (error.value.code, error.value.check) == expected
    assert repository.get(attempt_id) == before


def test_commit_rejects_noncanonical_outcome_before_mutation() -> None:
    repository = _attempt_repository()
    attempt_id, claim_token = _claimed_attempt(repository)
    before = repository.get(attempt_id)

    for _ in range(2):
        with pytest.raises(ValueError, match="canonical"):
            repository.commit(
                attempt_id, outcome_json='{ "status": "completed" }', verdict="PASS",
                receipt=_receipt(), committed_at_utc="2026-08-14T00:00:03Z",
                execution_claim_token=claim_token,
            )
        assert repository.get(attempt_id) == before


def test_honest_pass_commit_replays_idempotently() -> None:
    repository = _attempt_repository()
    attempt_id, claim_token = _claimed_attempt(repository)
    arguments = {
        "outcome_json": '{"status":"completed"}', "verdict": "PASS",
        "receipt": _receipt(), "committed_at_utc": "2026-08-14T00:00:03Z",
        "execution_claim_token": claim_token,
    }

    committed = repository.commit(attempt_id, **arguments)
    replayed = repository.commit(attempt_id, **arguments)

    assert replayed == committed
    assert repository.ledger(candidate_id=1, stage="optimization").attempts == (committed,)


def test_attested_backtest_refuses_post_run_effective_drift(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    launched: list[bool] = []
    monkeypatch.setattr(
        tester_backtest,
        "run_backtest",
        lambda *args, **kwargs: launched.append(True) or report,
    )
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    drifted = dataclasses.replace(
        EffectiveTesterConfiguration.from_profile(_profile()), model=1
    )
    with pytest.raises(InconclusiveTesterReceiptError, match="effective tester model"):
        tester_backtest.run_attested_backtest(
            object(),
            ex5,
            profile=_profile(),
            period="H1",
            from_date=date(2026, 1, 1),
            to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: drifted,
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            attempt_repository=_attempt_repository(),
            candidate_db_id=1,
            stage="optimization",
            ordinal=1,
            reservation_identity=_reservation_for(ex5),
        )
    assert launched == [True]


def test_attested_backtest_refuses_requested_inputs_without_post_run_observation(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    monkeypatch.setattr(tester_backtest, "run_backtest", lambda *args, **kwargs: report)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    with pytest.raises(BacktestError, match="parameters mismatch"):
        tester_backtest.run_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", '{"period":19}',
                "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z",
            ),
            attempt_repository=_attempt_repository(), candidate_db_id=1,
            stage="optimization", ordinal=1,
            reservation_identity=_reservation_for(ex5, inputs_json='{"period":20}'),
            inputs={"period": 20},
        )


def test_attested_backtest_refuses_observed_window_drift(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    monkeypatch.setattr(tester_backtest, "run_backtest", lambda *args, **kwargs: report)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    with pytest.raises(BacktestError, match="window mismatch"):
        tester_backtest.run_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-03T00:00:00Z"
            ),
            attempt_repository=_attempt_repository(), candidate_db_id=1,
            stage="optimization", ordinal=1,
            reservation_identity=_reservation_for(ex5),
        )


def test_professional_backtest_reserves_exact_identity_before_tester_spawn(
    tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    repository = _attempt_repository()
    reservation = _reservation_for(ex5)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    observed: list[str] = []
    primitive_calls: list[str] = []
    execute = tester_backtest.execute_attested_backtest
    monkeypatch.setattr(
        tester_backtest, "execute_attested_backtest",
        lambda *args, **kwargs: primitive_calls.append("execute") or execute(*args, **kwargs),
    )

    def fake_tester(*args, **kwargs):
        ledger = repository.ledger(candidate_id=1, stage="optimization")
        assert len(ledger.attempts) == 1
        assert ledger.attempts[0].state == "DISPATCHED"
        assert ledger.attempts[0].identity_json == reservation.canonical_json()
        observed.append("spawn")
        return report

    result = tester_backtest.run_attested_backtest(
        object(), ex5, profile=_profile(), period="H1",
        from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
        dataset_probe=lambda _stage: snapshot,
        effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
        effective_inputs_probe=lambda: EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        ),
        attempt_repository=repository, candidate_db_id=1,
        stage="optimization", ordinal=1, reservation_identity=reservation,
        tester_runner=fake_tester,
    )

    attempt = repository.ledger(candidate_id=1, stage="optimization").attempts[0]
    assert observed == ["spawn"]
    assert primitive_calls == ["execute"]
    assert attempt.state == "COMMITTED"
    assert attempt.verdict == "PASS"
    assert result.receipt.reservation_identity is reservation


def test_professional_backtest_reservation_is_visible_to_second_connection_at_boundary(
    tmp_path,
) -> None:
    db_path = tmp_path / "professional.sqlite3"
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    repository = _file_attempt_repository(db_path)
    reservation = _reservation_for(ex5)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    observed: list[tuple[object, ...]] = []

    def fake_tester(*args, **kwargs):
        observer = connect(db_path)
        try:
            row = observer.execute(
                "SELECT candidate_id,stage,ordinal,state,identity_json "
                "FROM professional_stage_attempts"
            ).fetchone()
            assert row is not None
            observed.append(tuple(row))
        finally:
            observer.close()
        return report

    tester_backtest.run_attested_backtest(
        object(), ex5, profile=_profile(), period="H1",
        from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
        dataset_probe=lambda _stage: snapshot,
        effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
        effective_inputs_probe=lambda: EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        ),
        attempt_repository=repository, candidate_db_id=1,
        stage="optimization", ordinal=1, reservation_identity=reservation,
        tester_runner=fake_tester,
    )

    assert observed == [
        (1, "optimization", 1, "DISPATCHED", reservation.canonical_json())
    ]


def test_concurrent_replay_cannot_cross_professional_tester_boundary(tmp_path) -> None:
    db_path = tmp_path / "professional.sqlite3"
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    seeding_repository = _file_attempt_repository(db_path)
    seeding_repository._conn.close()
    reservation = _reservation_for(ex5)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    first_entered = threading.Event()
    release_first = threading.Event()
    invocations: list[str] = []
    invocation_lock = threading.Lock()

    def fake_tester(*args, **kwargs):
        with invocation_lock:
            invocations.append(threading.current_thread().name)
            invocation_number = len(invocations)
        if invocation_number == 1:
            first_entered.set()
            assert release_first.wait(timeout=5)
        return report

    def run_once():
        conn = connect(db_path)
        try:
            return tester_backtest.run_attested_backtest(
                object(), ex5, profile=_profile(), period="H1",
                from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
                dataset_probe=lambda _stage: snapshot,
                effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
                effective_inputs_probe=lambda: EffectiveRunInputs(
                    "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
                ),
                attempt_repository=ProfessionalAttemptRepository(conn), candidate_db_id=1,
                stage="optimization", ordinal=1, reservation_identity=reservation,
                tester_runner=fake_tester,
            )
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="caller") as pool:
        winner = pool.submit(run_once)
        assert first_entered.wait(timeout=5)
        replay = pool.submit(run_once)
        try:
            with pytest.raises(BacktestError, match="execution claim"):
                replay.result(timeout=5)
        finally:
            release_first.set()
        winner.result(timeout=5)

    observer = connect(db_path)
    try:
        attempt = ProfessionalAttemptRepository(observer).ledger(
            candidate_id=1, stage="optimization"
        ).attempts[0]
        assert len(invocations) == 1
        assert attempt.state == "COMMITTED"
        assert attempt.verdict == "PASS"
    finally:
        observer.close()


def test_durable_reservation_refuses_outer_transaction_without_mutation_or_spawn(
    tmp_path,
) -> None:
    db_path = tmp_path / "professional.sqlite3"
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    repository = _file_attempt_repository(db_path)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    launched: list[bool] = []

    with transaction(repository._conn):
        with pytest.raises(RuntimeError, match="requires no active transaction"):
            tester_backtest.run_attested_backtest(
                object(), ex5, profile=_profile(), period="H1",
                from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
                dataset_probe=lambda _stage: snapshot,
                effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
                effective_inputs_probe=lambda: EffectiveRunInputs(
                    "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
                ),
                attempt_repository=repository, candidate_db_id=1,
                stage="optimization", ordinal=1,
                reservation_identity=_reservation_for(ex5),
                tester_runner=lambda *args, **kwargs: launched.append(True),
            )
        assert repository.ledger(candidate_id=1, stage="optimization").attempts == ()

    observer = connect(db_path)
    try:
        assert ProfessionalAttemptRepository(observer).ledger(
            candidate_id=1, stage="optimization"
        ).attempts == ()
    finally:
        observer.close()
    assert launched == []


def test_durable_reservation_survives_later_outer_transaction_rollback(tmp_path) -> None:
    db_path = tmp_path / "professional.sqlite3"
    repository = _file_attempt_repository(db_path)
    reservation = _DEFAULT_RESERVATION
    attempt = repository.reserve_durable(
        candidate_id=1,
        stage="optimization",
        ordinal=1,
        identity=reservation,
        dispatched_at_utc="2026-08-17T00:00:00Z",
    )

    with pytest.raises(RuntimeError, match="rollback outer caller"):
        with transaction(repository._conn):
            repository._conn.execute(
                "UPDATE candidates SET params_json='{\"temporary\":true}' WHERE id=1"
            )
            raise RuntimeError("rollback outer caller")

    observer = connect(db_path)
    try:
        visible = ProfessionalAttemptRepository(observer).get(attempt.attempt_id)
        assert visible is not None
        assert visible.state == "DISPATCHED"
        assert visible.identity_json == reservation.canonical_json()
    finally:
        observer.close()


def test_professional_backtest_commits_charged_inconclusive_when_tester_crashes(
    tmp_path,
) -> None:
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    repository = _attempt_repository()
    reservation = _reservation_for(ex5)
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())

    def crashing_tester(*args, **kwargs):
        assert repository.ledger(
            candidate_id=1, stage="optimization"
        ).attempts[0].state == "DISPATCHED"
        raise RuntimeError("simulated tester crash")

    with pytest.raises(RuntimeError, match="simulated tester crash"):
        tester_backtest.run_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            attempt_repository=repository, candidate_db_id=1,
            stage="optimization", ordinal=1, reservation_identity=reservation,
            tester_runner=crashing_tester,
        )

    attempt = repository.ledger(candidate_id=1, stage="optimization").attempts[0]
    assert attempt.state == "COMMITTED"
    assert attempt.verdict == "INCONCLUSIVE"
    assert "simulated tester crash" in (attempt.outcome_json or "")


def test_professional_backtest_refuses_mismatched_reservation_without_spawn(tmp_path) -> None:
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    repository = _attempt_repository()
    reservation = dataclasses.replace(_reservation_for(ex5), requested_period="M5")
    launched: list[bool] = []
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())

    with pytest.raises(BacktestError, match="does not match"):
        tester_backtest.run_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            attempt_repository=repository, candidate_db_id=1,
            stage="optimization", ordinal=1, reservation_identity=reservation,
            tester_runner=lambda *args, **kwargs: launched.append(True),
        )
    assert launched == []
    assert repository.ledger(candidate_id=1, stage="optimization").attempts == ()


def test_professional_backtest_refuses_known_dataset_drift_before_reserve_or_spawn(
    tmp_path,
) -> None:
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"attested")
    repository = _attempt_repository()
    drifted = TickDatasetSnapshot(snapshot_version=1, symbol="gbpusd", entries=())
    launched: list[bool] = []

    with pytest.raises(BacktestError, match="pre-run dataset.*profile"):
        tester_backtest.run_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: drifted,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            attempt_repository=repository, candidate_db_id=1,
            stage="oos", ordinal=1, reservation_identity=_reservation_for(ex5),
            tester_runner=lambda *args, **kwargs: launched.append(True),
        )

    assert launched == []
    assert repository.ledger(candidate_id=1, stage="oos").attempts == ()


def test_professional_backtest_locks_an_attested_immutable_ex5_snapshot(tmp_path) -> None:
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"attested")
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    repository = _attempt_repository()
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    executed_paths = []
    replacement = tmp_path / "replacement.ex5"

    def swapping_tester(_approved, executed_ex5, **_kwargs):
        ex5.write_bytes(b"swapped")
        replacement.write_bytes(b"swapped-private")
        with pytest.raises(PermissionError):
            replacement.replace(executed_ex5)
        executed_paths.append(executed_ex5)
        assert executed_ex5 != ex5
        assert executed_ex5.read_bytes() == b"attested"
        return report

    result = tester_backtest.run_attested_backtest(
        object(), ex5, profile=_profile(), period="H1",
        from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
        dataset_probe=lambda _stage: snapshot,
        effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
        effective_inputs_probe=lambda: EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        ),
        attempt_repository=repository, candidate_db_id=1,
        stage="oos", ordinal=1, reservation_identity=_reservation_for(ex5),
        tester_runner=swapping_tester,
    )
    expected_code_sha256 = hashlib.sha256(b"attested").hexdigest()
    assert result.receipt.reservation_identity.code_sha256 == expected_code_sha256
    assert not executed_paths[0].exists()


def test_professional_backtest_cleanup_failure_is_charged_inconclusive(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"attested")
    report = tmp_path / "report.htm"
    report.write_text("report", encoding="utf-8")
    repository = _attempt_repository()
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())
    real_unlink = type(ex5).unlink

    def refuse_private_cleanup(path, *args, **kwargs):
        if path.name.startswith(".rtb-") and path.suffix == ".ex5":
            raise PermissionError("simulated private EX5 lock")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(type(ex5), "unlink", refuse_private_cleanup)
    with pytest.raises(BacktestError, match="EX5 cleanup failed"):
        tester_backtest.run_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            attempt_repository=repository, candidate_db_id=1,
            stage="oos", ordinal=1, reservation_identity=_reservation_for(ex5),
            tester_runner=lambda *args, **kwargs: report,
        )

    attempt = repository.ledger(candidate_id=1, stage="oos").attempts[0]
    assert (attempt.verdict, attempt.evidence_valid) == ("INCONCLUSIVE", True)
    assert attempt.receipt_json is None
    assert list(tmp_path.glob(".rtb-*.ex5"))


def test_professional_backtest_does_not_spawn_when_reservation_store_refuses(tmp_path) -> None:
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    launched: list[bool] = []
    snapshot = TickDatasetSnapshot(snapshot_version=1, symbol="eurusd", entries=())

    class RefusingRepository:
        def has_authority(self):
            return True
        def reserve_durable(self, **kwargs):
            raise RuntimeError("simulated reservation refusal")

        def commit(self, *args, **kwargs):
            raise AssertionError("an unreserved attempt cannot be committed")

    with pytest.raises(RuntimeError, match="simulated reservation refusal"):
        tester_backtest.run_attested_backtest(
            object(), ex5, profile=_profile(), period="H1",
            from_date=date(2026, 1, 1), to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: snapshot,
            effective_probe=lambda: EffectiveTesterConfiguration.from_profile(_profile()),
            effective_inputs_probe=lambda: EffectiveRunInputs(
                "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
            ),
            attempt_repository=RefusingRepository(),  # type: ignore[arg-type]
            candidate_db_id=1, stage="optimization", ordinal=1,
            reservation_identity=_reservation_for(ex5),
            tester_runner=lambda *args, **kwargs: launched.append(True),
        )

    assert launched == []


def test_trial_repository_is_append_only_and_search_validation_rejects_bad_rows() -> None:
    conn = connect(":memory:")
    apply_migrations(conn)
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "VALUES (1,'c-1','{}','{\"max_candidates\":10,\"max_generations\":10,"
        "\"max_optimization_passes\":10,\"max_campaign_runtime_seconds\":1000,"
        "\"max_parameter_count\":10,\"max_strategy_complexity_score\":100}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01',"
        "'2024-03-01','2024-04-01','ACTIVE','2026-08-14T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{}',1,0,1,1.0,'2026-08-14T00:00:00Z')"
    )
    receipt = _receipt()
    repo = OptimizationTrialRepository(conn)
    row = OptimizationTrialWrite(
        candidate_id=1, pass_number=1, ordinal=1,
        parameters_json='{"period":10}', window_from_utc="2025-01-01T00:00:00Z",
        window_to_utc="2025-02-01T00:00:00Z", metrics_json='{"score":1.5}',
        tester_receipt_json=receipt.canonical_json(),
        tester_receipt_sha256=receipt.canonical_sha256(), verdict="PASS",
        recorded_at_utc="2026-08-14T00:00:00Z",
    )
    saved = repo.append(row)
    assert saved.ordinal == 1
    with pytest.raises(sqlite3.IntegrityError):
        repo.append(row)
    validation = validate_trial_search(repo.list_for_pass(1, 1), dispatched_count=1)
    assert validation.total_search_cost == 1
    invalid = dataclasses.replace(saved, metrics_json=json.dumps({"score": math.nan}))
    with pytest.raises(ValueError, match="non-finite"):
        validate_trial_search((invalid,), dispatched_count=1)
    with pytest.raises(ValueError, match="incomplete"):
        validate_trial_search((saved,), dispatched_count=2)


def _significance_evidence(net_results: tuple[float, ...] = ()) -> OOSSignificanceEvidence:
    report = assess_net_results(net_results)
    return OOSSignificanceEvidence(
        trade_count=report.trade_count,
        win_count=report.win_count,
        payoff_ratio=report.payoff_ratio,
        observed_net_hit_rate_percent=report.observed_win_rate_percent,
        breakeven_net_hit_rate_percent=report.breakeven_win_rate_percent,
        confidence_95_low_percent=report.confidence_low_percent,
        confidence_95_high_percent=report.confidence_high_percent,
        normal_approximation_adequate=report.normal_approximation_adequate,
        verdict=report.verdict.value if report.verdict is not None else None,
    )


def test_oos_promotion_distinguishes_economic_failure_from_inconclusive() -> None:
    policy = OOSPromotionPolicy.conservative_defaults()
    incomplete = evaluate_oos_promotion(
        {"net_profit": 1.0}, policy=policy, search_cost=None, significance=_significance_evidence()
    )
    assert incomplete.verdict is EvidenceVerdict.INCONCLUSIVE
    marginal = evaluate_oos_promotion(
        {"trades": 10, "net_results": (1.0,) * 5 + (-1.0,) * 5,
         "net_profit": 1.0, "stressed_net_expectancy": -0.1,
         "max_drawdown_pct": 2.0, "max_profit_concentration": 0.2,
         "profitable_subperiod_fraction": 0.8, "is_degradation": 0.1,
         "deflated_sharpe": 0.5}, policy=policy, search_cost=10,
        significance=_significance_evidence((1.0,) * 5 + (-1.0,) * 5),
    )
    assert marginal.verdict is EvidenceVerdict.FAIL


@pytest.mark.parametrize(
    ("net_results", "adequate", "verdict", "expected"),
    (
        ((1.0,) * 5 + (-1.0,) * 5, True, SignificanceVerdict.CROSSES, EvidenceVerdict.FAIL),
        ((1.0,) * 45 + (-1.0,) * 5, True, SignificanceVerdict.ABOVE, EvidenceVerdict.PASS),
        ((25.0,) * 36 + (-25.0,) * 5, True, SignificanceVerdict.ABOVE, EvidenceVerdict.PASS),
        ((-1.0,) * 45 + (1.0,) * 5, True, SignificanceVerdict.BELOW, EvidenceVerdict.FAIL),
        ((1.0,) * 9 + (-1.0,), False, SignificanceVerdict.ABOVE, EvidenceVerdict.FAIL),
    ),
)
def test_oos_promotion_uses_net_significance_verdict_and_adequacy(
    net_results: tuple[float, ...],
    adequate: bool,
    verdict: SignificanceVerdict,
    expected: EvidenceVerdict,
) -> None:
    result = evaluate_oos_promotion(
        {"trades": len(net_results), "net_results": net_results, "net_profit": 1.0,
         "stressed_net_expectancy": 1.0, "max_drawdown_pct": 1.0,
         "max_profit_concentration": 0.1, "profitable_subperiod_fraction": 1.0,
         "is_degradation": 0.1},
        policy=OOSPromotionPolicy.calibrated_defaults(), search_cost=1,
        significance=_significance_evidence(net_results),
    )
    assert result.significance.trade_count == len(net_results)
    assert result.significance.win_count == sum(value > 0 for value in net_results)
    assert result.significance.payoff_ratio is not None
    assert result.significance.normal_approximation_adequate is adequate
    assert result.significance.verdict == verdict.value
    assert result.verdict is expected


def test_oos_metrics_leaf_is_stdlib_only_and_rejects_unknown_envelopes() -> None:
    from pathlib import Path

    from rtb.oos_metrics import raw_backtest_metrics_json

    source = Path(__file__).parents[1] / "src" / "rtb" / "oos_metrics.py"
    assert "rtb." not in source.read_text(encoding="utf-8")
    raw = '{"gross_profit":2,"total_net_profit":1}'
    assert raw_backtest_metrics_json(raw) == '{"gross_profit":2,"total_net_profit":1}'
    for partial_envelope in (
        {"raw_backtest_metrics": {}},
        {"oos_promotion": {}},
        {"raw_backtest_metrics": {}, "oos_promotion": {}},
    ):
        with pytest.raises(ValueError, match="envelope"):
            raw_backtest_metrics_json(json.dumps(partial_envelope))
    envelope = json.dumps({
        "envelope_version": 1,
        "raw_backtest_metrics": json.loads(raw),
        "oos_promotion": {},
    }, sort_keys=True, separators=(",", ":"))
    with pytest.raises(ValueError, match="promotion"):
        raw_backtest_metrics_json(envelope)
    for malformed in (
        '{"envelope_version":2,"raw_backtest_metrics":{},"oos_promotion":{}}',
        '{"envelope_version":1,"raw_backtest_metrics":{},"oos_promotion":{},"extra":true}',
        '{"envelope_version":1,"raw_backtest_metrics":[],"oos_promotion":{}}',
    ):
        with pytest.raises(ValueError, match="envelope"):
            raw_backtest_metrics_json(malformed)


def test_policy_rejects_unsupported_version() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        OOSPromotionPolicy(2, 5, 0.0, 20.0, 0.5, 0.6, 0.5)


def test_policy_adequacy_threshold_is_validated_against_reporting_authority() -> None:
    from rtb.orchestrator.driver import _oos_significance_evidence

    policy = dataclasses.replace(OOSPromotionPolicy.calibrated_defaults(),
                                 minimum_normal_approximation_count=6)
    with pytest.raises(ValueError, match="adequacy threshold"):
        _oos_significance_evidence((1.0,) * 5 + (-1.0,) * 5, policy=policy)


def test_oos_decision_envelope_rejects_every_structural_tamper() -> None:
    from rtb.campaign.professional_gates import OOSPromotionResult, oos_decision_metrics_json
    from rtb.oos_metrics import raw_backtest_metrics_json

    encoded = oos_decision_metrics_json(
        '{"total_net_profit":1.0}',
        result=OOSPromotionResult(
            EvidenceVerdict.PASS, (),
            OOSSignificanceEvidence(10, 8, 2.0, 80.0, 50.0, 60.0, 90.0, True, "above"),
        ),
        policy=OOSPromotionPolicy.calibrated_defaults(),
        search_cost=1,
    )
    assert raw_backtest_metrics_json(encoded) == '{"total_net_profit":1.0}'
    missing_version = json.loads(encoded)
    del missing_version["envelope_version"]
    with pytest.raises(ValueError, match="envelope"):
        raw_backtest_metrics_json(
            json.dumps(missing_version, sort_keys=True, separators=(",", ":"))
        )
    mutations = (
        (("oos_promotion", "policy", "name"), "other"),
        (("oos_promotion", "verdict"), "MAYBE"),
        (("oos_promotion", "significance", "trade_count"), True),
        (("oos_promotion", "failing_conditions"), ["unknown"]),
        (("oos_promotion", "search_cost", "value"), 1.5),
        (("raw_backtest_metrics", "total_net_profit"), float("nan")),
        (("envelope_version",), 2),
    )
    for path, replacement in mutations:
        payload = json.loads(encoded)
        target = payload
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = replacement
        with pytest.raises(ValueError, match="OOS metrics"):
            raw_backtest_metrics_json(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def test_oos_promotion_uses_significance_unmeasurable_after_valid_search_cost() -> None:
    policy = OOSPromotionPolicy.calibrated_defaults()
    result = evaluate_oos_promotion(
        {
            "net_profit": 1.0,
            "stressed_net_expectancy": 1.0,
            "max_drawdown_pct": 1.0,
            "max_profit_concentration": 0.1,
            "profitable_subperiod_fraction": 1.0,
            "is_degradation": 0.1,
        },
        policy=policy,
        search_cost=1,
        significance=_significance_evidence(),
    )
    assert result.verdict is EvidenceVerdict.FAIL
    assert OOSPromotionFailureCode.SIGNIFICANCE_UNMEASURABLE in result.reasons


def test_oos_promotion_marks_missing_or_nonfinite_metrics_as_analytics_defect() -> None:
    policy = OOSPromotionPolicy.calibrated_defaults()
    for metrics in (
        {"net_profit": 1.0},
        {
            "net_profit": float("nan"), "stressed_net_expectancy": 1.0,
            "max_drawdown_pct": 1.0, "max_profit_concentration": 0.1,
            "profitable_subperiod_fraction": 1.0, "is_degradation": 0.1,
        },
    ):
        result = evaluate_oos_promotion(
            metrics, policy=policy, search_cost=1, significance=_significance_evidence()
        )
        assert result.verdict is EvidenceVerdict.FAIL
        assert result.reasons == (OOSPromotionFailureCode.POST_DISPATCH_ANALYTICS_DEFECT,)
