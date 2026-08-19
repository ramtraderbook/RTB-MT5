"""Production composition for authenticated causal and true-WFO evidence."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from rtb.causality.storage import CausalityEvidenceRepository
from rtb.optimization.config import OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.orchestrator.professional import (
    DiagnosticExecution,
    ProfessionalEvidenceCoordinator,
    run_attested_diagnostic,
)
from rtb.storage.campaigns import (
    CandidateCausalAuthorityRepository,
    ExecutionProfileRepository,
)
from rtb.storage.evidence import (
    FinalOosRepository,
    HmacEvidenceAuthority,
    ProfessionalAttemptRepository,
)
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.tester.backtest import (
    execute_attested_diagnostic_backtest,
    make_owned_process_runner,
)
from rtb.tester.profile_probe import copy_ticks_range_readonly
from rtb.tester.receipt import ReservationIdentity, TesterExecutionReceipt
from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal, parse_report
from rtb.walkforward.professional import (
    ForwardMetrics,
    ForwardValidationOutcome,
    FrozenSelection,
    TrainingTrialOutcome,
    build_forward_windows,
    run_resumable_true_walk_forward,
)


@dataclass(frozen=True, slots=True)
class ProfessionalBoundaryExecution:
    receipt: TesterExecutionReceipt
    net_profit: float
    total_trades: int
    diagnostic_log: bytes = b""
    report: BacktestReport | None = None


ProfessionalBoundary = Callable[..., ProfessionalBoundaryExecution]


class OwnedMt5ProfessionalBoundary:
    """Concrete MT5 boundary; missing independent observations fail closed."""

    def __init__(self, *, terminal_data_dir: str | Path, copy_ticks_range=None) -> None:
        self.terminal_data_dir = Path(terminal_data_dir)
        self.copy_ticks_range = copy_ticks_range or copy_ticks_range_readonly

    def __call__(
        self,
        *,
        approved,
        artifacts,
        reservation,
        stage,
        ordinal,
        professional_profile=None,
        **_kwargs,
    ):
        from rtb.tester.attestation import IndependentRunObserver, parse_mql_dependency_plan
        from rtb.tester.tickdata import snapshot_tick_dataset

        profile = professional_profile
        if profile is None:
            raise ValueError("professional MT5 boundary lacks runtime profile projection")
        attempt_id = _kwargs.get("attempt_id")
        if not isinstance(attempt_id, str) or not attempt_id:
            raise ValueError("professional MT5 boundary lacks attempt identity")
        if artifacts.mq5_path is None or not artifacts.mq5_path.is_file():
            raise ValueError("professional MT5 boundary lacks instrumented source authority")
        _probes, manifest = parse_mql_dependency_plan(
            artifacts.mq5_path.read_text(encoding="utf-8")
        )
        journal_path = (
            self.terminal_data_dir / "Tester" / "logs" / f"{datetime.now(UTC):%Y%m%d}.log"
        )
        work_root = Path(artifacts.jobs_cwd or "backend/var/tester_jobs")
        work_dir = work_root / "professional" / attempt_id
        runner = make_owned_process_runner(
            owner_name=f"Global\\rtb-professional-{attempt_id[:16]}",
            terminal_data_dir=self.terminal_data_dir,
            lease_sha256=reservation.canonical_sha256(),
            journal_path=journal_path,
        )
        observer = IndependentRunObserver(
            journal_path,
            self.copy_ticks_range,
            profile.symbol,
            -1,
            reservation.canonical_sha256(),
            attempt_id,
            profile.model,
            manifest,
        )

        def run_owned(*args, **kwargs):
            return __import__("rtb.tester.backtest", fromlist=["run_backtest"]).run_backtest(
                *args, **kwargs, runner=runner, cwd=work_dir
            )

        def owned_evidence():
            if (
                runner.origin is None
                or runner.artifact_evidence is None
                or runner.owned_composite_sha256 is None
            ):
                raise ValueError("owned process did not seal professional evidence")
            return runner.origin, runner.artifact_evidence, runner.owned_composite_sha256

        def dataset_probe(_stage):
            return snapshot_tick_dataset(self.terminal_data_dir, profile.symbol)

        result = execute_attested_diagnostic_backtest(
            approved,
            artifacts.ex5_path,
            profile=profile,
            period=reservation.requested_period,
            from_date=date.fromisoformat(reservation.requested_window_from_utc[:10]),
            to_date=date.fromisoformat(reservation.requested_window_to_utc[:10]),
            reservation_identity=reservation,
            inputs=json.loads(reservation.requested_parameters_json),
            dataset_probe=dataset_probe,
            frame_verifier=None,
            independent_observer=observer,
            log_probe=journal_path.read_bytes,
            owned_evidence_probe=owned_evidence,
            tester_runner=run_owned,
        )
        report = parse_report(result.report_path)
        execution = ProfessionalBoundaryExecution(
            result.receipt,
            report.metrics.total_net_profit,
            report.metrics.total_trades,
            result.diagnostic_log,
            report,
        )
        seal_execution_fn = _kwargs.get("seal_execution_fn")
        if seal_execution_fn is not None:
            seal_execution_fn(execution)
        return execution

    def recover_final_oos_claim(self, *, attempt_id, artifacts, **_kwargs) -> str:
        from rtb.owned_process import OwnedProcessLauncher

        owner_name = f"Global\\rtb-professional-{attempt_id[:16]}"
        if OwnedProcessLauncher().owner_exists(owner_name):
            raise ValueError("claimed final OOS process tree is still owned")
        work_root = Path(artifacts.jobs_cwd or "backend/var/tester_jobs")
        work_dir = work_root / "professional" / attempt_id
        if work_dir.exists() and any(
            path.is_file() and path.suffix.lower() in {".htm", ".html", ".xml"}
            for path in work_dir.rglob("*")
        ):
            raise ValueError("claimed final OOS has a report requiring sealed reconciliation")
        return json.dumps(
            {
                "attempt_id": attempt_id,
                "no_report": True,
                "owner_name": owner_name,
                "process_tree_dead": True,
            },
            sort_keys=True,
            separators=(",", ":"),
        )


def _reservation(
    conn, campaign, candidate, artifacts, parameters, *, stage, ordinal, from_date, to_date
) -> ReservationIdentity:
    authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
    projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
    runtime = ExecutionProfileRepository(conn).runtime_projection(projection.profile_id)
    profile = runtime.runtime_profile
    selected = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
    assert selected.seed is not None
    if GenerationAttemptRepository(conn).code_sha256(selected.attempt_id) != artifacts.code_sha256:
        raise ValueError("selected generation code authority differs from candidate artifact")
    nonce = hashlib.sha256(f"{candidate.candidate_id}:{stage}:{ordinal}".encode()).hexdigest()[:32]
    return ReservationIdentity(
        candidate_id=candidate.candidate_id,
        campaign_id=campaign.campaign_id,
        design_sha256=authority.design_sha256,
        code_sha256=artifacts.code_sha256,
        campaign_profile_sha256=projection.profile_sha256 or "",
        requested_profile_sha256=runtime.runtime_profile_sha256,
        causal_authority_sha256=authority.authority_sha256,
        terminal_id=profile.terminal_id,
        terminal_build=profile.terminal_build,
        dataset_sha256=profile.dataset_sha256,
        model=profile.model,
        requested_period=artifacts.period,
        requested_parameters_json=json.dumps(
            dict(parameters), sort_keys=True, separators=(",", ":"), allow_nan=False
        ),
        requested_window_from_utc=f"{from_date.isoformat()}T00:00:00Z",
        requested_window_to_utc=f"{to_date.isoformat()}T00:00:00Z",
        attempt_nonce=nonce,
        generation_attempt_id=selected.attempt_id,
        generation_seed_sha256=selected.seed.seed_sha256,
        attestation_plan_sha256=selected.seed.plan_sha256,
    )


def build_causal_producer(boundary: ProfessionalBoundary) -> Callable[..., object]:
    def produce(*, conn, approved, campaign, candidate, artifacts, parameters, now_fn):
        authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
        projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        profile = (
            ExecutionProfileRepository(conn)
            .runtime_projection(projection.profile_id)
            .runtime_profile
        )
        reservation = _reservation(
            conn,
            campaign,
            candidate,
            artifacts,
            parameters,
            stage="causality",
            ordinal=1,
            from_date=date.fromisoformat(campaign.train_start_utc[:10]),
            to_date=date.fromisoformat(campaign.validation_end_utc[:10]),
        )
        attempts = ProfessionalAttemptRepository(conn)
        key = os.environ.get("RTB_PROFESSIONAL_EVIDENCE_KEY")
        if not key:
            raise ValueError("professional evidence authority is unavailable")
        evidence_authority = HmacEvidenceAuthority(bytes.fromhex(key))
        coordinator = ProfessionalEvidenceCoordinator(
            CausalityEvidenceRepository(conn, evidence_authority), evidence_authority
        )
        if not attempts.has_authority():
            raise ValueError("professional evidence authority is unavailable")

        def spawn(attempt_id, identity):
            execution = boundary(
                approved=approved,
                artifacts=artifacts,
                profile=identity,
                reservation=identity,
                stage="causality",
                ordinal=1,
                attempt_id=attempt_id,
                professional_profile=profile,
                recorded_at_utc=moment,
            )
            return DiagnosticExecution(execution.receipt, execution.diagnostic_log)

        moment = now_fn()
        return run_attested_diagnostic(
            attempts=attempts,
            coordinator=coordinator,
            candidate_db_id=candidate.id,
            campaign_key=campaign.campaign_id,
            authority=authority,
            reservation=reservation,
            ordinal=1,
            spawn=spawn,
            dispatched_at_utc=moment,
            claimed_at_utc=moment,
            committed_at_utc=moment,
            recorded_at_utc=moment,
        )

    return produce


def _execute_attempt(
    *,
    attempts,
    boundary,
    approved,
    artifacts,
    candidate,
    reservation,
    stage,
    ordinal,
    professional_profile,
    now_fn,
) -> tuple[str, TesterExecutionReceipt, ForwardMetrics]:
    attempt = attempts.reserve_durable(
        candidate_id=candidate.id,
        stage=stage,
        ordinal=ordinal,
        identity=reservation,
        dispatched_at_utc=now_fn(),
    )
    if attempt.state == "COMMITTED":
        saved = attempts.require_passing_attempt(
            attempt_id=attempt.attempt_id, candidate_id=candidate.id, stage=stage
        )
        receipt = TesterExecutionReceipt.from_json(saved.receipt_json or "")
        outcome = json.loads(saved.outcome_json or "{}")
        return (
            saved.attempt_id,
            receipt,
            ForwardMetrics(outcome["net_profit"], outcome["total_trades"]),
        )
    if attempt.execution_claim_token is not None:
        raise ValueError("claimed-uncommitted professional execution requires recovery")
    claim = secrets.token_hex(32)
    attempts.claim_execution_durable(attempt.attempt_id, claim_token=claim, claimed_at_utc=now_fn())
    execution = boundary(
        approved=approved,
        artifacts=artifacts,
        reservation=reservation,
        stage=stage,
        ordinal=ordinal,
        professional_profile=professional_profile,
        recorded_at_utc=now_fn(),
        attempt_id=attempt.attempt_id,
    )
    execution.receipt.require_decisive()
    if execution.receipt.reservation_identity != reservation:
        raise ValueError("professional boundary receipt differs from reservation")
    outcome = json.dumps(
        {
            "net_profit": execution.net_profit,
            "status": "completed",
            "total_trades": execution.total_trades,
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    saved = attempts.commit(
        attempt.attempt_id,
        outcome_json=outcome,
        verdict="PASS",
        receipt=execution.receipt,
        committed_at_utc=now_fn(),
        execution_claim_token=claim,
    )
    return (
        saved.attempt_id,
        execution.receipt,
        ForwardMetrics(execution.net_profit, execution.total_trades),
    )


def _report_payload(report: BacktestReport) -> dict[str, object]:
    return {
        "deals": [
            {**dataclasses.asdict(deal), "time": deal.time.isoformat()}
            for deal in report.deals
        ],
        "metrics": dataclasses.asdict(report.metrics),
        "opening_balance": report.opening_balance,
        "opening_balance_at": (
            report.opening_balance_at.isoformat() if report.opening_balance_at else None
        ),
    }


def _report_from_payload(payload: object) -> BacktestReport:
    if not isinstance(payload, dict):
        raise ValueError("final OOS attempt report is absent")
    try:
        metrics = BacktestMetrics(**payload["metrics"])
        deals = tuple(
            TesterDeal(**{**item, "time": datetime.fromisoformat(item["time"])})
            for item in payload["deals"]
        )
        opened = payload.get("opening_balance_at")
        return BacktestReport(
            metrics,
            deals,
            payload.get("opening_balance"),
            datetime.fromisoformat(opened) if isinstance(opened, str) else None,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("final OOS attempt report is malformed") from exc


def _final_oos_execution_payload(execution: ProfessionalBoundaryExecution) -> str:
    if execution.report is None:
        raise ValueError("professional final OOS execution has no parsed report")
    return json.dumps(
        {
            "net_profit": execution.net_profit,
            "receipt": json.loads(execution.receipt.canonical_json()),
            "report": _report_payload(execution.report),
            "total_trades": execution.total_trades,
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _final_oos_execution_from_payload(payload_json: str) -> ProfessionalBoundaryExecution:
    try:
        payload = json.loads(payload_json)
        receipt = TesterExecutionReceipt.from_json(
            json.dumps(payload["receipt"], sort_keys=True, separators=(",", ":"))
        )
        report = _report_from_payload(payload["report"])
        execution = ProfessionalBoundaryExecution(
            receipt,
            float(payload["net_profit"]),
            int(payload["total_trades"]),
            report=report,
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("sealed final OOS recovery is malformed") from exc
    if (execution.net_profit, execution.total_trades) != (
        report.metrics.total_net_profit,
        report.metrics.total_trades,
    ):
        raise ValueError("sealed final OOS recovery report differs")
    return execution


def build_final_oos_producer(boundary: ProfessionalBoundary) -> Callable[..., BacktestReport]:
    """Own the single profile-bound final OOS execution before ingestion."""

    def produce(*, conn, approved, campaign, candidate, artifacts, parameters, now_fn):
        projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        profile = (
            ExecutionProfileRepository(conn)
            .runtime_projection(projection.profile_id)
            .runtime_profile
        )
        reservation = _reservation(
            conn,
            campaign,
            candidate,
            artifacts,
            parameters,
            stage="final-oos",
            ordinal=1,
            from_date=date.fromisoformat(campaign.oos_start_utc[:10]),
            to_date=date.fromisoformat(campaign.oos_end_utc[:10]),
        )
        attempts = ProfessionalAttemptRepository(conn)
        final_oos = FinalOosRepository(conn)
        if not attempts.has_authority():
            raise ValueError("professional evidence authority is unavailable")
        final_oos.reserve_campaign_attempt(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            ordinal=1,
            identity=reservation,
            dispatched_at_utc=now_fn(),
        )
        attempt = final_oos.active_attempt(
            campaign_id=campaign.id, candidate_id=candidate.id
        )
        reservation = ReservationIdentity(**json.loads(attempt.identity_json))
        if attempt.state == "COMMITTED":
            saved = attempts.require_passing_attempt(
                attempt_id=attempt.attempt_id,
                candidate_id=candidate.id,
                stage="final-oos",
            )
            receipt = TesterExecutionReceipt.from_json(saved.receipt_json or "")
            if receipt.reservation_identity != reservation:
                raise ValueError("committed final OOS receipt owner differs")
            outcome = json.loads(saved.outcome_json or "{}")
            if outcome.get("status") != "completed" or (
                outcome.get("report_sha256") != receipt.report_sha256
            ):
                raise ValueError("committed final OOS outcome binding differs")
            return _report_from_payload(outcome.get("report"))
        execution: ProfessionalBoundaryExecution | None = None
        if attempt.execution_claim_token is not None:
            sealed = final_oos.sealed_payload(attempt.attempt_id)
            if sealed is not None:
                execution = _final_oos_execution_from_payload(sealed)
            else:
                recover = getattr(boundary, "recover_final_oos_claim", None)
                if recover is None:
                    raise ValueError(
                        "claimed-uncommitted final OOS requires explicit recovery"
                    )
                proof_json = recover(
                    attempt_id=attempt.attempt_id,
                    approved=approved,
                    artifacts=artifacts,
                    reservation=reservation,
                )
                replacement_identity = _reservation(
                    conn,
                    campaign,
                    candidate,
                    artifacts,
                    parameters,
                    stage="final-oos",
                    ordinal=attempt.ordinal + 1,
                    from_date=date.fromisoformat(campaign.oos_start_utc[:10]),
                    to_date=date.fromisoformat(campaign.oos_end_utc[:10]),
                )
                attempt = final_oos.abandon_and_replace(
                    campaign_id=campaign.id,
                    candidate_id=candidate.id,
                    attempt_id=attempt.attempt_id,
                    proof_json=proof_json,
                    replacement_identity=replacement_identity,
                    recorded_at_utc=now_fn(),
                )
                reservation = replacement_identity
        if execution is None:
            claim = secrets.token_hex(32)
            attempt = attempts.claim_execution_durable(
                attempt.attempt_id,
                claim_token=claim,
                claimed_at_utc=now_fn(),
            )

            def seal_execution(value: ProfessionalBoundaryExecution) -> None:
                final_oos.append_sealed(
                    attempt_id=attempt.attempt_id,
                    payload_json=_final_oos_execution_payload(value),
                    recorded_at_utc=now_fn(),
                )

            execution = boundary(
                approved=approved,
                artifacts=artifacts,
                reservation=reservation,
                stage="final-oos",
                ordinal=attempt.ordinal,
                professional_profile=profile,
                recorded_at_utc=now_fn(),
                attempt_id=attempt.attempt_id,
                seal_execution_fn=seal_execution,
            )
            seal_execution(execution)
        claim = attempt.execution_claim_token
        if claim is None:
            raise ValueError("final OOS recovery lost execution ownership")
        execution.receipt.require_decisive()
        if execution.receipt.reservation_identity != reservation:
            raise ValueError("professional final OOS receipt differs from reservation")
        if execution.report is None or (
            execution.report.metrics.total_net_profit,
            execution.report.metrics.total_trades,
        ) != (execution.net_profit, execution.total_trades):
            raise ValueError("professional final OOS report differs from execution outcome")
        outcome = json.dumps(
            {
                "report": _report_payload(execution.report),
                "report_sha256": execution.receipt.report_sha256,
                "status": "completed",
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        attempts.commit(
            attempt.attempt_id,
            outcome_json=outcome,
            verdict="PASS",
            receipt=execution.receipt,
            committed_at_utc=max(
                now_fn(),
                execution.receipt.recorded_at_utc,
                attempt.execution_claimed_at_utc or attempt.dispatched_at_utc,
            ),
            execution_claim_token=claim,
        )
        return execution.report

    return produce


def build_true_walk_forward_producer(boundary: ProfessionalBoundary) -> Callable[..., object]:
    def produce(
        *,
        conn,
        approved,
        campaign,
        candidate,
        artifacts,
        parameters,
        config,
        optimization_config: OptimizationConfig,
        now_fn,
    ):
        windows = build_forward_windows(
            campaign.train_start_utc[:10], campaign.oos_start_utc[:10], config
        )
        attempts = ProfessionalAttemptRepository(conn)
        if not attempts.has_authority():
            raise ValueError("professional evidence authority is unavailable")
        grid = generate_optimization_grid(parameters, optimization_config)
        projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        profile = (
            ExecutionProfileRepository(conn)
            .runtime_projection(projection.profile_id)
            .runtime_profile
        )
        ordinal_by_parameters = {
            json.dumps(dict(point.params), sort_keys=True, separators=(",", ":")): point.index + 1
            for point in grid
        }

        def trial_plan(_window):
            return tuple(dict(point.params) for point in grid)

        def train(window, point):
            ordinal = ordinal_by_parameters[
                json.dumps(dict(point), sort_keys=True, separators=(",", ":"))
            ]
            reservation = _reservation(
                conn,
                campaign,
                candidate,
                artifacts,
                point,
                stage=f"wfo-train-{window.index}",
                ordinal=ordinal,
                from_date=date.fromisoformat(window.train_from),
                to_date=date.fromisoformat(window.train_to),
            )
            attempt_id, receipt, metrics = _execute_attempt(
                attempts=attempts,
                boundary=boundary,
                approved=approved,
                artifacts=artifacts,
                candidate=candidate,
                reservation=reservation,
                stage=f"wfo-train-{window.index}",
                ordinal=ordinal,
                professional_profile=profile,
                now_fn=now_fn,
            )
            return TrainingTrialOutcome(metrics, receipt.canonical_sha256(), attempt_id)

        def select(window, trials):
            selected = max(
                trials,
                key=lambda item: (
                    item.outcome.metrics.net_profit,
                    json.dumps(dict(item.parameters), sort_keys=True, separators=(",", ":")),
                ),
            )
            digest = hashlib.sha256(
                json.dumps(
                    [
                        {
                            "parameters": dict(item.parameters),
                            "receipt_sha256": item.outcome.receipt_sha256,
                        }
                        for item in trials
                    ],
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
            ).hexdigest()
            return FrozenSelection(
                dict(selected.parameters), window.train_from, window.train_to, digest
            )

        def validate(window, point: Mapping[str, object]):
            reservation = _reservation(
                conn,
                campaign,
                candidate,
                artifacts,
                point,
                stage=f"wfo-validate-{window.index}",
                ordinal=1,
                from_date=date.fromisoformat(window.validation_from),
                to_date=date.fromisoformat(window.validation_to),
            )
            attempt_id, receipt, metrics = _execute_attempt(
                attempts=attempts,
                boundary=boundary,
                approved=approved,
                artifacts=artifacts,
                candidate=candidate,
                reservation=reservation,
                stage=f"wfo-validate-{window.index}",
                ordinal=1,
                professional_profile=profile,
                now_fn=now_fn,
            )
            return ForwardValidationOutcome(metrics, receipt.canonical_sha256(), attempt_id)

        return run_resumable_true_walk_forward(
            conn,
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            config=config,
            windows=windows,
            trial_plan_fn=trial_plan,
            train_trial_fn=train,
            select_fn=select,
            evaluate_fn=validate,
            now_fn=now_fn,
            attempt_repository=attempts,
        )

    return produce
