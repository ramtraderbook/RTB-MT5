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
ownership.

REQUEST models are the deliberate exception to that "stay untyped" rule
(`AuditRunRequest`, and -- change `campaign-config-bound-at-creation` --
`CampaignCreateRequest`/`RobustnessConfigRequest` and their per-section
models): input coming off the wire must be shape-checked BEFORE it
reaches a handler, so an invalid body is a 422 with no side effect
whatsoever, never a 500 raised halfway through a write. The VALUE rules
still stay where they are owned -- each robustness section is turned
into the real engine dataclass, whose own `__post_init__` is the sole
judge of whether e.g. `n_folds=1` is acceptable; these models never
re-implement a threshold.

The four robustness-config dataclasses are imported from their LEAF
config modules (`rtb.walkforward.config`, `rtb.sensitivity.config`,
`rtb.robustness.config`, `rtb.optimization.config`), never from their
packages' `__init__` -- the leaf modules depend on nothing but their own
`errors` sibling, whereas each package `__init__` re-exports a `runner`
that reaches `rtb.tester`. Those three re-exports are lazy (PEP 562) for
exactly this reason, so `import rtb.api.app` still leaves `rtb.tester`
absent from `sys.modules` (spec `terminal-permissions`, requirement
"rtb.api Never Imports rtb.tester")."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from rtb.audit.window import InvalidWindowBoundError, parse_canonical_utc
from rtb.broker_clock import BrokerClock
from rtb.fidelity import (
    ExecutionFidelityPolicy,
    canonical_execution_fidelity_document,
    parse_execution_fidelity,
)
from rtb.identifiers import validate_identifier
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import OptimizationError
from rtb.optimization.profile_config import AutomaticProfileConfig, parse_optimization_config
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.errors import RobustnessError
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.errors import SensitivityError
from rtb.sensitivity.profile_config import PercentageOatConfig, parse_sensitivity_config
from rtb.serialization import canonical_config_json, canonical_monte_carlo_json
from rtb.storage.audits import AuditResult
from rtb.storage.campaigns import (
    ApprovedPackageRecord,
    Campaign,
    CampaignExecutionProfileInput,
    CampaignRobustnessConfigInput,
    Candidate,
    MonteCarloResultRecord,
    OOSResult,
    OptimizationResultRecord,
    SensitivityResultRecord,
    StoredExecutionProfileProjection,
    WalkForwardResultRecord,
)
from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardConfig, WalkForwardMode
from rtb.walkforward.errors import WalkForwardError

_FORBID_EXTRA = ConfigDict(extra="forbid")


class BrokerClockRequest(BaseModel):
    model_config = _FORBID_EXTRA
    kind: Literal["iana", "dst_schedule"]
    timezone: StrictStr | None = None
    standard_utc_offset_minutes: StrictInt | None = None
    daylight_utc_offset_minutes: StrictInt | None = None
    daylight_schedule_timezone: StrictStr | None = None

    def to_clock(self) -> BrokerClock:
        return BrokerClock.from_mapping(self.model_dump(exclude_none=True))


