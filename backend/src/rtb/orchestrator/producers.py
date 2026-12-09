"""Compose owned Model1 selection and authenticated Model4 evidence."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from rtb.campaign.staged_optimization_gate import (
    require_funnel_selection_authority,
    require_staged_decisive_authority,
)
from rtb.causal_manifest import require_valid_causal_manifest
from rtb.causality.models import CausalityVerdict, CausalObservation, StrategyCausalityMetadata
from rtb.causality.storage import CausalityEvidenceRepository
from rtb.dependency_timeframes import has_relative_declarations
from rtb.fidelity import ExecutionFidelityPolicy, RevalidationOutcome
from rtb.operator_jobs.progress import claim_attribution_from_environment
from rtb.optimization.config import OptimizationConfig, PromotionPolicyV1
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult
from rtb.optimization.objective import DEFAULT_OBJECTIVE_NAME, objective_from_config
from rtb.optimization.profile_config import AutomaticProfileConfig
from rtb.optimization.profile_plan import frozen_profile_plan
from rtb.orchestrator.models import (
    CandidateArtifacts,
    OperatorDecisionRequiredError,
    TrueWalkForwardInconclusiveError,
    WinnerRevalidationTechnicalInconclusiveError,
)
from rtb.orchestrator.professional import (
    DiagnosticExecution,
    ProfessionalEvidenceCoordinator,
    run_attested_diagnostic,
)
from rtb.orchestrator.staged_optimization import (
    execute_existing_staged_dispatch,
    run_funnel_selection,
    run_staged_optimization,
)
from rtb.robustness.costs import CostCoverageError
from rtb.storage.campaigns import (
    CandidateCausalAuthorityRepository,
    ExecutionProfileRepository,
)
from rtb.storage.db import transaction
from rtb.storage.divergence_decisions import (
    DIVERGENCE_CANONICAL_BUDGET_BYTES,
    DIVERGENCE_MAX_COLLECTION_ITEMS,
    DIVERGENCE_MAX_NESTING,
    DIVERGENCE_MAX_NODES,
    DivergenceDecisionRepository,
)
from rtb.storage.evidence import (
    FinalOosRepository,
    ProfessionalAttemptRepository,
    StagedOptimizationRepository,
    load_professional_evidence_authority,
)
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.tester.attestation import (
    DailyBidExtrema,
    MarketDivergenceEvidence,
    TickStreamEvidence,
)
from rtb.tester.backtest import (
    execute_attested_diagnostic_backtest,
    make_owned_process_runner,
)
from rtb.tester.exploratory import (
    ExploratoryExecutionReceipt,
    ExploratoryReservation,
    execute_exploratory_backtest,
)
from rtb.tester.receipt import (
    EffectiveRunInputs,
    EffectiveTesterConfiguration,
    ReservationIdentity,
    TesterExecutionReceipt,
)
from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal, TesterOrder, parse_report
from rtb.tester.tick_divergence import (
    DailyReachability,
    DivergenceWeights,
    ExposureOperation,
    analyze_exposure,
    calculate_divergence_weights,
)
from rtb.walkforward.professional import (
    ForwardMetrics,
    ForwardValidationOutcome,
    FrozenSelection,
    TrainingTrialOutcome,
    build_forward_windows,
    run_resumable_true_walk_forward,
)


@dataclass(frozen=True, slots=True)
class ProfessionalMarketDivergence:
    """Closed-bar-only, upper-bound assessment of validated market divergence."""

    evidence: object
    exposure: tuple[dict[str, object], ...]
    weights: DivergenceWeights


@dataclass(frozen=True, slots=True)
class ProfessionalBoundaryExecution:
    receipt: TesterExecutionReceipt
    net_profit: float
    total_trades: int
    diagnostic_log: bytes = b""
    report: BacktestReport | None = None
    market_divergence: ProfessionalMarketDivergence | None = None


@dataclass(frozen=True, slots=True)
class ExploratoryBoundaryExecution:
    receipt: ExploratoryExecutionReceipt
    report: BacktestReport


def professional_attempt_work_dir(
    jobs_cwd: str | Path | None, attempt_id: str
) -> Path:
    """The ONE program-owned work directory of one professional attempt.

    Both halves of the integration resolve this through the same function: the
    boundary that writes the attempt's artifacts, and the driver that retains the
    attempt's evidence once its execution has been committed. A second copy of the
    expression is how the two would silently disagree about where a decisive run's
    report lives, so there is exactly one.
    """
    return Path(jobs_cwd or "backend/var/tester_jobs") / "professional" / attempt_id


def professional_attempt_report_path(
    jobs_cwd: str | Path | None, attempt_id: str
) -> Path:
    """The report file the MT5 tester writes for one professional attempt."""
    return professional_attempt_work_dir(jobs_cwd, attempt_id) / "report.htm"


def _professional_journal_path(terminal_data_dir: Path, date_stamp: str) -> Path:
    """Return the local tester agent journal that owns EA ``Print`` frames."""
    return terminal_data_dir / "Tester" / "Agent-127.0.0.1-3000" / "logs" / f"{date_stamp}.log"


def _professional_journal_date_stamp(observed_at: datetime | None = None) -> str:
    """Match MT5's host-local daily journal rotation, not UTC rollover."""
    local_time = observed_at or datetime.now().astimezone()
    return f"{local_time:%Y%m%d}"


def _professional_rotating_journal(
    terminal_data_dir: Path,
    *,
    local_date_provider: Callable[[], date] | None = None,
    path_resolver: Callable[[date], Path] | None = None,
):
    """Create the one host-local journal reader shared by a professional run."""
    from rtb.tester.journal import RotatingJournal

    return RotatingJournal(
        path_resolver or (
            lambda day: _professional_journal_path(terminal_data_dir, f"{day:%Y%m%d}")
        ),
        local_date_provider or (lambda: datetime.now().astimezone().date()),
        journal_mode="replace",
    )


