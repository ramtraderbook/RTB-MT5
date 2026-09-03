from __future__ import annotations

import dataclasses
import hashlib
import json
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import rtb.orchestrator.driver as production_driver
from rtb.api.routes.campaigns import _professional_evidence_projection
from rtb.campaign.states import CandidateState
from rtb.causality.models import CausalObservation, StrategyCausalityMetadata
from rtb.orchestrator.__main__ import _build_tester_deps, _now_utc_iso
from rtb.orchestrator.models import CandidateArtifacts, OutcomeKind
from rtb.orchestrator.producers import (
    ExploratoryBoundaryExecution,
    OwnedMt5ProfessionalBoundary,
    ProfessionalBoundaryExecution,
    _causal_diagnostic_bundle,
    _professional_journal_date_stamp,
    _professional_journal_path,
)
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
from rtb.storage.evidence import (
    FinalOosRepository,
    ProfessionalAttemptRepository,
    StagedOptimizationRepository,
)
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from rtb.tester.professional_profile import canonical_symbol_contract_sha256
from rtb.tester.receipt import DatasetAttestation, EffectiveTesterConfiguration, PostRunEvidence
from rtb.tester.receipt import TesterExecutionReceipt as ExecutionReceipt
from rtb.tester.tickdata import (
    DatasetWindow,
    EvaluationDatasetManifestV2,
    canonical_evaluation_manifest_json,
    require_evaluation_window,
)
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode
from tests import test_orchestrator_driver as driver
from tests.test_professional_evidence import _profile


@pytest.fixture(autouse=True)
def _professional_evidence_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def test_professional_journal_date_uses_host_local_calendar_day() -> None:
    local_evening = datetime(
        2026, 8, 19, 17, 1, tzinfo=timezone(-timedelta(hours=7))
    )

    assert _professional_journal_date_stamp(local_evening) == "20260819"


def test_production_orchestrator_clock_emits_canonical_evidence_time() -> None:
    value = _now_utc_iso()

    assert value.endswith("Z")
    assert "." not in value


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
    deps = _build_tester_deps(Namespace(no_report=True, tick_pin_terminal_dir=str(tmp_path)))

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

    def read_stream(*args):
        calls.append(args)
        return streamed

    monkeypatch.setattr("rtb.tester.read_owned_tick_stream", read_stream)
    boundary = OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path)

    assert boundary.copy_ticks_range(symbol, "from", "to", -1) is streamed
    assert calls == [(tmp_path / "terminal64.exe", symbol, "from", "to", -1)]


def test_professional_journal_is_the_local_tester_agent_log(tmp_path) -> None:
    assert _professional_journal_path(tmp_path, "20260819") == (
        tmp_path / "Tester" / "Agent-127.0.0.1-3000" / "logs" / "20260819.log"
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
        return object()

    def execute(*_args, **kwargs):
        assert kwargs["independent_observer"] is not None
        captured["log_probe"] = kwargs["log_probe"]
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
    assert captured["log_probe"].__self__ is journal


def test_composition_root_runs_authenticated_wfo_through_pipeline_boundary(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = connect(":memory:")
    campaign, candidate, strategy, _ = driver._setup(
        conn, name="production_wfo", entry_state=CandidateState.GENERATED
    )
    profile = _profile()
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
    )
    pipeline_configs = dataclasses.replace(driver._configs(), true_walk_forward=config)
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
        execution = ProfessionalBoundaryExecution(
            receipt,
            parsed_report.metrics.total_net_profit,
            parsed_report.metrics.total_trades,
            diagnostic,
            parsed_report,
        )
        if kwargs["stage"] == "final-oos" and crash_after_final_oos_seal:
            kwargs["seal_execution_fn"](execution)
            crash_after_final_oos_seal = False
            raise SystemExit("crash after sealed final OOS response")
        return execution

    def exploratory(**kwargs) -> ExploratoryBoundaryExecution:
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

    deps = _build_tester_deps(Namespace(no_report=True), conn, professional_boundary=boundary)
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
    with pytest.raises(RuntimeError, match="crash after WFO attempt before staged seal"):
        driver._run(conn, **run_args)
    assert crashed_wfo_dispatch is not None
    assert conn.execute(
        "SELECT count(*) FROM professional_stage_attempts WHERE candidate_id=? "
        "AND stage='wfo-train-0' AND state='COMMITTED' AND verdict='PASS'",
        (candidate.id,),
    ).fetchone() == (1,)
    first_wfo_stage = next(call for call in calls if call.startswith("wfo-train-"))
    monkeypatch.setattr(StagedOptimizationRepository, "append_sealed", real_append_sealed)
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