class TesterExecutionProfileRequest(BaseModel):
    """Validated wire representation of the immutable tester profile."""

    model_config = _FORBID_EXTRA

    schema_version: StrictInt
    model: StrictInt
    deposit: float
    currency: StrictStr
    leverage: StrictInt
    terminal_id: StrictStr
    terminal_build: StrictInt
    tester_agent: StrictStr
    broker: StrictStr
    data_server: StrictStr
    account_mode: Literal["netting", "hedging"]
    symbol: StrictStr
    symbol_suffix: StrictStr
    symbol_digits: StrictInt
    point: float
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level_points: StrictInt
    freeze_level_points: StrictInt
    spread_points: float
    commission_per_lot: float
    swap_long: float
    swap_short: float
    slippage_points: float
    sessions: tuple[StrictStr, ...]
    timezone: StrictStr | None = None
    dataset_snapshot_json: StrictStr
    dataset_sha256: StrictStr
    broker_clock: BrokerClockRequest | None = None

    @model_validator(mode="after")
    def _validate_profile(self) -> TesterExecutionProfileRequest:
        if self.schema_version != 1 or self.model not in {0, 1, 2, 4}:
            raise ValueError("execution profile requires schema_version 1 and a valid model")
        if self.broker_clock is None:
            if self.timezone is None:
                raise ValueError("profile requires timezone or broker_clock")
            if not self.timezone or self.timezone != self.timezone.strip():
                raise ValueError("timezone must be non-empty and trimmed")
        else:
            if self.timezone is not None:
                raise ValueError("profile must declare exactly one of timezone or broker_clock")
            self.broker_clock.to_clock()
        positive = (
            self.deposit,
            self.point,
            self.contract_size,
            self.volume_min,
            self.volume_max,
            self.volume_step,
        )
        if any(not math.isfinite(value) or value <= 0 for value in positive):
            raise ValueError("execution profile positive numeric fields must be finite")
        costs = (self.spread_points, self.commission_per_lot, self.slippage_points)
        if any(not math.isfinite(value) or value < 0 for value in costs):
            raise ValueError("execution profile costs must be finite and non-negative")
        if any(not math.isfinite(value) for value in (self.swap_long, self.swap_short)):
            raise ValueError("execution profile swaps must be finite")
        if self.leverage <= 0 or self.terminal_build <= 0 or self.symbol_digits < 0:
            raise ValueError("execution profile integer bounds are invalid")
        if self.stops_level_points < 0 or self.freeze_level_points < 0:
            raise ValueError("execution profile stop/freeze levels must be non-negative")
        if self.volume_max < self.volume_min or not self.sessions:
            raise ValueError("execution profile volume/session declaration is invalid")
        text_fields = (
            self.currency,
            self.terminal_id,
            self.tester_agent,
            self.broker,
            self.data_server,
            self.symbol,
            *self.sessions,
        )
        if any(not value or value != value.strip() for value in text_fields):
            raise ValueError("execution profile text fields must be non-empty and trimmed")
        if self.currency != self.currency.upper():
            raise ValueError("execution profile currency must be uppercase")
        if self.symbol_suffix and not self.symbol.endswith(self.symbol_suffix):
            raise ValueError("execution profile symbol must end with symbol_suffix")
        try:
            json.loads(self.dataset_snapshot_json)
        except json.JSONDecodeError as exc:
            raise ValueError("dataset_snapshot_json must be valid JSON") from exc
        expected = hashlib.sha256(self.dataset_snapshot_json.encode()).hexdigest()
        if self.dataset_sha256 != expected:
            raise ValueError("dataset_sha256 must match dataset_snapshot_json")
        return self

    def to_storage_input(self) -> CampaignExecutionProfileInput:
        profile_json = json.dumps(
            self.model_dump(mode="json", exclude_none=True),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        return CampaignExecutionProfileInput(
            schema_version=self.schema_version,
            model=self.model,
            profile_json=profile_json,
            profile_sha256=hashlib.sha256(profile_json.encode()).hexdigest(),
        )


class StoredExecutionProfileResponse(BaseModel):
    id: int
    schema_version: int
    model: int
    profile_sha256: str
    recorded_at_utc: str
    readiness: Literal["READY", "INCONCLUSIVE"]
    blockers: tuple[str, ...]
    fields: dict[str, Any]

    @classmethod
    def from_projection(
        cls, profile: StoredExecutionProfileProjection
    ) -> StoredExecutionProfileResponse:
        return cls(
            id=profile.record.id,
            schema_version=profile.record.schema_version,
            model=profile.record.model,
            profile_sha256=profile.record.profile_sha256,
            recorded_at_utc=profile.record.recorded_at_utc,
            readiness=profile.readiness,
            blockers=profile.blockers,
            fields=profile.fields,
        )


__all__ = [
    "ApprovedPackageResponse",
    "AuditResultResponse",
    "AuditRunRequest",
    "CampaignCreateRequest",
    "CampaignProfileCompatibilityRequest",
    "CampaignResponse",
    "CandidateDetailResponse",
    "CandidateResponse",
    "MonteCarloConfigRequest",
    "MonteCarloResultResponse",
    "MonteCarloVisualizationResponse",
    "OOSResultResponse",
    "OptimizationAxisRequest",
    "OptimizationConfigRequest",
    "OptimizationResultResponse",
    "OperatorJobOutcomeItemResponse",
    "OperatorJobOutcomeSummaryResponse",
    "ParameterPerturbationRequest",
    "RobustnessConfigRequest",
    "SensitivityConfigRequest",
    "SensitivityResultResponse",
    "StoredExecutionProfileResponse",
    "StrategyLibraryCatalogueResponse",
    "StrategyLibraryDependenciesResponse",
    "StrategyLibraryDependencyResponse",
    "StrategyLibraryEvaluationLinkResponse",
    "StrategyLibraryEvidenceResponse",
    "StrategyLibraryPendingResponse",
    "StrategyLibraryPreviewCriterionResponse",
    "StrategyLibraryReusePreviewResponse",
    "StrategyLibraryStrategyResponse",
    "StrategyLibrarySupportedInputResponse",
    "StrategyLibraryUnavailableOriginResponse",
    "StrategyLibraryVersionDetailResponse",
    "StrategyLibraryVersionSummaryResponse",
    "ExecutionProfileCompatibilityResponse",
    "FinalResultArtifactResponse",
    "FinalResultAssetCountResponse",
    "FinalResultDetailResponse",
    "FinalResultListResponse",
    "FinalResultResponse",
    "WalkForwardConfigRequest",
    "WalkForwardResultResponse",
]

# Every robustness-section model below is `extra="forbid"`: an unknown
# key is a 422 naming it, never silently dropped. This mirrors
# `rtb.orchestrator.bootstrap._build_section()`'s own explicit
# unknown-key check (`ConfigLoadError` naming section + key) for the
# `--config` FILE path, so the two front doors onto the same four
# dataclasses agree about what a valid document is.
# A JSON number, with its int-vs-float distinction PRESERVED. Load-bearing,
# not pedantry: the campaign's canonical config identity is a JSON STRING
# (`rtb.serialization.canonical_config_json()`), and `json.dumps` does not
# normalize numeric type -- `0` and `0.0` are different canonical bytes. A
# plain `float` annotation would coerce an incoming `0` to `0.0`, so a
# campaign bound through this API would no longer canonicalize identically
# to the SAME document loaded from a `--config` file by
# `rtb.orchestrator.bootstrap.load_pipeline_configs()` (which passes raw
# JSON values straight into the dataclass), and the campaign's own first
# drive would be refused with a `RobustnessConfigMismatchError` naming a
# section the operator never changed.
#
# Strict on both arms, deliberately: it also rejects `true`/`"5"` where a
# number is required. That is STRICTER than the file loader, in the
# fail-closed direction -- a JSON string or boolean is never a value any
# of these fields legitimately holds.
_JsonNumber = StrictInt | StrictFloat


class FinalResultArtifactResponse(BaseModel):
    available: bool


class FinalResultAssetCountResponse(BaseModel):
    symbol: str
    timeframe: str
    count: int


class FinalResultResponse(BaseModel):
    oos_outcome: dict[str, Any] | None = None
    oos_sample_advisory: dict[str, Any] | None = None
    candidate_id: str
    campaign_id: str
    verdict: Literal["approved", "rejected", "positive_inconclusive"]
    completion: Literal["complete"]
    evidence_integrity: Literal["verified", "inconclusive"]
    final_oos_recorded_at_utc: str
    strategy_id: str
    strategy_version: int
    symbol: str
    timeframe: str
    total_net_profit: float
    profit_factor: float | None
    return_to_max_drawdown: float | None
    max_drawdown: float | None
    max_drawdown_percent: float | None
    total_trades: int


class FinalResultListResponse(BaseModel):
    items: list[FinalResultResponse]
    total: int
    counters: dict[str, int]
    asset_counts: list[FinalResultAssetCountResponse]
    limit: int
    offset: int


class FinalResultDemoPackageResponse(BaseModel):
    """Where an APPROVED result's demo package lives (`rtb.approved_location`)."""

    exported: bool
    directory: str
    absolute_directory: str
    preset_file: str | None
    # None when the source path holds a character no shell-portable command
    # can keep literal ($, %, backtick, ...): never a command that misleads.
    export_command: str | None


class TradeMetricRunsResponse(BaseModel):
    selected_is: dict[str, Any]
    final_oos: dict[str, Any]


class FinalResultDetailResponse(FinalResultResponse):
    trade_metrics: TradeMetricRunsResponse | None = None
    final_oos_metrics: dict[str, Any] | None
    artifacts: dict[str, FinalResultArtifactResponse]
    # Only for an approved verdict; null for rejected or inconclusive results.
    demo_package: FinalResultDemoPackageResponse | None = None


class OperatorJobEvaluationIdentityResponse(BaseModel):
    kind: Literal["oos_result"]
    id: int


class OperatorJobOutcomeItemResponse(BaseModel):
    job_id: str
    kind: str
    state: str
    campaign_public_id: str | None
    candidate_public_id: str | None
    created_at_utc: str
    finished_at_utc: str | None
    exit_code: int | None
    phase: str | None
    completed_units: int | None
    total_units: int | None
    unit: str | None
    recorded_at_utc: str | None
    execution_outcome: Literal["active", "completed", "failed", "lost", "unknown"]
    research_outcome: Literal[
        "oos_passed", "oos_failed", "oos_positive_inconclusive", "insufficient_evidence", "unknown"
    ]
    research_stage: str | None
    research_reason: str
    evaluation_identity: OperatorJobEvaluationIdentityResponse | None
    family_fingerprint: str | None
    diagnostic_category: Literal["none", "present"]


class OperatorJobOutcomeSummaryResponse(BaseModel):
    execution_jobs_total: int
    execution_state_counts: dict[str, int]
    execution_outcome_counts: dict[str, int]
    verified_evaluations_total: int
    oos_passed: int
    oos_failed: int
    oos_positive_inconclusive: int
    unknown_jobs: int
    oos_pass_percent: float | None
    oos_failed_percent: float | None
    distinct_candidates: int
    distinct_families: int
    unknown_family_jobs: int
    execution_unit: Literal["operator_job"]
    evaluation_unit: Literal["database_local_oos_evaluation"]
    family_unit: Literal["advisory_structural_family_fingerprint"]
    database_local: Literal[True]
    family_is_economic_independence: Literal[False]


class ReportSearchCostResponse(BaseModel):
    """Typed, nullable copy of one report's stamped search-cost evidence."""

    verdict: Literal["unmeasurable", "uncharged", "impossible_count", "clears", "below"] | None = (
        None
    )
    trade_count: int | None = None
    trial_count: int | None = None
    sharpe_per_trade: float | None = None
    undeflated_confidence: float | None = None
    selection_bar: float | None = None
    deflated_confidence: float | None = None
    approximate: bool | None = None
    measurable: bool | None = None
    charged: bool | None = None
    confident: bool | None = None


class ReportResponse(BaseModel):
    """One generated operator report, as `GET /reports` lists it.

    `url` is the API path this exact report is served at, composed by the
    server rather than by the client: a client would have to reproduce
    the route shape to build it, and a listing whose links are assembled
    somewhere other than where the route is defined drifts the moment the
    route changes.

    `stage` and `generated_at` are `| None` because both are parsed out of
    the FILENAME the writer minted. A file not carrying that shape --
    copied in by hand, renamed -- is still listed and still servable; it
    reports what could not be read as unknown rather than being hidden or
    guessed at.

    The metric fields come from the report's `.metrics.json` sidecar,
    read through `rtb.reports_root` -- the same leaf this route already
    takes the root path and the filename contract from, and for the same
    reason: `rtb.api` may not import `rtb.reporting`, so a second reader
    here would be a second contract. They are declared here and expanded
    from `METRIC_FIELDS` at the call site, so the tuple that says what a
    sidecar carries is the one place a metric is added.

    They are `| None` for THREE distinguishable reasons, and the listing
    does not pretend to tell them apart: no sidecar (a report predating
    it, or a grid page, which has no single profit factor), a sidecar
    key that could not be read, or a genuinely undefined measurement (a
    profit factor with no losing trades).

    NO SINGLE FIELD IS THE PRESENCE SIGNAL, and a draft of this docstring
    claimed otherwise -- that `trade_count` being non-null meant a real
    sidecar was read. It does not. The reader drops unreadable keys ONE
    AT A TIME, so a sidecar can yield three good numbers with
    `trade_count` null; a client testing that one field would conclude
    "no metrics" for a row this route is serving real measurements on,
    which is the two-surfaces-disagree defect this project already pins
    elsewhere. A client wanting the same test the index page makes should
    ask whether ANY metric field is non-null.
    """

    slug: str
    name: str
    stage: str | None
    generated_at: str | None
    size_bytes: int
    url: str

    stage_base: str | None = None
    variant: str | None = None
    """The split of `stage`, by `reports_root.split_stage`.

    For a report named `in-sample-ec50`, `stage` stays the FULL recorded
    `in-sample-ec50`, `stage_base` is `in-sample` and `variant` is
    `ec50`. Derived from the filename, so every report already on disk
    gains the split with nothing re-run.

    `stage` DELIBERATELY DID NOT CHANGE MEANING. A first version made it
    the base and that silently redefined a field this route has always
    answered with -- breaking the promise in the paragraph above, and
    degrading the `index.html` already on an operator's disk, which
    carries its own older page script and would have drawn six distinct
    runs as six rows all reading `in-sample`. That page is only rewritten
    on the next emission, so it can outlive a server upgrade by days. An
    added field costs one key; a redefined one costs every existing
    reader.

    `None` for a stage that is not a variation of a reserved name --
    including every name a human invented whole (`trendfilter-2021-2023-
    sma50`), which is left in `stage` untouched rather than chopped at
    its first dash into a structure it never had.
    """

    title: str | None = None
    phase: str | None = None
    """What the report's DIRECTORY is, from `reports_root.describe_slug`.

    `phase` is `design` or `candidate`; `title` is the human reading of
    a date-first slug (`EURUSD H4 · turtle-donchian`) or `None` for the
    directories that predate that convention.

    Both are functions of `slug` alone, so they repeat within a group.
    They travel per-row anyway because this payload is FLAT and shares
    its shape with the generated index -- a nested per-group object here
    would be a second shape for one renderer to reconcile, which is the
    drift the metric fields' own note describes.
    """

    kind: str = "exploratory"
    """`pipeline` or `exploratory`, from `rtb.reports_root.classify_report`.

    Whether a GATE stood behind this report. The shell and the generated
    index draw the two in separate blocks, because they are different
    kinds of claim: one candidate on this machine accumulated 66 reports
    of which exactly ONE was a pipeline stage, and a listing that drew
    all 66 alike made 65 hand-driven tanteos look like evidence.

    Classified in the shared leaf, not here, for the same reason the
    metric fields are read there: `rtb.api` may not import
    `rtb.reporting`, and a second rule on this side would be a second
    contract. Defaults to `exploratory` so an entry built without it is
    understated rather than lent authority.
    """

    profit_factor: float | None = None
    return_to_max_drawdown: float | None = None
    max_drawdown_percent: float | None = None
    max_stagnation_days: float | None = None
    trade_count: int | None = None
    search_cost: ReportSearchCostResponse | None = None
    funnel_search_cost: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    family_search_cost: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """Informational family-level search-cost evidence, additive and optional.

    Carried beside the campaign-only `search_cost` / `funnel_search_cost` fields;
    never a gate and never an input to a verdict. Omitted when the report has no
    family evidence, so every existing response keeps its exact old shape.
    """
    monte_carlo: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)
    """The Monte Carlo distribution sidecar, as `rtb.reports_root.read_report_monte_carlo`
    validates it (`status` recorded or malformed). OMITTED, not null, when a
    report has none, so every other report keeps its exact old response shape
    and this route stays identical to the generated index row."""


