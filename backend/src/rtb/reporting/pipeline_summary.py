"""Read-only, best-effort closure projection for the unattended runner.

A closure is not a gate: it reports retained evidence and never decides or
repairs it. Missing evidence and failed reads remain distinguishable.
"""
from __future__ import annotations

import math
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from rtb.analytics.performance import PerformanceSummary
from rtb.backtest_snapshot_contract import RunRole
from rtb.oos_outcome_explanation import explain_oos_decision
from rtb.oos_sample_advisory import OOSSampleAdvisory
from rtb.reporting.approval import _window
from rtb.storage.backtest_snapshots import SnapshotAssociation, snapshot_projection
from rtb.storage.campaigns import (
    CampaignRobustnessConfigRepository,
    CandidateBacktestRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    OOSResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.evaluation_read_model import get_final_evaluation
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.storage.oos_sample_evidence import oos_sample_advisory_for_candidate
from rtb.storage.repositories import BacktestOpeningRepository, BacktestRepository


@dataclass(frozen=True, slots=True)
class Stage:
    name: str
    status: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Measurement:
    status: str
    summary: PerformanceSummary | None = None
    start: str | None = None
    end: str | None = None
    capital: float | None = None
    currency: str | None = None


@dataclass(frozen=True, slots=True)
class PipelineSummary:
    run: str
    symbol: str
    timeframe: str
    outcome: str
    stages: tuple[Stage, ...]
    in_sample: Measurement
    out_of_sample: Measurement
    reason: str
    next_action: str = ""
    reports_url: str | None = None
    oos_sample_advisory: OOSSampleAdvisory | None = None


_SAFE_CODE = re.compile(r"[A-Za-z0-9_.:;,+/=<>-]{1,480}\Z")
_STATES = {
    "COMPILED": "compile", "SMOKE_TEST_PASSED": "smoke",
    "BACKTESTED": "in-sample", "OPTIMIZED": "optimization",
    "OUT_OF_SAMPLE_PASSED": "out-of-sample", "WALK_FORWARD_PASSED": "walk-forward",
    "SENSITIVITY_PASSED": "sensitivity", "MONTE_CARLO_PASSED": "monte-carlo",
    "APPROVED_FOR_DEMO": "approval",
}


def _safe(value: object, default: str = "unknown") -> str:
    if not isinstance(value, str) or not _SAFE_CODE.fullmatch(value):
        return default
    return value


_TERM = re.compile(r"([A-Za-z0-9_.-]+):value=([-+0-9.eE]+):threshold=([-+0-9.eE]+)")
_MC_POLICY_REASON = re.compile(r"montecarlo:policy-v(\d+):rejected:([a-z0-9_]+(?:,[a-z0-9_]+)*)")


def _terms(code: str) -> str | None:
    """Render `<stage>:rejected:<term>;<term>...` when every term is value/threshold."""
    match = re.fullmatch(r"[A-Za-z0-9_.-]+:rejected:(.+)", code)
    if not match:
        return None
    parts = []
    for term in match.group(1).split(";"):
        found = _TERM.fullmatch(term)
        try:
            if not found or not all(math.isfinite(float(v)) for v in found.group(2, 3)):
                return None
        except ValueError:
            return None
        parts.append(f"{found.group(1)}: observed {found.group(2)}; required {found.group(3)}")
    return " and ".join(parts) + f" ({code})"


def _monte_carlo_policy_detail(
    checks: tuple[str, ...], result_json: object, monte_carlo_json: object
) -> str | None:
    """Measured value and frozen limit per failed check, from persisted rows only.

    Display only: the verdict is the gate's; this never decides. Any missing or
    malformed field returns None so the caller keeps the check names alone.
    """
    import json

    try:
        result = json.loads(result_json)
        policy = json.loads(monte_carlo_json)["risk_policy"]
        capital = float(result["starting_balance"])
        if not (math.isfinite(capital) and capital > 0):
            return None
        parts = []
        for check in checks:
            if check == "drawdown":
                level = int(policy["drawdown_percentile"])
                value = float(result[f"dd_p{level}"])
                limit = float(policy["max_drawdown_pct"])
                parts.append(f"drawdown: dd_p{level} observed {value:.2f} "
                             f"({value / capital * 100:.2f}% of starting capital {capital:.2f}); "
                             f"limit <= {limit}%")
            elif check == "profit_p10":
                value = float(result["profit_p10"])
                limit = float(policy["min_profit_p10_pct"])
                parts.append(f"profit_p10: observed {value:.2f} "
                             f"({value / capital * 100:.2f}% of starting capital {capital:.2f}); "
                             f"required >= {limit}%")
            elif check == "ruin":
                value = float(result["risk_of_ruin"])
                limit = float(policy["ruin_max_frequency_pct"])
                parts.append(f"ruin: observed {value * 100:.2f}% of simulations; "
                             f"limit <= {limit}%")
            else:
                return None
            if not (math.isfinite(value) and math.isfinite(limit)):
                return None
        return " and ".join(parts)
    except (ValueError, TypeError, KeyError, IndexError, OverflowError):
        return None


def _walk_forward_detail(recorded: object, walk_forward_json: object) -> str | None:
    """Each failed walk-forward condition with its frozen limit, from persisted rows only.

    Display only: the verdict is the gate's; this never decides. Mirrors the
    criterion's three AND-ed terms. Missing or malformed evidence returns None.
    """
    import json

    try:
        config = json.loads(walk_forward_json)
        minimum = float(config["min_profitable_fold_fraction"])
        limit = float(config["max_fold_profit_share"])
        fraction = float(recorded.profitable_fold_fraction)
        share = float(recorded.max_fold_profit_share)
        folds = json.loads(recorded.fold_metrics_json)
        if not isinstance(folds, list) or not folds:
            return None
        total = sum(float(fold["net_profit"]) for fold in folds)
        if not all(math.isfinite(v) for v in (minimum, limit, fraction, share, total)):
            return None
        parts = []
        if fraction < minimum:
            parts.append(f"profitable_fold_fraction: observed {fraction:.4f}; "
                         f"required >= {minimum}")
        if total <= 0:
            parts.append(f"total_net_profit: observed {total:.2f}; required > 0")
        if share > limit:
            parts.append(f"max_fold_profit_share: observed {share:.4f}; limit <= {limit}")
        return " and ".join(parts) or None
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def _reason(value: object) -> str:
    code = _safe(value, "unavailable")
    policy = _MC_POLICY_REASON.fullmatch(code)
    if policy:
        checks = policy.group(2).replace(",", ", ")
        return f"Monte Carlo risk policy v{policy.group(1)} failed: {checks} ({code})"
    if ";" in code:
        rendered = _terms(code)
        if rendered:
            return rendered
    match = re.fullmatch(
        r"([A-Za-z0-9_.-]+):rejected:([A-Za-z0-9_.-]+):value=([-+0-9.eE]+):threshold=([-+0-9.eE]+)",
        code,
    )
    if match:
        try:
            if all(math.isfinite(float(v)) for v in match.group(3, 4)):
                return (
                    f"{match.group(2)}: observed {match.group(3)}; "
                    f"required {match.group(4)} ({code})"
                )
        except ValueError:
            pass
    match = re.fullmatch(
        r"optimization:rejected:all_points_unprofitable:points=(\d+):min_trades=(\d+)", code
    )
    if match:
        return (f"all_points_unprofitable: {match.group(1)} grid point(s), none profitable "
                f"with >= {match.group(2)} trades ({code})")
    match = re.fullmatch(r"smoke:rejected:trades=(\d+):min=(\d+)", code)
    if match:
        return f"smoke: observed {match.group(1)} trades; required >= {match.group(2)} ({code})"
    return (
        code + " (detail unavailable)"
        if code != "unavailable" else "Rejection detail unavailable"
    )


def _technical_job_reason(conn: sqlite3.Connection, job_id: object,
                          candidate_id: str, reason: str) -> str:
    """Translate only recognized retained facts, never arbitrary diagnostic text."""
    if reason != "technical_execution_failure" or not isinstance(job_id, str):
        return reason
    try:
        row = conn.execute(
            "SELECT error FROM operator_jobs WHERE id=? AND candidate_public_id=? "
            "AND kind='drive' AND state='failed'", (job_id, candidate_id),
        ).fetchone()
    except sqlite3.Error:
        return reason
    error = row[0] if row else None
    if (isinstance(error, str)
            and error.startswith("rtb.tester.errors.ProcessLaunchError:")
            and "IPC send failed" in error
            and "owned terminal lease lost authenticated identity" in error):
        return reason + ": MT5 communication failed (IPC); the owned terminal identity was lost"
    return reason


def _report_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 500 or any(c in value for c in "\r\n| "):
        return None
    try:
        url = urlsplit(value)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username
                or url.password or url.query or url.fragment or url.path != "/reports/index.html"):
            return None
        _ = url.port
    except ValueError:
        return None
    return value