def _causal_diagnostic_bundle(
    *,
    attempt_id: str,
    reservation: ReservationIdentity,
    receipt: TesterExecutionReceipt,
    observations: tuple[object, ...],
    manifest: tuple[tuple[str, str, int], ...],
) -> bytes:
    from rtb.tester.attestation import DependencyObservation

    typed = tuple(item for item in observations if isinstance(item, DependencyObservation))
    try:
        require_valid_causal_manifest(manifest)
    except ValueError as exc:
        raise ValueError("causal dependency manifest is invalid") from exc
    if len(typed) != len(observations) or len(typed) != len(manifest):
        raise ValueError("causal dependency observations are incomplete")
    if any(
        (item.indicator, item.timeframe) != (indicator, timeframe)
        for item, (indicator, timeframe, _required_warmup_bars) in zip(
            typed, manifest, strict=True
        )
    ):
        raise ValueError("causal dependency observations do not match manifest")

    if typed:
        from rtb.broker_clock import BrokerClock, broker_local_to_utc
        from rtb.tester.profile import TesterExecutionProfile

        try:
            receipt.require_decisive()
            profile = TesterExecutionProfile.from_json(receipt.requested_profile_json)
            if profile.canonical_sha256() != receipt.requested_profile_sha256:
                raise ValueError("receipt profile digest differs")
            if receipt.effective.timezone != profile.clock.reference():
                raise ValueError("receipt effective clock differs from frozen profile")
            clock = BrokerClock.from_reference(profile.clock.reference())
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("authenticated receipt/profile broker clock is unavailable") from exc

    def canonical_utc(value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            utc = (
                broker_local_to_utc(parsed, clock)
                if parsed.tzinfo is None
                else parsed.astimezone(UTC)
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "dependency timestamp is invalid under the frozen broker clock"
            ) from exc
        return utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    if any(not item.available for item in typed):
        raise ValueError("causal dependency source is unavailable")

    metadata = StrategyCausalityMetadata(
        max((item[2] for item in manifest), default=0),
        min((item.available_warmup_bars for item in typed), default=0),
        tuple(
            CausalObservation(
                item.indicator,
                item.timeframe,
                canonical_utc(item.source_open),
                canonical_utc(item.source_close),
                canonical_utc(item.source_close),
                canonical_utc(item.decision_server_time),
                item.available_warmup_bars,
            )
            for item in typed
        ),
        broker_clock=clock if typed else None,
    )
    return json.dumps(
        {
            "attempt_id": attempt_id,
            "metadata": json.loads(metadata.canonical_json()),
            "receipt_sha256": receipt.canonical_sha256(),
            "reservation_sha256": reservation.canonical_sha256(),
            "schema": "rtb.attested-diagnostic/v3" if typed else "rtb.attested-diagnostic/v2",
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def _persisted_evaluation_mode(conn, candidate) -> str:
    """Read the candidate-bound design; runtime kwargs are not execution authority."""
    from rtb.flow.models import StrategyDesign
    from rtb.storage.strategy_designs import StrategyDesignRepository

    record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    if record is None:
        raise ValueError("candidate evaluation mode authority is unavailable")
    try:
        return StrategyDesign.model_validate_json(record.design_json).execution.evaluate_on.value
    except (TypeError, ValueError) as exc:
        raise ValueError("candidate evaluation mode authority is malformed") from exc


def _analyze_closed_bar_divergence(
    report: BacktestReport, evidence: object,
) -> ProfessionalMarketDivergence:
    """Use Orders conservatively; unavailable lifecycle proof is never classified safe."""
    reachability = getattr(evidence, "reachability", None)
    independent = getattr(evidence, "independent", None)
    if not isinstance(reachability, tuple) or independent is None:
        raise ValueError("validated market divergence evidence is malformed")
    operations = tuple(
        ExposureOperation(
            str(order.ticket), order.time.replace(tzinfo=UTC), None,
            (order.price, order.stop_loss, order.take_profit),  # type: ignore[arg-type]
            evidence_complete=False,
        )
        for order in report.orders
    )
    exposure_facts = tuple(
        _exposure_fact(item, operations) if report.orders_evidence_complete else {
            **_exposure_fact(item, ()),
            "potentially_exposed_ids": ["orders-evidence-unavailable"],
            "no_exposure": False,
        }
        for item in reachability
    )
    exposed = {
        identifier
        for item in exposure_facts
        for identifier in item["potentially_exposed_ids"]
    }
    weights = calculate_divergence_weights(
        report.metrics.total_net_profit,
        report.metrics.gross_profit,
        report.metrics.gross_loss,
        (deal.profit for deal in report.deals if str(deal.order) in exposed),
    )
    unexposed_days = [
        str(item["divergent_day"])
        for item in exposure_facts
        if item["no_exposure"] is True
    ]
    exposure = tuple(item for item in exposure_facts if item["no_exposure"] is not True)
    if unexposed_days:
        exposure += ({
            "no_exposure": True,
            "operations": [],
            "potentially_exposed_ids": [],
            "unexposed_divergent_days": unexposed_days,
        },)
    return ProfessionalMarketDivergence(evidence, exposure, weights)


def _exposure_fact(reachability, operations: tuple[ExposureOperation, ...]) -> dict[str, object]:
    """Persist closed-bar reachability with only observed operation facts."""
    day_start = datetime.fromisoformat(reachability.day).replace(tzinfo=UTC)
    day_end = day_start + timedelta(days=1)
    active = tuple(
        operation
        for operation in operations
        if operation.opened_at < day_end
        and (operation.closed_at is None or operation.closed_at >= day_start)
    )
    analysis = analyze_exposure(reachability.day, reachability, active)
    return {
        "divergent_day": reachability.day,
        "owned_extrema": {
            "bid_min": reachability.source_bid_min,
            "bid_max": reachability.source_bid_max,
            "ask_min": reachability.source_ask_min,
            "ask_max": reachability.source_ask_max,
        },
        "independent_extrema": {
            "bid_min": reachability.independent_bid_min,
            "bid_max": reachability.independent_bid_max,
            "ask_min": reachability.independent_ask_min,
            "ask_max": reachability.independent_ask_max,
        },
        "operations": [
            {
                "operation_id": operation.operation_id,
                "opened_at_utc": operation.opened_at.isoformat().replace("+00:00", "Z"),
                "closed_at_utc": (
                    operation.closed_at.isoformat().replace("+00:00", "Z")
                    if operation.closed_at is not None else None
                ),
                "active_levels": {
                    "entry": operation.active_levels[0] if operation.active_levels else None,
                    "exit": None,
                    "stop_loss": (
                        operation.active_levels[1] if len(operation.active_levels) > 1 else None
                    ),
                    "take_profit": (
                        operation.active_levels[2] if len(operation.active_levels) > 2 else None
                    ),
                },
                "evidence_complete": operation.evidence_complete,
                "reachability": (
                    "potentially_exposed"
                    if operation.operation_id in analysis.potentially_exposed_ids
                    else "not_reachable"
                ),
            }
            for operation in active
        ],
        "potentially_exposed_ids": list(analysis.potentially_exposed_ids),
        "no_exposure": analysis.no_exposure,
    }


ProfessionalBoundary = Callable[..., ProfessionalBoundaryExecution]


_DIVERGENCE_ANALYZER_TYPES = (
    DailyBidExtrema,
    DailyReachability,
    DivergenceWeights,
    MarketDivergenceEvidence,
    TickStreamEvidence,
)


class _DivergencePrimitiveCanonicalizer:
    """Build one primitive tree while charging the storage canonical budget."""

    def __init__(self) -> None:
        self._bytes = 0
        self._nodes = 0

    def convert(self, value: object) -> object:
        return self._convert(value, depth=0)

    def _charge(self, token: str) -> None:
        self._bytes += len(token.encode("utf-8"))
        if self._bytes > DIVERGENCE_CANONICAL_BUDGET_BYTES:
            raise ValueError("divergence material exceeds the total canonical byte budget")

    def _enter_node(self, depth: int) -> None:
        if depth > DIVERGENCE_MAX_NESTING:
            raise ValueError("divergence payload nesting exceeds the production limit")
        self._nodes += 1
        if self._nodes > DIVERGENCE_MAX_NODES:
            raise ValueError("divergence payload node count exceeds the production limit")

    def _convert(self, value: object, *, depth: int) -> object:
        self._enter_node(depth)
        if type(value) in _DIVERGENCE_ANALYZER_TYPES:
            fields = dataclasses.fields(value)
            if len(fields) > DIVERGENCE_MAX_COLLECTION_ITEMS:
                raise ValueError("divergence analyzer collection exceeds the production limit")
            self._charge("{")
            result: dict[str, object] = {}
            for index, field in enumerate(sorted(fields, key=lambda item: item.name)):
                if index:
                    self._charge(",")
                self._charge(json.dumps(field.name, ensure_ascii=False))
                self._charge(":")
                result[field.name] = self._convert(getattr(value, field.name), depth=depth + 1)
            self._charge("}")
            return result
        if type(value) is tuple or isinstance(value, list):
            if len(value) > DIVERGENCE_MAX_COLLECTION_ITEMS:
                raise ValueError("divergence analyzer collection exceeds the production limit")
            self._charge("[")
            result_list: list[object] = []
            for index, item in enumerate(value):
                if index:
                    self._charge(",")
                result_list.append(self._convert(item, depth=depth + 1))
            self._charge("]")
            return result_list
        if type(value) is dict:
            if len(value) > DIVERGENCE_MAX_COLLECTION_ITEMS or not all(
                type(key) is str for key in value
            ):
                raise ValueError("divergence analyzer payload is not strict primitive material")
            self._charge("{")
            result_dict: dict[str, object] = {}
            for index, key in enumerate(sorted(value)):
                if index:
                    self._charge(",")
                self._charge(json.dumps(key, ensure_ascii=False))
                self._charge(":")
                result_dict[key] = self._convert(value[key], depth=depth + 1)
            self._charge("}")
            return result_dict
        if value is None or type(value) in {str, bool, int, float}:
            try:
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "divergence analyzer payload is not strict primitive material"
                ) from exc
            self._charge(encoded)
            return value
        raise ValueError("divergence analyzer payload is not strict primitive material")


def _canonicalize_divergence_value(value: object) -> object:
    """Convert sanctioned analyzer records into one bounded primitive JSON tree."""
    return _DivergencePrimitiveCanonicalizer().convert(value)


def _diagnostic_divergence(execution: ProfessionalBoundaryExecution) -> dict[str, object] | None:
    divergence = execution.market_divergence
    if divergence is None:
        return None
    material = _canonicalize_divergence_value({
        "source_evidence": divergence.evidence,
        "divergence": divergence.weights,
        "exposure": divergence.exposure,
    })
    assert type(material) is dict
    return material


def _record_market_divergence(
    conn, *, candidate_id: int, attempt_id: str, stage: str, ordinal: int,
    execution: ProfessionalBoundaryExecution, recorded_at_utc: str,
):
    """Append a divergence incident after its professional attempt is durable."""
    material = _diagnostic_divergence(execution)
    if material is None:
        return None
    return DivergenceDecisionRepository(conn).record_incident(
        candidate_id=candidate_id,
        attempt_id=attempt_id,
        stage=stage,
        ordinal=ordinal,
        source_evidence=material["source_evidence"],
        divergence=material["divergence"],
        exposure=material["exposure"],
        recorded_at_utc=recorded_at_utc,
    )


def build_optimization_producer(
    boundary: ProfessionalBoundary,
    *,
    dispatch_id: str | None = None,
    reserve_execution_fn: Callable[[str, str], None] | None = None,
) -> Callable[..., object]:
    """Freeze Model1 selection for funnel-v1 or run the legacy decisive shortlist."""

    def produce(
        *,
        conn,
        approved,
        campaign,
        candidate,
        artifacts,
        parameters,
        config,
        execution_fidelity=None,
        now_fn,
    ):
        attempts = ProfessionalAttemptRepository(conn)
        if not attempts.has_authority():
            raise ValueError("professional evidence authority is unavailable")
        projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        runtime_projection = ExecutionProfileRepository(conn).runtime_projection(
            projection.profile_id
        )
        profile = runtime_projection.runtime_profile
        profile_plan = None
        if isinstance(config, AutomaticProfileConfig):
            if candidate.lineage_strategy_id != config.strategy_id:
                raise ValueError("automatic profile strategy reference differs from candidate")
            profile_plan = frozen_profile_plan(
                StagedOptimizationRepository(conn), candidate.id, parameters, config,
            )
        grid = (profile_plan.grid() if profile_plan is not None
                else generate_optimization_grid(parameters, config))
        by_parameters = {
            json.dumps(dict(point.params), sort_keys=True, separators=(",", ":")): point
            for point in grid
        }
        bounds = {
            axis.name: (
                str(min(point.params[axis.name] for point in grid)),
                str(max(point.params[axis.name] for point in grid)),
            )
            for axis in config.axes
        } if profile_plan is None else profile_plan.normalization_bounds()
        policy = PromotionPolicyV1(
            config.promotion_quantum,
            bounds,
            config.promotion_plateau_radius,
            config.promotion_plateau_epsilon,
            config.promotion_minimum_neighbours,
            config.promotion_shortlist_k,
            config.promotion_minimum_k,
            DEFAULT_OBJECTIVE_NAME,
            **({"plateau_version": "zone-median-v2",
                "diversity_version": "normalized-farthest-floor-v2",
                "second_floor_fraction": "0.5"}
               if getattr(config, "promotion_rule", None) == "zone-median-v2" else {}),
        )
        selected_generation = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
        explore = getattr(boundary, "execute_exploratory", None)
        if not callable(explore):
            raise ValueError("professional boundary lacks owned Model1 exploratory execution")
        objective = objective_from_config(config)

        def _report_causes(drawdown, score):
            from rtb.orchestrator.profile_evidence_binding import scalar_cause_annotations

            return scalar_cause_annotations({"max_drawdown": drawdown}, score is not None)

        def execute(stage, point_parameters, dispatch):
            point = by_parameters[
                json.dumps(dict(point_parameters), sort_keys=True, separators=(",", ":"))
            ]
            if stage == "SCREENING_MODEL1_M1_OHLC":
                subject = (
                    f"funnel-selection;candidate={candidate.candidate_id};"
                    f"point={point.index};dispatch={dispatch.dispatch_id}"
                )
                execution = explore(
                    approved=approved, artifacts=artifacts, candidate=candidate,
                    campaign=campaign, parameters=point.params, dispatch=dispatch,
                    generation=selected_generation, professional_profile=profile,
                    from_date=date.fromisoformat(campaign.train_start_utc[:10]),
                    to_date=date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1),
                    recorded_at_utc=now_fn(),
                    before_dispatch=(
                        None if reserve_execution_fn is None
                        else lambda: reserve_execution_fn("MODEL1", subject)
                    ),
                )
                execution.receipt.require_non_decisive()
                from rtb.orchestrator.staged_screening_metrics import screening_report_metrics

                metrics = execution.report.metrics
                score = objective(OptimizationPointResult(
                    point.index, point.offsets, metrics.total_net_profit,
                    metrics.max_drawdown, metrics.total_trades,
                ))
                return (
                    {"max_drawdown": metrics.max_drawdown,
                     "net_profit": metrics.total_net_profit,
                     "objective": score if score is not None else "0",
                     "selectable": score is not None,
                     "total_trades": metrics.total_trades,
                     **screening_report_metrics(execution.report),
                     **({"report_metric_causes": _report_causes(metrics.max_drawdown, score)}
                        if isinstance(config, AutomaticProfileConfig) else {})},
                    json.loads(execution.receipt.canonical_json()),
                )
            ordinal = int(json.loads(dispatch.identity_json)["professional_ordinal"])
            reservation = _reservation(
                conn, campaign, candidate, artifacts, point.params,
                stage="optimization", ordinal=ordinal,
                from_date=date.fromisoformat(campaign.train_start_utc[:10]),
                to_date=date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1),
            )
            attempt_id, receipt, metrics = _execute_attempt(
                conn=conn, attempts=attempts, boundary=boundary, approved=approved,
                artifacts=artifacts, candidate=candidate, reservation=reservation,
                stage="optimization", ordinal=ordinal, professional_profile=profile,
                now_fn=now_fn,
            )
            saved_outcome = json.loads(
                attempts.require_passing_attempt(
                    attempt_id=attempt_id, candidate_id=candidate.id, stage="optimization"
                ).outcome_json or "{}"
            )
            saved_attempt = attempts.require_passing_attempt(
                attempt_id=attempt_id, candidate_id=candidate.id, stage="optimization"
            )
            saved_outcome.pop("_pass_authority", None)
            point_result = OptimizationPointResult(
                point.index, point.offsets, metrics.net_profit,
                saved_outcome["max_drawdown"], metrics.total_trades,
            )
            score = objective(point_result)
            return (
                {"attempt_id": attempt_id,
                 "attempt_outcome_sha256": hashlib.sha256(
                     (saved_attempt.outcome_json or "").encode()
                 ).hexdigest(),
                 "metrics": {
                     "max_drawdown": saved_outcome["max_drawdown"],
                     "net_profit": metrics.net_profit,
                     "total_trades": metrics.total_trades,
                 },
                 "objective": score, "receipt_sha256": receipt.canonical_sha256(),
                 "reservation_sha256": receipt.reservation_identity.canonical_sha256(),
                 "selectable": score is not None,
                 **({"report_metric_causes": _report_causes(saved_outcome["max_drawdown"], score)}
                    if isinstance(config, AutomaticProfileConfig) else {})},
                json.loads(receipt.canonical_json()),
            )

        def screening_loss():
            from rtb.campaign.staged_optimization_gate import (
                require_profile_bound_optimization_loss,
            )
            return require_profile_bound_optimization_loss(
                conn, candidate, config,
                Path(artifacts.jobs_cwd or "backend/var/tester_jobs") / "exploratory",
            )

        decisive_end = date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1)
        if dispatch_id is not None:
            return execute_existing_staged_dispatch(
                StagedOptimizationRepository(conn), candidate_id=candidate.id,
                dispatch_id=dispatch_id, execute=execute, now_fn=now_fn,
            )
        if execution_fidelity is not None:
            return run_funnel_selection(
                StagedOptimizationRepository(conn), candidate_id=candidate.id,
                points=tuple(dict(point.params) for point in grid), policy=policy,
                execute=execute, now_fn=now_fn,
                minimum_trades_per_point=config.min_trades_per_point,
                screening_loss_validator=screening_loss,
                **({"profile_plan": profile_plan.envelope()} if profile_plan is not None else {}),
            )
        return run_staged_optimization(
            StagedOptimizationRepository(conn), candidate_id=candidate.id,
            points=tuple(dict(point.params) for point in grid), policy=policy,
            execute=execute, now_fn=now_fn,
            minimum_trades_per_point=config.min_trades_per_point,
            screening_loss_validator=screening_loss,
            **({"profile_plan": profile_plan.envelope()} if profile_plan is not None else {}),
            decisive_context={
                "profile_sha256": runtime_projection.runtime_profile_sha256,
                "window_from_utc": f"{campaign.train_start_utc[:10]}T00:00:00Z",
                "window_to_utc": decisive_end.strftime("%Y-%m-%dT00:00:00Z"),
            },
        )

    return produce