class CampaignResponse(BaseModel):
    activated: bool | None = None
    """Whether creating this campaign also made it the ACTIVE research
    binding.

    `None` on every read path -- a listing says nothing about activation,
    and defaulting it to `False` there would report every existing
    campaign as "not active", which is a different and false claim. Only
    `POST /campaigns` sets it.
    """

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
    real_tick_admission_policy: str | None = None
    screening_opt_in: bool = False
    oos_outcome: dict[str, Any] | None = None
    """The campaign's single final-OOS decision explained; null before any OOS."""
    oos_sample_advisory: dict[str, Any] | None = None
    """Pre-OOS sample advisory of the OOS candidate; detail route only."""

    @classmethod
    def from_campaign(
        cls,
        campaign: Campaign,
        *,
        activated: bool | None = None,
        real_tick_admission_policy: str | None = None,
        oos_outcome: dict[str, Any] | None = None,
        oos_sample_advisory: dict[str, Any] | None = None,
    ) -> CampaignResponse:
        return cls(
            activated=activated,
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
            real_tick_admission_policy=real_tick_admission_policy,
            screening_opt_in=campaign.screening_opt_in,
            oos_outcome=oos_outcome,
            oos_sample_advisory=oos_sample_advisory,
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
    oos_outcome: dict[str, Any] | None = None
    oos_sample_advisory: dict[str, Any] | None = None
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


class DivergenceDecisionRequest(BaseModel):
    """Authenticated, exact-idempotent operator disposition of one incident."""

    model_config = _FORBID_EXTRA

    decision: Literal["continue", "reject"]
    justification: StrictStr

    @field_validator("justification")
    @classmethod
    def _require_nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class ScreeningDecisionRequest(BaseModel):
    model_config = _FORBID_EXTRA
    decision: Literal["continue", "reject"]


class ScreeningDecisionResponse(BaseModel):
    candidate_id: str
    decision: Literal["continue", "reject"]
    disposition: Literal["resumable", "rejected"]


class DivergenceDecisionResponse(BaseModel):
    incident_id: int
    decision: Literal["continue", "reject"]
    disposition: Literal["resumable", "rejected"]
    actionable: bool = False


class DivergenceWeightsResponse(BaseModel):
    net_profit_fraction: float | None
    gross_profit_fraction: float | None
    gross_loss_fraction: float | None


class DivergenceIncidentResponse(BaseModel):
    id: int
    professional_attempt_id: str
    stage: str
    ordinal: int
    is_oos: bool
    status: Literal["pending", "auto_continued", "continued", "rejected"]
    receipt_sha256: str
    payload_sha256: str
    actionable: bool
    recorded_at_utc: str
    source_evidence: dict[str, Any]
    active_facts: list[dict[str, Any]]
    decision: dict[str, Any] | None = None


class OosDivergenceIncidentResponse(DivergenceIncidentResponse):
    projection_kind: Literal["oos"] = "oos"


class NonOosDivergenceIncidentResponse(DivergenceIncidentResponse):
    projection_kind: Literal["non_oos"] = "non_oos"
    weights: DivergenceWeightsResponse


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
    tick_divergences: list[OosDivergenceIncidentResponse | NonOosDivergenceIncidentResponse] = []


class MonteCarloVisualizationResponse(BaseModel):
    status: Literal["available", "legacy_absent", "malformed", "unsupported"]
    artifact: dict[str, Any] | None = None
    reason: str | None = None


class MetricProjection(BaseModel):
    label: str
    value: str | int | float | bool | None = None
    unit: str | None = None
    provenance: str
    unavailable_reason: str | None = None


class ThresholdProjection(BaseModel):
    label: str
    value: str | int | float | bool
    unit: str | None = None


class StageProjection(BaseModel):
    key: str
    status: Literal["passed", "failed", "inconclusive", "unavailable", "not_reached"]
    label: str
    reason: str | None = None
    occurred_at_utc: str | None = None
    source: str
    metrics: list[MetricProjection] = []
    thresholds: list[ThresholdProjection] = []


class OptimizationAttemptProjection(BaseModel):
    pass_number: int
    verdict: Literal["passed", "failed"]
    objective_name: str
    top_observed_score: float
    top_observed_index: int
    grid_points_evaluated: int
    evaluation_from_utc: str
    evaluation_to_utc: str
    recorded_at_utc: str
    top_observed_parameters: list[MetricProjection]


class DesignLineageProjection(BaseModel):
    design_id: str
    campaign_id: str
    status: str
    candidate_id: str | None = None
    failure_stage: str | None = None
    created_at_utc: str
    finalized_at_utc: str | None = None


class AnalyticalLimitation(BaseModel):
    key: Literal[
        "balance_not_equity",
        "monte_carlo_summary_only",
        "funnel_global_scope",
        "selection_bias",
        "swap_drift",
        "discard_has_no_calibration",
        "m1_never_approves",
    ]
    title: str
    explanation: str


class ScreeningProjection(BaseModel):
    state: Literal["not_enabled", "pending", "continue", "reject", "unavailable"]
    actionable: bool
    decision: Literal["continue", "reject"] | None = None
    recorded_at_utc: str | None = None
    continuation_cost: str


class FunnelCalibrationProjection(BaseModel):
    scope: Literal["global_by_policy"] = "global_by_policy"
    observations: int
    first_passes: int
    second_passes: int
    failures: int
    first_choice_pass_rate: float | None = None
    second_choice_pass_rate: float | None = None
    no_pass_rate: float | None = None
    status: Literal["CALIBRATING", "REVIEW_REQUIRED", "ACCEPTABLE"]


class RoleSnapshotFactProjection(BaseModel):
    """One persisted context fact of a retained extension, exactly as written.

    `status` and `reason` are the contract's own availability vocabulary: a fact the
    producer could not establish is reported by name, never filled from another
    role's context and never defaulted to a plausible value.
    """

    value: Any = None
    status: str
    reason: str | None = None
    source_ref: str | None = None


class RoleSnapshotMetricTraceProjection(BaseModel):
    """One native row/cell trace retained beside a metric's value."""

    source_label: str | None = None
    raw_value: Any = None
    row_index: int | None = None
    cell_index: int | None = None


class RoleSnapshotMetricProjection(BaseModel):
    """One persisted metric, with the basis and unit it was measured under.

    TYPED ON PURPOSE, unlike this module's nested robustness shapes: `basis`, `unit`,
    `curve_basis`, `count_basis` and `window_basis` are the facts that make two
    metrics with the same name non-comparable, so a consumer must be able to read
    them without decoding an opaque payload. The producing authority is
    `rtb.storage.backtest_snapshots.snapshot_projection`, which this module mirrors;
    the mirror is pinned by `test_api_candidate_role_snapshots.py` so an added or
    renamed key cannot silently vanish from the API.

    `value` is a union WITH `None`, and that is the point: an unavailable measurement
    is reported by its `status` and `reason` and is NEVER rendered as a zero this
    layer invented. A genuine measured `0` stays `0`.
    """

    registry: Literal["native_snapshot", "rich"]
    identifier: str
    meaning: str
    unit: str
    source: str
    basis: str
    formula_version: str | None = None
    curve_basis: str | None = None
    count_basis: str | None = None
    window_basis: str | None = None
    value: Any = None
    status: str
    reason: str | None = None
    currency: str | None = None
    sample_size: int | None = None
    sample_basis: str | None = None
    quality_flags: list[str] = []
    native_traces: list[RoleSnapshotMetricTraceProjection] = []


class RoleSnapshotGroupProjection(BaseModel):
    """One display group of a retained extension, in the contract's own order."""

    key: str
    label: str
    metrics: list[RoleSnapshotMetricProjection]


class RoleSnapshotSummaryValueProjection(BaseModel):
    """One field of the persisted 19-field performance summary."""

    field: str
    value: Any = None
    status: str
    reason: str | None = None
    unit: str
    basis: str
    population: str
    currency: str | None = None


class RoleSnapshotSummaryTimestampProjection(BaseModel):
    """One datetime field of the summary, verbatim with the clock it was read on.

    `clock` is nullable because the contract itself allows a timestamp whose clock
    could not be established; the clock is never assumed to be UTC here.
    """

    field: str
    value: Any = None
    status: str
    reason: str | None = None
    clock: str | None = None


class RoleSnapshotTimeContextProjection(BaseModel):
    """The clock and window the summary's timestamps were read against."""

    clock: str | None = None
    clock_reason: str | None = None
    window_from: Any = None
    window_to: Any = None
    window_status: str
    window_reason: str | None = None


class RoleSnapshotSummaryProjection(BaseModel):
    """The persisted 19-field summary section, or its explicit absence.

    `absent` is reported BY NAME with its reason and never recomputed on read: a run
    whose extension predates the section says so instead of showing arithmetic this
    layer derived.
    """

    available: bool
    unavailable_reason: str | None = None
    values: list[RoleSnapshotSummaryValueProjection] = []
    timestamps: list[RoleSnapshotSummaryTimestampProjection] = []
    time_context: RoleSnapshotTimeContextProjection | None = None


class RoleSnapshotPanelMeasureProjection(BaseModel):
    name: str
    unit: str
    value: Any = None
    status: str
    reason: str | None = None


class RoleSnapshotPanelRowProjection(BaseModel):
    key: str
    label: str
    is_empty: bool
    measures: list[RoleSnapshotPanelMeasureProjection] = []


class RoleSnapshotPanelFlagProjection(BaseModel):
    identifier: str
    meaning: str
    value: Any = None
    status: str
    reason: str | None = None


class RoleSnapshotPanelProjection(BaseModel):
    key: str
    label: str
    kind: str
    status: str
    reason: str | None = None
    references: list[Any] = []
    flags: list[RoleSnapshotPanelFlagProjection] = []
    rows: list[RoleSnapshotPanelRowProjection] = []


class RoleSnapshotEvidenceProjection(BaseModel):
    """The retained evidence of ONE extension: digests, locator and generation count."""

    report_sha256: str | None = None
    retained_raw_report: bool | None = None
    raw_report_byte_length: int | None = None
    raw_report_sha256: str | None = None
    evidence_locator: str | None = None
    snapshot_content_sha256: str | None = None
    rich_content_sha256: str | None = None
    snapshot_created_at_utc: str | None = None
    recorded_at_utc: str | None = None
    persisted_generations: int | None = None


class RoleSnapshotIdentityProjection(BaseModel):
    """The identity the RETAINED PAYLOAD declares, as persisted beside its row."""

    candidate_id: str
    run_identity: str
    stage: str
    role: str
    attempt_identity: str | None = None
    schema_version: int
    calculation_version: str
    rich_calculation_version: str


class RoleSnapshotProjection(BaseModel):
    """One run role's retained extension, or its explicit, reasoned absence.

    `context`, `identity` and `evidence` are `None` exactly when the extension could
    not be read, and `groups`, `panels` and `summary` then report their own absence
    rather than an empty measurement. Nothing about this shape is synthesized: it is
    the `snapshot_projection` read model, carried through unchanged.
    """

    available: bool
    unavailable_reason: str | None = None
    unavailable_detail: str | None = None
    identity: RoleSnapshotIdentityProjection | None = None
    evidence: RoleSnapshotEvidenceProjection | None = None
    context: dict[str, RoleSnapshotFactProjection] | None = None
    groups: list[RoleSnapshotGroupProjection] = []
    panels: list[RoleSnapshotPanelProjection] = []
    summary: RoleSnapshotSummaryProjection
    notes: list[str] = []


class RoleSnapshotAuthenticationProjection(BaseModel):
    """The role's authentication, copied from persisted evidence and never guessed."""

    available: bool
    status: str
    limitation: str | None = None


class RoleSnapshotRoleEntryProjection(BaseModel):
    """ONE role: its declared scope, its authenticated attempt and its extension.

    `run_identity` and `attempt_identity` describe the extension actually returned
    and are `None` when nothing matched, so a matched identity can never be read out
    of an absence. `scoped_attempt_identity` is the authenticated attempt this reader
    resolved for the role -- the fact the association was matched against -- and is
    reported even when the extension is absent. `availability` plus
    `unavailable_reason`/`unavailable_detail` state the absence explicitly rather
    than letting a consumer infer it from an empty list.
    """

    role: str
    label: str
    stage: str | None = None
    scoped_candidate_db_id: int
    scoped_candidate_id: str
    backtest_id: int | None = None
    run_identity: str | None = None
    attempt_identity: str | None = None
    scoped_attempt_identity: str | None = None
    availability: Literal["available", "unavailable"]
    unavailable_reason: str | None = None
    unavailable_detail: str | None = None
    authentication: RoleSnapshotAuthenticationProjection
    snapshot: RoleSnapshotProjection


class RoleSnapshotsProjection(BaseModel):
    """The three run roles of one candidate, in the contract's declared order.

    `roles` is an ORDERED LIST rather than a mapping so no surface depends on JSON
    object key order to keep its own order, and the label maps are carried as data
    because the React dossier and the standalone report render the SAME block: one
    definition is what makes the two agree about the label as well as the number.
    """

    available: bool
    label: str
    note: str
    columns: dict[str, str]
    identity_labels: dict[str, str]
    context_labels: dict[str, str]
    roles: list[RoleSnapshotRoleEntryProjection]


class CandidateDossierResponse(BaseModel):
    oos_outcome: dict[str, Any] | None = None
    oos_sample_advisory: dict[str, Any] | None = None
    candidate: CandidateResponse
    outcome: str
    outcome_reason: str
    timeline: list[StageProjection]
    optimization_attempts: list[OptimizationAttemptProjection]
    design: DesignLineageProjection | None = None
    report_slugs: list[str]
    limitations: list[AnalyticalLimitation]
    screening: ScreeningProjection | None = None
    funnel_calibration: FunnelCalibrationProjection | None = None
    professional_summary: ProfessionalDecisionSummary | None = None
    professional_evidence: ProfessionalEvidenceProjection | None = None
    optimization_trials: list[OptimizationTrialProjection] = []
    # Additive and nullable: a dossier served by a build without the retained-extension
    # read model omits it, and the view renders unchanged rather than failing closed.
    role_snapshots: RoleSnapshotsProjection | None = None


class ProfessionalDecisionSummary(BaseModel):
    status: Literal["PASS", "FAIL", "INCONCLUSIVE", "LEGACY"]
    profile_conformance: Literal["PASS", "FAIL", "INCONCLUSIVE", "LEGACY"]
    statistical_sufficiency: Literal["PASS", "FAIL", "INCONCLUSIVE", "LEGACY"]
    causality: Literal["PASS", "FAIL", "INCONCLUSIVE", "LEGACY"]
    true_walk_forward: Literal["PASS", "FAIL", "INCONCLUSIVE", "LEGACY"]
    reproducibility: Literal["PASS", "FAIL", "INCONCLUSIVE", "LEGACY"]
    blockers: list[str]


class PersistedEvidenceReference(BaseModel):
    record_id: int
    status: Literal["PASS", "FAIL", "REJECT", "INCONCLUSIVE", "LEGACY"]
    sha256: str
    recorded_at_utc: str


class ProfessionalProfileProjection(BaseModel):
    profile_id: int
    profile_sha256: str
    model: int
    status: Literal["PASS", "INCONCLUSIVE", "LEGACY"]
    fields: dict[str, Any]


class ProfessionalAttemptProjection(BaseModel):
    attempt_id: str
    stage: str
    ordinal: int
    state: str
    verdict: str | None
    receipt_sha256: str | None
    evidence_valid: bool
    dispatched_at_utc: str
    committed_at_utc: str | None
    causality: PersistedEvidenceReference | None = None


class WalkForwardCheckpointProjection(BaseModel):
    kind: str
    fold_index: int
    ordinal: int
    payload: dict[str, Any]
    payload_sha256: str


class StagedSearchAttemptProjection(BaseModel):
    attempt_ordinal: int
    category: str
    dispatch_id: str
    identity_sha256: str
    point_ordinal: int
    outcome_sha256: str | None
    receipt_sha256: str | None
    search_cost_charge: int
    status: str


class StagedSearchCostProjection(BaseModel):
    integrity: Literal["PASS", "INCONCLUSIVE", "LEGACY"]
    selection_total: int | None
    categories: dict[str, int]
    validation_counts: dict[str, int]
    roots: dict[str, str | None]
    policy: dict[str, Any] | None
    shortlist: dict[str, Any] | None
    attempts: list[StagedSearchAttemptProjection]


class FunnelSearchCostProjection(BaseModel):
    source: Literal["funnel-grid"]
    status: Literal["complete", "unavailable"]
    reason: str | None
    trial_count: int | None
    selection_counts: dict[str, int]
    validation_counts: dict[str, int]


class ProfessionalEvidenceProjection(BaseModel):
    integrity: Literal["PASS", "INCONCLUSIVE", "LEGACY"]
    next_action: str
    oos_status: Literal["PASS", "FAIL", "NOT_SPENT", "POSITIVE_INCONCLUSIVE"]
    profile: ProfessionalProfileProjection | None
    causality: PersistedEvidenceReference | None
    true_walk_forward: PersistedEvidenceReference | None
    total_search_cost: int
    staged_search: StagedSearchCostProjection
    funnel_search_cost: FunnelSearchCostProjection | None = None
    attempts: list[ProfessionalAttemptProjection]
    walk_forward_checkpoints: list[WalkForwardCheckpointProjection]
    summary_lineage_sha256: str | None


class OptimizationTrialProjection(BaseModel):
    pass_number: int
    ordinal: int
    parameters: dict[str, object]
    metrics: dict[str, object]
    verdict: str
    tester_receipt_sha256: str


class DesignDossierResponse(BaseModel):
    design: DesignLineageProjection
    outcome: str
    outcome_reason: str
    timeline: list[StageProjection]
    report_slugs: list[str]
    candidate_id: str | None = None


class ComparisonRow(BaseModel):
    design_id: str | None = None
    candidate_id: str | None = None
    outcome: str
    reason: str
    metrics: list[MetricProjection]
    report_slugs: list[str]


class CampaignComparisonResponse(BaseModel):
    campaign_id: str
    rows: list[ComparisonRow]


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


# -- Campaign creation (change `campaign-config-bound-at-creation`) ----
#
# Every model below is a SHAPE gate only. Each `to_config()` hands the
# supplied keys straight to the real engine dataclass, so that dataclass's
# own `__post_init__` remains the single authority on whether a VALUE is
# acceptable -- no threshold, bound or relation is re-implemented here.
#
# `exclude_unset=True` on every dump is what makes "omitted" mean "use the
# dataclass's own default" rather than "use a default this module also
# declares". There is exactly ONE place each default lives (the dataclass),
# so the API can never drift into offering a different one. The one
# consequence worth naming: a field explicitly sent as `null` is NOT the
# same as an omitted field here -- it is forwarded as `None`, which only
# the genuinely `| None` fields accept (enumerated once, by
# `_GENUINELY_NULLABLE_FIELDS` in `test_api_campaign_create.py`, and derived
# from these models by its sweep); anywhere else the dataclass refuses it,
# which is the correct fail-closed answer.
#
# That last sentence is a claim about every optional field of every model
# below, and it was FALSE for two of them until they got their type
# guard (`rtb.sensitivity.config._validate()`, which reached a bare
# `0.0 < None <= 1.0` and returned an unhandled 500 instead of a 422).
# It is now pinned rather than asserted: `test_api_campaign_create.
# _NULLABLE_SWEEP` DERIVES the complement of those four fields from these
# request models and posts an explicit `null` into every one of them, so
# a section that regains a bare comparison -- or a model that gains a
# field -- fails loudly instead of quietly making this paragraph wrong
# again.


class WalkForwardConfigRequest(BaseModel):
    """Request shape for `rtb.walkforward.config.WalkForwardConfig`."""

    model_config = _FORBID_EXTRA

    n_folds: _JsonNumber | None = None
    min_fold_days: _JsonNumber | None = None
    min_trades_per_fold: _JsonNumber | None = None
    min_profitable_fold_fraction: _JsonNumber | None = None
    max_fold_profit_share: _JsonNumber | None = None

    def to_config(self) -> WalkForwardConfig:
        return WalkForwardConfig(**self.model_dump(exclude_unset=True))


class ParameterPerturbationRequest(BaseModel):
    """Request shape for `rtb.sensitivity.config.ParameterPerturbation`
    -- one axis of the sensitivity grid. `name` is a candidate PARAMETER
    name, which is why the campaign's bound config scopes it to one
    parameter family (see `rtb.storage.campaigns.
    CampaignRobustnessConfigRepository`'s "SCOPE OF MANY CANDIDATES"
    paragraph)."""

    model_config = _FORBID_EXTRA

    name: StrictStr
    step: _JsonNumber
    n_steps: _JsonNumber | None = None
    min_value: _JsonNumber | None = None
    max_value: _JsonNumber | None = None

    def to_config(self) -> ParameterPerturbation:
        return ParameterPerturbation(**self.model_dump(exclude_unset=True))


class SensitivityConfigRequest(BaseModel):
    """Request shape for `rtb.sensitivity.config.SensitivityConfig`."""

    model_config = _FORBID_EXTRA

    perturbations: list[ParameterPerturbationRequest]
    max_grid_points: _JsonNumber | None = None
    min_trades_per_point: _JsonNumber | None = None
    min_robust_point_fraction: _JsonNumber | None = None
    max_neighbor_profit_degradation: _JsonNumber | None = None

    def to_config(self) -> SensitivityConfig:
        # `model_dump()` would render the nested models as plain dicts;
        # the dataclass wants a TUPLE of `ParameterPerturbation`. The
        # tuple (not list) matters beyond typing: `dataclasses.asdict()`
        # renders both as JSON arrays, but a list would leave a MUTABLE
        # field on a frozen config.
        kwargs = self.model_dump(exclude_unset=True)
        kwargs["perturbations"] = tuple(item.to_config() for item in self.perturbations)
        return SensitivityConfig(**kwargs)


class MonteCarloRiskPolicyRequest(BaseModel):
    """Request shape for `rtb.robustness.config.MonteCarloRiskPolicy`.

    Every value is REQUIRED, with no default: an operator declares the whole
    policy or none of it. Ruin values are required keys too, and are null
    exactly when `ruin_enabled` is false. Bounds and the version stay owned
    by the engine dataclass, whose refusal the robustness validator turns
    into a 422."""

    model_config = _FORBID_EXTRA

    version: StrictInt
    max_drawdown_pct: _JsonNumber
    drawdown_percentile: StrictInt
    min_profit_p10_pct: _JsonNumber
    ruin_enabled: StrictBool
    ruin_critical_loss_pct: _JsonNumber | None
    ruin_max_frequency_pct: _JsonNumber | None


class MonteCarloCostStressRequest(BaseModel):
    """Request shape for `rtb.robustness.costs.MonteCarloCostStress`.

    Every value is REQUIRED, with no default: ranges, calendar, clock basis,
    validity period, source and observation time are all declared. Bounds and
    the version stay owned by the engine dataclass, whose refusal the
    robustness validator turns into a 422."""

    model_config = _FORBID_EXTRA

    version: StrictInt
    account_currency: StrictStr
    spread_extra_points_min: _JsonNumber
    spread_extra_points_max: _JsonNumber
    swap_extra_per_lot_night_min: _JsonNumber
    swap_extra_per_lot_night_max: _JsonNumber
    clock_basis: StrictStr
    rollover_cutoff: StrictStr
    cutoff_weekday_multipliers: list[StrictInt]
    valid_from: StrictStr
    valid_to: StrictStr
    source: StrictStr
    observed_at_utc: StrictStr


class MonteCarloConfigRequest(BaseModel):
    """Request shape for `rtb.robustness.config.MonteCarloConfig`.

    `seed` is accepted for field parity with the dataclass but is DROPPED
    from the campaign's canonical identity by
    `rtb.serialization.canonical_monte_carlo_json()` -- it is a
    per-candidate value the driver derives at drive time
    (`rtb.robustness.input.derive_seed()`), never part of a campaign's own
    declared config. Sending it therefore has no effect on what this
    campaign is bound to; that is the existing contract, surfaced here
    rather than silently rejected."""

    model_config = _FORBID_EXTRA

    n_simulations: _JsonNumber | None = None
    methods: list[StrictStr] | None = None
    dropout_rate: _JsonNumber | None = None
    per_trade_cost: _JsonNumber | None = None
    slippage_max: _JsonNumber | None = None
    ruin_threshold_pct: _JsonNumber | None = None
    starting_balance: _JsonNumber | None = None
    min_trades: _JsonNumber | None = None
    seed: StrictInt | None = None
    risk_of_ruin_ceiling: _JsonNumber | None = None
    # Optional declared policy (T2a). Absent stays absent: `exclude_unset`
    # below never forwards it, so legacy configs canonicalize unchanged.
    risk_policy: MonteCarloRiskPolicyRequest | None = None
    # Optional declared cost stress (T3b); absent stays absent, like risk_policy.
    cost_stress: MonteCarloCostStressRequest | None = None

    def to_config(self) -> MonteCarloConfig:
        kwargs = self.model_dump(exclude_unset=True)
        # `methods` is `tuple[str, ...]` on the dataclass and its ORDER is
        # part of the canonical identity (the locked draw order), so it is
        # preserved exactly as sent -- never sorted or de-duplicated here.
        if kwargs.get("methods") is not None:
            kwargs["methods"] = tuple(kwargs["methods"])
        return MonteCarloConfig(**kwargs)


class OptimizationAxisRequest(BaseModel):
    """Request shape for `rtb.optimization.config.OptimizationAxis` --
    one axis of the in-sample optimization grid, keyed by candidate
    PARAMETER name (see `ParameterPerturbationRequest` above)."""

    model_config = _FORBID_EXTRA

    name: StrictStr
    step: _JsonNumber
    n_steps: _JsonNumber | None = None
    min_value: _JsonNumber | None = None
    max_value: _JsonNumber | None = None

    def to_config(self) -> OptimizationAxis:
        return OptimizationAxis(**self.model_dump(exclude_unset=True))


class OptimizationConfigRequest(BaseModel):
    """Request shape for `rtb.optimization.config.OptimizationConfig`."""

    model_config = _FORBID_EXTRA

    axes: list[OptimizationAxisRequest]
    max_grid_points: _JsonNumber | None = None
    min_trades_per_point: _JsonNumber | None = None
    promotion_shortlist_k: _JsonNumber | None = None
    promotion_minimum_k: _JsonNumber | None = None
    promotion_quantum: str | None = None
    promotion_plateau_radius: str | None = None
    promotion_plateau_epsilon: str | None = None
    promotion_minimum_neighbours: _JsonNumber | None = None

    def to_config(self) -> OptimizationConfig:
        kwargs = self.model_dump(exclude_unset=True)
        kwargs["axes"] = tuple(item.to_config() for item in self.axes)
        return OptimizationConfig(**kwargs)


class EligibleParameterRequest(BaseModel):
    model_config = _FORBID_EXTRA

    name: StrictStr
    numeric_type: Literal["int", "real"]
    baseline: _JsonNumber
    min_value: _JsonNumber
    max_value: _JsonNumber
    unit: StrictStr = "unspecified"


class PercentAxisRequest(BaseModel):
    model_config = _FORBID_EXTRA

    name: StrictStr
    mode: Literal["percent-v1"]
    percent: _JsonNumber = 20
    requested_levels: StrictInt = 5
    zero_anchor_span: _JsonNumber | None = None
    min_value: _JsonNumber | None = None
    max_value: _JsonNumber | None = None


class PercentageOatConfigRequest(SensitivityConfigRequest):
    mode: Literal["percentage-oat-v1"]
    perturbations: list[PercentAxisRequest]
    eligible_parameters: list[EligibleParameterRequest]
    strategy_id: StrictStr
    strategy_revision: StrictStr

    def to_config(self) -> PercentageOatConfig:
        return parse_sensitivity_config(self.model_dump(exclude_unset=True))


class DistributionCriterionRequest(BaseModel):
    model_config = _FORBID_EXTRA

    version: Literal["distribution-v1"]
    min_profitable_neighbor_fraction: _JsonNumber = 0.8
    min_median_retention: _JsonNumber = 0.5


class DistributionOatConfigRequest(SensitivityConfigRequest):
    mode: Literal["distribution-oat-v1"]
    criterion: DistributionCriterionRequest

    def to_config(self) -> SensitivityConfig:
        return parse_sensitivity_config(self.model_dump(exclude_unset=True))


class DistributionPercentageOatConfigRequest(PercentageOatConfigRequest):
    criterion: DistributionCriterionRequest

    def to_config(self) -> PercentageOatConfig:
        return parse_sensitivity_config(self.model_dump(exclude_unset=True))


class AutomaticProfileConfigRequest(OptimizationConfigRequest):
    """Separate opt-in shape, never nullable extensions to the legacy config."""

    axes: list[PercentAxisRequest | OptimizationAxisRequest]
    mode: Literal["automatic-profile-v1"]
    max_grid_points: StrictInt
    strategy_id: StrictStr
    strategy_revision: StrictStr
    eligible_parameters: list[EligibleParameterRequest]
    seed_label: StrictStr = "0"
    promotion_rule: Literal["zone-median-v2"] | None = None

    def to_config(self) -> AutomaticProfileConfig:
        return parse_optimization_config(self.model_dump(exclude_unset=True))


class ProfessionalWalkForwardConfigRequest(BaseModel):
    """Request shape for the campaign's canonical professional WFO plan."""

    model_config = _FORBID_EXTRA

    mode: Literal["ROLLING", "ANCHORED"]
    n_windows: StrictInt
    train_days: StrictInt
    validation_days: StrictInt
    step_days: StrictInt
    min_trades_per_forward_window: StrictInt | None = None
    min_profitable_fold_fraction: _JsonNumber | None = None
    max_fold_profit_share: _JsonNumber | None = None
    funnel_stage: StrictBool = False

    def to_config(self) -> ProfessionalWalkForwardConfig:
        values = self.model_dump(exclude_none=True)
        values["mode"] = WalkForwardMode(self.mode)
        return ProfessionalWalkForwardConfig(**values)


class RobustnessConfigRequest(BaseModel):
    """The campaign's DECLARED canonical robustness config -- all four
    sections, all required.

    All four are required because the persisted row is all-four-or-nothing
    (`campaign_robustness_configs` has four `NOT NULL` columns) and
    write-once: there is no later opportunity to fill a section in. This
    is the same fixed section set `rtb.orchestrator.bootstrap.
    load_pipeline_configs()` requires of a `--config` file, minus `smoke`
    and `oos_criterion` -- those two are per-DRIVE inputs the driver
    consumes directly and are not part of the campaign's persisted
    canonical config, so asking for them here would be asking the operator
    to declare something this endpoint then throws away."""

    model_config = _FORBID_EXTRA

    walk_forward: WalkForwardConfigRequest
    sensitivity: (
        DistributionPercentageOatConfigRequest | DistributionOatConfigRequest
        | PercentageOatConfigRequest | SensitivityConfigRequest
    )
    monte_carlo: MonteCarloConfigRequest
    optimization: AutomaticProfileConfigRequest | OptimizationConfigRequest
    true_walk_forward: ProfessionalWalkForwardConfigRequest

    def to_canonical_json(
        self, *, real_tick_admission_policy: str = "legacy-unspecified"
    ) -> CampaignRobustnessConfigInput:
        """The four canonical JSON strings this campaign binds itself to,
        produced by building the REAL engine dataclasses and handing them
        to the SAME canonicalizers every other consumer uses
        (`rtb.serialization.canonical_config_json()` /
        `canonical_monte_carlo_json()`, re-exported by
        `rtb.campaign.robustness_config_store`). Never a local
        `json.dumps` of the request body: a campaign bound here must
        canonicalize byte-identically to the same config arriving later
        through `rtb.orchestrator.driver.run_candidate_pipeline()`, or the
        campaign's own first drive would be refused against its own
        declaration.

        Raises whichever engine-typed error a section's `__post_init__`
        rejects a value with (`WalkForwardError`, `SensitivityError`,
        `RobustnessError`, `OptimizationError`) -- unchanged, so the
        message the operator sees is the engine's own. The validator below
        is what turns those into a 422."""
        return CampaignRobustnessConfigInput(
            walk_forward_json=canonical_config_json(self.walk_forward.to_config()),
            sensitivity_json=canonical_config_json(self.sensitivity.to_config()),
            monte_carlo_json=canonical_monte_carlo_json(self.monte_carlo.to_config()),
            optimization_json=canonical_config_json(self.optimization.to_config()),
            true_walk_forward_json=self.true_walk_forward.to_config().canonical_json(),
            real_tick_admission_policy=real_tick_admission_policy,
        )

    @model_validator(mode="after")
    def _validate_every_section_builds(self) -> RobustnessConfigRequest:
        """Build all four sections at VALIDATION time and discard the
        result, so a value any engine's `__post_init__` rejects is a 422
        raised before the route handler ever runs -- matching
        `AuditRunRequest`'s own "fails closed with NO partial state"
        placement, and mattering more here because the handler's very
        first act is a write.

        Calls `to_canonical_json()` rather than duplicating the
        construction, so there is exactly ONE build path and the thing
        validated is literally the thing later persisted. The four engine
        errors do not derive from `ValueError`, so pydantic would let them
        escape as a 500; re-raising as `ValueError` is what routes them
        into the standard 422 body, with the engine's own message
        preserved verbatim in the text."""
        try:
            self.to_canonical_json()
        except (
            WalkForwardError,
            SensitivityError,
            RobustnessError,
            OptimizationError,
        ) as exc:
            raise ValueError(f"{type(exc).__name__}: {exc}") from exc
        return self


def _reject_non_finite_numbers(value: Any, *, path: str = "spec") -> None:
    """Recursively rejects a NaN/Infinity/-Infinity float anywhere inside
    a JSON-parsed value (change `campaign-config-bound-at-creation`
    Judgment Day fix, WARNING item).

    Starlette parses the request body with stock `json.loads`, which --
    unlike `json.dumps` -- accepts the non-standard `NaN`/`Infinity`/
    `-Infinity` literals by default, so a client-declared `spec` can
    already carry a live Python `float('nan')` by the time pydantic sees
    it; `spec: dict[str, Any]` does not itself constrain floats the way
    `_JsonNumber` fields do. Left unchecked, `create_campaign()` persists
    it with `json.dumps(request.spec, sort_keys=True)` (`allow_nan=True`
    by default), so `campaigns.spec_json` at rest would not be RFC-8259
    JSON; `CampaignResponse.spec` then reads it back through pydantic's
    `ser_json_inf_nan='null'` serialization and would silently return
    `null` where the immutable stored row says `NaN` -- three different
    values (declared, stored, served) for a write-once row with no verb
    to correct it. Rejecting here, at the model layer, turns that into a
    clean 422 with no persisted row at all -- the fail-closed answer,
    rather than `allow_nan=False` at the `json.dumps` call site, which
    would only convert the same defect into an unhandled 500."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(
            f"{path} contains a non-finite number ({value!r}) -- NaN/Infinity/-Infinity "
            "are not valid JSON (RFC 8259) and are never a legitimate spec value"
        )
    if isinstance(value, dict):
        for key, item in value.items():
            _reject_non_finite_numbers(item, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _reject_non_finite_numbers(item, path=f"{path}[{index}]")


class CampaignProfileCompatibilityRequest(BaseModel):
    model_config = _FORBID_EXTRA

    symbol: StrictStr
    timeframe: StrictStr
    limits: dict[str, _JsonNumber]
    train_start_utc: StrictStr
    train_end_utc: StrictStr
    validation_start_utc: StrictStr
    validation_end_utc: StrictStr
    oos_start_utc: StrictStr
    oos_end_utc: StrictStr
    robustness_config: RobustnessConfigRequest

    @field_validator("symbol", "timeframe")
    @classmethod
    def _validate_instrument_text(cls, value: str) -> str:
        if not value.strip() or value != value.strip():
            raise ValueError("must be non-empty and contain no surrounding whitespace")
        return value


class ExecutionProfileCompatibilityResponse(BaseModel):
    profile_id: int
    compatible: bool
    blockers: tuple[str, ...]


class CampaignCreateRequest(BaseModel):
    """Request body for `POST /campaigns` (change
    `campaign-config-bound-at-creation`).

    `robustness_config` and `execution_profile_id` are REQUIRED -- the endpoint
    binds both professional authorities atomically. The whole point is
    that the production creation path always makes the campaign's
    write-once robustness binding an EXPLICIT declaration, instead of an
    invisible side effect of whichever candidate happened to drive the
    campaign first. `CampaignRepository.create()` still accepts campaigns
    without one (back-compat for existing databases and in-process
    callers), but no HTTP client can create an unprofiled campaign.

    Limits and the six window bounds are deliberately NOT re-validated
    here: `CampaignRepository.create()` owns those rules
    (`_validate_limits()` / `_validate_window()`) and refuses BEFORE any
    INSERT, so re-stating them in this model would create a second,
    drifting copy of a check that already fails closed. Their typed
    refusals are mapped to 422 by `rtb.api.app`'s exception handlers."""

    model_config = _FORBID_EXTRA

    symbol: StrictStr | None = None
    """The instrument this campaign researches, e.g. `EURUSD`.

    OPTIONAL HERE, REQUIRED IN PRACTICE, and the asymmetry is the same
    one `campaign_id`'s date rule already lives with: the production
    creation surface tightens what the repository leaves permissive.

    It exists because creating a campaign also ACTIVATES it for research,
    and the research server needs a symbol. Every campaign on this
    machine already declares one inside the free-form `spec` -- by
    CONVENTION, with nothing enforcing it -- so naming it here makes the
    convention a field the form can present and the route can rely on,
    without changing a write-once row's schema or refusing the in-process
    callers and the hundreds of tests that pass a bare spec.

    When given, it is merged into `spec`; when absent, `spec["symbol"]`
    is used if the caller put it there, and activation reports `False`
    if neither did.
    """

    timeframe: StrictStr | None = None
    """The period this campaign researches, e.g. `H1`. Same rule as
    `symbol` above, and spelled `timeframe` because that is what the
    campaigns already on disk call it -- `period` is the MCP flag's
    name for the same thing."""

    campaign_id: StrictStr
    """`<YYYYMMDD>-<name>`, validated below.

    The ONE creation surface that enforces the shape.
    `CampaignRepository.create()` still accepts any non-empty string --
    see `rtb.campaign.naming` for why refusing there would be an outage
    rather than a guard -- so this is where a human-created campaign gets
    a name that sorts chronologically.
    """

    spec: dict[str, Any]
    limits: dict[str, _JsonNumber]
    train_start_utc: StrictStr
    train_end_utc: StrictStr
    validation_start_utc: StrictStr
    validation_end_utc: StrictStr
    oos_start_utc: StrictStr
    oos_end_utc: StrictStr
    robustness_config: RobustnessConfigRequest
    execution_profile_id: StrictInt
    real_tick_admission_policy: Literal["legacy-unspecified", "real-ticks-only"] = (
        "legacy-unspecified"
    )
    screening_opt_in: bool = False
    execution_fidelity: dict[str, Any] | None = Field(
        default_factory=canonical_execution_fidelity_document
    )
    oos_promotion_policy: Literal["professional", "none"]

    @model_validator(mode="after")
    def _require_canonical_screening_fidelity(self) -> CampaignCreateRequest:
        if self.execution_fidelity is None:
            raise ValueError("execution_fidelity must not be null; omit it to use funnel-v1")
        parse_execution_fidelity(self.execution_fidelity)
        return self

    def to_execution_fidelity_policy(self) -> ExecutionFidelityPolicy:
        assert self.execution_fidelity is not None
        return parse_execution_fidelity(self.execution_fidelity)

    @field_validator("campaign_id")
    @classmethod
    def _validate_campaign_id_is_date_first(cls, value: str) -> str:
        # Refused BEFORE any INSERT, like every other rule on this
        # request. The id is write-once with no rename path anywhere in
        # `rtb.storage`, so a badly-named campaign is recovered by
        # creating a new one and by nothing else -- which makes the
        # creation gate the only moment this can be caught at all.
        return validate_identifier(value, kind="campaign_id")

    @field_validator("symbol", "timeframe")
    @classmethod
    def _validate_instrument_text(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or value != value.strip()):
            raise ValueError("must be non-empty and contain no surrounding whitespace")
        return value

    @field_validator("spec")
    @classmethod
    def _validate_spec_has_no_non_finite_numbers(cls, value: dict[str, Any]) -> dict[str, Any]:
        _reject_non_finite_numbers(value)
        return value


class ResearchBindingResponse(BaseModel):
    """What the NEXT research server start will bind to.

    `campaign_id` is `| None` for a checkout where nothing has been
    activated yet -- a real state, not an error.
    """

    path: str
    campaign_id: str | None = None
    symbol: str | None = None
    period: str | None = None
    from_date: str | None = None
    to_date: str | None = None
    min_trades: int | None = None
    staging_root: str | None = None


# --- Reusable strategy library projections -------------------------------
#
# EVERY model below is `extra="forbid"`, and the reason is stronger than the
# request models' (a malformed body must be a 422): these are RESPONSE
# projections of documents `rtb.strategy_library.preview` builds, and a drift
# between the two is the failure mode this feature exists to prevent -- a
# projection that silently DROPS the criterion it does not understand would
# report "compatible" for a check nobody performed. Forbidding extra keys turns
# that drift into a failing response (and a failing test) instead of a quiet
# omission.
#
# The nested JSON columns (`context`, `detail`, `effective_inputs`,
# `requested`) stay `dict[str, Any]` for the same reason the module docstring
# gives for the robustness evidence: their shape is owned by the storage
# contract that wrote them, and re-typing them here would duplicate and drift.


class StrategyLibrarySupportedInputResponse(BaseModel):
    """One input a library version's published contract exposes."""

    model_config = ConfigDict(extra="forbid")

    name: StrictStr
    kind: StrictStr
    required: bool
    minimum: int | float | None = None
    maximum: int | float | None = None


class StrategyLibraryDependencyResponse(BaseModel):
    """One audited kernel file a version was built against."""

    model_config = ConfigDict(extra="forbid")

    path: StrictStr
    sha256: StrictStr


class StrategyLibraryDependenciesResponse(BaseModel):
    """The complete dependency set a version pins, with its kernel version."""

    model_config = ConfigDict(extra="forbid")

    kernel_version: StrictStr
    dependencies: list[StrategyLibraryDependencyResponse]


class StrategyLibraryVersionSummaryResponse(BaseModel):
    """One immutable version and its CURRENT technical qualification.

    `qualified` is a TECHNICAL statement about observed native checks: it is
    never profitability and never an approval, and `checks` reports each of the
    four states so a reader can see WHICH one is missing rather than trusting a
    single boolean. `checks` is `None` only for a version that records no
    provenance digest, where no observation can be attributed at all.
    """

    model_config = ConfigDict(extra="forbid")

    version_id: StrictStr
    library_strategy_id: StrictStr
    description: StrictStr
    created_at_utc: StrictStr
    source_sha256: StrictStr
    manifest_sha256: StrictStr
    provenance_sha256: StrictStr | None = None
    dependencies: StrategyLibraryDependenciesResponse
    supported_inputs: list[StrategyLibrarySupportedInputResponse]
    checks: dict[str, StrictStr] | None = None
    qualified: bool
    eligible_for_compatibility_execution: bool
    technical_qualification: dict[str, Any] | None = None
    subject_symbol: StrictStr | None = None
    subject_timeframe: StrictStr | None = None


class StrategyLibraryPendingResponse(BaseModel):
    """An authorship retained with incomplete human publication metadata.

    `resolved_version_id` is derived, never stored: completion is the existence
    of a version carrying this provenance digest.
    """

    model_config = ConfigDict(extra="forbid")

    pending_id: StrictStr
    library_strategy_id: StrictStr
    design_id: StrictStr
    campaign_id: StrictStr
    candidate_id: StrictStr
    provenance_sha256: StrictStr
    authored_source_sha256: StrictStr
    missing_metadata: list[StrictStr]
    reason: StrictStr
    created_at_utc: StrictStr
    resolved_version_id: StrictStr | None = None


class StrategyLibraryRunResponse(BaseModel):
    """One RUN of the strategy's own database that used it; no performance figure.

    `final_verdict` is set only for a completed final evaluation (the same read
    model the final-results report uses); `final_results_source` names the report
    source serving that database, or `None` when no registered source does.
    """

    model_config = ConfigDict(extra="forbid")

    campaign_id: StrictStr
    candidate_id: StrictStr | None = None
    symbol: StrictStr | None = None
    timeframe: StrictStr | None = None
    final_verdict: Literal["approved", "rejected", "positive_inconclusive"] | None = None
    final_results_source: StrictStr | None = None


class StrategyLibraryAuthoredRevisionDraftResponse(BaseModel):
    """A source-present authored revision, not a published version."""

    model_config = ConfigDict(extra="forbid")

    design_id: StrictStr
    origin_key: StrictStr
    workspace_directory: StrictStr
    authorship: Literal["authored_draft"]


class StrategyLibraryStrategyResponse(BaseModel):
    """One library strategy grouping: identity, versions and pending items.

    `origin_key` is the ADDITIVE source tag: `None` for the database this process
    serves, the origin's opaque 64-lowerhex key for a federated one -- validated
    as an opaque token, never a free string.
    """

    model_config = ConfigDict(extra="forbid")

    library_strategy_id: StrictStr
    name: StrictStr | None = None
    description: StrictStr | None = None
    created_at_utc: StrictStr | None = None
    versions: list[StrategyLibraryVersionSummaryResponse]
    pending_registrations: list[StrategyLibraryPendingResponse]
    origin_key: StrictStr | None = None
    authorship: Literal["authored_draft", "registered"] | None = None
    workspace_directory: StrictStr | None = None
    runs: list[StrategyLibraryRunResponse] | None = None
    authored_revision_drafts: list[StrategyLibraryAuthoredRevisionDraftResponse] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("origin_key")
    @classmethod
    def _validate_origin_key_is_opaque(cls, value: str | None) -> str | None:
        """Accept `None` (the primary database) or a 64-lowercase-hex origin key."""
        if value is None:
            return None
        if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("origin_key must be a 64-character lowercase hex token")
        return value


class StrategyLibraryUnavailableOriginResponse(BaseModel):
    """One source this build could not read: opaque key plus generic reason code.

    Closed on purpose, so a LOCATION is unrepresentable here rather than filtered
    out of a diagnostic later: `origin_key` is `None` only for a registry fault.
    """

    model_config = ConfigDict(extra="forbid")

    origin_key: StrictStr | None = None
    reason: StrictStr

    @field_validator("reason")
    @classmethod
    def _require_a_reason_code(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reason must be a non-empty generic reason code")
        return value


class StrategyLibraryCatalogueResponse(BaseModel):
    """The OPT-IN federated catalogue: groups, source health, completeness.

    `strategies` keeps the primary answer's flat array shape with an `origin_key`
    per group; `partial` is true exactly when `unavailable_origins` is non-empty,
    because availability is PER SOURCE and one gap never empties the whole.
    """

    model_config = ConfigDict(extra="forbid")

    strategies: list[StrategyLibraryStrategyResponse]
    unavailable_origins: list[StrategyLibraryUnavailableOriginResponse]
    partial: bool


class StrategyLibraryCatalogueVersionIdentityResponse(BaseModel):
    """Immutable list identity only; technical qualification requires a separate read."""

    model_config = ConfigDict(extra="forbid")

    version_id: StrictStr
    library_strategy_id: StrictStr
    created_at_utc: StrictStr
    manifest_sha256: StrictStr
    source_sha256: StrictStr


class StrategyLibraryCatalogueEntryResponse(StrategyLibraryStrategyResponse):
    versions: list[StrategyLibraryCatalogueVersionIdentityResponse]


class StrategyLibraryCatalogueSummaryResponse(StrategyLibraryCatalogueResponse):
    strategies: list[StrategyLibraryCatalogueEntryResponse]


class StrategyLibraryVersionQualificationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: StrictStr
    qualified: StrictBool


class StrategyLibraryEvidenceResponse(BaseModel):
    """One observed native check, exactly as it was persisted."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: StrictStr
    check_kind: StrictStr
    state: StrictStr
    observed_at_utc: StrictStr
    recorded_at_utc: StrictStr
    subject_source_sha256: StrictStr | None = None
    subject_ex5_sha256: StrictStr | None = None
    design_id: StrictStr
    campaign_id: StrictStr
    candidate_id: StrictStr
    context: dict[str, Any]
    detail: dict[str, Any]


class StrategyLibraryEvaluationLinkResponse(BaseModel):
    """One recorded reuse of one version in one market evaluation.

    A link records WHICH immutable version an evaluation resolved, never that
    the evaluation passed; the native result stays the native result.
    """

    model_config = ConfigDict(extra="forbid")

    evaluation_link_id: StrictStr
    version_id: StrictStr
    manifest_sha256: StrictStr
    campaign_id: StrictStr | None = None
    design_id: StrictStr | None = None
    candidate_id: StrictStr | None = None
    symbol: StrictStr | None = None
    timeframe: StrictStr | None = None
    effective_inputs: dict[str, Any]
    native_result_reference: StrictStr | None = None
    created_at_utc: StrictStr


class StrategyLibraryVersionDetailResponse(BaseModel):
    """One version's full read-only dossier."""

    model_config = ConfigDict(extra="forbid")

    strategy: StrategyLibraryStrategyResponse
    version: StrategyLibraryVersionSummaryResponse
    evidence: list[StrategyLibraryEvidenceResponse]
    evaluation_links: list[StrategyLibraryEvaluationLinkResponse]


class StrategyLibraryPreviewCriterionResponse(BaseModel):
    """One answered preview question: `compatible` / `incompatible` / `unknown`."""

    model_config = ConfigDict(extra="forbid")

    name: StrictStr
    status: StrictStr
    reason: StrictStr
    evidence: dict[str, Any]


class StrategyLibraryReusePreviewResponse(BaseModel):
    """The read-only compatibility verdict for one proposed reuse.

    `executable` is `status == "compatible"` AND `qualified`; an `unknown`
    criterion is never executable, and neither is a version whose native checks
    are incomplete. Nothing in this projection creates a campaign, a request or
    a job -- it is preparation evidence, not authorization.
    """

    model_config = ConfigDict(extra="forbid")

    version_id: StrictStr | None = None
    library_strategy_id: StrictStr | None = None
    manifest_sha256: StrictStr | None = None
    provenance_sha256: StrictStr | None = None
    source_sha256: StrictStr | None = None
    status: StrictStr
    qualified: bool
    executable: bool
    blocked_reason: StrictStr | None = None
    blockers: list[StrictStr]
    criteria: list[StrategyLibraryPreviewCriterionResponse]
    technical_qualification: dict[str, Any] | None = None
    requested: dict[str, Any]