def _measurement(conn: sqlite3.Connection, candidate: int, stage: str,
                 *, backtest_id: int | None = None,
                 candidate_public_id: str | None = None) -> Measurement:
    evidence = (CandidateBacktestRepository(conn).get_evidence(candidate, stage)
                if backtest_id is None else None)
    start = evidence.evaluation_from_utc if evidence else None
    end = evidence.evaluation_to_utc if evidence else None
    if backtest_id is None and evidence:
        backtest_id = evidence.backtest_id
    if backtest_id is None:
        return Measurement("not recorded")
    if evidence and evidence.backtest_id != backtest_id:
        return Measurement("unavailable", start=start, end=end)
    row = BacktestRepository(conn).get(backtest_id)
    opening = BacktestOpeningRepository(conn).get(backtest_id)
    # _window supplies legacy zero/fallback values; never expose them as evidence.
    required = (row.total_net_profit, row.gross_profit, row.gross_loss, row.max_drawdown)
    if (opening is None or not opening.opening_balance_at_utc
            or not math.isfinite(opening.opening_balance) or opening.opening_balance <= 0
            or any(value is None or not math.isfinite(value) for value in required)
            or any(value is not None and not math.isfinite(value)
                   for value in (row.profit_factor, row.max_drawdown_percent))):
        return Measurement("unavailable", start=start, end=end)
    window = _window(conn, stage, backtest_id)
    if window is None or window.summary is None or not window.points:
        return Measurement("unavailable", start=start, end=end)
    # A conflicting opening timestamp makes _window fall back to a derived seed.
    from datetime import datetime
    try:
        recorded_at = datetime.fromisoformat(opening.opening_balance_at_utc.replace("Z", "+00:00"))
        first_at = datetime.fromisoformat(window.points[0][0].replace("Z", "+00:00"))
    except ValueError:
        return Measurement("unavailable", start=start, end=end)
    if recorded_at != first_at or window.points[0][1] != opening.opening_balance:
        return Measurement("unavailable", start=start, end=end)
    currency = None
    if stage == "in-sample" and candidate_public_id is not None:
        try:
            projection = snapshot_projection(conn, backtest_id, association=SnapshotAssociation(
                role=RunRole.INITIAL_IS, stage="in-sample", attempt_identity=None,
                candidate_id=candidate_public_id, run_identity=row.run_hash,
            ))
            fact = projection["context"]["currency"] if projection["available"] is True else {}
            value = fact.get("value")
            if (fact.get("status") == "available" and isinstance(value, str)
                    and re.fullmatch(r"[A-Z]{3}", value)):
                currency = value
        except (sqlite3.Error, ValueError, TypeError, KeyError, AttributeError):
            pass  # Snapshot evidence is optional; preserve the measured result.
    return Measurement("measured", window.summary, start, end, opening.opening_balance, currency)


