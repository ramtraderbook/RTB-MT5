"""Truth-preserving, SELECT-fed operator projections.

This module performs no SQL and owns no pipeline decisions.  It translates
persisted records into explicit display states; absence never becomes success.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable

from rtb.api.models import (
    AnalyticalLimitation,
    CandidateDossierResponse,
    CandidateResponse,
    DesignDossierResponse,
    DesignLineageProjection,
    DivergenceWeightsResponse,
    FunnelCalibrationProjection,
    MetricProjection,
    MonteCarloVisualizationResponse,
    NonOosDivergenceIncidentResponse,
    OosDivergenceIncidentResponse,
    OptimizationAttemptProjection,
    OptimizationTrialProjection,
    ProfessionalDecisionSummary,
    ProfessionalEvidenceProjection,
    RoleSnapshotsProjection,
    ScreeningProjection,
    StageProjection,
    ThresholdProjection,
)
from rtb.oos_metrics import raw_backtest_metrics_json
from rtb.oos_outcome_explanation import explain_oos_decision
from rtb.robustness.errors import RobustnessError
from rtb.robustness.models import (
    MAX_VISUALIZATION_JSON_BYTES,
    MonteCarloVisualizationV1,
    RepresentativePathV1,
    VisualizationProvenanceV1,
)
from rtb.storage.campaigns import (
    Candidate,
    MonteCarloResultRecord,
    MonteCarloVisualizationArtifactRecord,
    OOSResult,
    OptimizationResultRecord,
    SensitivityResultRecord,
    TransitionLog,
    WalkForwardResultRecord,
)
from rtb.storage.divergence_decisions import DivergenceDecision, DivergenceIncident
from rtb.storage.evidence import (
    OptimizationTrialRecord,
    ProfessionalApprovalEvidenceRecord,
)
from rtb.storage.repositories import Backtest
from rtb.storage.strategy_designs import StrategyDesignRecord


def monte_carlo_visualization(
    record: MonteCarloVisualizationArtifactRecord | None,
) -> MonteCarloVisualizationResponse:
    if record is None:
        return MonteCarloVisualizationResponse(
            status="legacy_absent",
            reason="Monte Carlo visualization evidence was not recorded for this candidate.",
        )
    if record.schema_version != 1:
        return MonteCarloVisualizationResponse(
            status="unsupported",
            reason=(
                f"Monte Carlo visualization schema version "
                f"{record.schema_version} is unsupported."
            ),
        )
    encoded = record.artifact_json.encode("utf-8")
    if len(encoded) > MAX_VISUALIZATION_JSON_BYTES:
        return _malformed_visualization("Artifact JSON exceeds the supported byte limit.")
    if hashlib.sha256(encoded).hexdigest() != record.artifact_sha256:
        return _malformed_visualization("Artifact hash does not match the persisted JSON.")
    try:
        payload = json.loads(record.artifact_json)
        if not isinstance(payload, dict):
            raise ValueError("artifact JSON root is not an object")
        provenance = payload["provenance"]
        percentiles = payload["percentiles"]
        paths = payload["representative_paths"]
        if not isinstance(provenance, dict) or not isinstance(percentiles, dict):
            raise ValueError("artifact envelope has invalid object fields")
        if not isinstance(paths, list) or not isinstance(provenance.get("config"), dict):
            raise ValueError("artifact envelope has invalid list/config fields")
        if type(payload.get("schema_version")) is not int or not isinstance(
            payload.get("unit"), str
        ):
            raise ValueError("artifact schema_version/unit types are invalid")
        if not isinstance(payload.get("step_axis"), list) or any(
            type(step) is not int for step in payload["step_axis"]
        ):
            raise ValueError("artifact step axis must contain integers")
        if type(provenance.get("seed")) is not int or any(
            not isinstance(provenance.get(key), str)
            for key in ("input_sha256", "engine_version", "numpy_version")
        ):
            raise ValueError("artifact provenance types are invalid")
        input_hash = provenance["input_sha256"]
        if len(input_hash) != 64 or any(char not in "0123456789abcdef" for char in input_hash):
            raise ValueError("artifact input hash is invalid")
        if any(
            not isinstance(path, dict)
            or type(path.get("rank")) is not int
            or type(path.get("simulation_index")) is not int
            or path["rank"] < 0
            or path["simulation_index"] < 0
            for path in paths
        ):
            raise ValueError("artifact representative path metadata is invalid")
        model = MonteCarloVisualizationV1(
            schema_version=payload["schema_version"],
            step_axis=tuple(payload["step_axis"]),
            unit=payload["unit"],
            observed=tuple(payload["observed"]),
            percentile_curves=tuple(
                tuple(percentiles[key]) for key in ("p05", "p10", "p25", "p50", "p75", "p90", "p95")
            ),
            representative_paths=tuple(
                RepresentativePathV1(
                    rank=path["rank"],
                    simulation_index=path["simulation_index"],
                    values=tuple(path["values"]),
                )
                for path in paths
            ),
            provenance=VisualizationProvenanceV1(
                seed=provenance["seed"],
                config_json=json.dumps(provenance["config"], sort_keys=True, separators=(",", ":")),
                input_sha256=provenance["input_sha256"],
                engine_version=provenance["engine_version"],
                numpy_version=provenance["numpy_version"],
            ),
        )
        if model.to_dict() != payload:
            raise ValueError("artifact JSON has unknown, missing, or non-canonical fields")
    except (KeyError, TypeError, ValueError, RobustnessError) as exc:
        return _malformed_visualization(f"Artifact JSON is malformed: {exc}")
    return MonteCarloVisualizationResponse(status="available", artifact=payload)


def _malformed_visualization(reason: str) -> MonteCarloVisualizationResponse:
    return MonteCarloVisualizationResponse(status="malformed", reason=reason)


_OOS_PROHIBITED_RESULT_KEYS = frozenset({
    "weight", "weights", "net_profit", "gross_profit", "gross_loss", "profit",
    "loss", "numerator", "denominator", "fraction", "aggregate", "performance",
    "metric", "metrics", "trade", "trades", "deal", "deals", "count", "outcome",
    "verdict", "result",
})


def _assert_oos_exposure_only(value: object) -> None:
    """Fail closed if an OOS projection contains performance-result vocabulary."""
    if isinstance(value, dict):
        for key, nested in value.items():
            if (
                not isinstance(key, str)
                or (
                    key not in {"stop_loss", "take_profit"}
                    and any(word in key.casefold() for word in _OOS_PROHIBITED_RESULT_KEYS)
                )
            ):
                raise ValueError("OOS divergence projection contains result-derived facts")
            _assert_oos_exposure_only(nested)
    elif isinstance(value, list):
        for nested in value:
            _assert_oos_exposure_only(nested)


def _oos_exposure_facts(value: object) -> list[dict[str, object]]:
    """Return only reachability facts needed to decide an OOS divergence pause."""
    if not isinstance(value, list):
        raise ValueError("OOS divergence exposure is malformed")
    projected: list[dict[str, object]] = []
    for day in value:
        if not isinstance(day, dict):
            raise ValueError("OOS divergence exposure is malformed")
        operations = day.get("operations")
        if not isinstance(operations, list):
            raise ValueError("OOS divergence exposure is malformed")
        projected_operations: list[dict[str, object]] = []
        for operation in operations:
            if not isinstance(operation, dict):
                raise ValueError("OOS divergence exposure is malformed")
            levels = operation.get("active_levels")
            if not isinstance(levels, dict):
                raise ValueError("OOS divergence exposure is malformed")
            projected_operations.append({
                "operation_id": operation.get("operation_id"),
                "opened_at_utc": operation.get("opened_at_utc"),
                "closed_at_utc": operation.get("closed_at_utc"),
                "active_levels": {
                    key: levels.get(key)
                    for key in ("entry", "exit", "stop_loss", "take_profit")
                },
                "evidence_complete": operation.get("evidence_complete"),
                "reachability": operation.get("reachability"),
            })
        extrema = {}
        for name in ("owned_extrema", "independent_extrema"):
            candidate = day.get(name)
            if not isinstance(candidate, dict):
                raise ValueError("OOS divergence exposure is malformed")
            extrema[name] = {
                key: candidate.get(key)
                for key in ("bid_min", "bid_max", "ask_min", "ask_max")
            }
        projected.append({
            "divergent_day": day.get("divergent_day"),
            **extrema,
            "operations": projected_operations,
            "potentially_exposed_ids": day.get("potentially_exposed_ids"),
            "no_exposure": day.get("no_exposure"),
        })
    _assert_oos_exposure_only(projected)
    return projected


def divergence_incident(
    incident: DivergenceIncident, decision: DivergenceDecision | None,
) -> OosDivergenceIncidentResponse | NonOosDivergenceIncidentResponse:
    """Project validated immutable divergence evidence without deriving facts."""
    try:
        source = json.loads(incident.source_evidence_json)
        active_facts = json.loads(incident.exposure_json)
        weights = json.loads(incident.divergence_json)
        if (
            not isinstance(source, dict)
            or not isinstance(active_facts, list)
            or not isinstance(weights, dict)
        ):
            raise ValueError("incident payload shape is invalid")
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("divergence incident cannot be projected") from exc
    common = {
        "id": incident.id,
        "professional_attempt_id": incident.professional_attempt_id,
        "stage": incident.stage,
        "ordinal": incident.ordinal,
        "is_oos": incident.is_oos,
        "status": incident.status,
        "receipt_sha256": incident.receipt_sha256,
        "payload_sha256": incident.payload_sha256,
        "actionable": incident.status == "pending",
        "recorded_at_utc": incident.recorded_at_utc,
        "source_evidence": source,
        "active_facts": active_facts,
        "decision": (
            {
                "decision": decision.decision,
                "actor": decision.actor,
                "justification": decision.justification,
                "request_identity": decision.request_identity,
                "decision_sha256": decision.decision_sha256,
                "recorded_at_utc": decision.recorded_at_utc,
            }
            if decision is not None else None
        ),
    }
    if incident.is_oos:
        # Result evidence and weights are deliberately never projected for OOS.
        common["source_evidence"] = {}
        common["active_facts"] = _oos_exposure_facts(active_facts)
        return OosDivergenceIncidentResponse(**common)
    source.setdefault("localization", {
        "status": "unavailable", "reason": "segment_evidence_unavailable", "segments": [],
    })
    return NonOosDivergenceIncidentResponse(
        **common,
        weights=DivergenceWeightsResponse(
            net_profit_fraction=weights.get("net_profit_fraction"),
            gross_profit_fraction=weights.get("gross_profit_fraction"),
            gross_loss_fraction=weights.get("gross_loss_fraction"),
        ),
    )


_CANDIDATE_STAGES = (
    ("generation", "Generation", "IDEA", "GENERATED"),
    ("compilation", "Compilation", "GENERATED", "COMPILED"),
    ("smoke", "Smoke test", "COMPILED", "SMOKE_TEST_PASSED"),
    ("in_sample", "In-sample backtest", "SMOKE_TEST_PASSED", "BACKTESTED"),
    ("optimization", "Optimization", "BACKTESTED", "OPTIMIZED"),
    ("walk_forward", "Walk-forward", "OUT_OF_SAMPLE_PASSED", "WALK_FORWARD_PASSED"),
    ("sensitivity", "Parameter sensitivity", "WALK_FORWARD_PASSED", "SENSITIVITY_PASSED"),
    ("monte_carlo", "Monte Carlo", "SENSITIVITY_PASSED", "MONTE_CARLO_PASSED"),
    ("oos", "Out-of-sample", "OPTIMIZED", "OUT_OF_SAMPLE_PASSED"),
    ("approval", "Demo approval", "MONTE_CARLO_PASSED", "APPROVED_FOR_DEMO"),
)


def _metric(
    label: str, value: object, provenance: str, unit: str | None = None
) -> MetricProjection:
    if not isinstance(value, (str, int, float, bool)) and value is not None:
        return MetricProjection(
            label=label,
            provenance=provenance,
            unavailable_reason="Persisted value is not a displayable scalar.",
        )
    return MetricProjection(label=label, value=value, unit=unit, provenance=provenance)


def _metrics(payload: dict[str, object], source: str) -> list[MetricProjection]:
    labels = {
        "total_net_profit": "Net profit",
        "profit_factor": "Profit factor",
        "max_drawdown": "Maximum drawdown",
        "real_max_drawdown": "Observed maximum drawdown",
        "max_drawdown_percent": "Maximum drawdown",
        "total_trades": "Trades",
        "profitable_fold_fraction": "Profitable folds",
        "max_fold_profit_share": "Largest fold profit share",
        "robust_point_fraction": "Robust neighboring points",
        "baseline_net_profit": "Baseline net profit",
        "risk_of_ruin": "Risk of ruin",
        "dd_p90": "90th percentile simulated drawdown",
        "dd_p95": "95th percentile simulated drawdown",
        "profit_p10": "10th percentile profit",
        "prob_end_negative": "Probability of ending negative",
    }
    units = {
        "total_net_profit": "account currency",
        "gross_profit": "account currency",
        "gross_loss": "account currency",
        "expected_payoff": "account currency/trade",
        "max_drawdown": "account currency",
        "real_max_drawdown": "account currency",
        "max_drawdown_percent": "%",
        "total_trades": "trades",
        "total_deals": "deals",
        "profitable_fold_fraction": "fraction",
        "max_fold_profit_share": "fraction",
        "robust_point_fraction": "fraction",
        "baseline_net_profit": "account currency",
        "risk_of_ruin": "fraction",
        "dd_p50": "account currency",
        "dd_p80": "account currency",
        "dd_p90": "account currency",
        "dd_p95": "account currency",
        "profit_p10": "account currency",
        "profit_p50": "account currency",
        "profit_p90": "account currency",
        "prob_end_negative": "fraction",
    }
    result: list[MetricProjection] = []
    for key, value in payload.items():
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            value = ", ".join(value)
        if not isinstance(value, (str, int, float, bool)) and value is not None:
            continue
        result.append(
            _metric(
                labels.get(key, key.replace("_", " ").capitalize()),
                value,
                f"{source}.{key}",
                units.get(key),
            )
        )
    return result


def _evidence_metrics(value: object, *, label: str, provenance: str) -> list[MetricProjection]:
    """Flatten persisted structured evidence without exposing raw JSON.

    Every scalar leaf remains reachable with its indexed/keyed provenance. Counts make
    empty collections explicit instead of silently dropping them.
    """
    if isinstance(value, dict):
        metrics = [_metric(f"{label} item count", len(value), f"{provenance}.__count", "items")]
        for key, child in value.items():
            metrics.extend(
                _evidence_metrics(
                    child,
                    label=f"{label} · {key.replace('_', ' ')}",
                    provenance=f"{provenance}.{key}",
                )
            )
        return metrics
    if isinstance(value, list):
        metrics = [_metric(f"{label} item count", len(value), f"{provenance}.__count", "items")]
        for index, child in enumerate(value):
            metrics.extend(
                _evidence_metrics(
                    child,
                    label=f"{label} · item {index + 1}",
                    provenance=f"{provenance}[{index}]",
                )
            )
        return metrics
    return [_metric(label, value, provenance)]


def _optimization_metrics(rows: tuple[OptimizationResultRecord, ...]) -> list[MetricProjection]:
    result: list[MetricProjection] = []
    for row in rows:
        prefix = f"Optimization pass {row.pass_number}"
        source = f"optimization_results.pass[{row.pass_number}]"
        result.extend(
            [
                _metric(f"{prefix} · objective", row.objective_name, f"{source}.objective_name"),
                _metric(
                    f"{prefix} · evaluation start",
                    row.evaluation_from_utc,
                    f"{source}.evaluation_from_utc",
                ),
                _metric(
                    f"{prefix} · evaluation end",
                    row.evaluation_to_utc,
                    f"{source}.evaluation_to_utc",
                ),
                *_evidence_metrics(
                    json.loads(row.base_params_json),
                    label=f"{prefix} · base parameters",
                    provenance=f"{source}.base_params_json",
                ),
                *_evidence_metrics(
                    json.loads(row.grid_points_json),
                    label=f"{prefix} · grid points",
                    provenance=f"{source}.grid_points_json",
                ),
                *_evidence_metrics(
                    json.loads(row.grid_metrics_json),
                    label=f"{prefix} · grid metrics",
                    provenance=f"{source}.grid_metrics_json",
                ),
                *_evidence_metrics(
                    json.loads(row.scores_json),
                    label=f"{prefix} · scores",
                    provenance=f"{source}.scores_json",
                ),
            ]
        )
    return result


def lineage(
    design: StrategyDesignRecord, campaign_public_id: str, candidate_public_id: str | None
) -> DesignLineageProjection:
    return DesignLineageProjection(
        design_id=design.design_id,
        campaign_id=campaign_public_id,
        status=design.status,
        candidate_id=candidate_public_id,
        failure_stage=design.failure_stage,
        created_at_utc=design.created_at_utc,
        finalized_at_utc=design.finalized_at_utc,
    )


def _last_reason(transitions: Iterable[TransitionLog], fallback: str) -> str:
    rows = tuple(transitions)
    return rows[-1].reason if rows else fallback


def _gate_reason(
    passed: bool, transitions: tuple[TransitionLog, ...], persisted_description: str
) -> str:
    # A failed gate is terminal, so the final transition carries its reason.
    # A passed intermediate gate must not be mislabeled with a later gate's
    # final transition reason.
    return persisted_description if passed else _last_reason(transitions, persisted_description)


def candidate_dossier(
    *,
    candidate: Candidate,
    campaign_public_id: str,
    design: StrategyDesignRecord | None,
    transitions: tuple[TransitionLog, ...],
    optimization: tuple[OptimizationResultRecord, ...],
    in_sample: Backtest | None = None,
    oos: OOSResult | None,
    walk_forward: WalkForwardResultRecord | None,
    sensitivity: SensitivityResultRecord | None,
    monte_carlo: MonteCarloResultRecord | None,
    thresholds_by_stage: dict[str, list[ThresholdProjection]] | None = None,
    professional: ProfessionalApprovalEvidenceRecord | None = None,
    professional_evidence: ProfessionalEvidenceProjection | None = None,
    trials: tuple[OptimizationTrialRecord, ...] = (),
    has_execution_profile: bool = False,
    screening: object | None = None,
    screening_opt_in: bool = False,
    funnel_calibration: object | None = None,
    role_snapshots: RoleSnapshotsProjection | None = None,
    monte_carlo_legacy_rule: bool = True,
) -> CandidateDossierResponse:
    """`monte_carlo_legacy_rule` says whether the legacy observed-DD/P90 criterion
    decided Monte Carlo; the caller supplies a declared policy's limits as thresholds."""
    thresholds_by_stage = thresholds_by_stage or {}
    evidence: dict[str, tuple[bool, str, str, list[MetricProjection]]] = {}
    if in_sample is not None:
        evidence["in_sample"] = (
            True,
            "Persisted in-sample backtest evidence.",
            in_sample.ingested_at_utc,
            _metrics(
                {
                    "total_net_profit": in_sample.total_net_profit,
                    "gross_profit": in_sample.gross_profit,
                    "gross_loss": in_sample.gross_loss,
                    "profit_factor": in_sample.profit_factor,
                    "expected_payoff": in_sample.expected_payoff,
                    "total_trades": in_sample.total_trades,
                    "max_drawdown": in_sample.max_drawdown,
                    "max_drawdown_percent": in_sample.max_drawdown_percent,
                },
                "backtests",
            ),
        )
    if optimization:
        latest = optimization[-1]
        evidence["optimization"] = (
            latest.passed,
            "The final persisted pass was selectable."
            if latest.passed
            else _last_reason(transitions, "No persisted optimization pass was selectable."),
            latest.recorded_at_utc,
            [
                _metric(
                    "Highest observed objective score",
                    latest.best_score,
                    "optimization_results.best_score",
                ),
                *_optimization_metrics(optimization),
            ],
        )
    explanation = explain_oos_decision(oos.metrics_json) if oos is not None else None
    if oos is not None:
        try:
            raw_oos_metrics = json.loads(raw_backtest_metrics_json(oos.metrics_json))
        except ValueError:
            raw_oos_metrics = {}
        evidence["oos"] = (
            oos.passed,
            explanation.reason_es if explanation and explanation.positive_inconclusive else
            _gate_reason(oos.passed, transitions, "Persisted OOS gate verdict."),
            oos.recorded_at_utc,
            _metrics(
                    raw_oos_metrics,
                    "oos_results.metrics_json",
                ),
        )
    if walk_forward is not None:
        fold_metrics = json.loads(walk_forward.fold_metrics_json)
        total_net_profit = sum(
            float(item.get("net_profit", 0.0)) for item in fold_metrics if isinstance(item, dict)
        )
        evidence["walk_forward"] = (
            walk_forward.passed,
            _gate_reason(walk_forward.passed, transitions, "Persisted walk-forward gate verdict."),
            walk_forward.recorded_at_utc,
            [
                _metric(
                    "Evidence kind",
                    walk_forward.evidence_kind,
                    "walk_forward_results.evidence_kind",
                )
            ]
            + _metrics(
                {
                    "profitable_fold_fraction": walk_forward.profitable_fold_fraction,
                    "max_fold_profit_share": walk_forward.max_fold_profit_share,
                    "total_net_profit": total_net_profit,
                },
                "walk_forward_results",
            )
            + _evidence_metrics(
                json.loads(walk_forward.fold_windows_json),
                label="Fold windows",
                provenance="walk_forward_results.fold_windows_json",
            )
            + _evidence_metrics(
                fold_metrics,
                label="Individual fold metrics",
                provenance="walk_forward_results.fold_metrics_json",
            ),
        )
    if sensitivity is not None:
        evidence["sensitivity"] = (
            sensitivity.passed,
            _gate_reason(sensitivity.passed, transitions, "Persisted sensitivity gate verdict."),
            sensitivity.recorded_at_utc,
            _metrics(
                {
                    "robust_point_fraction": sensitivity.robust_point_fraction,
                    "baseline_net_profit": sensitivity.baseline_net_profit,
                },
                "sensitivity_results",
            )
            + [
                _metric(
                    "Evaluation start",
                    sensitivity.evaluation_from_utc,
                    "sensitivity_results.evaluation_from_utc",
                ),
                _metric(
                    "Evaluation end",
                    sensitivity.evaluation_to_utc,
                    "sensitivity_results.evaluation_to_utc",
                ),
            ]
            + _evidence_metrics(
                json.loads(sensitivity.base_params_json),
                label="Base parameters",
                provenance="sensitivity_results.base_params_json",
            )
            + _evidence_metrics(
                json.loads(sensitivity.grid_points_json),
                label="Sensitivity grid points",
                provenance="sensitivity_results.grid_points_json",
            )
            + _evidence_metrics(
                json.loads(sensitivity.grid_metrics_json),
                label="Per-point sensitivity metrics",
                provenance="sensitivity_results.grid_metrics_json",
            ),
        )
    if monte_carlo is not None:
        evidence["monte_carlo"] = (
            monte_carlo.passed,
            _gate_reason(monte_carlo.passed, transitions, "Persisted Monte Carlo gate verdict."),
            monte_carlo.recorded_at_utc,
            _metrics({"real_max_drawdown": monte_carlo.real_max_drawdown}, "monte_carlo_results")
            + _evidence_metrics(
                json.loads(monte_carlo.result_json),
                label="Simulation summary",
                provenance="monte_carlo_results.result_json",
            ),
        )

        result = json.loads(monte_carlo.result_json)
        dd_p90 = result.get("dd_p90") if isinstance(result, dict) else None
        if monte_carlo_legacy_rule and isinstance(dd_p90, (int, float)):
            thresholds_by_stage.setdefault("monte_carlo", []).append(
                ThresholdProjection(
                    label="Enforced: observed maximum drawdown ≤ simulated dd_p90",
                    value=dd_p90,
                    unit="account currency",
                )
            )

    timeline: list[StageProjection] = []
    stopped = False
    for key, label, source_state, success_state in _CANDIDATE_STAGES:
        succeeded = next((row for row in transitions if row.to_state == success_state), None)
        rejected = next(
            (
                row
                for row in transitions
                if row.from_state == source_state and row.to_state == "CANDIDATE_REJECTED"
            ),
            None,
        )
        stage_evidence = evidence.get(key)
        if rejected is not None:
            timeline.append(
                StageProjection(
                    key=key,
                    status="failed",
                    label=label,
                    reason=rejected.reason,
                    occurred_at_utc=rejected.occurred_at_utc,
                    source="transition_log",
                    metrics=stage_evidence[3] if stage_evidence else [],
                    thresholds=thresholds_by_stage.get(key, []),
                )
            )
            stopped = True
            continue
        if stopped:
            timeline.append(
                StageProjection(
                    key=key,
                    status="not_reached",
                    label=label,
                    reason="Pipeline stopped after an earlier failed stage.",
                    source="pipeline_order",
                    thresholds=thresholds_by_stage.get(key, []),
                )
            )
            continue
        if succeeded is not None:
            timeline.append(
                StageProjection(
                    key=key,
                    status="passed",
                    label=label,
                    reason=succeeded.reason,
                    occurred_at_utc=succeeded.occurred_at_utc,
                    source="transition_log",
                    metrics=stage_evidence[3] if stage_evidence else [],
                    thresholds=thresholds_by_stage.get(key, []),
                )
            )
            continue
        if stage_evidence is not None:
            passed, reason, occurred, metrics = stage_evidence
            timeline.append(
                StageProjection(
                    key=key,
                    status=(
                        "inconclusive" if key == "oos" and explanation
                        and explanation.positive_inconclusive else "passed" if passed else "failed"
                    ),
                    label=label,
                    reason=reason,
                    occurred_at_utc=occurred,
                    source="persisted_gate_result",
                    metrics=metrics,
                    thresholds=thresholds_by_stage.get(key, []),
                )
            )
            stopped = not passed
        elif key == "generation" and candidate.state == "IDEA":
            timeline.append(
                StageProjection(
                    key=key,
                    status="inconclusive",
                    label=label,
                    reason="Candidate remains at IDEA; generation has no terminal outcome.",
                    source="candidates",
                )
            )
        elif key == "approval" and candidate.state == "APPROVED_FOR_DEMO":
            timeline.append(
                StageProjection(
                    key=key,
                    status="passed",
                    label=label,
                    reason="Candidate state records demo approval.",
                    source="candidates",
                )
            )
        else:
            timeline.append(
                StageProjection(
                    key=key,
                    status="unavailable",
                    label=label,
                    reason="No persisted result establishes this stage's verdict.",
                    source="persisted_evidence",
                    thresholds=thresholds_by_stage.get(key, []),
                )
            )

    attempts = [
        OptimizationAttemptProjection(
            pass_number=row.pass_number,
            verdict="passed" if row.passed else "failed",
            objective_name=row.objective_name,
            top_observed_score=row.best_score,
            top_observed_index=row.best_index,
            grid_points_evaluated=len(json.loads(row.grid_points_json)),
            evaluation_from_utc=row.evaluation_from_utc,
            evaluation_to_utc=row.evaluation_to_utc,
            recorded_at_utc=row.recorded_at_utc,
            top_observed_parameters=[
                _metric(name, value, "optimization_results.best_params_json")
                for name, value in json.loads(row.best_params_json).items()
            ],
        )
        for row in optimization
    ]
    reason = (
        explanation.reason_es if explanation and explanation.positive_inconclusive
        else _last_reason(transitions, "No transition reason was persisted for this legacy record.")
    )
    if professional is None:
        legacy_status = "INCONCLUSIVE" if has_execution_profile else "LEGACY"
        professional_summary = ProfessionalDecisionSummary(
            status=legacy_status,
            profile_conformance=legacy_status,
            statistical_sufficiency=legacy_status,
            causality=legacy_status,
            true_walk_forward=legacy_status,
            reproducibility=legacy_status,
            blockers=(
                ["Professional approval evidence has not been persisted."]
                if has_execution_profile else ["Legacy candidate predates professional evidence."]
            ),
        )
    else:
        statuses = (
            professional.tester_profile_status, professional.statistical_status,
            professional.causality_status, professional.walk_forward_status,
        )
        blockers = [name for name, status in zip(
            ("Tester profile", "Statistical sufficiency", "Causality", "True walk-forward"),
            statuses, strict=True,
        ) if status != "PASS"]
        overall = "PASS" if not blockers else (
            "FAIL" if "FAIL" in statuses else "INCONCLUSIVE"
        )
        professional_summary = ProfessionalDecisionSummary(
            status=overall,
            profile_conformance=professional.tester_profile_status,
            statistical_sufficiency=professional.statistical_status,
            causality=professional.causality_status,
            true_walk_forward=professional.walk_forward_status,
            reproducibility="PASS" if overall == "PASS" else "INCONCLUSIVE",
            blockers=blockers,
        )
    if (
        professional_evidence is not None
        and professional_evidence.integrity != "PASS"
        and professional_summary.status == "PASS"
    ):
        professional_summary = professional_summary.model_copy(
            update={
                "status": "INCONCLUSIVE",
                "reproducibility": "INCONCLUSIVE",
                "blockers": [
                    *professional_summary.blockers,
                    "Professional summary lineage is incomplete, malformed, or drifted.",
                ],
            }
        )
    if not screening_opt_in:
        screening_projection = ScreeningProjection(
            state="not_enabled", actionable=False,
            continuation_cost="No screening checkpoint was selected for this campaign.",
        )
    elif screening is not None:
        screening_projection = ScreeningProjection(
            state=screening.decision, actionable=False, decision=screening.decision,
            recorded_at_utc=screening.recorded_at_utc,
            continuation_cost=(
                "A continue decision permits the frozen Model4 shortlist; M1 does not approve."
            ),
        )
    elif candidate.state == "OPTIMIZED" and all(
        row is not None and row.passed for row in (sensitivity, walk_forward, monte_carlo)
    ):
        screening_projection = ScreeningProjection(
            state="pending", actionable=True,
            continuation_cost=(
                "A decision is required before any Model4 producer; no OOS work is dispatched."
            ),
        )
    else:
        screening_projection = ScreeningProjection(
            state="unavailable", actionable=False,
            continuation_cost="The M1 robustness checkpoint is incomplete.",
        )
    calibration_projection = None if funnel_calibration is None else FunnelCalibrationProjection(
        observations=funnel_calibration.observations,
        first_passes=funnel_calibration.first_passes,
        second_passes=funnel_calibration.second_passes,
        failures=funnel_calibration.failures,
        first_choice_pass_rate=funnel_calibration.first_choice_pass_rate,
        second_choice_pass_rate=funnel_calibration.second_choice_pass_rate,
        no_pass_rate=funnel_calibration.no_pass_rate,
        status=funnel_calibration.status,
    )
    return CandidateDossierResponse(
        candidate=CandidateResponse.from_candidate(candidate),
        outcome=candidate.state,
        outcome_reason=reason,
        timeline=timeline,
        optimization_attempts=attempts,
        design=lineage(design, campaign_public_id, candidate.candidate_id) if design else None,
        report_slugs=(
            [design.design_id, candidate.candidate_id] if design else [candidate.candidate_id]
        ),
        limitations=[
            AnalyticalLimitation(
                key="balance_not_equity",
                title="Realized balance is not intratrade equity",
                explanation=(
                    "Tester results contain realized balance outcomes, not a time series of "
                    "open-position "
                    "equity. Intratrade drawdown is therefore unavailable and is not synthesized."
                ),
            ),
            AnalyticalLimitation(
                key="monte_carlo_summary_only",
                title="Monte Carlo paths are not persisted",
                explanation=(
                    "Persisted Monte Carlo values are distribution summaries and percentiles, "
                    "not full "
                    "simulation paths. No equity cone is inferred from them."
                ),
            ),
            AnalyticalLimitation(
                key="funnel_global_scope", title="Global calibration scope",
                explanation=(
                    "Funnel calibration aggregates all candidates under the policy, "
                    "not this campaign alone."
                ),
            ),
            AnalyticalLimitation(
                key="selection_bias", title="Selection bias",
                explanation=(
                    "Only candidates the operator continued past the screening checkpoint "
                    "acquire a Model4 result. The pass rate therefore estimates how often "
                    "that continuation judgement was right, not how often M1 agrees with "
                    "real ticks."
                ),
            ),
            AnalyticalLimitation(
                key="swap_drift", title="Swap drift",
                explanation=(
                    "The Model1 and Model4 objectives are measured at different times, and "
                    "the tester applies the swap rates in force at each run. Part of the "
                    "difference between them is swap drift rather than execution fidelity, "
                    "and no historical swap data exists to separate the two."
                ),
            ),
            AnalyticalLimitation(
                key="discard_has_no_calibration", title="Discard has no calibration row",
                explanation=(
                    "A screening rejection dispatches no Model4 work and creates no "
                    "funnel calibration row."
                ),
            ),
            AnalyticalLimitation(
                key="m1_never_approves", title="M1 never approves",
                explanation=(
                    "M1 robustness evidence only reaches the screening checkpoint; "
                    "it never grants approval."
                ),
            ),
        ],
        screening=screening_projection,
        funnel_calibration=calibration_projection,
        professional_summary=professional_summary,
        professional_evidence=professional_evidence,
        role_snapshots=role_snapshots,
        optimization_trials=[
            OptimizationTrialProjection(
                pass_number=row.pass_number,
                ordinal=row.ordinal,
                parameters=json.loads(row.parameters_json),
                metrics=json.loads(row.metrics_json),
                verdict=row.verdict,
                tester_receipt_sha256=row.tester_receipt_sha256,
            ) for row in trials
        ],
    )


