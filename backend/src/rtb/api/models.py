"""Pydantic response models for `rtb.api` (PR1 read endpoints; PR2 adds
`ApprovedPackageResponse`/`AuditResultResponse` consumers).

Every model is a read-projection of an existing storage dataclass --
`*_json` columns are decoded to `dict`/`list` fields here (design
decision "Evidence shape (Q4)": typed envelope per record, with `*_json`
columns decoded to `dict[str, Any]`) so API consumers never have to
double-decode a JSON string embedded in a JSON response. Nested
robustness-evidence shapes (metrics, fold data, grid data, manifest,
comparison) stay untyped (`dict[str, Any]` / `list[Any]`) rather than
fully re-typed here -- they are canonically owned by their producing
domain module (`rtb.campaign`, `rtb.walkforward`, `rtb.sensitivity`,
`rtb.robustness`, `rtb.optimization`, `rtb.analytics.baseline`), and
retyping them in this module would duplicate and drift from that
ownership."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, field_validator, model_validator

from rtb.audit.window import InvalidWindowBoundError, parse_canonical_utc
from rtb.storage.audits import AuditResult
from rtb.storage.campaigns import (
    ApprovedPackageRecord,
    Campaign,
    Candidate,
    MonteCarloResultRecord,
    OOSResult,
    OptimizationResultRecord,
    SensitivityResultRecord,
    WalkForwardResultRecord,
)

__all__ = [
    "ApprovedPackageResponse",
    "AuditResultResponse",
    "AuditRunRequest",
    "CampaignResponse",
    "CandidateDetailResponse",
    "CandidateResponse",
    "MonteCarloResultResponse",
    "OOSResultResponse",
    "OptimizationResultResponse",
    "SensitivityResultResponse",
    "WalkForwardResultResponse",
]


class CampaignResponse(BaseModel):
    id: int
    campaign_id: str
    spec: dict[str, Any]
    limits: dict[str, Any]
    train_start_utc: str
    train_end_utc: str
    validation_start_utc: str
    validation_end_utc: str
    oos_start_utc: str
    oos_end_utc: str
    state: str
    created_at_utc: str

    @classmethod
    def from_campaign(cls, campaign: Campaign) -> CampaignResponse:
        return cls(
            id=campaign.id,
            campaign_id=campaign.campaign_id,
            spec=json.loads(campaign.spec_json),
            limits=campaign.limits,
            train_start_utc=campaign.train_start_utc,
            train_end_utc=campaign.train_end_utc,
            validation_start_utc=campaign.validation_start_utc,
            validation_end_utc=campaign.validation_end_utc,
            oos_start_utc=campaign.oos_start_utc,
            oos_end_utc=campaign.oos_end_utc,
            state=campaign.state,
            created_at_utc=campaign.created_at_utc,
        )


class OOSResultResponse(BaseModel):
    id: int
    campaign_id: int
    candidate_id: int
    backtest_id: int | None
    passed: bool
    metrics: dict[str, Any]
    recorded_at_utc: str

    @classmethod
    def from_oos_result(cls, result: OOSResult) -> OOSResultResponse:
        return cls(
            id=result.id,
            campaign_id=result.campaign_id,
            candidate_id=result.candidate_id,
            backtest_id=result.backtest_id,
            passed=result.passed,
            metrics=json.loads(result.metrics_json),
            recorded_at_utc=result.recorded_at_utc,
        )


class WalkForwardResultResponse(BaseModel):
    id: int
    candidate_id: int
    fold_windows: list[Any]
    fold_metrics: list[Any]
    profitable_fold_fraction: float
    max_fold_profit_share: float
    passed: bool
    recorded_at_utc: str

    @classmethod
    def from_record(cls, record: WalkForwardResultRecord) -> WalkForwardResultResponse:
        return cls(
            id=record.id,
            candidate_id=record.candidate_id,
            fold_windows=json.loads(record.fold_windows_json),
            fold_metrics=json.loads(record.fold_metrics_json),
            profitable_fold_fraction=record.profitable_fold_fraction,
            max_fold_profit_share=record.max_fold_profit_share,
            passed=record.passed,
            recorded_at_utc=record.recorded_at_utc,
        )


class SensitivityResultResponse(BaseModel):
    id: int
    candidate_id: int
    base_params: dict[str, Any]
    grid_points: list[Any]
    grid_metrics: list[Any]
    robust_point_fraction: float
    baseline_net_profit: float
    evaluation_from_utc: str
    evaluation_to_utc: str
    passed: bool
    recorded_at_utc: str

    @classmethod
    def from_record(cls, record: SensitivityResultRecord) -> SensitivityResultResponse:
        return cls(
            id=record.id,
            candidate_id=record.candidate_id,
            base_params=json.loads(record.base_params_json),
            grid_points=json.loads(record.grid_points_json),
            grid_metrics=json.loads(record.grid_metrics_json),
            robust_point_fraction=record.robust_point_fraction,
            baseline_net_profit=record.baseline_net_profit,
            evaluation_from_utc=record.evaluation_from_utc,
            evaluation_to_utc=record.evaluation_to_utc,
            passed=record.passed,
            recorded_at_utc=record.recorded_at_utc,
        )


class MonteCarloResultResponse(BaseModel):
    id: int
    candidate_id: int
    backtest_id: int | None
    passed: bool
    real_max_drawdown: float
    result: dict[str, Any]
    recorded_at_utc: str

    @classmethod
    def from_record(cls, record: MonteCarloResultRecord) -> MonteCarloResultResponse:
        return cls(
            id=record.id,
            candidate_id=record.candidate_id,
            backtest_id=record.backtest_id,
            passed=record.passed,
            real_max_drawdown=record.real_max_drawdown,
            result=json.loads(record.result_json),
            recorded_at_utc=record.recorded_at_utc,
        )


class OptimizationResultResponse(BaseModel):
    """Read-projection of ONE `optimization_results` row (migration 010,
    change `phase-9b-candidate-optimization`).

    `phase-8-round2` R2-F1: this evidence stage was persisted but had no
    API projection at all, so `GET /candidates/{id}` advertised a
    robustness-evidence chain with a hole in it -- a human auditing why a
    candidate reached `APPROVED_FOR_DEMO` could see only
    `optimization_passes`, a bare COUNT, and never the selected point,
    its objective score, or the grid the gate actually evaluated.

    `pass_number` is carried explicitly BECAUSE this table is the only
    multi-pass evidence table (`OPTIMIZED -> OPTIMIZED` self-loop): the
    reader must be able to tell WHICH pass this row is, and to reconcile
    it against `CandidateResponse.optimization_passes`, which stays the
    unchanged count of passes performed."""

    id: int
    candidate_id: int
    pass_number: int
    base_params: dict[str, Any]
    grid_points: list[Any]
    grid_metrics: list[Any]
    scores: list[Any]
    objective_name: str
    best_index: int
    best_params: dict[str, Any]
    best_score: float
    evaluation_from_utc: str
    evaluation_to_utc: str
    passed: bool
    recorded_at_utc: str

    @classmethod
    def from_record(cls, record: OptimizationResultRecord) -> OptimizationResultResponse:
        return cls(
            id=record.id,
            candidate_id=record.candidate_id,
            pass_number=record.pass_number,
            base_params=json.loads(record.base_params_json),
            grid_points=json.loads(record.grid_points_json),
            grid_metrics=json.loads(record.grid_metrics_json),
            scores=json.loads(record.scores_json),
            objective_name=record.objective_name,
            best_index=record.best_index,
            best_params=json.loads(record.best_params_json),
            best_score=record.best_score,
            evaluation_from_utc=record.evaluation_from_utc,
            evaluation_to_utc=record.evaluation_to_utc,
            passed=record.passed,
            recorded_at_utc=record.recorded_at_utc,
        )


class CandidateResponse(BaseModel):
    id: int
    campaign_id: int
    candidate_id: str
    state: str
    params: dict[str, Any]
    lineage_strategy_id: str | None
    generation: int
    optimization_passes: int
    parameter_count: int
    complexity_score: float
    created_at_utc: str

    @classmethod
    def from_candidate(cls, candidate: Candidate) -> CandidateResponse:
        return cls(
            id=candidate.id,
            campaign_id=candidate.campaign_id,
            candidate_id=candidate.candidate_id,
            state=candidate.state,
            params=json.loads(candidate.params_json),
            lineage_strategy_id=candidate.lineage_strategy_id,
            generation=candidate.generation,
            optimization_passes=candidate.optimization_passes,
            parameter_count=candidate.parameter_count,
            complexity_score=candidate.complexity_score,
            created_at_utc=candidate.created_at_utc,
        )


class CandidateDetailResponse(CandidateResponse):
    """`CandidateResponse` plus OOS/walk-forward/sensitivity/Monte Carlo/
    optimization evidence, each `None` when the candidate has not reached
    that gate yet (spec `web-api`, scenario "List and detail endpoints
    return stored data unmodified").

    `phase-8-round2` R2-F1: `optimization_result` is the fifth block and
    obeys exactly the convention of the other four -- `None` means "this
    candidate has no such persisted evidence", nothing else. It is
    declared LAST rather than in pipeline order (optimization precedes
    OOS) purely so the serialization order of the four pre-existing
    blocks does not shift under existing consumers."""

    oos_result: OOSResultResponse | None = None
    walk_forward_result: WalkForwardResultResponse | None = None
    sensitivity_result: SensitivityResultResponse | None = None
    monte_carlo_result: MonteCarloResultResponse | None = None
    optimization_result: OptimizationResultResponse | None = None


class ApprovedPackageResponse(BaseModel):
    id: int
    candidate_id: int
    manifest: dict[str, Any]
    code_sha256: str
    package_sha256: str
    recorded_at_utc: str

    @classmethod
    def from_record(cls, record: ApprovedPackageRecord) -> ApprovedPackageResponse:
        return cls(
            id=record.id,
            candidate_id=record.candidate_id,
            manifest=json.loads(record.manifest_json),
            code_sha256=record.code_sha256,
            package_sha256=record.package_sha256,
            recorded_at_utc=record.recorded_at_utc,
        )


class AuditResultResponse(BaseModel):
    id: int
    approved_package_id: int
    audit_hash: str
    deals_sha256: str
    terminal_id: str
    account_login: int
    account_kind: str
    window_start_utc: str
    window_end_utc: str
    verdict: str
    blocked_reason: str | None
    comparison: dict[str, Any] | None
    threshold_config: dict[str, Any]
    deal_count: int
    recorded_at_utc: str

    @classmethod
    def from_audit_result(cls, result: AuditResult) -> AuditResultResponse:
        return cls(
            id=result.id,
            approved_package_id=result.approved_package_id,
            audit_hash=result.audit_hash,
            deals_sha256=result.deals_sha256,
            terminal_id=result.terminal_id,
            account_login=result.account_login,
            account_kind=result.account_kind,
            window_start_utc=result.window_start_utc,
            window_end_utc=result.window_end_utc,
            verdict=result.verdict,
            blocked_reason=result.blocked_reason,
            comparison=(
                json.loads(result.comparison_json) if result.comparison_json is not None else None
            ),
            threshold_config=json.loads(result.threshold_config_json),
            deal_count=result.deal_count,
            recorded_at_utc=result.recorded_at_utc,
        )


class AuditRunRequest(BaseModel):
    """Request body for `POST /audits/run` (PR2, design "Audit Execution
    Flow"). All four fields are required -- FastAPI/pydantic returns 422
    before any connection attempt when one is missing or the wrong type
    (spec `web-api`, scenario "Missing required input yields a 4xx
    response").

    `window_start_utc`/`window_end_utc` are validated here (bugfix,
    `jd-fix-round-1` FIX-4; refactored `phase-8a-api-hardening` onto the
    shared public `rtb.audit.window` module) with the EXACT SAME
    canonical-UTC parsing rule the audit-execution runner itself uses
    (`parse_canonical_utc` -- reused directly, not duplicated, so the two
    can never silently drift out of sync): a malformed or non-canonical
    bound is rejected with HTTP 422
    by Pydantic BEFORE the request handler ever runs, so no MT5 connect
    attempt and no persisted `audit_results` row happens for it. Before
    this fix, a malformed bound instead reached `run_audit()`, which
    persisted a write-once BLOCKED row full of the raw garbage and
    returned 200 -- each distinct garbage string defeated idempotency
    (unbounded table growth) and violated the "fails closed with NO
    partial state" contract for genuinely invalid input. A valid
    canonical bound is returned unchanged and still runs exactly as
    before."""

    terminal_id: str
    candidate_id: int
    window_start_utc: str
    window_end_utc: str

    @field_validator("window_start_utc", "window_end_utc")
    @classmethod
    def _validate_canonical_utc_window_bound(cls, value: str) -> str:
        try:
            parse_canonical_utc(value)
        except InvalidWindowBoundError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @model_validator(mode="after")
    def _validate_window_is_a_real_interval(self) -> AuditRunRequest:
        """`jd-fix-round-9`, G4: rejects `window_start_utc >
        window_end_utc` at the SAME 422-before-any-persistence layer the
        per-field canonical-UTC check above already enforces -- matching
        that validator's documented "fails closed with NO partial state"
        rationale. Runs AFTER the per-field validators above, so both
        bounds are already known to be valid canonical UTC text here;
        comparing the PARSED instants (never the raw strings) is what
        makes this correct regardless of formatting. Without this check,
        an inverted window passed field validation and reached
        `run_audit()`, which persisted a write-once `BLOCKED`
        `zero_window_deals` row that mislabeled the real problem and
        polluted the audit_results table.

        `phase-8-consolidated-audit` C3 extends the same rule to EQUAL
        bounds. A zero-width window is degenerate rather than merely
        empty: an audit compares a live window's analytics against an
        approved baseline, and a single instant is not an interval any
        such comparison can be computed over. It nonetheless passed the
        strict `>` check, so it acquired the process-global MT5 execution
        lock, ran a full connect/history/disconnect cycle against a live
        terminal, and then persisted a write-once `BLOCKED`
        `zero_window_deals` row -- expensive, and again mislabeled (the
        real problem is the request, not the account's deal history).
        Rejecting it here costs nothing and writes nothing. Note this is
        NOT justified by "a zero-width window can never match a deal":
        `run_audit()`'s membership filter is inclusive on BOTH bounds, so
        a deal whose canonical second equals that instant would in fact
        match. The justification is that a zero-width interval is not a
        meaningful audit window in the first place."""
        start = parse_canonical_utc(self.window_start_utc)
        end = parse_canonical_utc(self.window_end_utc)
        if start == end:
            raise ValueError(
                f"window_start_utc and window_end_utc are the same instant "
                f"({self.window_start_utc!r}) -- a zero-width audit window is never valid"
            )
        if start > end:
            raise ValueError(
                f"window_start_utc {self.window_start_utc!r} is after window_end_utc "
                f"{self.window_end_utc!r} -- an inverted audit window is never valid"
            )
        return self