def _limit_dispatch_kwargs(artifacts: CandidateArtifacts, custody: dict) -> dict:
    """Transport an already-selected build pin without granting proof authority."""
    from rtb.tester.pending_registry import PendingRegistryRefusal

    expected = getattr(artifacts, "verified_limit_ex5_sha256", None)
    if expected is None:
        return {}
    if (type(expected) is not str or len(expected) != 64
            or any(c not in "0123456789abcdef" for c in expected)):
        raise PendingRegistryRefusal("LIMIT dispatch has an invalid verified EX5 digest")
    if custody.get("pending_registry_authority") is None:
        raise PendingRegistryRefusal("LIMIT dispatch requires captured pending custody")
    return {"require_limit_completion": True, "expected_limit_ex5_sha256": expected}


class OwnedMt5ProfessionalBoundary:
    """Concrete MT5 boundary; missing independent observations fail closed."""

    def __init__(
        self,
        *,
        terminal_data_dir: str | Path,
        copy_ticks_range=None,
        progress=None,
        tester_timeout_seconds: float = 300.0,
        m1_tester_timeout_seconds: float = 300.0,
    ) -> None:
        if (
            isinstance(tester_timeout_seconds, bool)
            or not isinstance(tester_timeout_seconds, (int, float))
            or not math.isfinite(tester_timeout_seconds)
            or tester_timeout_seconds <= 0
        ):
            raise ValueError("tester_timeout_seconds must be finite positive seconds")
        self.terminal_data_dir = Path(terminal_data_dir)
        self.progress = progress
        self._tester_timeout_seconds = float(tester_timeout_seconds)
        from rtb.orchestrator.models import _require_m1_tester_timeout_seconds

        self._m1_tester_timeout_seconds = _require_m1_tester_timeout_seconds(
            m1_tester_timeout_seconds
        )
        if copy_ticks_range is None:
            from rtb.tester import read_owned_tick_stream
            from rtb.tester.attestation import IndependentTickEvidenceReader

            terminal_path = self.terminal_data_dir / "terminal64.exe"
            def read_ticks(symbol, start, end, flags, timeframe=None, *, owned_segments=None):
                return read_owned_tick_stream(
                    terminal_path,
                    symbol,
                    start,
                    end,
                    flags,
                    timeout=self._independent_tick_timeout_seconds(),
                    **({"timeframe": timeframe} if timeframe is not None else {}),
                    **({"owned_segments": owned_segments} if owned_segments is not None else {}),
                    **({"on_progress": self.progress.advance} if self.progress is not None else {}),
                )

            self.copy_ticks_range = IndependentTickEvidenceReader(
                read_ticks, supports_segment_comparison=True,
            )
        else:
            self.copy_ticks_range = copy_ticks_range

    def _independent_tick_timeout_seconds(self) -> float:
        if self.progress is None:
            raise RuntimeError(
                "independent tick probe lacks an authenticated operator-job deadline"
            )
        return self.progress.remaining_deadline_seconds()

    def read_conversion_quotes(self, *, expected, instruments, closes_utc, server_clock):
        """Exact-close FX quotes in one owned session, under the operator-job deadline."""
        from rtb.tester import read_owned_conversion_quotes

        return read_owned_conversion_quotes(
            self.terminal_data_dir / "terminal64.exe",
            expected=expected, instruments=instruments, closes_utc=closes_utc,
            server_clock=server_clock, timeout=self._independent_tick_timeout_seconds(),
        )

    def execute_exploratory(
        self,
        *,
        approved,
        artifacts,
        candidate,
        parameters,
        dispatch,
        generation,
        professional_profile,
        from_date,
        to_date,
        recorded_at_utc,
        before_dispatch: Callable[[], None] | None = None,
        **_kwargs,
    ) -> ExploratoryBoundaryExecution:
        from rtb.tester import backtest as tester_backtest
        from rtb.tester import read_owned_m1_identity

        supervision = {}
        if self.progress is not None:
            started_at = time.monotonic()
            remaining = self.progress.remaining_deadline_seconds()
            if (isinstance(remaining, bool) or not isinstance(remaining, (int, float))
                    or not math.isfinite(remaining) or remaining <= 0):
                raise ValueError("authenticated remaining deadline must be finite positive seconds")
            supervision = {
                "runtime_deadline": started_at + remaining,
                "inactivity_timeout_seconds": 900.0,
                "progress_supervision": True,
            }
        else:
            supervision = {"runtime_timeout_seconds": self._m1_tester_timeout_seconds}

        pending_kwargs = {}
        if _kwargs.get("pending_registry_authority") is not None:
            pending_kwargs["pending_registry_authority"] = _kwargs["pending_registry_authority"]
        tester_backtest._bind_profile_pending_authority(professional_profile, pending_kwargs)
        limit_kwargs = _limit_dispatch_kwargs(artifacts, pending_kwargs)

        start = datetime.combine(from_date, datetime.min.time(), tzinfo=UTC)
        end = datetime.combine(to_date + timedelta(days=1), datetime.min.time(), tzinfo=UTC)

        def identity(_stage):
            return read_owned_m1_identity(
                self.terminal_data_dir / "terminal64.exe",
                professional_profile.symbol,
                start,
                end,
            )

        pinned = identity("pin")
        reservation = ExploratoryReservation(
            candidate.candidate_id,
            dispatch.dispatch_id,
            dispatch.plan_sha256,
            generation.attempt_id,
            artifacts.code_sha256,
            professional_profile.canonical_sha256(),
            json.dumps(dict(parameters), sort_keys=True, separators=(",", ":")),
            professional_profile.symbol,
            "M1",
            pinned.window_from_utc,
            pinned.window_to_utc,
            pinned.canonical_sha256(),
        )
        journal = _professional_journal_path(
            self.terminal_data_dir, _professional_journal_date_stamp()
        )
        work_root = Path(artifacts.jobs_cwd or "backend/var/tester_jobs")
        runner = make_owned_process_runner(
            owner_name=f"Global\\rtb-exploratory-{dispatch.dispatch_id[:16]}",
            terminal_data_dir=self.terminal_data_dir,
            lease_sha256=reservation.dispatch_id,
            journal_path=journal,
            # MetaTester can delete and recreate the same-name Agent log mid-run
            # (size-driven, not the daily rotation). This journal is only hashed
            # into the selection-only receipt, never parsed, so it uses the same
            # replace semantics as the professional runner instead of refusing
            # the recreation as a truncation.
            journal_mode="replace",
            **supervision,
        )

        def run_model1(**_forced):
            return tester_backtest.run_backtest(
                approved,
                artifacts.ex5_path,
                symbol=professional_profile.symbol,
                period=artifacts.period,
                from_date=from_date,
                to_date=to_date,
                inputs=parameters,
                model=1,
                deposit=float(professional_profile.deposit),
                currency=professional_profile.currency,
                leverage=professional_profile.leverage,
                runner=runner,
                timeout=self._m1_tester_timeout_seconds,
                cwd=work_root / "exploratory" / dispatch.dispatch_id,
                **pending_kwargs,
                **limit_kwargs,
            )

        def owned_evidence():
            if runner.origin is None or runner.artifact_evidence is None:
                raise ValueError("owned exploratory process evidence is incomplete")
            return (
                runner.origin.canonical_sha256(),
                runner.artifact_evidence.report_sha256,
                runner.owned_composite_sha256 or "",
            )

        receipt = execute_exploratory_backtest(
            reservation,
            bar_probe=identity,
            tester_runner=run_model1,
            owned_evidence_probe=owned_evidence,
            recorded_at_utc=recorded_at_utc,
            before_dispatch=before_dispatch,
        )
        return ExploratoryBoundaryExecution(
            receipt, parse_report(work_root / "exploratory" / dispatch.dispatch_id / "report.htm")
        )

    def __call__(
        self,
        *,
        approved,
        artifacts,
        reservation,
        stage,
        ordinal,
        professional_profile=None,
        before_prepare: Callable[[], None] | None = None,
        before_dispatch: Callable[[], None] | None = None,
        **_kwargs,
    ):
        from rtb.tester.attestation import (
            IndependentRunObserver,
            attestation_capability_ready,
            copy_ticks_range_evidence,
            extract_attestation_diagnostics,
            journal_attestation_ready,
            parse_mql_dependency_plan,
        )

        profile = professional_profile
        if profile is None:
            raise ValueError("professional MT5 boundary lacks runtime profile projection")
        profile.require_professional_decisive()
        from rtb.tester.backtest import _bind_profile_pending_authority

        pending_kwargs = {}
        if _kwargs.get("pending_registry_authority") is not None:
            pending_kwargs["pending_registry_authority"] = _kwargs["pending_registry_authority"]
        _bind_profile_pending_authority(profile, pending_kwargs)
        limit_kwargs = _limit_dispatch_kwargs(artifacts, pending_kwargs)
        if before_prepare is not None:
            before_prepare()
        attempt_id = _kwargs.get("attempt_id")
        if not isinstance(attempt_id, str) or not attempt_id:
            raise ValueError("professional MT5 boundary lacks attempt identity")
        if artifacts.mq5_path is None or not artifacts.mq5_path.is_file():
            raise ValueError("professional MT5 boundary lacks instrumented source authority")
        dependency_source = artifacts.mq5_path.read_text(encoding="utf-8")
        dependency_context = (
            {"run_timeframe": getattr(artifacts, "period", None)}
            if has_relative_declarations(dependency_source) else {}
        )
        _probes, manifest = parse_mql_dependency_plan(dependency_source, **dependency_context)
        journal = _professional_rotating_journal(self.terminal_data_dir)
        journal_path = _professional_journal_path(
            self.terminal_data_dir, _professional_journal_date_stamp()
        )
        work_dir = professional_attempt_work_dir(artifacts.jobs_cwd, attempt_id)
        reservation_sha256 = reservation.canonical_sha256()

        def journal_ready(appended: bytes) -> bool:
            return journal_attestation_ready(
                appended, attempt_id=attempt_id, reservation_sha256=reservation_sha256
            )

        def journal_canary(appended: bytes) -> bool:
            return attestation_capability_ready(
                appended, attempt_id=attempt_id, reservation_sha256=reservation_sha256
            )

        def journal_diagnostics(appended: bytes) -> tuple[str, ...]:
            return extract_attestation_diagnostics(
                appended, attempt_id=attempt_id, reservation_sha256=reservation_sha256
            )

        runner = make_owned_process_runner(
            owner_name=f"Global\\rtb-professional-{attempt_id[:16]}",
            terminal_data_dir=self.terminal_data_dir,
            lease_sha256=reservation_sha256,
            journal_path=journal_path,
            frame_admission=journal_ready,
            journal_diagnostics=journal_diagnostics,
                journal_canary=journal_canary,
                startup_wait_seconds=self._tester_timeout_seconds,
            journal_wait_seconds=15.0,
            journal_mode="replace",
            journal_reader=journal,
        )
        observer = IndependentRunObserver(
            journal,
            self.copy_ticks_range,
            profile.symbol,
            -1,
            reservation.canonical_sha256(),
            attempt_id,
            profile.model,
            manifest,
            journal_mode="replace",
            expected_configuration=EffectiveTesterConfiguration.from_profile(profile),
            expected_inputs=EffectiveRunInputs(
                reservation.requested_period,
                reservation.requested_parameters_json,
                reservation.requested_window_from_utc,
                reservation.requested_window_to_utc,
            ),
            progress=self.progress,
            progress_activity_id=f"{attempt_id}:attestation",
        )

        def run_owned(*args, **kwargs):
            if before_dispatch is not None:
                before_dispatch()
            if self.progress is not None:
                self.progress.begin(
                    activity_id=f"{attempt_id}:mt5",
                    phase="MT5_EXECUTION",
                    unit="tester_runs",
                    total_units=1,
                )
            report_path = __import__("rtb.tester.backtest", fromlist=["run_backtest"]).run_backtest(
                *args, **kwargs, runner=runner, cwd=work_dir, **limit_kwargs,
            )
            if self.progress is not None:
                self.progress.advance(1, total_units=1)
            return report_path

        def owned_evidence():
            if (
                runner.origin is None
                or runner.artifact_evidence is None
                or runner.owned_composite_sha256 is None
            ):
                raise ValueError("owned process did not seal professional evidence")
            return runner.origin, runner.artifact_evidence, runner.owned_composite_sha256

        def dataset_probe(_stage):
            if self.progress is not None:
                self.progress.begin(
                    activity_id=f"{attempt_id}:dataset:{_stage}",
                    phase="INDEPENDENT_TICK_EVIDENCE",
                    unit="canonical_ticks",
                    total_units=None,
                )
            evidence = copy_ticks_range_evidence(
                self.copy_ticks_range,
                symbol=profile.symbol,
                start_utc=datetime.fromisoformat(
                    reservation.requested_window_from_utc.replace("Z", "+00:00")
                ),
                end_utc=datetime.fromisoformat(
                    reservation.requested_window_to_utc.replace("Z", "+00:00")
                ),
                selection_flags=-1,
            )
            if self.progress is not None:
                self.progress.advance(evidence.count, total_units=evidence.count)
            return evidence

        evaluation_mode = _kwargs.get("evaluation_mode")
        if evaluation_mode not in {"tick", "closed_bar"}:
            raise ValueError("professional evaluation mode is invalid")
        result = execute_attested_diagnostic_backtest(
            approved,
            artifacts.ex5_path,
            profile=profile,
            **pending_kwargs,
            timeout=self._tester_timeout_seconds,
            period=reservation.requested_period,
            from_date=date.fromisoformat(reservation.requested_window_from_utc[:10]),
            to_date=date.fromisoformat(reservation.requested_window_to_utc[:10]),
            reservation_identity=reservation,
            inputs=json.loads(reservation.requested_parameters_json),
            dataset_probe=dataset_probe,
            frame_verifier=None,
            independent_observer=observer,
            attestation_attempt_id=attempt_id,
            log_probe=journal.read_bytes,
            owned_evidence_probe=owned_evidence,
            tester_runner=run_owned,
            evaluation_mode=evaluation_mode,
        )
        report = parse_report(result.report_path)
        # THE FRESH FACTS ARE PUBLISHED BEFORE THIS RUN IS SEALED OR COMMITTED.
        # The boundary that just ran the tester is the only layer that can prove
        # these bytes belong to this attempt, so it hands them to the caller's
        # capture channel here; a report the channel refuses stops the execution
        # while nothing has been sealed, instead of leaving a decisive attempt
        # whose evidence nobody can retain. The call is optional by contract: a
        # boundary that publishes nothing (a double, a legacy caller) is simply
        # resolved later from the database or from the program-owned path.
        capture_fresh_report_fn = _kwargs.get("capture_fresh_report_fn")
        if capture_fresh_report_fn is not None:
            capture_fresh_report_fn(
                attempt_id=attempt_id,
                report_path=result.report_path,
                expected_sha256=result.receipt.report_sha256,
                report=report,
            )
        divergence = (
            _analyze_closed_bar_divergence(report, result.market_divergence)
            if result.market_divergence is not None else None
        )
        execution = ProfessionalBoundaryExecution(
            result.receipt,
            report.metrics.total_net_profit,
            report.metrics.total_trades,
            (
                _causal_diagnostic_bundle(
                    attempt_id=attempt_id,
                    reservation=reservation,
                    receipt=result.receipt,
                    observations=result.observations,
                    manifest=manifest,
                )
                if stage in {"causality", "winner-revalidation"}
                else result.diagnostic_log
            ),
            report,
            divergence,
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
        work_dir = professional_attempt_work_dir(artifacts.jobs_cwd, attempt_id)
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


def _attempt_nonce(candidate_id: str, stage: str, ordinal: int) -> str:
    """Derive the stable per-stage reservation nonce."""
    return hashlib.sha256(f"{candidate_id}:{stage}:{ordinal}".encode()).hexdigest()[:32]


def _retry_reservation_identity(
    reservation: ReservationIdentity, *, stage: str, ordinal: int,
) -> ReservationIdentity:
    """Derive a retry from frozen authority using the canonical reservation nonce."""
    reservation.require_complete()
    return dataclasses.replace(
        reservation, attempt_nonce=_attempt_nonce(reservation.candidate_id, stage, ordinal),
    )


def _reservation(
    conn, campaign, candidate, artifacts, parameters, *, stage, ordinal, from_date, to_date,
    oos_spend_confirmed: bool = False,
) -> ReservationIdentity:
    if stage == FinalOosRepository.STAGE and oos_spend_confirmed is not True:
        raise OperatorDecisionRequiredError(
            reason="OOS spend confirmation required; resume with --oos-spend-confirmed true",
            retry_hint="confirm-oos-spend",
        )
    authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
    projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
    runtime = ExecutionProfileRepository(conn).runtime_projection(projection.profile_id)
    profile = runtime.runtime_profile
    selected = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
    assert selected.seed is not None
    if GenerationAttemptRepository(conn).code_sha256(selected.attempt_id) != artifacts.code_sha256:
        raise ValueError("selected generation code authority differs from candidate artifact")
    nonce = _attempt_nonce(candidate.candidate_id, stage, ordinal)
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


PROFESSIONAL_TECHNICAL_RETRY_LIMIT = 1


def build_causal_producer(
    boundary: ProfessionalBoundary, *, validate_before_prepare: Callable[[], None] | None = None,
) -> Callable[..., object]:
    def produce(*, conn, approved, campaign, candidate, artifacts, parameters, now_fn):
        require_staged_decisive_authority(conn, candidate.id)
        authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
        projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        runtime_projection = ExecutionProfileRepository(conn).runtime_projection(
            projection.profile_id
        )
        profile = runtime_projection.runtime_profile
        evidence_authority = load_professional_evidence_authority(required=True)
        assert evidence_authority is not None
        attempts = ProfessionalAttemptRepository(conn, evidence_authority)
        prior = attempts.ledger(candidate_id=candidate.id, stage="causality").attempts
        latest = prior[-1] if prior else None
        if latest is not None and latest.verdict == "INCONCLUSIVE":
            if latest.retry_ordinal > PROFESSIONAL_TECHNICAL_RETRY_LIMIT:
                raise ValueError("standalone causality technical retry limit is exhausted")
            ordinal = max(item.ordinal for item in prior) + 1
            retry_ordinal = latest.retry_ordinal + 1
        else:
            ordinal = latest.ordinal if latest is not None else 1
            retry_ordinal = latest.retry_ordinal if latest is not None else 1
        reservation = _reservation(
            conn,
            campaign,
            candidate,
            artifacts,
            parameters,
            stage="causality",
            ordinal=ordinal,
            from_date=date.fromisoformat(campaign.train_start_utc[:10]),
            to_date=date.fromisoformat(campaign.validation_end_utc[:10]),
        )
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
                ordinal=ordinal,
                attempt_id=attempt_id,
                evaluation_mode=_persisted_evaluation_mode(conn, candidate),
                professional_profile=profile,
                recorded_at_utc=moment,
                before_prepare=validate_before_prepare,
            )
            return DiagnosticExecution(
                execution.receipt,
                execution.diagnostic_log,
                execution.net_profit,
                execution.total_trades,
                execution.report.metrics.max_drawdown if execution.report is not None else None,
                _diagnostic_divergence(execution),
            )

        moment = now_fn()
        result = run_attested_diagnostic(
            attempts=attempts,
            coordinator=coordinator,
            candidate_db_id=candidate.id,
            campaign_key=campaign.campaign_id,
            authority=authority,
            reservation=reservation,
            ordinal=ordinal,
            spawn=spawn,
            dispatched_at_utc=moment,
            claimed_at_utc=moment,
            committed_at_utc=moment,
            recorded_at_utc=moment,
            completed_at_fn=now_fn,
            shortlist_position=1,
            retry_ordinal=retry_ordinal,
        )
        return result

    return produce