def project(db: Path | None, candidate_id: str | None, evidence: dict[str, object],
            *, run: str = "unknown", symbol: str = "unknown",
            timeframe: str = "unknown") -> PipelineSummary:
    """Project only an existing SQLite file; never initialize or reconcile it."""
    outcome_data = evidence.get("outcome")
    outcome_data = outcome_data if isinstance(outcome_data, dict) else {}
    mission_state = _safe(outcome_data.get("mission_state"))
    job_state = _safe(outcome_data.get("job_state"))
    mission_id = outcome_data.get("mission_id")
    reports_url = _report_url(outcome_data.get("report_index_url"))
    events = evidence.get("events")
    authoring: dict[str, Stage] = {}
    for event in events if isinstance(events, list) else ():
        if not isinstance(event, dict) or not isinstance(event.get("payload"), dict):
            continue
        payload = event["payload"]
        if event.get("event") != "response":
            continue
        event_stage = event.get("stage")
        if payload.get("ok") is False:
            if event_stage in {"compile", "static", "smoke", "semantic", "mint"}:
                authoring[event_stage] = Stage(event_stage, "error", "tool refused")
            continue
        if event_stage in {"static", "smoke"} and type(payload.get("passed")) is bool:
            authoring[event_stage] = Stage(
                event_stage, "passed" if payload["passed"] else "rejected",
                "verification, not performance",
            )
        elif event_stage == "semantic" and payload.get("outcome") in {"VERIFIED", "REFUTED"}:
            authoring[event_stage] = Stage(
                event_stage, "passed" if payload["outcome"] == "VERIFIED" else "rejected",
                "verification, not performance",
            )
        elif event_stage == "compile" and isinstance(payload.get("ex5_path"), str):
            authoring[event_stage] = Stage(event_stage, "passed")
        elif event_stage == "mint" and payload.get("candidate_state") == "GENERATED":
            authoring[event_stage] = Stage(event_stage, "passed")
            authoring["generation"] = Stage("generation", "passed")
        if event.get("tool") == "get_operator_job_progress":
            job_state = _safe(payload.get("state"))
            reports_url = _report_url(payload.get("report_index_url")) or reports_url
        if isinstance(payload.get("mission_id"), str):
            mission_id = payload["mission_id"]
    status = _safe(evidence.get("status"))
    failed_stage = _safe(evidence.get("stage")) if status == "error" else "unknown"
    outcome = mission_state if mission_state in {
        "APPROVED", "REJECTED", "NEEDS_DECISION", "INSUFFICIENT_EVIDENCE"
    } else ("error" if status == "error" else "unknown")
    stages: list[Stage] = list(authoring.values())
    reason = "Details unavailable"
    gate_rejection_exit = False
    ins = Measurement("unavailable")
    oos = Measurement("unavailable")
    advisory = None
    mission_measured = None
    if db is not None and candidate_id and db.is_file():
        try:
            with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                conn.execute("PRAGMA query_only=ON")
                if isinstance(mission_id, str):
                    try:
                        row = conn.execute(
                            "SELECT to_state, measured_outcome FROM unattended_mission_transitions "
                            "WHERE mission_id=? ORDER BY ordinal DESC LIMIT 1", (mission_id,)
                        ).fetchone()
                        if row and row[0] in {
                            "APPROVED", "REJECTED", "NEEDS_DECISION", "INSUFFICIENT_EVIDENCE"
                        }:
                            outcome = row[0]
                            mission_measured = row[1]
                            reason = _technical_job_reason(
                                conn, outcome_data.get("job_id"), candidate_id,
                                _safe(row[1], "Mission detail unavailable"),
                            )
                    except sqlite3.Error:
                        pass
                candidate = CandidateRepository(conn).get(candidate_id)
                if candidate.state == "CANDIDATE_REJECTED" and outcome in {"unknown", "error"}:
                    outcome = "REJECTED"
                if (candidate.state in {"CANDIDATE_REJECTED", "CANDIDATE_POSITIVE_INCONCLUSIVE"}
                        and job_state == "failed"):
                    # Exit 3 denotes a terminal gate outcome, not a technical failure.
                    try:
                        row = conn.execute(
                            "SELECT exit_code FROM operator_jobs WHERE id=? "
                            "AND candidate_public_id=? AND kind='drive' AND state='failed'",
                            (outcome_data.get("job_id"), candidate_id),
                        ).fetchone()
                        gate_rejection_exit = bool(row) and type(row[0]) is int and row[0] == 3
                    except sqlite3.Error:
                        pass
                if candidate.state == "APPROVED_FOR_DEMO" and outcome == "unknown":
                    try:
                        final = get_final_evaluation(conn, candidate_id)
                        if final is not None and final.verdict == "approved":
                            outcome = "APPROVED"
                    except (sqlite3.Error, ValueError, TypeError, OverflowError):
                        pass
                try:
                    advisory = oos_sample_advisory_for_candidate(conn, candidate.id)
                except (sqlite3.Error, ValueError, TypeError, OverflowError,
                        KeyError, AttributeError):
                    pass
                transitions = TransitionLogRepository(conn).list_for_candidate(candidate.id)
                rejection_code = ""
                for transition in transitions:
                    name = _STATES.get(transition.to_state)
                    if name and (name != "approval" or outcome == "APPROVED"):
                        # Post-OOS robustness states are replay transitions, not proof of execution.
                        detail = (
                            "replayed transition" if "replayed-pre-oos" in transition.reason else ""
                        )
                        stages.append(Stage(name, "passed", detail))
                    if (transition.to_state == "CANDIDATE_REJECTED" and not (
                        candidate.state == "CANDIDATE_POSITIVE_INCONCLUSIVE"
                        and transition.reason.startswith("oos:")
                    )):
                        code = _safe(transition.reason, "unavailable")
                        stages.append(Stage(_safe(transition.reason.split(":", 1)[0]),
                                            "rejected", code))
                        reason = _reason(transition.reason)
                        rejection_code = code
                try:
                    ins = _measurement(conn, candidate.id, "in-sample",
                                       candidate_public_id=candidate_id)
                except (sqlite3.Error, ValueError, TypeError, OverflowError, KeyError):
                    ins = Measurement("unavailable")
                try:
                    result = OOSResultRepository(conn).get(candidate.campaign_id)
                    if (result is not None and result.candidate_id == candidate.id
                            and candidate.state == "CANDIDATE_POSITIVE_INCONCLUSIVE"):
                        explanation = explain_oos_decision(result.metrics_json)
                        # A technical or ambiguous execution stop keeps precedence:
                        # the outcome is claimed only when the mission projected it or
                        # no mission/job evidence contradicts it.
                        claim = (
                            (outcome == "INSUFFICIENT_EVIDENCE"
                             and mission_measured == "native_positive_inconclusive")
                            or (outcome in {"unknown", "error"}
                                and job_state not in {"lost", "refused", "running", "queued"})
                        )
                        if explanation.positive_inconclusive:
                            stages.append(Stage("out-of-sample", "positive-inconclusive"))
                            if claim:
                                outcome = "POSITIVE_INCONCLUSIVE"
                                reason = explanation.reason_es or "Details unavailable"
                    if (result is not None and result.candidate_id == candidate.id
                            and result.backtest_id is not None):
                        oos = _measurement(conn, candidate.id, "out-of-sample",
                                           backtest_id=result.backtest_id)
                    elif result is None:
                        oos = Measurement("not recorded")
                        # Absence proves non-reach only for a terminal pre-OOS rejection
                        # under the authenticated funnel policy, never from state order.
                        rejection = next((t.reason for t in reversed(transitions)
                                          if t.to_state == "CANDIDATE_REJECTED"), "")
                        if candidate.state == "CANDIDATE_REJECTED" and rejection.startswith(
                            ("optimization:rejected:", "sensitivity:rejected:",
                             "walkforward:rejected:", "montecarlo:rejected:")
                        ):
                            try:
                                ExecutionFidelityRepository(conn).require(candidate.campaign_id)
                                stages.append(
                                    Stage("out-of-sample", "not reached", "no OOS result")
                                )
                                attempts = conn.execute(
                                    "SELECT 1 FROM professional_stage_attempts "
                                    "WHERE candidate_id=? AND stage='winner-revalidation' LIMIT 1",
                                    (candidate.id,)
                                ).fetchone()
                                if attempts is None:
                                    stages.append(Stage(
                                        "winner-revalidation", "not reached", "no attempt recorded"
                                    ))
                            except (sqlite3.Error, ValueError, TypeError):
                                pass
                    else:
                        oos = Measurement("unavailable")
                except (sqlite3.Error, ValueError, TypeError, OverflowError, KeyError):
                    oos = Measurement("unavailable")
                try:
                    attempts = conn.execute(
                        "SELECT state, verdict FROM professional_stage_attempts "
                        "WHERE candidate_id=? AND stage='winner-revalidation' ORDER BY ordinal",
                        (candidate.id,),
                    ).fetchall()
                    if attempts:
                        state, verdict = attempts[-1]
                        if state == "DISPATCHED":
                            stages.append(Stage(
                                "winner-revalidation", "recorded",
                                "dispatch reservation; execution unknown",
                            ))
                        elif state == "COMMITTED" and verdict in {"PASS", "FAIL", "INCONCLUSIVE"}:
                            stages.append(Stage(
                                "winner-revalidation", "recorded",
                                f"committed {verdict} (not authenticated)",
                            ))
                        else:
                            stages.append(Stage(
                                "winner-revalidation", "unknown", "attempt evidence malformed"
                            ))
                except sqlite3.Error:
                    pass
                for name, repository in (("monte-carlo", MonteCarloResultRepository),
                                         ("sensitivity", SensitivityResultRepository),
                                         ("walk-forward", WalkForwardResultRepository)):
                    try:
                        recorded = repository(conn).get(candidate.id)
                        if recorded is not None:
                            stages.append(Stage(name, "passed" if recorded.passed else "rejected",
                                                "persisted result"))
                            policy_reason = _MC_POLICY_REASON.fullmatch(rejection_code)
                            if name == "monte-carlo" and not recorded.passed and policy_reason:
                                pinned = CampaignRobustnessConfigRepository(conn).get(
                                    candidate.campaign_id)
                                detail = _monte_carlo_policy_detail(
                                    tuple(policy_reason.group(2).split(",")),
                                    recorded.result_json,
                                    None if pinned is None else pinned.monte_carlo_json,
                                )
                                if detail:
                                    reason = (f"Monte Carlo risk policy v{policy_reason.group(1)} "
                                              f"failed: {detail} ({rejection_code})")
                            if (name == "walk-forward" and not recorded.passed
                                    and rejection_code == "walkforward:rejected"):
                                pinned = CampaignRobustnessConfigRepository(conn).get(
                                    candidate.campaign_id)
                                detail = _walk_forward_detail(
                                    recorded, None if pinned is None else pinned.walk_forward_json)
                                if detail:
                                    reason = f"walk-forward failed: {detail} ({rejection_code})"
                    except (sqlite3.Error, ValueError, TypeError):
                        pass
        except (sqlite3.Error, OSError, KeyError, ValueError, TypeError, OverflowError):
            if reason == "Details unavailable":
                reason = "Persisted evidence unavailable or unreadable"
    if status == "error":
        stages.append(Stage(failed_stage, "error"))
        if reason == "Details unavailable":
            reason = "Runner error; consult stderr and retained evidence"
    if gate_rejection_exit and outcome == "POSITIVE_INCONCLUSIVE":
        stages.append(Stage("job", "finished",
                            "exit 3: positive-inconclusive, not a technical failure"))
    elif gate_rejection_exit and outcome == "REJECTED":
        stages.append(Stage("job", "finished", "exit 3: gate rejection, not a technical failure"))
    elif job_state in {"failed", "refused", "lost", "running", "queued"}:
        stages.append(Stage("job", job_state))
    if not stages:
        stages.append(Stage("pipeline", "unknown"))
    for name in ("generation", "compile", "static", "smoke", "semantic", "mint",
                 "in-sample", "optimization", "walk-forward", "sensitivity", "monte-carlo",
                 "winner-revalidation", "out-of-sample", "approval"):
        if not any(stage.name == name for stage in stages):
            stages.append(Stage(name, "unknown"))
    # Prefer the latest explicit verdict; never render contradictory duplicate rows.
    unique: dict[str, Stage] = {}
    for stage in stages:
        unique[stage.name] = stage
    stages = list(unique.values())
    action = (
        "No aprobado ni rechazado: el OOS ya se usó. Puede observarse en demo "
        "(decisión del operador) o evaluarse con más historia en una campaña nueva."
        if outcome == "POSITIVE_INCONCLUSIVE" else
        "Inspect persisted state and retained evidence before continuing"
        if outcome != "APPROVED" else ""
    )
    return PipelineSummary(_safe(run), _safe(symbol), _safe(timeframe), outcome,
                           tuple(stages), ins, oos, reason, action, reports_url, advisory)


