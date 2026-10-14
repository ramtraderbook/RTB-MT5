"""Report-only native binding. Descriptions never grant execution or gate authority.

Staged inputs require existing reconstruction, signed seals and native receipts/context.
OAT has no observed-model/plan-ID receipt: its separate write-time context states that
limitation explicitly. Neither path creates receipts, populations, dispatches or evidence.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from rtb.campaign.staged_optimization_gate import (
    reconstruct_funnel_selection,
    reconstruct_staged_optimization,
)
from rtb.optimization.models import FunnelSelectionResult
from rtb.optimization.profile_plan import validate_profile_document
from rtb.orchestrator.staged_optimization import resolve_staged_attempt
from rtb.reporting.profile_evidence import (
    METRICS,
    AxisLevels,
    MetricObservation,
    PopulationInput,
    PopulationKey,
    build_profile_statistics,
)
from rtb.reporting.profile_neighbours import build_profile_neighbours
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from rtb.tester.receipt import TesterExecutionReceipt
from rtb.tester.report import parse_report


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _native_context(conn, candidate_id: int):
    row = conn.execute("SELECT candidate_id FROM candidates WHERE id=?", (candidate_id,)).fetchone()
    if row is None:
        raise ValueError("profile report native candidate is unavailable")
    candidate = CandidateRepository(conn).get(row[0])
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    profiles = ExecutionProfileRepository(conn)
    projection = profiles.project_for_campaign(campaign.id)
    runtime = profiles.runtime_projection(projection.profile_id)
    generation = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
    if generation is None:
        raise ValueError("profile report selected generation is unavailable")
    code = GenerationAttemptRepository(conn).code_sha256(generation.attempt_id)
    causal = CandidateCausalAuthorityRepository(conn).get(candidate.id)
    if (causal is None or causal.candidate_key != candidate.candidate_id
            or causal.campaign_id != campaign.id or code != causal.code_sha256
            or causal.runtime_profile_sha256 != runtime.runtime_profile_sha256
            or causal.campaign_profile_sha256 != runtime.campaign_profile_sha256):
        raise ValueError("profile report native code/profile authority differs")
    return candidate, campaign, generation, runtime, code


def _m1(repository, plan, dispatch, saved, parameters, expected, report_root):
    payload = json.loads(saved[1])
    raw = json.loads(saved[2])
    receipt = ExploratoryExecutionReceipt(**{
        **raw, "reservation": ExploratoryReservation(**raw["reservation"]),
    })
    receipt.require_non_decisive()
    if type(receipt.model) is not int or type(receipt.schema_version) is not int:
        raise ValueError("profile report exploratory model/schema type differs")
    reservation = receipt.reservation
    if (dispatch.candidate_id != plan.candidate_id
            or dispatch.stage != "SCREENING_MODEL1_M1_OHLC"
            or dispatch.plan_sha256 != plan.plan_sha256
            or reservation.dispatch_id != dispatch.dispatch_id
            or payload.get("dispatch_id") != dispatch.dispatch_id
            or reservation.plan_sha256 != plan.plan_sha256
            or reservation.parameters_json != _json(parameters)
            or any(getattr(reservation, name) != value for name, value in expected.items())):
        raise ValueError("profile report exploratory native reservation differs")
    if report_root is None:
        raise ValueError("profile report exploratory report root is unavailable")
    root = Path(report_root).resolve()
    report_path = (root / dispatch.dispatch_id / "report.htm").resolve()
    if (not report_path.is_relative_to(root)
            or hashlib.sha256(report_path.read_bytes()).hexdigest() != receipt.report_sha256):
        raise ValueError("profile report exploratory report hash differs")
    metrics = parse_report(report_path).metrics
    measured = {"net_profit": metrics.total_net_profit, "max_drawdown": metrics.max_drawdown,
                "total_trades": metrics.total_trades}
    native_metrics = payload.get("metrics", payload)
    if any(type(native_metrics.get(name)) not in (int, float)
           or native_metrics.get(name) != value for name, value in measured.items()):
        raise ValueError("profile report exploratory native parsed metrics differ")
    # A selectable boolean alone is not score authentication. Reapply the frozen native rule.
    identity = json.loads(dispatch.identity_json)
    objective = identity.get("objective_name", "net_profit_over_max_drawdown")
    minimum = identity.get("minimum_trades", json.loads(plan.plan_json)["minimum_trades_per_point"])
    net, dd, trades = measured.values()
    if objective == "net_profit_over_max_drawdown":
        score = net / dd if trades >= minimum and net > 0 and dd > 0 else None
    elif objective == "net_profit":
        score = net
    else:
        raise ValueError("profile report unsupported native objective")
    if (type(payload.get("selectable")) is not bool
            or payload["selectable"] != (score is not None)
            or (score is not None and float(payload["objective"]) != score)
            or (score is None and payload.get("objective") not in (None, "0", 0))):
        raise ValueError("profile report exploratory native objective differs")
    return receipt, native_metrics, payload


def _m4(repository, dispatch, saved, expected, campaign):
    identity = json.loads(dispatch.identity_json)
    payload = repository.require_authenticated_ranking(
        dispatch, objective_name=identity["objective_name"],
            minimum_trades=identity["minimum_trades"],
    )
    receipt = TesterExecutionReceipt.from_json(saved[2])
    reservation = receipt.reservation_identity
    if (reservation is None or receipt.effective.model != 4
            or reservation.candidate_id != expected["candidate_id"]
            or reservation.code_sha256 != expected["code_sha256"]
            or reservation.generation_attempt_id != expected["generation_attempt_id"]
            or reservation.requested_profile_sha256 != expected["runtime_profile_sha256"]
            or reservation.campaign_id != campaign.campaign_id
            or (receipt.dataset.window_from_utc, receipt.dataset.window_to_utc) != (
                expected["window_from_utc"], expected["window_to_utc"])):
        raise ValueError("profile report decisive native context differs")
    return receipt, payload["metrics"], payload


def _coordinate(rank: str, domains: list[dict]) -> tuple[int, ...]:
    # Decode ONLY authenticated saved ranks; no sampling, Cartesian traversal or new IDs.
    remainder = int(rank)
    result = []
    for domain in reversed(domains):
        remainder, index = divmod(remainder, len(domain["values"]))
        result.append(index)
    if remainder:
        raise ValueError("profile report rank exceeds its saved domain")
    return tuple(reversed(result))


def _return_drawdown_missing_reason(metrics):
    """Classify retained DD applicability without coercing or replacing native values."""
    if "max_drawdown" not in metrics:
        return "not_retained"
    dd = metrics["max_drawdown"]
    if dd is None:
        return "unknown"
    if (type(dd) not in (int, float) or dd <= 0
            or (type(dd) is float and not math.isfinite(dd))):
        return "not_applicable"
    return None


def _observations(pid, key, metrics, payload=None, *, retained=False):
    values = {"net_profit": metrics.get("net_profit"),
              "max_drawdown": metrics.get("max_drawdown"),
              "trade_count": metrics.get("total_trades")}
    if retained:
        values.update({name: metrics[name] for name in METRICS if name in metrics})
    if payload is not None:
        values["score"] = payload.get("objective") if payload["selectable"] else None
    # Return/DD is descriptive; never replace a native score or supply a gate metric.
    net, dd = values["net_profit"], values["max_drawdown"]
    dd_reason = _return_drawdown_missing_reason(metrics)
    if (dd_reason is None and type(net) in (int, float)
            and (type(net) is int or math.isfinite(net))):
        values["return_to_max_drawdown"] = net / dd
    annotations = payload.get("report_metric_causes") if payload is not None else None
    if annotations is not None:
        if _json(annotations) != _json(scalar_cause_annotations(metrics, payload["selectable"])):
            raise ValueError("profile report sealed scalar causes differ from native values")
    rows = []
    for name in METRICS:
        excluded = "native_objective_exclusion" if (
            name == "score" and payload is not None and payload["selectable"] is False) else None
        reason = None
        if name not in values:
            reason = "not_retained"
        elif values[name] is None and excluded is None:
            reason = "unknown"
        if name == "return_to_max_drawdown" and dd_reason is not None:
            reason = dd_reason
        rows.append(MetricObservation(pid, name, key, values.get(name), excluded, reason))
    return tuple(rows)


def scalar_cause_annotations(metrics: dict, selectable: bool) -> dict:
    """Only newly retained, explicit causes; required native metrics stay untouched."""
    causes = {}
    if selectable is False:
        causes["score"] = {"state": "excluded", "reason": "native_objective_exclusion"}
    if metrics.get("max_drawdown") == 0:
        causes["return_to_max_drawdown"] = {"state": "missing", "reason": "not_applicable"}
    return {"schema_version": 1, "causes": causes}


# Native dimensions already used by reporting.comparison; independent of retained values.
_NATIVE_METRIC_UNITS = (
    ("trade_count", "count"), ("profit_factor", "ratio"),
    ("return_to_max_drawdown", "ratio"), ("win_rate_percent", "percent"),
    ("max_drawdown_percent", "percent"), ("max_stagnation_days", "days"),
)


def bind_staged_profile_evidence(conn, *, candidate_id: int, result,
    report_root=None) -> str | None:
    """Bind one native stage/model/window, then invoke public pure D4/D5 projections."""
    repository = StagedOptimizationRepository(conn)
    plan = repository.get_plan(candidate_id)
    if plan is None:
        raise ValueError("profile report staged plan is unavailable")
    document = json.loads(plan.plan_json)
    if "profile_plan" not in document:
        return None  # Legacy calls remain byte-for-byte payload compatible.
    if isinstance(result, FunnelSelectionResult):
        reconstruct_funnel_selection(conn, candidate_id, result)
        stage = "SCREENING_MODEL1_M1_OHLC"
        ordinals = tuple(range(len(document["points"])))
    else:
        reconstruct_staged_optimization(conn, candidate_id, result)
        stage = "DECISIVE_MODEL4"
        promotion = conn.execute(
            "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        ordinals = tuple(row["ordinal"] for row in json.loads(promotion[0])["shortlist"])
    frozen = validate_profile_document(document).envelope()
    candidate, campaign, generation, runtime, code = _native_context(conn, candidate_id)
    pinned = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    if (pinned is None or _json(json.loads(pinned.optimization_json)) != _json(frozen["config"])
            or candidate.lineage_strategy_id != frozen["config"]["strategy_id"]):
        raise ValueError("profile report native frozen config/strategy binding differs")
    expected = {"candidate_id": candidate.candidate_id,
        "generation_attempt_id": generation.attempt_id,
                "code_sha256": code, "runtime_profile_sha256": runtime.runtime_profile_sha256,
                "symbol": runtime.runtime_profile.symbol, "period": "M1",
                "window_from_utc": campaign.train_start_utc,
                    "window_to_utc": campaign.oos_start_utc}
    if stage == "SCREENING_MODEL1_M1_OHLC":
        expected["window_from_utc"] = (
            f"{date.fromisoformat(campaign.train_start_utc[:10]).isoformat()}T00:00:00Z"
        )
        expected["window_to_utc"] = (
            f"{date.fromisoformat(campaign.oos_start_utc[:10]).isoformat()}T00:00:00Z"
        )
    if stage == "DECISIVE_MODEL4":
        # Existing producer reservation is inclusive; M1 bar attestation is exclusive.
        native_end = date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1)
        expected["window_from_utc"] = f"{campaign.train_start_utc[:10]}T00:00:00Z"
        expected["window_to_utc"] = native_end.strftime("%Y-%m-%dT00:00:00Z")
    window = (expected["window_from_utc"], expected["window_to_utc"])
    key = PopulationKey(stage, "1" if stage.startswith("SCREENING") else "4", window)
    axes = tuple(AxisLevels(d["name"], tuple(d["values"])) for d in frozen["domains"])
    ids, coordinates, observations, receipts = [], [], [], []
    currency = None
    for ordinal in ordinals:
        point = frozen["points"][ordinal]
        selection = resolve_staged_attempt(repository, candidate_id=candidate_id,
                                           stage=stage, ordinal=ordinal)
        dispatch, saved = selection.dispatch, selection.outcome
        if (saved is None or saved[2] is None or dispatch.point_ordinal != ordinal
                or dispatch.plan_sha256 != plan.plan_sha256
                or _json(json.loads(dispatch.identity_json)["parameters"])
                != _json(point["parameters"])
                or repository.sealed_outcome(dispatch.dispatch_id) != saved[1:]):
            raise ValueError("profile report native selected dispatch/seal differs")
        if key.model == "1":
            receipt, metrics, payload = _m1(
                repository, plan, dispatch, saved, point["parameters"], expected, report_root,
            )
            source_period = receipt.reservation.period
        else:
            receipt, metrics, payload = _m4(repository, dispatch, saved, expected, campaign)
            currency = receipt.effective.currency
            source_period = receipt.reservation_identity.requested_period
        coordinate = _coordinate(point["rank"], frozen["domains"])
        if any(point["parameters"][axis.name] != axis.values[index]
               for axis, index in zip(axes, coordinate, strict=True)):
            raise ValueError("profile report native coordinate/parameters differ")
        ids.append(point["point_id"])
        coordinates.append((point["point_id"], coordinate))
        observations.extend(_observations(point["point_id"], key, metrics, payload))
        receipts.append({
            "point_id": point["point_id"], "dispatch_id": dispatch.dispatch_id,
            "receipt_sha256": receipt.canonical_sha256(), "source_period": source_period,
            "source_period_role": "bar_cache_probe" if key.model == "1" else "tester_period",
            "tester_period": None if key.model == "1" else source_period,
        })
    population = PopulationInput(
        key, tuple(ids), tuple(ids), tuple(ids),
        int(frozen["N"]) if key.model == "1" else None, axes, tuple(coordinates),
        currency=currency, drawdown_basis="native_report_max_drawdown_absolute",
    )
    units = _NATIVE_METRIC_UNITS + (
        (("net_profit", currency), ("max_drawdown", currency)) if currency is not None else ()
    )
    return _json({
        "schema_version": 1, "kind": "staged_joint_profile", "state": "available",
        "binding": "existing_native_seal_receipt_and_context",
        "source_plan": frozen, "native_plan_sha256": plan.plan_sha256,
        "native_receipts": receipts,
        "statistics": build_profile_statistics(
            population, tuple(observations), units=units,
        ).document(),
        "neighbours": build_profile_neighbours(
            population, tuple(observations), units=units,
        ).document(),
        "limitations": ["raw_launch_retry_reuse_failure_counts_not_retained",
                        "descriptive_not_gate_or_approval_evidence"],
    })


@dataclass(frozen=True, slots=True)
class OatReportContext:
    """Write-time native input/window admission, not observed-model/completion authority."""
    envelope_json: str
    candidate_id: str
    campaign_id: str
    window: tuple[str, str]


def bind_oat_profile_evidence(context: OatReportContext, result) -> str:
    """Separate OAT measured-row reading; unknown A/C/model never become completion."""
    if type(context) is not OatReportContext:
        raise ValueError("explicit immutable OAT report context required")
    envelope = json.loads(context.envelope_json)
    provenance = envelope["anchor_provenance"]
    if (envelope.get("schema_version") != 1 or envelope.get("mode") != "percentage-oat-v1"
            or provenance.get("candidate_id") != context.candidate_id
            or provenance.get("campaign_id") != context.campaign_id
            or (provenance.get("evaluation_from_utc"),
                provenance.get("evaluation_to_utc")) != context.window):
        raise ValueError("OAT report input/window context differs")
    material = {name: value for name, value in envelope.items() if name != "plan_digest"}
    if hashlib.sha256(_json(material).encode()).hexdigest() != envelope.get("plan_digest"):
        raise ValueError("OAT report saved plan integrity differs; not native receipt authority")
    points = envelope["points"]
    native_grid = tuple(point.to_dict() for point in result.grid_points)
    if native_grid != tuple({k: v for k,
        v in point.items() if k != "point_id"} for point in points):
        raise ValueError("OAT report measured grid differs from its admitted input")
    key = PopulationKey("sensitivity", None, context.window)
    axes = tuple(AxisLevels(d["name"], tuple(d["values"])) for d in envelope["domains"])
    ids = tuple(point["point_id"] for point in points)
    coords = tuple((point["point_id"],
        tuple(axis.values.index(point["params"][axis.name]) for axis in axes))
                   for point in points)
    geometry = PopulationInput(key, ids, axes=axes, coordinates=coords)
    # Scalar denominators are actual measured rows, not admitted input plans or C.
    population = PopulationInput(key, axes=axes)
    by_index = {point["index"]: point for point in points}
    seen, observations = set(), []
    for row in result.point_results:
        if row.index not in by_index or row.index in seen:
            raise ValueError("OAT report duplicate/foreign measured row")
        point = by_index[row.index]
        if (row.param_name, row.offset) != (point["param_name"], point["offset"]):
            raise ValueError("OAT report measured row/input identity differs")
        seen.add(row.index)
        metrics = {name: getattr(row, name) for name in (
            "net_profit", "max_drawdown", "total_trades", "profit_factor", "expected_payoff",
                "max_drawdown_percent",
        )}
        observations.extend(_observations(point["point_id"], key, metrics, retained=True))
    return _json({
        "schema_version": 1, "kind": "separate_oat_profile", "state": "partial_provenance",
        "binding": "native_write_time_inputs_and_window_only", "source_plan": envelope,
        "oat_population_size": envelope["N"],
        "statistics": build_profile_statistics(
            population, tuple(observations), units=_NATIVE_METRIC_UNITS,
        ).document(),
        "neighbours": build_profile_neighbours(
            geometry, tuple(observations), units=_NATIVE_METRIC_UNITS,
        ).document(),
        "limitations": ["observed_model_and_completed_plan_ids_not_retained",
                        "A_C_and_raw_launch_retry_reuse_failure_counts_unavailable",
                        "scalar_denominators_are_measured_rows_not_native_completion",
                        "OAT_N_is_not_a_Cartesian_joint_population",
                        "OAT_not_joint_interaction_proof_or_gate_evidence"],
    })