WINNER_REVALIDATION_TECHNICAL_RETRY_LIMIT = PROFESSIONAL_TECHNICAL_RETRY_LIMIT


def build_revalidation_producer(
    boundary: ProfessionalBoundary,
    *,
    reserve_execution_fn: Callable[[str, str], None] | None = None,
    validate_before_prepare: Callable[[], None] | None = None,
) -> Callable[..., object]:
    """Revalidate an ordered Model1 shortlist under one attested Model4 run at a time.

    The accepted run also supplies the causal observations, so the decisive
    window is never executed twice for performance and causality.
    """

    def produce(
        *,
        conn,
        approved,
        campaign,
        candidate,
        artifacts,
        optimization_config,
        execution_fidelity: ExecutionFidelityPolicy,
        now_fn,
        **_kwargs,
    ) -> RevalidationOutcome:
        # The caller's fresh-only capture channel, if it supplied one. It reaches the
        # boundary so the attempt's own bytes are published BEFORE the attested commit.
        capture_fresh_report_fn = _kwargs.get("capture_fresh_report_fn")
        policy = ExecutionFidelityRepository(conn).require(campaign.id)
        if policy != execution_fidelity:
            raise ValueError("runtime funnel policy differs from campaign authority")
        selection = require_funnel_selection_authority(conn, candidate.id)
        calibration = FunnelCalibrationRepository(conn)
        existing = calibration.outcome(candidate.id)
        if existing is not None:
            return existing
        promotion_row = conn.execute(
            "SELECT shortlist_json,promotion_sha256 FROM staged_promotions WHERE candidate_id=?",
            (candidate.id,),
        ).fetchone()
        if promotion_row is None or promotion_row[1] != selection.promotion_sha256:
            raise ValueError("revalidation shortlist authority is unavailable")
        shortlist = json.loads(promotion_row[0])["shortlist"]
        if not 1 <= len(shortlist) <= execution_fidelity.shortlist_size:
            raise ValueError("revalidation shortlist width differs from frozen policy")

        authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
        projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        runtime_projection = ExecutionProfileRepository(conn).runtime_projection(
            projection.profile_id
        )
        profile = runtime_projection.runtime_profile
        profile.require_professional_decisive()
        attempts = ProfessionalAttemptRepository(conn)
        evidence_authority = load_professional_evidence_authority(required=True)
        assert evidence_authority is not None
        coordinator = ProfessionalEvidenceCoordinator(
            CausalityEvidenceRepository(conn, evidence_authority), evidence_authority
        )
        objective = objective_from_config(optimization_config)

        for position, promoted in enumerate(shortlist, start=1):
            existing_attempts = attempts.ledger(
                candidate_id=candidate.id, stage="winner-revalidation",
            ).attempts
            at_position = tuple(
                attempt for attempt in existing_attempts
                if attempt.shortlist_position == position
            )
            latest = at_position[-1] if at_position else None
            calibrated = calibration.get_attempt(candidate.id, position)
            if calibrated is not None and calibrated.verdict == "FAIL":
                continue
            if latest is not None and latest.verdict == "FAIL" and latest.receipt_json is not None:
                continue
            replaying_committed = (
                latest is not None
                and latest.state == "COMMITTED"
                and latest.verdict == "PASS"
                and latest.receipt_json is not None
            )
            if (
                latest is not None
                and latest.verdict == "INCONCLUSIVE"
                and latest.retry_ordinal > WINNER_REVALIDATION_TECHNICAL_RETRY_LIMIT
            ):
                raise WinnerRevalidationTechnicalInconclusiveError(
                    "winner revalidation technical retry limit is exhausted"
                )
            retry_ordinal = (
                latest.retry_ordinal
                if replaying_committed
                else latest.retry_ordinal + 1
                if latest is not None and latest.verdict == "INCONCLUSIVE"
                else 1
            )
            sequence_ordinal = (
                latest.ordinal
                if replaying_committed
                else max((attempt.ordinal for attempt in existing_attempts), default=0) + 1
            )
            parameters_json = promoted["parameters_json"]
            parameters = json.loads(parameters_json)
            reservation = (
                ReservationIdentity(**json.loads(latest.identity_json))
                if replaying_committed
                else _reservation(
                    conn,
                    campaign,
                    candidate,
                    artifacts,
                    parameters,
                    stage="winner-revalidation",
                    ordinal=sequence_ordinal,
                    from_date=date.fromisoformat(campaign.train_start_utc[:10]),
                    to_date=date.fromisoformat(campaign.validation_end_utc[:10]),
                )
            )
            if (
                replaying_committed
                and reservation.requested_parameters_json != parameters_json
            ):
                raise ValueError("revalidation attempt parameters differ from frozen shortlist")
            observed_score: list[float | None] = []
            moment = now_fn()

            def accept(
                execution: DiagnosticExecution,
                *,
                promoted=promoted,
                observed_score=observed_score,
            ) -> bool:
                if (
                    execution.net_profit is None
                    or execution.total_trades is None
                    or execution.max_drawdown is None
                ):
                    raise ValueError("revalidation execution metrics are incomplete")
                score = objective(
                    OptimizationPointResult(
                        int(promoted["ordinal"]),
                        {},
                        execution.net_profit,
                        execution.max_drawdown,
                        execution.total_trades,
                    )
                )
                observed_score.append(score)
                return score is not None

            def spawn(
                attempt_id, identity, *, position=position,
                sequence_ordinal=sequence_ordinal, moment=moment,
                retry_ordinal=retry_ordinal,
            ):
                if reserve_execution_fn is not None and retry_ordinal > 1:
                    reserve_execution_fn(
                        "TRANSIENT_RETRY",
                        f"winner-revalidation-retry;candidate={identity.candidate_id};"
                        f"position={position};retry={retry_ordinal};attempt={attempt_id}",
                    )
                subject = (
                    f"winner-revalidation;candidate={identity.candidate_id};"
                    f"position={position};retry={retry_ordinal};attempt={attempt_id};"
                    f"reservation={identity.canonical_sha256()}"
                )
                execution = boundary(
                    approved=approved,
                    artifacts=artifacts,
                    reservation=identity,
                    stage="winner-revalidation",
                    ordinal=sequence_ordinal,
                    attempt_id=attempt_id,
                    evaluation_mode=_persisted_evaluation_mode(conn, candidate),
                    professional_profile=profile,
                    recorded_at_utc=moment,
                    before_prepare=(
                        None if validate_before_prepare is None
                        else lambda: validate_before_prepare("MODEL4_REVALIDATION", attempt_id)
                    ),
                    before_dispatch=(
                        None if reserve_execution_fn is None
                        else lambda: reserve_execution_fn("MODEL4_REVALIDATION", subject)
                    ),
                    capture_fresh_report_fn=capture_fresh_report_fn,
                )
                return DiagnosticExecution(
                    execution.receipt,
                    execution.diagnostic_log,
                    execution.net_profit,
                    execution.total_trades,
                    execution.report.metrics.max_drawdown if execution.report is not None else None,
                    _diagnostic_divergence(execution),
                    report_payload=(
                        _report_payload(execution.report)
                        if isinstance(execution.report, BacktestReport) else None
                    ),
                )

            def run_revalidation_attempt(
                reservation=reservation, sequence_ordinal=sequence_ordinal,
                position=position, moment=moment, retry_ordinal=retry_ordinal,
            ):
                try:
                    return run_attested_diagnostic(
                        attempts=attempts,
                        coordinator=coordinator,
                        candidate_db_id=candidate.id,
                        campaign_key=campaign.campaign_id,
                        authority=authority,
                        reservation=reservation,
                        ordinal=sequence_ordinal,
                        spawn=spawn,
                        dispatched_at_utc=moment,
                        claimed_at_utc=moment,
                        committed_at_utc=moment,
                        recorded_at_utc=moment,
                        completed_at_fn=now_fn,
                        stage="winner-revalidation",
                        accept_fn=accept,
                        shortlist_position=position,
                        retry_ordinal=retry_ordinal,
                    )
                except TrueWalkForwardInconclusiveError:
                    raise
                except Exception as exc:
                    current = attempts.ledger(
                        candidate_id=candidate.id, stage="winner-revalidation",
                    ).attempts
                    if any(
                        attempt.ordinal == sequence_ordinal and attempt.state == "COMMITTED"
                        and attempt.verdict == "INCONCLUSIVE" and attempt.receipt_json is None
                        for attempt in current
                    ):
                        raise WinnerRevalidationTechnicalInconclusiveError(
                            "winner revalidation committed a technical inconclusive result"
                        ) from exc
                    raise

            causal = run_revalidation_attempt()
            # Preserve the post-attempt observation boundary without owning incidents here.
            now_fn()
            attempt_row = conn.execute(
                "SELECT attempt_id,outcome_json,receipt_json FROM professional_stage_attempts "
                "WHERE candidate_id=? AND stage='winner-revalidation' AND shortlist_position=? "
                "ORDER BY retry_ordinal DESC, ordinal DESC LIMIT 1",
                (candidate.id, position),
            ).fetchone()
            if attempt_row is None or attempt_row[2] is None:
                raise ValueError("revalidation professional attempt is unavailable")
            outcome = json.loads(attempt_row[1])
            receipt = TesterExecutionReceipt.from_json(attempt_row[2])
            score = (
                observed_score[0]
                if observed_score
                else objective(
                    OptimizationPointResult(
                        int(promoted["ordinal"]),
                        {},
                        float(outcome["net_profit"]),
                        float(outcome["max_drawdown"]),
                        int(outcome["total_trades"]),
                    )
                )
            )
            passed = (
                causal is not None
                and causal.verdict == CausalityVerdict.PASS
                and score is not None
            )
            calibration.append_attempt(
                candidate_id=candidate.id,
                shortlist_position=position,
                model1_ordinal=int(promoted["ordinal"]),
                parameters_json=parameters_json,
                model1_objective=float(promoted["quantized_objective"]),
                professional_attempt_id=attempt_row[0],
                model4_objective=None if score is None else float(score),
                verdict="PASS" if passed else "FAIL",
                receipt=receipt,
                recorded_at_utc=now_fn(),
            )
            if passed:
                final = "FIRST_PASS" if position == 1 else "SECOND_PASS"
                calibration.finalize(
                    campaign_id=campaign.id,
                    candidate_id=candidate.id,
                    outcome=final,
                    policy=policy,
                    recorded_at_utc=now_fn(),
                )
                return RevalidationOutcome("PASS", parameters_json, position)

        calibration.finalize(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            outcome="NONE_PASS",
            policy=policy,
            recorded_at_utc=now_fn(),
        )
        return RevalidationOutcome("FAIL", None, None)

    return produce