def render_ea_reference(
    evidence: dict[str, object], *, design_id: str | None = None,
    candidate_id: str | None = None, campaign_id: str | None = None,
    source_relpath: str | None = None, source_bytes: int | None = None,
    library_declaration: dict[str, object] | None = None,
) -> str:
    """Render confirmed authoring/link identity, not driver-execution authority.

    Configuration supplies expected identity only. A request alone proves no
    materialization, publication, qualification or executed strategy.
    """
    def identity(value: object) -> bool:
        return (isinstance(value, str)
                and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,191}", value)))

    def digest(value: object) -> bool:
        return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{64}", value))

    result = "unavailable"
    responses: dict[str, dict[str, object]] = {}
    tools = {"write": "write_project_file", "materialize": "materialize_strategy_version",
             "mint": "freeze_and_mint"}
    events = evidence.get("events")
    for event in events if isinstance(events, list) else ():
        if not isinstance(event, dict) or event.get("event") != "response":
            continue
        stage, payload = event.get("stage"), event.get("payload")
        if (isinstance(stage, str) and stage in tools and event.get("tool") == tools[stage]
                and isinstance(payload, dict)):
            responses[stage] = payload
    written, minted = responses.get("write", {}), responses.get("mint", {})
    publication = minted.get("publication")
    publication = publication if isinstance(publication, dict) else {}
    bound = (
        identity(design_id) and identity(candidate_id) and identity(campaign_id)
        and minted.get("ok") is True and minted.get("candidate_state") == "GENERATED"
        and publication.get("design_id") == design_id
        and publication.get("candidate_id") == candidate_id
        and publication.get("campaign_id") == campaign_id
        and identity(publication.get("library_strategy_id"))
    )
    failure_stage = evidence.get("stage") if evidence.get("status") == "error" else None
    if isinstance(library_declaration, dict):
        version = library_declaration.get("version_id")
        manifest = library_declaration.get("expected_manifest_sha256")
        if identity(version) and digest(manifest):
            linked = (bound and publication.get("status") == "linked"
                      and publication.get("version_id") == version
                      and publication.get("manifest_sha256") == manifest
                      and publication.get("evaluation_link_id")
                      == f"reuse-{design_id}-candidate-{candidate_id}" and failure_stage != "mint")
            materialized = responses.get("materialize", {})
            observed = (
                identity(design_id) and identity(campaign_id)
                and materialized.get("ok") is True
                and materialized.get("outcome") == "materialized"
                and materialized.get("design_id") == design_id
                and materialized.get("campaign_id") == campaign_id
                and materialized.get("version_id") == version
                and materialized.get("manifest_sha256") == manifest
                and digest(materialized.get("source_sha256"))
                and identity(materialized.get("library_strategy_id"))
                and type(materialized.get("bytes_written")) is int
                and materialized["bytes_written"] > 0 and failure_stage != "materialize"
            )
            if linked:
                library = publication["library_strategy_id"]
                if not observed or materialized["library_strategy_id"] == library:
                    result = f"reused {library} / {version} (candidate link recorded)"
            elif observed:
                result = (f"library {materialized['library_strategy_id']} / {version} "
                          "(materialized; candidate link not recorded)")
    else:
        receipt = (identity(design_id) and isinstance(source_relpath, str)
                   and type(source_bytes) is int and source_bytes > 0
                   and written.get("relpath") == source_relpath
                   and type(written.get("bytes_written")) is int
                   and written["bytes_written"] == source_bytes)
        if receipt and written.get("ok") is True and failure_stage != "write":
            result = f"authored {design_id} (source written; publication not recorded)"
        if (receipt and written.get("source_written") is True
                and written.get("error") == "CatalogueIndexUnavailable"
                and written.get("catalogue_visibility") == "unavailable"):
            result = f"authored {design_id} (source written; catalogue indexing unavailable)"
        elif (bound and publication.get("library_strategy_id") == f"strategy-{design_id}"
              and failure_stage != "mint"):
            library = publication["library_strategy_id"]
            if publication.get("status") == "registration_pending":
                result = f"{library} (publication pending; not qualified by this reference)"
            elif (publication.get("status") == "published"
                  and identity(publication.get("version_id"))
                  and digest(publication.get("manifest_sha256"))):
                result = f"{library} / {publication['version_id']} (published; not demo approval)"
    return f"EA reference: {result}\nEA catalogue: /strategies"