def design_dossier(
    *,
    design: StrategyDesignRecord,
    campaign_public_id: str,
    candidate_public_id: str | None,
) -> DesignDossierResponse:
    stages = (
        ("structural", "Structural validation"),
        ("compile", "Compilation"),
        ("static", "Static verification"),
        ("smoke", "Smoke test"),
        ("semantic", "Semantic verification"),
        ("minting", "Candidate minting"),
    )
    failure_key = design.failure_stage if design.failure_stage in dict(stages) else None
    timeline: list[StageProjection] = []
    stopped = False
    for key, label in stages:
        if design.status == "GENERATED" and key == "minting":
            status = "passed"
            stage_reason = "The design record binds a minted candidate and code hash."
        elif design.status == "GENERATED":
            status = "unavailable"
            stage_reason = "No stage-specific persisted verdict is available."
        elif design.status == "DRAFTED":
            status = "unavailable"
            stage_reason = "The drafted design has no stage-specific persisted verdict."
        elif key == failure_key:
            status = "failed"
            stage_reason = f"Persisted generation failure stage: {design.failure_stage}."
            stopped = True
        elif stopped:
            status = "not_reached"
            stage_reason = "Generation stopped after an earlier failed stage."
        elif failure_key is None:
            status = "unavailable"
            stage_reason = "The legacy failure stage is unknown; no verdict is inferred."
        else:
            status = "unavailable"
            stage_reason = "No stage-specific persisted verdict is available."
        timeline.append(
            StageProjection(
                key=key,
                status=status,
                label=label,
                reason=stage_reason,
                occurred_at_utc=(
                    design.finalized_at_utc if status == "failed" or key == "minting" else None
                ),
                source="strategy_designs",
            )
        )
    if design.status == "GENERATION_FAILED":
        reason = f"Generation stopped at {design.failure_stage or 'an unknown stage'}."
    elif design.status == "GENERATED":
        reason = "Generation completed and a candidate was minted."
    else:
        reason = "Design is drafted; generation has no terminal outcome yet."
    return DesignDossierResponse(
        design=lineage(design, campaign_public_id, candidate_public_id),
        outcome=design.status,
        outcome_reason=reason,
        timeline=timeline,
        report_slugs=[design.design_id],
        candidate_id=candidate_public_id,
    )