def _execute_attempt(
    *,
    conn,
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
    before_prepare: Callable[[], None] | None = None,
    reserve_execution_fn: Callable[[str, str], None] | None = None,
    validate_budget_before_prepare: Callable[[str, str], None] | None = None,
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
        marker = outcome.get("market_divergence")
        if marker is True or isinstance(marker, dict):
            incident = DivergenceDecisionRepository(conn).get_incident(saved.attempt_id)
            if incident is None:
                raise ValueError("committed market divergence incident is unavailable")
            if incident.status == "pending":
                raise OperatorDecisionRequiredError(incident.id)
        return (
            saved.attempt_id,
            receipt,
            ForwardMetrics(outcome["net_profit"], outcome["total_trades"]),
        )
    from rtb.operator_jobs.claim_context import consume_claim, remember_claim

    subject = (f"true-walk-forward;candidate={reservation.candidate_id};"
               f"stage={stage};attempt={attempt.attempt_id}")
    if attempt.execution_claim_token is not None:
        claim = consume_claim(conn, attempt.attempt_id)
        if claim is None or not attempts.claim_not_entered(attempt.attempt_id, claim):
            raise ValueError("claimed-uncommitted professional execution requires recovery")
    else:
        claim = secrets.token_hex(32)
        job_id, owner_name = claim_attribution_from_environment()
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token=claim, claimed_at_utc=now_fn(),
            operator_job_id=job_id, owner_name=owner_name,
        )
        remember_claim(conn, attempt.attempt_id, claim)
    evaluation_mode = _persisted_evaluation_mode(conn, candidate)
    attempts.mark_boundary_entered(attempt.attempt_id, claim)
    execution = boundary(
        approved=approved,
        artifacts=artifacts,
        reservation=reservation,
        stage=stage,
        ordinal=ordinal,
        evaluation_mode=evaluation_mode,
        professional_profile=professional_profile,
        recorded_at_utc=now_fn(),
        attempt_id=attempt.attempt_id,
        before_prepare=(
            (lambda: validate_budget_before_prepare("TRUE_WALK_FORWARD_MODEL4", attempt.attempt_id))
            if validate_budget_before_prepare is not None else before_prepare
        ),
        before_dispatch=(
            None if getattr(reserve_execution_fn, "revalidate_true_wfo", None) is None
            else lambda: reserve_execution_fn.revalidate_true_wfo(
                "TRUE_WALK_FORWARD_MODEL4", subject
            )
        ),
    )
    if execution.receipt is None:
        raise ValueError("professional boundary receipt is absent")
    execution.receipt.require_decisive()
    if execution.receipt.reservation_identity != reservation:
        raise ValueError("professional boundary receipt differs from reservation")
    divergence_material = (
        _diagnostic_divergence(execution)
        if execution.market_divergence is not None else False
    )
    outcome = json.dumps(
        {
            "market_divergence": divergence_material,
            "max_drawdown": (
                execution.report.metrics.max_drawdown if execution.report is not None else None
            ),
            "net_profit": execution.net_profit,
            "status": "completed",
            "total_trades": execution.total_trades,
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    with transaction(conn):
        saved = attempts.commit(
            attempt.attempt_id,
            outcome_json=outcome,
            verdict="PASS",
            receipt=execution.receipt,
            committed_at_utc=now_fn(),
            execution_claim_token=claim,
        )
        incident = _record_market_divergence(
            conn,
            candidate_id=candidate.id,
            attempt_id=saved.attempt_id,
            stage=stage,
            ordinal=ordinal,
            execution=execution,
            recorded_at_utc=now_fn(),
        )
    if incident is not None and incident.status == "pending":
        raise OperatorDecisionRequiredError(incident.id)
    return (
        saved.attempt_id,
        execution.receipt,
        ForwardMetrics(execution.net_profit, execution.total_trades),
    )


def _report_payload(report: BacktestReport) -> dict[str, object]:
    return {
        "deals": [
            {**dataclasses.asdict(deal), "time": deal.time.isoformat()} for deal in report.deals
        ],
        "metrics": dataclasses.asdict(report.metrics),
        "orders": [
            {**dataclasses.asdict(order), "time": order.time.isoformat()} for order in report.orders
        ],
        "opening_balance": report.opening_balance,
        "opening_balance_at": (
            report.opening_balance_at.isoformat() if report.opening_balance_at else None
        ),
        "orders_evidence_complete": report.orders_evidence_complete,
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
        orders = tuple(
            TesterOrder(**{**item, "time": datetime.fromisoformat(item["time"])})
            for item in payload["orders"]
        )
        opened = payload.get("opening_balance_at")
        return BacktestReport(
            metrics,
            deals,
            payload.get("opening_balance"),
            datetime.fromisoformat(opened) if isinstance(opened, str) else None,
            orders,
            bool(payload["orders_evidence_complete"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("final OOS attempt report is malformed") from exc


def _final_oos_execution_payload(execution: ProfessionalBoundaryExecution) -> str:
    if execution.report is None:
        raise ValueError("professional final OOS execution has no parsed report")
    return json.dumps(
        {
            "market_divergence": (
                dataclasses.asdict(execution.market_divergence)
                if execution.market_divergence is not None else None
            ),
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
        divergence_payload = payload["market_divergence"]
        divergence = (
            None if divergence_payload is None else ProfessionalMarketDivergence(
                divergence_payload["evidence"],
                tuple(divergence_payload["exposure"]),
                divergence_payload["weights"],
            )
        )
        execution = ProfessionalBoundaryExecution(
            receipt,
            float(payload["net_profit"]),
            int(payload["total_trades"]),
            report=report,
            market_divergence=divergence,
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("sealed final OOS recovery is malformed") from exc
    if (execution.net_profit, execution.total_trades) != (
        report.metrics.total_net_profit,
        report.metrics.total_trades,
    ):
        raise ValueError("sealed final OOS recovery report differs")
    return execution


def build_final_oos_producer(
    boundary: ProfessionalBoundary,
    *,
    oos_spend_confirmed: bool,
    reserve_execution_fn: Callable[[str, str], None] | None = None,
    validate_before_prepare: Callable[[], None] | None = None,
) -> Callable[..., BacktestReport]:
    """Own the single profile-bound final OOS execution before ingestion."""
    if type(oos_spend_confirmed) is not bool:
        raise TypeError("oos_spend_confirmed must be an explicit boolean operator answer")

    def produce(
        *, conn, approved, campaign, candidate, artifacts, parameters, now_fn,
        capture_fresh_report_fn=None,
    ):
        fidelity = conn.execute(
            "SELECT 1 FROM campaign_execution_fidelity_policies WHERE campaign_id=?",
            (campaign.id,),
        ).fetchone()
        if fidelity is None:
            require_staged_decisive_authority(conn, candidate.id)
        else:
            require_funnel_selection_authority(conn, candidate.id)
            revalidation = FunnelCalibrationRepository(conn).outcome(candidate.id)
            expected = json.dumps(
                dict(parameters), sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            if (
                revalidation is None
                or revalidation.verdict != "PASS"
                or revalidation.selected_parameters_json != expected
            ):
                raise ValueError("final OOS requires the exact decisive revalidated winner")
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
            stage=FinalOosRepository.STAGE,
            oos_spend_confirmed=oos_spend_confirmed,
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
        attempt = final_oos.active_attempt(campaign_id=campaign.id, candidate_id=candidate.id)
        reservation = ReservationIdentity(**json.loads(attempt.identity_json))
        if attempt.state == "COMMITTED":
            saved = attempts.require_passing_attempt(
                attempt_id=attempt.attempt_id,
                candidate_id=candidate.id,
                stage=FinalOosRepository.STAGE,
            )
            receipt = TesterExecutionReceipt.from_json(saved.receipt_json or "")
            if receipt.reservation_identity != reservation:
                raise ValueError("committed final OOS receipt owner differs")
            outcome = json.loads(saved.outcome_json or "{}")
            if outcome.get("status") != "completed" or (
                outcome.get("report_sha256") != receipt.report_sha256
            ):
                raise ValueError("committed final OOS outcome binding differs")
            marker = outcome.get("market_divergence")
            if marker is True or isinstance(marker, dict):
                incident = DivergenceDecisionRepository(conn).get_incident(saved.attempt_id)
                if incident is None:
                    raise ValueError("committed market divergence incident is unavailable")
                if incident.status == "pending":
                    raise OperatorDecisionRequiredError(incident.id)
            return _report_from_payload(outcome.get("report"))
        execution: ProfessionalBoundaryExecution | None = None
        if attempt.execution_claim_token is not None:
            sealed = final_oos.sealed_payload(attempt.attempt_id)
            if sealed is not None:
                execution = _final_oos_execution_from_payload(sealed)
            else:
                recover = getattr(boundary, "recover_final_oos_claim", None)
                if recover is None:
                    raise ValueError("claimed-uncommitted final OOS requires explicit recovery")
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
                    stage=FinalOosRepository.STAGE,
                    oos_spend_confirmed=oos_spend_confirmed,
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
            job_id, owner_name = claim_attribution_from_environment()
            attempt = attempts.claim_execution_durable(
                attempt.attempt_id,
                claim_token=claim,
                claimed_at_utc=now_fn(),
                operator_job_id=job_id,
                owner_name=owner_name,
            )

            def seal_execution(value: ProfessionalBoundaryExecution) -> None:
                final_oos.append_sealed(
                    attempt_id=attempt.attempt_id,
                    payload_json=_final_oos_execution_payload(value),
                    recorded_at_utc=now_fn(),
                )

            subject = (
                f"final-oos;candidate={candidate.candidate_id};attempt={attempt.attempt_id};"
                f"reservation={reservation.canonical_sha256()}"
            )
            execution = boundary(
                approved=approved,
                artifacts=artifacts,
                reservation=reservation,
                stage=FinalOosRepository.STAGE,
                ordinal=attempt.ordinal,
                evaluation_mode=_persisted_evaluation_mode(conn, candidate),
                professional_profile=profile,
                recorded_at_utc=now_fn(),
                attempt_id=attempt.attempt_id,
                seal_execution_fn=seal_execution,
                capture_fresh_report_fn=capture_fresh_report_fn,
                before_prepare=(
                    None if validate_before_prepare is None
                    else lambda: validate_before_prepare("FINAL_OOS", attempt.attempt_id)
                ),
                before_dispatch=(
                    None if reserve_execution_fn is None
                    else lambda: reserve_execution_fn("FINAL_OOS", subject)
                ),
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
        divergence_material = (
            _diagnostic_divergence(execution)
            if execution.market_divergence is not None else False
        )
        outcome = json.dumps(
            {
                "market_divergence": divergence_material,
                "report": _report_payload(execution.report),
                "report_sha256": execution.receipt.report_sha256,
                "status": "completed",
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        with transaction(conn):
            saved = attempts.commit(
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
            incident = _record_market_divergence(
                conn,
                candidate_id=candidate.id,
                attempt_id=saved.attempt_id,
                stage=FinalOosRepository.STAGE,
                ordinal=attempt.ordinal,
                execution=execution,
                recorded_at_utc=now_fn(),
            )
        if incident is not None and incident.status == "pending":
            raise OperatorDecisionRequiredError(incident.id)
        return execution.report

    return produce


def build_true_walk_forward_producer(
    boundary: ProfessionalBoundary, *, validate_before_prepare: Callable[[], None] | None = None,
    unattended: bool = False, reserve_execution_fn: Callable[[str, str], None] | None = None,
) -> Callable[..., object]:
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
        if config.funnel_stage:
            if unattended:
                raise OperatorDecisionRequiredError(
                    reason="unattended true walk-forward Model4 budget is not authorized",
                    retry_hint="true-walk-forward-budget-unavailable",
                )
            require_funnel_selection_authority(conn, candidate.id)
            revalidation = FunnelCalibrationRepository(conn).outcome(candidate.id)
            expected = json.dumps(
                dict(parameters), sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            if (revalidation is None or revalidation.verdict != "PASS"
                    or revalidation.selected_parameters_json != expected):
                raise ValueError("true walk-forward requires the accepted Model4 winner")
        else:
            require_staged_decisive_authority(conn, candidate.id)
        windows = build_forward_windows(
            campaign.train_start_utc[:10], campaign.oos_start_utc[:10], config
        )
        attempts = ProfessionalAttemptRepository(conn)
        if not attempts.has_authority():
            raise ValueError("professional evidence authority is unavailable")
        staged = StagedOptimizationRepository(conn)
        staged_plan = staged.get_plan(candidate.id)
        promotion_row = conn.execute(
            "SELECT plan_sha256,shortlist_json,promotion_sha256 FROM staged_promotions "
            "WHERE candidate_id=?",
            (candidate.id,),
        ).fetchone()
        if (
            staged_plan is None
            or promotion_row is None
            or promotion_row[0] != staged_plan.plan_sha256
        ):
            raise ValueError("walk-forward requires the frozen staged shortlist")
        promotion = json.loads(promotion_row[1])
        shortlist = tuple(json.loads(point["parameters_json"]) for point in promotion["shortlist"])
        if not shortlist:
            raise ValueError("walk-forward frozen shortlist is empty")
        budget_preflight = getattr(reserve_execution_fn, "require_true_wfo_budget", None)
        if config.funnel_stage and budget_preflight is not None:
            budget_preflight(config.n_windows * (len(shortlist) + 1))
        plan_binding = {
            "promotion_sha256": promotion_row[2],
            "shortlist": list(shortlist),
            "staged_plan_sha256": staged_plan.plan_sha256,
        }
        projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        runtime_projection = ExecutionProfileRepository(conn).runtime_projection(
            projection.profile_id
        )
        profile = runtime_projection.runtime_profile
        ordinal_by_parameters = {
            json.dumps(point, sort_keys=True, separators=(",", ":")): index
            for index, point in enumerate(shortlist, start=1)
        }

        def trial_plan(_window):
            return shortlist

        def train(window, point):
            ordinal = ordinal_by_parameters[
                json.dumps(dict(point), sort_keys=True, separators=(",", ":"))
            ]
            search_ordinal = window.index * len(shortlist) + ordinal - 1
            existing = [
                row
                for row in staged.list_dispatches(candidate.id)
                if row.stage == "WFO_SELECTION_MODEL4" and row.point_ordinal == search_ordinal
            ]
            search = existing[-1] if existing else None
            if existing:
                assert search is not None
                search_identity = json.loads(search.identity_json)
                expected_ordinal, expected_identity = staged.expected_wfo_dispatch_identity(
                    candidate_id=candidate.id,
                    plan_sha256=staged_plan.plan_sha256,
                    fold_index=window.index,
                    professional_ordinal=search_identity["professional_ordinal"],
                    attempt_ordinal=search.attempt_ordinal,
                )
                if search_ordinal != expected_ordinal or search.identity_json != expected_identity:
                    raise ValueError("WFO canonical search identity differs")
                saved = staged.outcome(search.dispatch_id)
                if saved is None and staged.claimed_uncommitted(search.dispatch_id):
                    recovered = staged.recover_committed_ranking(search.dispatch_id, now_fn())
                    if recovered is None:
                        raise ValueError("claimed-uncommitted WFO training requires recovery")
                    staged.commit_outcome(
                        search.dispatch_id,
                        "PASS",
                        recovered[0],
                        now_fn(),
                        receipt_json=recovered[1],
                    )
                    saved = staged.outcome(search.dispatch_id)
                    if saved is None:
                        raise ValueError("recovered WFO staged outcome is absent")
                if saved is not None:
                    payload = staged.require_authenticated_ranking(
                        search,
                        objective_name="net_profit",
                        minimum_trades=0,
                    )
                    receipt = TesterExecutionReceipt.from_json(saved[2] or "")
                    attempts.require_passing_attempt(
                        attempt_id=payload["attempt_id"],
                        candidate_id=candidate.id,
                        stage=f"wfo-train-{window.index}",
                    )
                    return TrainingTrialOutcome(
                        ForwardMetrics(
                            payload["metrics"]["net_profit"],
                            payload["metrics"]["total_trades"],
                        ),
                        receipt.canonical_sha256(),
                        payload["attempt_id"],
                    )
            if search is None:
                expected_ordinal, expected_identity = staged.expected_wfo_dispatch_identity(
                    candidate_id=candidate.id,
                    plan_sha256=staged_plan.plan_sha256,
                    fold_index=window.index,
                    professional_ordinal=ordinal,
                )
                if search_ordinal != expected_ordinal:
                    raise ValueError("WFO canonical search ordinal differs")
                search = staged.dispatch(
                    candidate.id,
                    staged_plan.plan_sha256,
                    "WFO_SELECTION_MODEL4",
                    search_ordinal,
                    1,
                    expected_identity,
                    now_fn(),
                )
            staged.claim(
                search.dispatch_id,
                secrets.token_hex(32),
                json.dumps(
                    {"candidate_id": candidate.id, "fold_index": window.index},
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                now_fn(),
            )
            effective_ordinal = int(json.loads(search.identity_json)["professional_ordinal"])
            reservation = _reservation(
                conn,
                campaign,
                candidate,
                artifacts,
                point,
                stage=f"wfo-train-{window.index}",
                ordinal=effective_ordinal,
                from_date=date.fromisoformat(window.train_from),
                to_date=date.fromisoformat(window.train_to),
            )
            attempt_id, receipt, metrics = _execute_attempt(
                conn=conn,
                attempts=attempts,
                boundary=boundary,
                approved=approved,
                artifacts=artifacts,
                candidate=candidate,
                reservation=reservation,
                stage=f"wfo-train-{window.index}",
                ordinal=effective_ordinal,
                professional_profile=profile,
                now_fn=now_fn,
                before_prepare=(
                    validate_before_prepare
                    if not config.funnel_stage or reserve_execution_fn is None else None
                ),
                reserve_execution_fn=reserve_execution_fn if config.funnel_stage else None,
                validate_budget_before_prepare=(
                    validate_before_prepare
                    if config.funnel_stage and reserve_execution_fn is not None else None
                ),
            )
            saved_attempt = attempts.require_passing_attempt(
                attempt_id=attempt_id, candidate_id=candidate.id,
                stage=f"wfo-train-{window.index}",
            )
            attempt_outcome = json.loads(saved_attempt.outcome_json or "{}")
            attempt_outcome.pop("_pass_authority", None)
            outcome_json = json.dumps(
                {"attempt_id": attempt_id,
                 "attempt_outcome_sha256": hashlib.sha256(
                     (saved_attempt.outcome_json or "").encode()
                 ).hexdigest(),
                 "dispatch_id": search.dispatch_id,
                 "metrics": {
                     "max_drawdown": attempt_outcome["max_drawdown"],
                     **metrics.to_dict(),
                 },
                 "objective": metrics.net_profit,
                 "receipt_sha256": receipt.canonical_sha256(),
                 "reservation_sha256": receipt.reservation_identity.canonical_sha256(),
                 "selectable": True},
                sort_keys=True, separators=(",", ":"),
            )
            receipt_json = receipt.canonical_json()
            staged.append_sealed(search.dispatch_id, outcome_json, receipt_json, now_fn())
            staged.commit_outcome(
                search.dispatch_id, "PASS", outcome_json, now_fn(),
                receipt_json=receipt_json,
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
                conn=conn,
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
                before_prepare=(
                    validate_before_prepare
                    if not config.funnel_stage or reserve_execution_fn is None else None
                ),
                reserve_execution_fn=reserve_execution_fn if config.funnel_stage else None,
                validate_budget_before_prepare=(
                    validate_before_prepare
                    if config.funnel_stage and reserve_execution_fn is not None else None
                ),
            )
            return ForwardValidationOutcome(metrics, receipt.canonical_sha256(), attempt_id)

        def reserve_before_claim(kind, window, ordinal, point):
            from rtb.storage.evidence import _attempt_material

            training = kind == "TRIAL"
            stage = f"wfo-{'train' if training else 'validate'}-{window.index}"
            reservation = _reservation(
                conn, campaign, candidate, artifacts, point, stage=stage, ordinal=ordinal,
                from_date=date.fromisoformat(
                    window.train_from if training else window.validation_from),
                to_date=date.fromisoformat(window.train_to if training else window.validation_to),
            )
            attempt_id, _ = _attempt_material(
                candidate_id=candidate.id, stage=stage, ordinal=ordinal, identity=reservation,
            )
            subject = (f"true-walk-forward;candidate={reservation.candidate_id};"
                       f"stage={stage};attempt={attempt_id}")
            getattr(reserve_execution_fn, "reserve_true_wfo_before_claim", reserve_execution_fn)(
                "TRUE_WALK_FORWARD_MODEL4", subject
            )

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
            plan_binding=plan_binding,
            before_claim_fn=(reserve_before_claim
                             if config.funnel_stage and reserve_execution_fn is not None else None),
        )

    return produce


_CAPTURE_REFUSAL_REASONS = frozenset({"identity_mismatch", "metadata_mismatch", "request_invalid"})
"""Probe reasons that are invariant violations, never ordinary missing data."""


def build_cost_conversion_capture_producer(boundary, *, authority_fn=None):
    """Exact-close FX evidence capture for one evaluated Monte Carlo input (T2 / FX4b).

    The returned `capture(conn, campaign=, candidate=, backtest_id=, now_fn=)`
    checks that the candidate belongs to the campaign and that `backtest_id` is
    its `sensitivity_stage(0)` baseline, derives the exact closes and the
    profile's observed route through `conversion_capture_target`, reads the
    selected quotes through `boundary.read_conversion_quotes` (one owned
    terminal session that freshly observes identity and route metadata), and
    records one authenticated compact batch with `record_evidence`.

    Expected availability failures (unavailable provider or terminal, timeout,
    missing or stale quote) raise `ConversionCaptureUnavailableError`, a
    `CostCoverageError`: a resumable INCONCLUSIVE with nothing recorded.
    Identity or metadata disagreement and ownership violations raise
    `InputBindingError`. The route is metadata only; the quotes are the price
    evidence.
    """

    def capture(conn, *, campaign, candidate, backtest_id, now_fn):
        from rtb.orchestrator.errors import InputBindingError
        from rtb.robustness.conversion import MAX_QUOTE_AGE_SECONDS, utc_text
        from rtb.sensitivity.models import sensitivity_stage
        from rtb.storage.campaigns import CandidateBacktestRepository
        from rtb.storage.cost_conversion import (
            conversion_capture_target,
            record_evidence,
            recorded_provenance,
        )
        from rtb.tester import ConversionQuoteProbeError

        if candidate.campaign_id != campaign.id:
            raise InputBindingError(
                f"candidate {candidate.candidate_id!r} does not belong to campaign "
                f"{campaign.campaign_id!r}; no conversion evidence is captured"
            )
        baseline = CandidateBacktestRepository(conn).get(candidate.id, sensitivity_stage(0))
        if baseline is None or baseline != backtest_id:
            raise InputBindingError(
                f"backtest {backtest_id!r} is not candidate {candidate.candidate_id!r}'s "
                f"sensitivity_stage(0) baseline {baseline!r}; no conversion evidence is captured"
            )
        target = conversion_capture_target(
            conn, candidate_id=candidate.id, backtest_id=backtest_id
        )
        if target.route is None:
            raise CostCoverageError(
                f"candidate {candidate.candidate_id!r}: the bound execution profile carries no "
                "observed currency conversion route; capture a new execution profile before "
                "conversion evidence can be captured"
            )
        instruments = [
            {"symbol": item.symbol, "currency_base": item.currency_base,
             "currency_profit": item.currency_profit, "trade_calc_mode": item.trade_calc_mode}
            for item in target.route
        ]
        try:
            observed = boundary.read_conversion_quotes(
                expected=dict(target.expected_identity), instruments=instruments,
                closes_utc=list(target.closes), server_clock=target.server_clock,
            )
        except ConversionQuoteProbeError as exc:
            if exc.reason_code in _CAPTURE_REFUSAL_REASONS:
                raise InputBindingError(
                    f"candidate {candidate.candidate_id!r} backtest {backtest_id}: exact-close "
                    f"conversion capture refused: {exc}"
                ) from exc
            raise ConversionCaptureUnavailableError(
                f"candidate {candidate.candidate_id!r} backtest {backtest_id}: exact-close "
                f"conversion quotes are unavailable ({exc}); nothing was recorded and a later "
                "authorized drive captures them again"
            ) from exc
        first = datetime.fromisoformat(target.closes[0][:-1]).replace(tzinfo=UTC)
        document = {
            "version": 1, "profile_sha256": target.profile_sha256,
            "account_currency": target.account_currency,
            "profit_currency": target.profit_currency,
            "profile_symbol": target.profile_symbol,
            "window_from_utc": utc_text(first - timedelta(seconds=MAX_QUOTE_AGE_SECONDS)),
            "window_to_utc": target.closes[-1],
            "instruments": instruments,
            "quotes": observed["quotes"],
        }
        gaps = observed.get("session_gap_closes")
        if gaps:
            document["version"] = 2
            document["session_gap_closes"] = gaps
            earliest = min(
                datetime.fromisoformat(quote["time_utc"][:-1]).replace(tzinfo=UTC)
                for series in observed["quotes"].values() for quote in series
            )
            document["window_from_utc"] = utc_text(min(
                first - timedelta(seconds=MAX_QUOTE_AGE_SECONDS), earliest))
        identity = observed["observed"]
        provenance = {
            "capture_kind": "owned_exact_close_v1",
            "capture_request_sha256": observed["request_sha256"],
            "observed_at_utc": observed["observed_at_utc"],
            "account_currency": identity["account_currency"],
            "broker": identity["broker"],
            "data_server": identity["data_server"],
            "terminal_build": identity["terminal_build"],
        }
        # The same document captured again (another evaluation with identical closes
        # and quotes) keeps the provenance it was first recorded with.
        provenance = recorded_provenance(conn, document) or provenance
        authority = (
            authority_fn() if authority_fn is not None
            else load_professional_evidence_authority(required=True)
        )
        return record_evidence(
            conn, candidate_id=candidate.id, backtest_id=backtest_id, document=document,
            provenance=provenance, authority=authority, recorded_at_utc=now_fn(),
        )

    return capture


class ConversionCaptureUnavailableError(CostCoverageError):
    """Exact-close conversion quotes could not be captured now (resumable INCONCLUSIVE)."""