def _cell(value: object, limit: int = 240) -> str:
    return str(value).replace("|", "/").replace("\n", " ").replace("\r", " ")[:limit]


def _metric(value: object) -> str:
    return "unavailable" if value is None else _cell(value)


def render(summary: PipelineSummary) -> str:
    lines = [f"RUN: {_cell(summary.run)} | Asset: {_cell(summary.symbol)} | "
             f"Timeframe: {_cell(summary.timeframe)}",
             f"Outcome: {_cell(summary.outcome)}", "| Stage | Status | Detail |",
             "| --- | --- | --- |"]
    lines.extend(f"| {_cell(s.name)} | {_cell(s.status)} | {_cell(s.detail)} |"
                 for s in summary.stages)
    lines.extend(("| Measurement | Status | Net profit | Profit factor | Trades | Max DD % | "
                  "Return/DD | Stagnation days |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- |"))
    for label, measurement in (("IS", summary.in_sample), ("OOS", summary.out_of_sample)):
        s = measurement.summary
        values = (s.net_profit, s.profit_factor, s.trade_count, s.max_drawdown_percent,
                  s.return_to_max_drawdown, s.max_stagnation_days) if s else (None,) * 6
        lines.append(f"| {label} | {_cell(measurement.status)} | " +
                     " | ".join(_metric(value) for value in values) + " |")
        lines.append(
            f"{label} opening capital: {_metric(measurement.capital)}; "
            f"currency: {_metric(measurement.currency)}"
        )
        if measurement.start or measurement.end:
            lines.append(
                f"{label} evaluation window: {_cell(measurement.start or 'unknown')} "
                f"to {_cell(measurement.end or 'unknown')}"
            )
    if summary.oos_sample_advisory is not None:
        advisory = summary.oos_sample_advisory
        lines.append(
            f"OOS sample advisory: {advisory.status}; expected OOS trades "
            f"{_metric(advisory.expected_oos_trades)} vs trades needed "
            f"{_metric(advisory.trades_needed)}; {advisory.caveat}"
        )
    reason = (summary.reason.replace("\n", " ").replace("\r", " ")
              if summary.outcome == "POSITIVE_INCONCLUSIVE" else _cell(summary.reason, 720))
    lines.append(f"Reason: {reason}")
    lines.append(f"Reports: {_cell(summary.reports_url) if summary.reports_url else 'unavailable'}")
    if summary.next_action:
        action = (summary.next_action if summary.outcome == "POSITIVE_INCONCLUSIVE"
                  else _cell(summary.next_action))
        lines.append(f"Next: {action}")
    return "\n".join(lines)
