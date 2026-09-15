"""Repository layer for the Phase 4 campaign tables (migration 002):
`campaigns`, `candidates`, `oos_results`, `transition_log`. Also holds
`MonteCarloResultRepository` (migration 004, change
`phase-5-monte-carlo-robustness`, PR2) for the additive
`monte_carlo_results` table -- unlike `OOSResultRepository`, it is fully
public: inserting a Monte-Carlo result row never mutates candidate/
campaign `state` by itself (that is `rtb.campaign.machine.transition()`'s
job, called separately by `rtb.campaign.montecarlo_gate`), so there is no
guarded-transaction bypass risk analogous to `OOSResultRepository`'s
private `_record()`.

Same no-ORM, hand-written-SQL, frozen-dataclass, typed-error pattern as
`repositories.py` (design decision "Storage placement" — kept as a
separate module so Phase 3's `repositories.py` stays untouched).

`OOSResultRepository.locked()` is the restart-proof OOS lock check: it
issues a fresh `SELECT ... EXISTS` against `oos_results` on every call —
there is no cached flag anywhere in this module, so the answer is
correct immediately after opening a brand-new connection to an existing
database file (design decision "OOS-lock source of truth" — lock =
existence of an `oos_results` row, never a mutable flag).

`CandidateRepository.create()` and `OOSResultRepository._record()` add a
repository-layer refusal (`OOSWriteOnceViolationError`) ON TOP OF the
migration-002 triggers: both pre-check `oos_results` presence before
attempting the INSERT, and also translate the trigger's raw
`sqlite3.IntegrityError` into the typed error if a race slips past the
pre-check (design decision "Enforcement depth: 4 layers" — schema
`UNIQUE` + `RAISE` triggers + repository refusal + state-machine guard,
the last of which is `rtb.campaign.machine`, out of scope for this PR1
slice).

`OOSResultRepository._record()` is deliberately PRIVATE (Judgment Day
fix, change `phase-4-campaign-state-machine`): it is not exported from
this module's `__all__` and not re-exported from `rtb.storage`'s
`__all__` either. The only sanctioned way to record the campaign's
"one look" is `rtb.campaign.service.record_oos_result()`, which performs
the equivalent insert as one step of its own single guarded transaction
(campaign ACTIVE -> OOS lock -> limits -> candidate OPTIMIZED guards,
then insert + candidate/campaign state update + audit log, committed
together). A public standalone `record()` would let a caller insert a
passed/failed `oos_results` row with none of those guards ever
running.

`CampaignRepository.create()` validates all six required limits are
present and positive BEFORE issuing any INSERT — no partial row is ever
persisted for a rejected campaign (spec `campaign-limits`, requirement
"Every Campaign MUST Declare All Six Limits at Creation"). Campaign
windows and limits have no update method anywhere in this module — they
are immutable by omission, matching spec `oos-write-once-lock` ("OOS
Window Is Fixed Per-Campaign at Creation") and `campaign-limits`
("Limits Are Immutable Once the Campaign Exists").
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping
from dataclasses import astuple, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from rtb.broker_clock import BrokerClock, broker_local_to_utc
from rtb.causal_manifest import require_valid_causal_manifest
from rtb.evaluation_dataset import EvaluationDatasetError
from rtb.fidelity import ExecutionFidelityPolicy, default_execution_fidelity
from rtb.oos_metrics import OOSPromotionPolicy
from rtb.serialization import canonical_json_matches
from rtb.storage.db import transaction
from rtb.storage.errors import (
    InvalidCampaignWindowError,
    InvalidCandidateStateError,
    MissingLimitsError,
    OOSWriteOnceViolationError,
)
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.storage.oos_promotion import OOSPromotionPolicyRepository
from rtb.storage.profile_authority import (
    profile_is_professionally_eligible,
    require_professionally_eligible,
    valid_v2_profile_record,
    validate_v2_profile_identity,
)

__all__ = [
    "REQUIRED_LIMIT_KEYS",
    "validate_campaign_declaration",
    "ApprovedPackageRecord",
    "ApprovedPackageRepository",
    "Campaign",
    "CampaignRepository",
    "CampaignExecutionProfileInput",
    "CandidateCausalAuthority",
    "CandidateCausalAuthorityRepository",
    "ExecutionProfileProjection",
    "ExecutionProfileSelectionError",
    "CampaignExecutionProfileProjection",
    "CampaignRobustnessConfigInput",
    "CampaignRobustnessConfigRecord",
    "CampaignRobustnessConfigRepository",
    "CampaignTrueWalkForwardConfigRecord",
    "CampaignTrueWalkForwardConfigRepository",
    "Candidate",
    "CandidateRepository",
    "ExecutionProfileRecord",
    "ExecutionProfileRepository",
    "server_time_to_utc",
    "StoredExecutionProfileProjection",
    "MonteCarloResultRecord",
    "MonteCarloResultRepository",
    "MonteCarloVisualizationArtifactRecord",
    "MonteCarloVisualizationArtifactRepository",
    "OOSResult",
    # NOTE: "OOSResultRepository" is deliberately absent from `__all__`
    # (Judgment Day fix, change `phase-4-campaign-state-machine`) — its
    # only public capability, `.record()`, was a bypass around
    # `rtb.campaign.service.record_oos_result()`'s single guarded
    # transaction; it is now the private `_record()`. `.locked()` and
    # `.get()` remain safe, read-only, and are still reachable via an
    # explicit `from rtb.storage.campaigns import OOSResultRepository`
    # submodule import for internal/test use — they are simply no longer
    # part of the package's advertised public surface.
    "OptimizationResultRecord",
    "OptimizationResultRepository",
    "SensitivityResultRecord",
    "SensitivityResultRepository",
    "TransitionLog",
    "TransitionLogRepository",
    "WalkForwardResultRecord",
    "WalkForwardResultRepository",
]


class ExecutionProfileSelectionError(ValueError):
    pass


INITIAL_CANDIDATE_STATE: str = "IDEA"
"""The only legitimate state a candidate may be CREATED in --
`CandidateRepository.create()` rejects any other `state` argument with
`InvalidCandidateStateError` (Judgment Day ROUND-2 FIX 2). Every other
candidate state is reached only by UPDATE, via
`rtb.campaign.machine.transition()` or
`rtb.campaign.service.record_oos_result()` -- never by INSERT. Migration
002's `candidates_insert_must_be_initial_state` BEFORE INSERT trigger
enforces the identical invariant independently, even against raw SQL
that bypasses this repository entirely."""

REQUIRED_LIMIT_KEYS: tuple[str, ...] = (
    "max_candidates",
    "max_generations",
    "max_optimization_passes",
    "max_campaign_runtime_seconds",
    "max_parameter_count",
    "max_strategy_complexity_score",
)

_DEFAULT_EXECUTION_FIDELITY = object()

_INTEGER_LIMIT_KEYS: frozenset[str] = frozenset(
    {"max_candidates", "max_generations", "max_optimization_passes", "max_parameter_count"}
)
"""The four `REQUIRED_LIMIT_KEYS` `rtb.campaign.limits.CampaignLimits.
from_mapping()` casts with `int()` -- `_validate_limits()` below rejects a
fractional value for any of these BEFORE that cast could silently
truncate it. `max_campaign_runtime_seconds` and
`max_strategy_complexity_score` are float-typed and deliberately
excluded."""


def _is_finite_number(value: object) -> bool:
    """True iff `value` is a real number representable as a FINITE float.
    Guards `math.isfinite()` against a value it cannot convert -- notably an
    `int` too large for a float (e.g. `10**400`, which JSON decodes without
    bound), which would otherwise escape as an untyped `OverflowError`
    instead of the typed `MissingLimitsError` this validator promises. Only
    reached after the positivity check has confirmed a non-bool int/float."""
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


@dataclass(frozen=True, slots=True)
class Campaign:
    id: int
    campaign_id: str
    spec_json: str
    limits_json: str
    train_start_utc: str
    train_end_utc: str
    validation_start_utc: str
    validation_end_utc: str
    oos_start_utc: str
    oos_end_utc: str
    state: str
    created_at_utc: str
    screening_opt_in: bool = False

    @property
    def limits(self) -> dict[str, float]:
        """`limits_json` decoded back into a mapping."""
        return json.loads(self.limits_json)


@dataclass(frozen=True, slots=True)
class Candidate:
    id: int
    campaign_id: int
    candidate_id: str
    state: str
    params_json: str
    lineage_strategy_id: str | None
    generation: int
    optimization_passes: int
    parameter_count: int
    complexity_score: float
    created_at_utc: str


@dataclass(frozen=True, slots=True)
class OOSResult:
    id: int
    campaign_id: int
    candidate_id: int
    backtest_id: int | None
    passed: bool
    metrics_json: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class TransitionLog:
    id: int
    campaign_id: int
    candidate_id: int | None
    from_state: str
    to_state: str
    reason: str
    occurred_at_utc: str


@dataclass(frozen=True, slots=True)
class MonteCarloResultRecord:
    """One persisted row of `monte_carlo_results` (migration 004) --
    the storage-layer envelope around `rtb.robustness.models.
    MonteCarloResult.to_json()` plus the real observed max-drawdown and
    the gate's pass/fail outcome. Not to be confused with
    `rtb.robustness.models.MonteCarloResult`, the in-memory domain
    object this row's `result_json` serializes."""

    id: int
    candidate_id: int
    backtest_id: int | None
    passed: bool
    real_max_drawdown: float
    result_json: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class MonteCarloVisualizationArtifactRecord:
    candidate_id: int
    schema_version: int
    artifact_json: str
    artifact_sha256: str
    created_at_utc: str


@dataclass(frozen=True, slots=True)
class WalkForwardResultRecord:
    """One persisted row of `walk_forward_results` (migration 005,
    change `campaign-walk-forward`) -- the storage-layer envelope
    around `rtb.walkforward.models.WalkForwardResult`'s fold windows and
    per-fold metrics (stored as two separate JSON columns), plus the
    aggregate stability metrics and the gate's pass/fail outcome. Not
    to be confused with `rtb.walkforward.models.WalkForwardResult`, the
    in-memory domain object these JSON columns serialize."""

    id: int
    candidate_id: int
    fold_windows_json: str
    fold_metrics_json: str
    profitable_fold_fraction: float
    max_fold_profit_share: float
    passed: bool
    provenance_json: str | None
    provenance_sha256: str | None
    recorded_at_utc: str

    @property
    def evidence_kind(self) -> str:
        """Migration-005 rows measured disjoint temporal stability, not true WFO."""
        return "temporal_stability"


@dataclass(frozen=True, slots=True)
class SensitivityResultRecord:
    """One persisted row of `sensitivity_results` (migration 006,
    change `campaign-sensitivity`) -- the storage-layer envelope around
    `rtb.sensitivity.models.SensitivityResult`'s base params, grid
    points, and per-point metrics (stored as three separate JSON
    columns), plus the aggregate stability metrics, the
    `evaluation_from_utc`/`evaluation_to_utc` shared in-sample window
    every grid point in this row was backtested over, and the gate's
    pass/fail outcome. Not to be confused with `rtb.sensitivity.models.
    SensitivityResult`, the in-memory domain object these JSON columns
    serialize."""

    id: int
    candidate_id: int
    base_params_json: str
    grid_points_json: str
    grid_metrics_json: str
    robust_point_fraction: float
    baseline_net_profit: float
    evaluation_from_utc: str
    evaluation_to_utc: str
    passed: bool
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class CampaignRobustnessConfigRecord:
    """One persisted row of `campaign_robustness_configs` (migration
    013, Judgment Day round-1 "Residual A" closure) -- the campaign's
    OWN canonical robustness config, recorded once (write-once) either by
    `CampaignRepository.create(robustness_config=...)` at campaign
    creation (change `campaign-config-bound-at-creation`, the production
    path) or, for a campaign created without a declared config, by
    `rtb.orchestrator.driver.run_candidate_pipeline()` before its
    dispatch loop. Read by all three robustness gates
    (`rtb.campaign.montecarlo_gate`/`sensitivity_gate`/
    `walk_forward_gate`) to bind their own caller-supplied `config`
    against it. Each `*_json` field is the canonical serialization
    (`rtb.campaign.robustness_config_store.canonical_config_json()`/
    `canonical_monte_carlo_json()`) of the corresponding
    `rtb.orchestrator.models.PipelineConfigs` field -- never a
    round-trippable encoding; binding is by canonical-STRING equality,
    so this module never deserializes these columns back into a
    dataclass."""

    id: int
    campaign_id: int
    walk_forward_json: str
    sensitivity_json: str
    monte_carlo_json: str
    optimization_json: str
    recorded_at_utc: str
    real_tick_admission_policy: str


@dataclass(frozen=True, slots=True)
class CampaignRobustnessConfigInput:
    """The four canonical robustness-config JSON strings a campaign
    DECLARES at creation time (change `campaign-config-bound-at-creation`)
    -- the optional `robustness_config` argument to
    `CampaignRepository.create()`, which writes them into
    `campaign_robustness_configs` inside the SAME transaction as the
    `campaigns` row itself.

    A value type rather than four loose keyword arguments, deliberately:
    the campaign's canonical config is all-four-or-nothing (the schema's
    four `NOT NULL` columns say so), and one dataclass makes that
    structural at the call site instead of leaving four independently
    omittable parameters that could be half-supplied.

    Each field carries the SAME canonical serialization
    `CampaignRobustnessConfigRepository.put_once()` expects -- produced by
    `rtb.serialization.canonical_config_json()` /
    `canonical_monte_carlo_json()` (re-exported by
    `rtb.campaign.robustness_config_store`), never a hand-rolled
    `json.dumps`. Binding is by canonical-STRING equality, so a config
    declared here and the identical config later passed to a drive
    compare equal only if BOTH went through those functions.

    This repository does not validate the strings' CONTENT: it stores what
    it is given. Producing them from real engine dataclasses (so each
    field's declared default and type is applied) belongs to the caller --
    see `rtb.api.models.RobustnessConfigRequest.to_canonical_json()` for
    the production path that does exactly that."""

    walk_forward_json: str
    sensitivity_json: str
    monte_carlo_json: str
    optimization_json: str
    true_walk_forward_json: str | None = None
    real_tick_admission_policy: str = "legacy-unspecified"

    def __post_init__(self) -> None:
        if self.real_tick_admission_policy not in {"legacy-unspecified", "real-ticks-only"}:
            raise ValueError("unsupported real-tick admission policy")


@dataclass(frozen=True, slots=True)
class CampaignTrueWalkForwardConfigRecord:
    campaign_id: int
    config_json: str
    recorded_at_utc: str


_V2_PROFILE_FIELDS_V1 = frozenset(
    (
        "schema_version model deposit currency leverage terminal_id terminal_build tester_agent "
        "broker data_server account_mode symbol symbol_suffix symbol_digits point contract_size "
        "volume_min volume_max volume_step stops_level_points freeze_level_points spread_points "
        "commission_per_lot swap_long swap_short slippage_points sessions timezone "
        "dataset_snapshot_json dataset_sha256"
    ).split()
)
_V2_PROFILE_FIELDS_V2 = (_V2_PROFILE_FIELDS_V1 - {"timezone"}) | {"broker_clock"}
_V2_DECLARED_FIELDS = frozenset(
    (
        "model deposit tester_agent commission_per_lot slippage_points sessions timezone "
        "broker_clock "
        "dataset_snapshot_json dataset_sha256"
    ).split()
)
_V2_DATASET_FIELDS = frozenset({"dataset_snapshot_json", "dataset_sha256"})
_V2_CORRECTABLE_OBSERVED_FIELDS = frozenset(
    (
        "currency leverage terminal_build broker data_server account_mode symbol symbol_suffix "
        "symbol_digits point contract_size volume_min volume_max volume_step stops_level_points "
        "freeze_level_points spread_points swap_long swap_short"
    ).split()
)
_V2_PROVENANCE_KEYS = frozenset(
    {"value", "source_kind", "source_identity", "captured_at", "verification"}
)


def _is_utc_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value or value.strip() != value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == UTC.utcoffset(parsed)


def _validate_v2_profile_identity(model: int, payload: object) -> None:
    """Compatibility wrapper; storage authority is tester-free."""
    try:
        validate_v2_profile_identity(model, payload)
    except ValueError as exc:
        raise ValueError(f"profile_json v2 {exc}") from exc


def _legacy_validate_v2_profile_identity(model: int, payload: object) -> None:
    if model != 4 or isinstance(model, bool):
        raise ValueError("profile_json v2 authority requires MT5 Model 4")
    if not isinstance(payload, dict) or "schema_version" not in payload:
        raise ValueError("profile_json v2 must contain the exact canonical profile fields")
    if any(
        not isinstance(field, dict) or set(field) != _V2_PROVENANCE_KEYS
        for field in payload.values()
    ):
        raise ValueError("profile_json v2 must contain canonical provenance fields")

    runtime_schema = payload["schema_version"].get("value")
    expected_fields = _V2_PROFILE_FIELDS_V2 if "broker_clock" in payload else _V2_PROFILE_FIELDS_V1
    if runtime_schema != 1:
        expected_fields = frozenset()
    if set(payload) != expected_fields:
        raise ValueError("profile_json v2 must contain the exact canonical profile fields")
    terminal_id = payload["terminal_id"]["value"]
    if not isinstance(terminal_id, str) or not terminal_id or terminal_id.strip() != terminal_id:
        raise ValueError("profile_json v2 terminal_id must be non-blank canonical text")
    if payload["model"]["value"] != 4 or isinstance(payload["model"]["value"], bool):
        raise ValueError("profile_json v2 Model 4 disagrees with its envelope")

    values = {name: field["value"] for name, field in payload.items()}
    try:
        # Import lazily so the storage module does not trigger the tester package's
        # process-facing facade during module initialization.
        from rtb.tester.profile import TesterExecutionProfile

        TesterExecutionProfile.from_json(
            json.dumps(
                values,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("profile_json v2 has invalid TesterExecutionProfile values") from exc

    for name, field in payload.items():
        source_kind = field["source_kind"]
        source_identity = field["source_identity"]
        verification = field["verification"]
        if (
            not isinstance(source_identity, str)
            or not source_identity
            or source_identity.strip() != source_identity
            or not _is_utc_timestamp(field["captured_at"])
        ):
            raise ValueError(f"profile_json v2 field {name!r} has invalid provenance")
        if name in _V2_DATASET_FIELDS and source_kind == "observed":
            valid = source_identity == terminal_id and verification == "verified"
        elif name in _V2_DECLARED_FIELDS:
            valid = source_kind == "declared" and verification == "verified"
        elif source_kind == "observed":
            valid = source_identity == terminal_id and verification == "verified"
        else:
            valid = (
                name in _V2_CORRECTABLE_OBSERVED_FIELDS
                and source_kind == "declared"
                and verification == "operator-corrected"
            )
        if not valid:
            raise ValueError(f"profile_json v2 field {name!r} has invalid provenance semantics")


def _valid_v2_profile_record(record: ExecutionProfileRecord) -> bool:
    return valid_v2_profile_record(
        schema_version=record.schema_version,
        model=record.model,
        profile_json=record.profile_json,
        profile_sha256=record.profile_sha256,
    )


def _has_observed_dataset_provenance(record: ExecutionProfileRecord) -> bool:
    try:
        payload = json.loads(record.profile_json)
        return all(
            payload[name]["source_kind"] == "observed"
            and payload[name]["source_identity"] == payload["terminal_id"]["value"]
            and payload[name]["verification"] == "verified"
            for name in _V2_DATASET_FIELDS
        )
    except (KeyError, TypeError, json.JSONDecodeError):
        return False


@dataclass(frozen=True, slots=True)
class CampaignExecutionProfileInput:
    """Storage-safe canonical profile envelope supplied at campaign creation.

    This type intentionally lives below ``rtb.tester`` so importing storage
    (including from the API) never loads the tester process-launch package.
    ``TesterExecutionProfile`` produces these four primitive values.
    """

    schema_version: int
    model: int
    profile_json: str
    profile_sha256: str

    def __post_init__(self) -> None:
        if self.schema_version <= 0 or isinstance(self.schema_version, bool):
            raise ValueError("execution profile schema_version must be positive")
        if self.model not in {0, 1, 2, 4} or isinstance(self.model, bool):
            raise ValueError("execution profile model must be 0, 1, 2, or 4")
        expected = hashlib.sha256(self.profile_json.encode("utf-8")).hexdigest()
        if self.profile_sha256 != expected:
            raise ValueError("profile_sha256 must match the exact profile_json bytes")
        try:
            payload = json.loads(self.profile_json)
        except json.JSONDecodeError as exc:
            raise ValueError("profile_json must be valid canonical JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("profile_json must contain an object")
        canonical = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
        if canonical != self.profile_json:
            raise ValueError("profile_json must use canonical JSON serialization")
        if self.schema_version == 1:
            if payload.get("schema_version") != self.schema_version:
                raise ValueError("profile_json schema_version disagrees with its envelope")
            if payload.get("model") != self.model:
                raise ValueError("profile_json model disagrees with its envelope")
        elif self.schema_version == 2:
            _validate_v2_profile_identity(self.model, payload)
        else:
            raise ValueError("unsupported execution profile schema_version")


@dataclass(frozen=True, slots=True)
class ExecutionProfileRecord:
    id: int
    schema_version: int
    model: int
    profile_json: str
    profile_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class StoredExecutionProfileProjection:
    """Read-only profile picker data; malformed history never gains authority."""

    record: ExecutionProfileRecord
    fields: dict[str, object]
    readiness: Literal["READY", "INCONCLUSIVE"]
    blockers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CampaignExecutionProfileProjection:
    """Truthful compatibility view; absent legacy evidence stays absent."""

    campaign_id: int
    profile_id: int | None
    profile_sha256: str | None
    model: int | None
    provenance_status: str
    decisive_status: str


@dataclass(frozen=True, slots=True)
class ExecutionProfileProjection:
    runtime_profile: Any
    campaign_profile_sha256: str
    runtime_profile_sha256: str


def server_time_to_utc(value: str, timezone: str) -> str:
    try:
        utc = broker_local_to_utc(value, BrokerClock.from_reference(timezone))
    except ValueError as exc:
        raise ValueError(f"invalid IANA or typed broker server clock/local time: {exc}") from exc
    return utc.isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class CandidateCausalAuthority:
    campaign_id: int
    candidate_id: int
    candidate_key: str
    design_sha256: str
    code_sha256: str
    campaign_profile_sha256: str
    runtime_profile_sha256: str
    server_timezone: str
    manifest: tuple[tuple[str, str, int], ...]
    recorded_at_utc: str

    def __post_init__(self) -> None:
        digests = (
            self.design_sha256,
            self.code_sha256,
            self.campaign_profile_sha256,
            self.runtime_profile_sha256,
        )
        if any(
            len(item) != 64 or any(ch not in "0123456789abcdef" for ch in item) for item in digests
        ):
            raise ValueError("causal authority digest is malformed")
        BrokerClock.from_reference(self.server_timezone)
        try:
            require_valid_causal_manifest(self.manifest)
        except ValueError as exc:
            if "duplicate" in str(exc):
                raise ValueError("causal authority manifest contains a duplicate") from exc
            raise ValueError("causal authority manifest is malformed") from exc

    def canonical_json(self) -> str:
        return json.dumps(
            {
                "domain": "rtb.candidate-causal-authority",
                "schema_version": 1,
                "campaign_id": self.campaign_id,
                "candidate_id": self.candidate_id,
                "candidate_key": self.candidate_key,
                "design_sha256": self.design_sha256,
            "code_sha256": self.code_sha256,
            "campaign_profile_sha256": self.campaign_profile_sha256,
            "runtime_profile_sha256": self.runtime_profile_sha256,
                "server_timezone": self.server_timezone,
                "manifest": self.manifest,
                "recorded_at_utc": self.recorded_at_utc,
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    @property
    def authority_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class CampaignTickDatasetRecord:
    """One persisted row of `campaign_tick_datasets` (migration 020, SDD
    change `campaign-tick-data-pinning`) -- the campaign's own pinned
    tick-dataset snapshot for ONE symbol, recorded once (write-once) per
    `(campaign_id, symbol)` pair by `rtb.orchestrator.driver.
    run_candidate_pipeline()`'s required `tick_pin_terminal_dir` authority,
    immediately after the existing `campaign_robustness_configs`
    write-once binding and before the dispatch loop. `snapshot_json` is
    the canonical serialization
    (`rtb.tester.tickdata.canonical_tick_dataset_json()`) of a
    `rtb.tester.tickdata.TickDatasetSnapshot` -- never a
    round-trippable encoding; binding is by canonical-STRING equality,
    so this module never deserializes this column back into a
    dataclass. `snapshot_sha256` is stored alongside for auditability
    and cheap external comparison, never as the sole identity: the
    canonical bytes are what actually decide a match
    (`CampaignTickDatasetRepository._mismatched_fields()`)."""

    id: int
    campaign_id: int
    symbol: str
    snapshot_json: str
    snapshot_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class OptimizationResultRecord:
    """One persisted row of `optimization_results` (migration 010,
    change `phase-9b-candidate-optimization`) -- the storage-layer
    envelope around `rtb.optimization.models.OptimizationResult`'s base
    params, grid points, per-point metrics, and objective scores (stored
    as separate JSON columns, mirroring `SensitivityResultRecord`'s
    shape), plus the selected best point, the `evaluation_from_utc`/
    `evaluation_to_utc` in-sample window every grid point in this row
    was backtested over, and the gate's pass outcome. UNLIKE every other
    evidence record in this module, `pass_number` makes this table
    MULTI-PASS per candidate (`OPTIMIZED -> OPTIMIZED` self-loop, bounded
    by `CampaignLimits.max_optimization_passes`) -- `(candidate_id,
    pass_number)` is the UNIQUE pair, not `candidate_id` alone. Not to be
    confused with `rtb.optimization.models.OptimizationResult`, the
    in-memory domain object these JSON columns serialize."""

    id: int
    candidate_id: int
    pass_number: int
    base_params_json: str
    grid_points_json: str
    grid_metrics_json: str
    scores_json: str
    objective_name: str
    best_index: int
    best_params_json: str
    best_score: float
    evaluation_from_utc: str
    evaluation_to_utc: str
    passed: bool
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class ApprovedPackageRecord:
    """One persisted row of `approved_packages` (migration 007, change
    `phase-6-approved-package-freezing`) -- the write-once, checksummed
    package handoff for one frozen candidate: the canonical manifest
    (`rtb.campaign.manifest.build_manifest()`'s `manifest_json`, the
    EXACT canonical bytes that re-hash to `package_sha256`),
    `code_sha256` (the caller-precomputed EA source checksum), and
    `package_sha256` itself. Mirrors `OOSResult`'s write-once shape."""

    id: int
    candidate_id: int
    manifest_json: str
    code_sha256: str
    package_sha256: str
    recorded_at_utc: str


_CAMPAIGN_COLUMNS = (
    "id",
    "campaign_id",
    "spec_json",
    "limits_json",
    "train_start_utc",
    "train_end_utc",
    "validation_start_utc",
    "validation_end_utc",
    "oos_start_utc",
    "oos_end_utc",
    "state",
    "created_at_utc",
)


def _campaign_columns(conn: sqlite3.Connection) -> tuple[str, ...]:
    """Return the campaign projection supported by the live schema.

    Migration 060 added ``screening_opt_in``. Repository callers also operate
    against historical migration fixtures, where selecting or inserting that
    column would make an otherwise compatible campaign unavailable.
    """
    names = {row[1] for row in conn.execute("PRAGMA table_info(campaigns)")}
    if "screening_opt_in" in names:
        return (*_CAMPAIGN_COLUMNS, "screening_opt_in")
    return _CAMPAIGN_COLUMNS


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    """Whether an optional additive table is available in this live schema.

    ``CampaignRepository`` deliberately supports historical migration fixtures.
    Migration 064's OOS-promotion table is absent there, so creation must retain
    the legacy no-row contract rather than importing schema-version authority
    into this repository.
    """
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_name,)
    ).fetchone() is not None

def _pin_recorded_at_utc(created_at_utc: str) -> str:
    """Derive a canonical UTC-Z timestamp for a newly inserted evidence pin.

    Campaign creation historically preserves created_at_utc verbatim,
    including legacy malformed text. Parseable naive values use the
    repository's established UTC convention, aware values convert to UTC,
    and unparseable legacy text uses this insertion's actual UTC instant
    without changing the campaign row.
    """
    try:
        parsed = datetime.fromisoformat(
            created_at_utc[:-1] + "+00:00" if created_at_utc.endswith("Z") else created_at_utc
        )
    except (TypeError, ValueError):
        parsed = datetime.now(UTC)
    else:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        else:
            parsed = parsed.astimezone(UTC)
    return parsed.isoformat(timespec="seconds").replace("+00:00", "Z")


_EXECUTION_PROFILE_COLUMNS = (
    "id",
    "schema_version",
    "model",
    "profile_json",
    "profile_sha256",
    "recorded_at_utc",
)

_CANDIDATE_COLUMNS = (
    "id",
    "campaign_id",
    "candidate_id",
    "state",
    "params_json",
    "lineage_strategy_id",
    "generation",
    "optimization_passes",
    "parameter_count",
    "complexity_score",
    "created_at_utc",
)

_OOS_RESULT_COLUMNS = (
    "id",
    "campaign_id",
    "candidate_id",
    "backtest_id",
    "passed",
    "metrics_json",
    "recorded_at_utc",
)

_TRANSITION_LOG_COLUMNS = (
    "id",
    "campaign_id",
    "candidate_id",
    "from_state",
    "to_state",
    "reason",
    "occurred_at_utc",
)

_MONTE_CARLO_RESULT_COLUMNS = (
    "id",
    "candidate_id",
    "backtest_id",
    "passed",
    "real_max_drawdown",
    "result_json",
    "recorded_at_utc",
)

_MONTE_CARLO_VISUALIZATION_COLUMNS = (
    "candidate_id",
    "schema_version",
    "artifact_json",
    "artifact_sha256",
    "created_at_utc",
)

_WALK_FORWARD_RESULT_COLUMNS = (
    "id",
    "candidate_id",
    "fold_windows_json",
    "fold_metrics_json",
    "profitable_fold_fraction",
    "max_fold_profit_share",
    "passed",
    "recorded_at_utc",
)


def _walk_forward_result_columns(conn: sqlite3.Connection) -> tuple[str, ...]:
    """Return the walk-forward projection supported by the live schema."""
    names = {row[1] for row in conn.execute("PRAGMA table_info(walk_forward_results)")}
    if {"provenance_json", "provenance_sha256"} <= names:
        return (
            *_WALK_FORWARD_RESULT_COLUMNS[:-1],
            "provenance_json",
            "provenance_sha256",
            _WALK_FORWARD_RESULT_COLUMNS[-1],
        )
    return _WALK_FORWARD_RESULT_COLUMNS


_LEGACY_WALK_FORWARD_PROVENANCE_JSON = '{"legacy":true,"stage":"walk_forward"}'
_LEGACY_WALK_FORWARD_PROVENANCE_SHA256 = hashlib.sha256(
    _LEGACY_WALK_FORWARD_PROVENANCE_JSON.encode()
).hexdigest()


def _normalize_walk_forward_provenance(
    provenance_json: str, provenance_sha256: str
) -> tuple[str, str]:
    """Return canonical, hash-bound explicit walk-forward provenance."""
    try:
        canonical_json = json.dumps(
            json.loads(provenance_json), sort_keys=True, separators=(",", ":")
        )
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("walk-forward provenance must be JSON-valid") from exc
    expected_sha256 = hashlib.sha256(canonical_json.encode()).hexdigest()
    if provenance_sha256 != expected_sha256:
        raise ValueError("walk-forward provenance must be hash-bound")
    return canonical_json, expected_sha256

_SENSITIVITY_RESULT_COLUMNS = (
    "id",
    "candidate_id",
    "base_params_json",
    "grid_points_json",
    "grid_metrics_json",
    "robust_point_fraction",
    "baseline_net_profit",
    "evaluation_from_utc",
    "evaluation_to_utc",
    "passed",
    "recorded_at_utc",
)

_OPTIMIZATION_RESULT_COLUMNS = (
    "id",
    "candidate_id",
    "pass_number",
    "base_params_json",
    "grid_points_json",
    "grid_metrics_json",
    "scores_json",
    "objective_name",
    "best_index",
    "best_params_json",
    "best_score",
    "evaluation_from_utc",
    "evaluation_to_utc",
    "passed",
    "recorded_at_utc",
)

_CAMPAIGN_ROBUSTNESS_CONFIG_COLUMNS = (
    "id",
    "campaign_id",
    "walk_forward_json",
    "sensitivity_json",
    "monte_carlo_json",
    "optimization_json",
    "recorded_at_utc",
    "real_tick_admission_policy",
)

_APPROVED_PACKAGE_COLUMNS = (
    "id",
    "candidate_id",
    "manifest_json",
    "code_sha256",
    "package_sha256",
    "recorded_at_utc",
)

_CAMPAIGN_TICK_DATASET_COLUMNS = (
    "id",
    "campaign_id",
    "symbol",
    "snapshot_json",
    "snapshot_sha256",
    "recorded_at_utc",
)


def _parse_utc_calendar_date(text: str, *, field_name: str) -> date:
    """Local duplicate of `rtb.walkforward.folds.parse_utc_date()`'s own
    UTC-aware calendar-date parsing (Judgment Day Phase-9 audit round 2,
    item CF7) -- `rtb.storage` is this codebase's LOWEST layer and
    imports no other `rtb.*` package (confirmed: no other module in this
    package does either), so this small, already-tested comparison is
    duplicated locally rather than reaching up into `rtb.walkforward`,
    mirroring `rtb.tester.compile`'s own stated rationale for duplicating
    `rtb.tester.guard`'s realpath-prefix check instead of importing it.

    FAILS CLOSED with `InvalidCampaignWindowError` on an unparseable or
    non-UTC-offset timestamp -- a silently-taken local calendar date
    could otherwise shift the campaign's own IS/OOS confinement boundary
    by the offset amount."""
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise InvalidCampaignWindowError(
            f"campaign {field_name} {text!r} is not a valid ISO-8601 date or UTC timestamp: {exc}"
        ) from exc
    if parsed.tzinfo is not None and parsed.utcoffset() != timedelta(0):
        raise InvalidCampaignWindowError(
            f"campaign {field_name} {text!r} has a non-UTC offset "
            f"({parsed.utcoffset()}); campaign timestamps are contractually UTC -- "
            "refusing to silently take a local calendar date that could shift the "
            "window boundary"
        )
    return parsed.date()


def _validate_window(
    *,
    train_start_utc: str,
    train_end_utc: str,
    validation_start_utc: str,
    validation_end_utc: str,
    oos_start_utc: str,
    oos_end_utc: str,
) -> None:
    """Raise `InvalidCampaignWindowError` -- BEFORE any INSERT -- unless
    `train_start_utc <= train_end_utc <= oos_start_utc < oos_end_utc`
    AND `train_start_utc <= validation_start_utc <= validation_end_utc
    <= oos_start_utc` (Judgment Day Phase-9 audit round 2, items CF7 +
    RC7): the adjacent shape (`train_end_utc == oos_start_utc`, this
    codebase's own standard campaign shape, matching the half-open
    `[train_start, oos_start)` IS/OOS convention every gate/
    `_in_sample_upper_bound()` confinement check assumes) is explicitly
    ALLOWED, as is a degenerate (zero-length) `validation_start_utc ==
    validation_end_utc` window; an inverted or otherwise degenerate
    window (`oos_end_utc <= oos_start_utc`, `oos_start_utc <
    train_end_utc`, or a `validation_start_utc`/`validation_end_utc`
    pair falling outside the campaign's own `[train_start_utc,
    oos_start_utc]` bound) is refused here, at creation time -- this was
    previously the ONLY campaign-shape gate absent from
    `CampaignRepository.create()` (limits were validated, the window
    never was). `validation_start_utc`/`validation_end_utc` are
    otherwise UNUSED anywhere downstream today (no gate, the driver, or
    any confinement check reads them) -- this validates the field
    VALUES are at least internally consistent with the campaign's own
    declared IS/OOS bound, never that they are consumed by anything."""
    train_start = _parse_utc_calendar_date(train_start_utc, field_name="train_start_utc")
    train_end = _parse_utc_calendar_date(train_end_utc, field_name="train_end_utc")
    validation_start = _parse_utc_calendar_date(
        validation_start_utc, field_name="validation_start_utc"
    )
    validation_end = _parse_utc_calendar_date(validation_end_utc, field_name="validation_end_utc")
    oos_start = _parse_utc_calendar_date(oos_start_utc, field_name="oos_start_utc")
    oos_end = _parse_utc_calendar_date(oos_end_utc, field_name="oos_end_utc")
    if not (train_start <= train_end <= oos_start < oos_end):
        raise InvalidCampaignWindowError(
            f"campaign window is inverted/degenerate: train_start_utc "
            f"({train_start_utc!r}) .. train_end_utc ({train_end_utc!r}) .. "
            f"oos_start_utc ({oos_start_utc!r}) .. oos_end_utc ({oos_end_utc!r}) "
            "must satisfy train_start <= train_end <= oos_start < oos_end "
            "(the adjacent train_end == oos_start shape is allowed) -- refusing "
            "to persist an invalid campaign window"
        )
    if not (train_start <= validation_start <= validation_end <= oos_start):
        raise InvalidCampaignWindowError(
            f"campaign validation window is inverted/out-of-bound: "
            f"validation_start_utc ({validation_start_utc!r}) .. validation_end_utc "
            f"({validation_end_utc!r}) must satisfy train_start_utc "
            f"({train_start_utc!r}) <= validation_start_utc <= validation_end_utc <= "
            f"oos_start_utc ({oos_start_utc!r}) -- refusing to persist an invalid "
            "campaign window"
        )


def _validate_limits(limits: Mapping[str, float]) -> None:
    """Raise `MissingLimitsError` if any of `REQUIRED_LIMIT_KEYS` is
    absent from `limits`, or present but not a positive number — no
    "unlimited" sentinel (0, negative, `None`) is ever accepted (spec
    `campaign-limits`, requirement "Every Campaign MUST Declare All Six
    Limits at Creation")."""
    missing = [key for key in REQUIRED_LIMIT_KEYS if key not in limits]
    if missing:
        raise MissingLimitsError(f"campaign limits missing required keys: {sorted(missing)}")
    non_positive = [
        key
        for key in REQUIRED_LIMIT_KEYS
        if not isinstance(limits[key], (int, float))
        or isinstance(limits[key], bool)
        or limits[key] <= 0
    ]
    if non_positive:
        raise MissingLimitsError(
            f"campaign limits must be positive numbers, got non-positive/invalid "
            f"values for: {sorted(non_positive)}"
        )
    # This is `CampaignRepository.create()`'s CREATION-time gate.
    # `rtb.campaign.limits.CampaignLimits.from_mapping()` carries this SAME
    # non_finite/non_integer logic and is ALSO asserted on every READ of a
    # persisted campaign's limits (`enforce_campaign_limits()` re-derives
    # `CampaignLimits` from `Campaign.limits` on every guarded transition) --
    # deliberately failing closed with a typed error on a legacy-invalid
    # value (e.g. a row persisted before this check existed) rather than
    # silently accepting it, which would reintroduce the exact bug this
    # check exists to close.
    non_finite = [key for key in REQUIRED_LIMIT_KEYS if not _is_finite_number(limits[key])]
    if non_finite:
        raise MissingLimitsError(
            f"campaign limits must be finite numbers, got inf/nan or a value out of "
            f"float range for: {sorted(non_finite)}"
        )
    # An `int` value is integral by definition -- no `int()` truncation
    # risk -- so only a `float` needs checking here; `float.is_integer()`
    # is exact and never rounds a large integral value the way
    # `float(x) != int(x)` would above 2**53 (scoped re-judgment R2-2
    # precision fix).
    non_integer = [
        key
        for key in _INTEGER_LIMIT_KEYS
        if isinstance(limits[key], float) and not limits[key].is_integer()
    ]
    if non_integer:
        raise MissingLimitsError(
            f"campaign count limits must be whole numbers (int() would silently "
            f"truncate), got fractional values for: {sorted(non_integer)}"
        )


def validate_campaign_declaration(
    *,
    limits: Mapping[str, float],
    train_start_utc: str,
    train_end_utc: str,
    validation_start_utc: str,
    validation_end_utc: str,
    oos_start_utc: str,
    oos_end_utc: str,
) -> None:
    """Run the repository-owned immutable campaign checks without writing."""
    _validate_limits(limits)
    _validate_window(
        train_start_utc=train_start_utc,
        train_end_utc=train_end_utc,
        validation_start_utc=validation_start_utc,
        validation_end_utc=validation_end_utc,
        oos_start_utc=oos_start_utc,
        oos_end_utc=oos_end_utc,
    )


class CampaignRepository:
    """Repository for the `campaigns` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create(
        self,
        *,
        campaign_id: str,
        spec_json: str,
        limits: Mapping[str, float],
        train_start_utc: str,
        train_end_utc: str,
        validation_start_utc: str,
        validation_end_utc: str,
        oos_start_utc: str,
        oos_end_utc: str,
        created_at_utc: str,
        state: str = "ACTIVE",
        robustness_config: CampaignRobustnessConfigInput | None = None,
        execution_profile: CampaignExecutionProfileInput | None = None,
        selectable_execution_profile_id: int | None = None,
        execution_profile_symbol: str | None = None,
        execution_profile_period: str | None = None,
        execution_profile_windows: tuple[tuple[str, str], ...] | None = None,
        screening_opt_in: bool = False,
        execution_fidelity: ExecutionFidelityPolicy | None | object = _DEFAULT_EXECUTION_FIDELITY,
        oos_promotion_policy: OOSPromotionPolicy | None = None,
    ) -> Campaign:
        """Create a new campaign row. `limits` MUST contain all of
        `REQUIRED_LIMIT_KEYS`, each a positive number — raises
        `MissingLimitsError` BEFORE any INSERT is attempted otherwise, so
        no row is ever persisted for a rejected campaign. Train/
        validation/OOS windows are fixed here, at creation — there is no
        method anywhere in this repository to change them afterward
        (spec `oos-write-once-lock`, requirement "OOS Window Is Fixed
        Per-Campaign at Creation").

        All six of `train_start_utc`/`train_end_utc`/
        `validation_start_utc`/`validation_end_utc`/`oos_start_utc`/
        `oos_end_utc` MUST each parse as a contractually-UTC timestamp
        and satisfy `train_start <= train_end <= oos_start < oos_end`
        (the adjacent `train_end_utc == oos_start_utc` shape is allowed)
        AND `train_start <= validation_start <= validation_end <=
        oos_start` (a degenerate, zero-length validation window is
        allowed) -- raises `InvalidCampaignWindowError` BEFORE any
        INSERT otherwise (Judgment Day Phase-9 audit round 2, items CF7
        + RC7; see `_validate_window()`'s own docstring for the exact
        invariant). Note `validation_start_utc`/`validation_end_utc`
        are validated for internal consistency only -- no gate, driver,
        or confinement check anywhere in this codebase reads them back
        today.

        `robustness_config` (change `campaign-config-bound-at-creation`)
        is the campaign's DECLARED canonical robustness config. When
        supplied, its four canonical JSON strings are inserted into
        `campaign_robustness_configs` inside the SAME transaction as the
        `campaigns` row above -- either BOTH rows land or NEITHER does,
        which is the whole point of doing it here rather than as a second
        call the caller could forget or half-complete. `recorded_at_utc`
        on that row is this call's own `created_at_utc`, so the config's
        timestamp IS the campaign's declaration instant, single-sourced.

        WHAT THIS CHANGES, precisely: WHEN the campaign's canonical
        robustness config is bound, not WHETHER it can later be changed.
        Before this parameter existed, the row was written by whichever
        candidate happened to drive the campaign FIRST
        (`rtb.orchestrator.driver.run_candidate_pipeline()`'s
        `CampaignRobustnessConfigRepository.put_once()` call at pipeline
        start), so the binding was an invisible side effect that nobody
        declared and nobody was told about. Declaring it here makes it an
        explicit, intentional choice at the campaign's own declaration
        point.

        WHAT IT DOES NOT BUY, stated because the opposite is easy to
        assume: it does NOT make a badly-chosen config correctable.
        Write-once is still write-once -- once this row exists, every
        later `put_once()` is a verify-only no-op and a DIFFERENT config
        raises `rtb.campaign.errors.RobustnessConfigMismatchError`. That
        is deliberate: a mid-campaign threshold swap is exactly the
        integrity problem the write-once rule exists to prevent. The
        recovery for a bad config remains a NEW campaign.

        Omitting `robustness_config` is fully supported and unchanged:
        the campaign is created with no `campaign_robustness_configs` row
        at all, and its first drive's `put_once()` binds it exactly as it
        does today. Every pre-existing caller (and every campaign already
        in a database) is on that path."""
        _validate_limits(limits)
        _validate_window(
            train_start_utc=train_start_utc,
            train_end_utc=train_end_utc,
            validation_start_utc=validation_start_utc,
            validation_end_utc=validation_end_utc,
            oos_start_utc=oos_start_utc,
            oos_end_utc=oos_end_utc,
        )
        limits_json = json.dumps(dict(limits), sort_keys=True)
        pin_recorded_at_utc = _pin_recorded_at_utc(created_at_utc)
        if not isinstance(screening_opt_in, bool):
            raise ValueError("screening_opt_in must be a bool")
        if execution_fidelity is _DEFAULT_EXECUTION_FIDELITY:
            execution_fidelity = default_execution_fidelity()
        if execution_fidelity is None:
            raise ValueError(
                "execution_fidelity must not be null; omit it to use funnel-v1"
            )
        if not isinstance(execution_fidelity, ExecutionFidelityPolicy):
            raise ValueError("execution_fidelity must be an ExecutionFidelityPolicy")

        if execution_profile is not None and selectable_execution_profile_id is not None:
            raise ValueError(
                "execution_profile and selectable_execution_profile_id are mutually exclusive"
            )

        with transaction(self._conn):
            # Resolve authority only after BEGIN IMMEDIATE owns SQLite's write
            # lock.  A profile correction is itself a write, so it cannot commit
            # between this selectability check and the campaign/binding inserts.
            # Conversely, a correction that committed first is observed here and
            # refuses before any campaign mutation.
            selected_profile = None
            if selectable_execution_profile_id is not None:
                selected_profile = ExecutionProfileRepository(self._conn).get_selectable(
                    selectable_execution_profile_id,
                    symbol=execution_profile_symbol,
                    period=execution_profile_period,
                    windows=execution_profile_windows,
                )
            campaign_columns = _campaign_columns(self._conn)
            values: tuple[object, ...] = (
                campaign_id,
                spec_json,
                limits_json,
                train_start_utc,
                train_end_utc,
                validation_start_utc,
                validation_end_utc,
                oos_start_utc,
                oos_end_utc,
                state,
                created_at_utc,
            )
            if "screening_opt_in" in campaign_columns:
                values += (int(screening_opt_in),)
            cursor = self._conn.execute(
                "INSERT INTO campaigns "
                f"({', '.join(campaign_columns[1:])}) "
                f"VALUES ({', '.join('?' for _ in values)})",
                values,
            )
            campaign_row_id = cursor.lastrowid
            if campaign_row_id is None:
                raise RuntimeError("campaign insert did not return an identity")
            # Same transaction as the INSERT above, deliberately: the
            # `transaction()` context manager rolls the WHOLE block back
            # on any exception (spec `storage-transactions`, "failure on
            # the LAST statement still rolls back earlier ones"), so a
            # refusal here -- e.g. this campaign somehow already carrying
            # a `campaign_robustness_configs` row, caught by
            # `UNIQUE(campaign_id)`/the `*_one_per_campaign` trigger --
            # leaves NO campaign row behind either. A campaign that was
            # asked to declare a config and could not must not exist in a
            # half-declared state, because its next drive's `put_once()`
            # would then silently bind whatever that drive passed in,
            # which is the exact invisible side effect this parameter
            # exists to remove.
            if robustness_config is not None:
                self._conn.execute(
                    "INSERT INTO campaign_robustness_configs "
                    "(campaign_id, walk_forward_json, sensitivity_json, monte_carlo_json, "
                    "optimization_json, recorded_at_utc, real_tick_admission_policy) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        campaign_row_id,
                        robustness_config.walk_forward_json,
                        robustness_config.sensitivity_json,
                        robustness_config.monte_carlo_json,
                        robustness_config.optimization_json,
                        created_at_utc,
                        robustness_config.real_tick_admission_policy,
                    ),
                )
                if robustness_config.true_walk_forward_json is not None:
                    self._conn.execute(
                        "INSERT INTO campaign_true_walk_forward_configs "
                        "(campaign_id, config_json, recorded_at_utc) VALUES (?, ?, ?)",
                        (
                            campaign_row_id,
                            robustness_config.true_walk_forward_json,
                            created_at_utc,
                        ),
                    )
            # Migration 058 is additive. Historical repository fixtures may
            # intentionally create campaigns before its table exists; those rows
            # retain their legacy no-policy state and are never reinterpreted.
            if _table_exists(self._conn, "campaign_execution_fidelity_policies"):
                ExecutionFidelityRepository(self._conn)._pin_once(
                    campaign_id=campaign_row_id,
                    policy=execution_fidelity,
                    recorded_at_utc=pin_recorded_at_utc,
                )
            # Migration 064 is additive. Historical repository fixtures may
            # intentionally create campaigns before its table exists; those rows
            # remain legacy (no policy row), even once later upgraded.
            if _table_exists(self._conn, "campaign_oos_promotion_policies"):
                OOSPromotionPolicyRepository(self._conn)._pin_once(
                    campaign_id=campaign_row_id,
                    policy=oos_promotion_policy,
                    recorded_at_utc=pin_recorded_at_utc,
                )
            if execution_profile is not None:
                # The profile and campaign binding share this transaction with
                # campaign creation. A malformed/drifting binding therefore
                # cannot leave a half-created campaign behind.
                ExecutionProfileRepository(self._conn)._bind_once(
                    campaign_row_id,
                    profile=execution_profile,
                    recorded_at_utc=created_at_utc,
                )
            elif selected_profile is not None:
                # Bind the exact stored row that was checked above.  Going back
                # through hash-based put_once would make identity implicit and is
                # unnecessary for a profile that must already exist.
                self._conn.execute(
                    "INSERT INTO campaign_execution_profiles "
                    "(campaign_id, profile_id, recorded_at_utc) VALUES (?, ?, ?)",
                    (campaign_row_id, selected_profile.id, created_at_utc),
                )
        return self._get_by_row_id(campaign_row_id)

    def get(self, campaign_id: str) -> Campaign:
        """Read one campaign row by its public `campaign_id`. Raises
        `KeyError` if unknown."""
        columns = ", ".join(_campaign_columns(self._conn))
        row = self._conn.execute(
            f"SELECT {columns} FROM campaigns WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        if row is None:
            raise KeyError(campaign_id)
        return Campaign(*row)

    def list_campaigns(self) -> tuple[Campaign, ...]:
        """Every persisted campaign, ordered by `id` ascending.
        SELECT-only, additive -- no schema change, no effect on any
        other method (change `phase-8a-web-api`, spec
        `storage-list-queries`, requirement "CampaignRepository.
        list_campaigns() Enumerates All Campaigns")."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_campaign_columns(self._conn))} FROM campaigns ORDER BY id ASC"
        ).fetchall()
        return tuple(Campaign(*row) for row in rows)

    def get_by_row_id(self, row_id: int) -> Campaign:
        """Read one campaign row by its INTERNAL integer row id -- the
        public counterpart to `get()`'s public `campaign_id` text
        lookup (design D1, change `system-a-driver-cli`). Additive,
        SELECT-only: a thin public wrapper around the existing
        `_get_by_row_id()` primitive `create()` already uses internally
        above. Exists because `Candidate.campaign_id` IS the internal
        integer row id, not the public `campaign_id` text (verified
        against `CandidateRepository.create()` below) -- the launcher's
        own campaign lookup (`rtb.orchestrator.bootstrap`) needs exactly
        this key, and a redundant `--campaign-id` operator flag
        cross-checked against the candidate would only add an operator
        error channel this repository already answers. Raises
        `KeyError` if unknown, mirroring `get()`'s own not-found
        contract."""
        return self._get_by_row_id(row_id)

    def _get_by_row_id(self, row_id: int) -> Campaign:
        row = self._conn.execute(
            f"SELECT {', '.join(_campaign_columns(self._conn))} FROM campaigns WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return Campaign(*row)


class CandidateRepository:
    """Repository for the `candidates` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create(
        self,
        *,
        campaign_id: int,
        candidate_id: str,
        params_json: str,
        generation: int,
        parameter_count: int,
        complexity_score: float,
        created_at_utc: str,
        state: str = "IDEA",
        lineage_strategy_id: str | None = None,
        optimization_passes: int = 0,
    ) -> Candidate:
        """Insert one candidate row for `campaign_id` (the campaign's
        INTEGER row id, not its public `campaign_id` text). Refuses with
        `OOSWriteOnceViolationError` — no row persisted — if the campaign
        already has an `oos_results` row (spec `oos-write-once-lock`,
        requirement "Touching the OOS Closes Candidate Generation for the
        Campaign"). The migration-002 trigger
        `candidates_no_insert_after_campaign_oos` enforces the same
        invariant independently, even for raw SQL that bypasses this
        repository entirely — this pre-check plus the `except` below are
        the repository-layer half of the 4-layer enforcement.

        Also refuses with `InvalidCandidateStateError` — no row
        persisted — if `state` is anything other than
        `INITIAL_CANDIDATE_STATE` (`'IDEA'`) (Judgment Day ROUND-2
        FIX 2): a candidate may only be CREATED at the legitimate
        initial state; every later state is reached exclusively by
        UPDATE, via `rtb.campaign.machine.transition()` or
        `rtb.campaign.service.record_oos_result()`. Migration 002's
        `candidates_insert_must_be_initial_state` BEFORE INSERT trigger
        enforces the same invariant independently, even for raw SQL
        (including `INSERT OR REPLACE`) that bypasses this repository
        entirely."""
        if state != INITIAL_CANDIDATE_STATE:
            raise InvalidCandidateStateError(
                f"candidates may only be created in {INITIAL_CANDIDATE_STATE!r} state, "
                f"got {state!r}"
            )
        with transaction(self._conn):
            if self._campaign_has_oos_result(campaign_id):
                raise OOSWriteOnceViolationError(
                    f"campaign row id {campaign_id!r} already has a recorded oos_results "
                    "row: no new candidates may be created"
                )

            try:
                cursor = self._conn.execute(
                    "INSERT INTO candidates "
                    "(campaign_id, candidate_id, state, params_json, lineage_strategy_id, "
                    "generation, optimization_passes, parameter_count, complexity_score, "
                    "created_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        campaign_id,
                        candidate_id,
                        state,
                        params_json,
                        lineage_strategy_id,
                        generation,
                        optimization_passes,
                        parameter_count,
                        complexity_score,
                        created_at_utc,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                if (
                    self._campaign_has_oos_result(campaign_id)
                    or str(exc) == "campaign OOS closed: no new candidates"
                ):
                    raise OOSWriteOnceViolationError(
                        f"campaign row id {campaign_id!r} refused candidate insert: {exc}"
                    ) from exc
                raise
        return self._get_by_row_id(cursor.lastrowid)

    def get(self, candidate_id: str) -> Candidate:
        """Read one candidate row by its public `candidate_id`. Raises
        `KeyError` if unknown."""
        row = self._conn.execute(
            f"SELECT {', '.join(_CANDIDATE_COLUMNS)} FROM candidates WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        if row is None:
            raise KeyError(candidate_id)
        return Candidate(*row)

    def list_candidates_for_campaign(self, campaign_id: int) -> tuple[Candidate, ...]:
        """Every candidate belonging to `campaign_id` (the campaign's
        INTEGER row id), ordered by `id` ascending -- none from any
        other campaign. SELECT-only, additive (change
        `phase-8a-web-api`, spec `storage-list-queries`, requirement
        "CandidateRepository.list_candidates_for_campaign() Enumerates
        Candidates by Campaign")."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_CANDIDATE_COLUMNS)} FROM candidates "
            "WHERE campaign_id = ? ORDER BY id ASC",
            (campaign_id,),
        ).fetchall()
        return tuple(Candidate(*row) for row in rows)

    def count_candidates_for_campaign(self, campaign_id: int) -> int:
        """The number of PERSISTED `candidates` rows for `campaign_id`
        (the campaign's INTEGER row id) -- a count, not a materializing
        read (change `campaign-usage-computation`): the closest existing
        method, `list_candidates_for_campaign` above, fetches and
        constructs every full row, which is wasteful for a count and not
        the same contract. SELECT-only, additive.

        Deliberately does NOT add 1 for a candidate about to be minted --
        that "count the pending candidate" claim belongs to
        `rtb.campaign.usage.compute_campaign_usage()`, which applies the
        `+ 1` itself so its `candidate_count` agrees with the DB trigger
        `candidates_respect_max_candidates`'s own PRE-insert `COUNT(*) >=
        max_candidates` check at every value. This method reports only
        the true, already-persisted count."""
        row = self._conn.execute(
            "SELECT COUNT(*) FROM candidates WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        return int(row[0])

    def _get_by_row_id(self, row_id: int) -> Candidate:
        row = self._conn.execute(
            f"SELECT {', '.join(_CANDIDATE_COLUMNS)} FROM candidates WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return Candidate(*row)

    def _campaign_has_oos_result(self, campaign_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM oos_results WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        return row is not None


class OOSResultRepository:
    """Repository for the write-once `oos_results` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def _record(
        self,
        *,
        campaign_id: int,
        candidate_id: int,
        backtest_id: int | None,
        passed: bool,
        metrics_json: str,
        recorded_at_utc: str,
    ) -> OOSResult:
        """INTERNAL primitive — insert the ONE `oos_results` row this
        campaign will ever have. Deliberately NOT public API: it commits
        immediately after its own `INSERT`, on its own, outside of any
        candidate/campaign state transition. The ONLY sanctioned way to
        record the "one look" is `rtb.campaign.service.record_oos_result()`,
        which performs the equivalent insert itself, inline, as ONE step
        of its single guarded transaction (campaign ACTIVE -> OOS lock ->
        limits -> candidate OPTIMIZED, THEN insert + candidate/campaign
        state update + audit log, all committed together). A public
        standalone `record()` would let a caller fabricate a passed/failed
        `oos_results` row without any of those guards ever running — the
        Judgment Day CRITICAL finding this method's privacy fixes. Kept
        here, private, only for this module's own internal use and for
        tests that need to seed an `oos_results` row directly without
        exercising the full service. Refuses with
        `OOSWriteOnceViolationError` — no row persisted — if a result
        already exists for `campaign_id` (spec `oos-write-once-lock`,
        requirement "The Locked OOS May Be Evaluated At Most Once Per
        Campaign"). The schema's `UNIQUE(campaign_id)` constraint and the
        `oos_results_one_per_campaign` trigger enforce the same
        invariant independently, even for raw SQL bypassing every
        repository."""
        with transaction(self._conn):
            if self.locked(campaign_id):
                raise OOSWriteOnceViolationError(
                    f"campaign row id {campaign_id!r} already has a recorded oos_results row"
                )

            try:
                cursor = self._conn.execute(
                    "INSERT INTO oos_results "
                    "(campaign_id, candidate_id, backtest_id, passed, metrics_json, "
                    "recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        campaign_id,
                        candidate_id,
                        backtest_id,
                        int(bool(passed)),
                        metrics_json,
                        recorded_at_utc,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise OOSWriteOnceViolationError(
                    f"campaign row id {campaign_id!r} refused oos_results insert: {exc}"
                ) from exc
        return self._get_by_row_id(cursor.lastrowid)

    def locked(self, campaign_id: int) -> bool:
        """Whether `campaign_id` (the campaign's INTEGER row id) has a
        recorded OOS result — DERIVED fresh from `oos_results` on every
        call, never from a cached flag. Restart-proof: correct
        immediately on a brand-new connection to an existing database
        file, because the row's existence, not process memory, is the
        source of truth (design decision "OOS-lock source of truth")."""
        row = self._conn.execute(
            "SELECT 1 FROM oos_results WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        return row is not None

    def get(self, campaign_id: int) -> OOSResult | None:
        """The recorded OOS result for `campaign_id`, or `None` if the
        campaign hasn't been evaluated yet."""
        row = self._conn.execute(
            f"SELECT {', '.join(_OOS_RESULT_COLUMNS)} FROM oos_results WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        return self._row_to_result(row) if row is not None else None

    def _get_by_row_id(self, row_id: int) -> OOSResult:
        row = self._conn.execute(
            f"SELECT {', '.join(_OOS_RESULT_COLUMNS)} FROM oos_results WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_result(row)

    @staticmethod
    def _row_to_result(row: tuple[object, ...]) -> OOSResult:
        (id_, campaign_id, candidate_id, backtest_id, passed, metrics_json, recorded_at_utc) = row
        return OOSResult(
            id=id_,
            campaign_id=campaign_id,
            candidate_id=candidate_id,
            backtest_id=backtest_id,
            passed=bool(passed),
            metrics_json=metrics_json,
            recorded_at_utc=recorded_at_utc,
        )


class TransitionLogRepository:
    """Repository for the append-only `transition_log` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self,
        *,
        campaign_id: int,
        from_state: str,
        to_state: str,
        reason: str,
        occurred_at_utc: str,
        candidate_id: int | None = None,
    ) -> TransitionLog:
        """Append one audit row. `transition_log` has no update/delete
        path anywhere in this repository — the `transition_log_no_update`
        / `transition_log_no_delete` triggers enforce append-only-ness
        independently, even against raw SQL (Judgment Day audit trail,
        design decision "Audit").

        Wrapped in `transaction()` (change `phase-4b-resilience-hardening`,
        WU-1). Callers that previously relied on this method's own
        `commit()` being the one that flushed a whole preceding sequence
        of uncommitted writes (`rtb.campaign.service.record_oos_result()`,
        `rtb.campaign.machine.transition()`,
        `rtb.campaign.limits.enforce_campaign_limits()`) now wrap their
        OWN sequence in an explicit `with transaction(conn):` — this call
        JOINS that outer transaction (no double-commit) instead of being
        the implicit commit point."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO transition_log "
                "(campaign_id, candidate_id, from_state, to_state, reason, occurred_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (campaign_id, candidate_id, from_state, to_state, reason, occurred_at_utc),
            )
        return self._get_by_row_id(cursor.lastrowid)

    def list_for_campaign(self, campaign_id: int) -> tuple[TransitionLog, ...]:
        """All audit rows for one campaign, ordered by `id` ascending
        (insertion order — append-only, so this is also chronological
        order)."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_TRANSITION_LOG_COLUMNS)} FROM transition_log "
            "WHERE campaign_id = ? ORDER BY id ASC",
            (campaign_id,),
        ).fetchall()
        return tuple(TransitionLog(*row) for row in rows)

    def list_for_candidate(self, candidate_id: int) -> tuple[TransitionLog, ...]:
        """All audit rows attributed to one candidate, in append order."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_TRANSITION_LOG_COLUMNS)} FROM transition_log "
            "WHERE candidate_id = ? ORDER BY id ASC",
            (candidate_id,),
        ).fetchall()
        return tuple(TransitionLog(*row) for row in rows)

    def _get_by_row_id(self, row_id: int) -> TransitionLog:
        row = self._conn.execute(
            f"SELECT {', '.join(_TRANSITION_LOG_COLUMNS)} FROM transition_log WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return TransitionLog(*row)


class MonteCarloResultRepository:
    """Repository for the additive `monte_carlo_results` table
    (migration 004, change `phase-5-monte-carlo-robustness`, PR2)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def insert(
        self,
        *,
        candidate_id: int,
        passed: bool,
        real_max_drawdown: float,
        result_json: str,
        recorded_at_utc: str,
        backtest_id: int | None = None,
    ) -> MonteCarloResultRecord:
        """Insert one Monte-Carlo result row for `candidate_id` (the
        candidate's INTEGER row id). `candidate_id` is `UNIQUE` at the
        schema layer -- a second insert for the same candidate raises
        `sqlite3.IntegrityError`, matching the fact that the sanctioned
        write path (`rtb.campaign.montecarlo_gate.
        evaluate_monte_carlo_gate()`) only ever reaches this call once
        per candidate."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO monte_carlo_results "
                "(candidate_id, backtest_id, passed, real_max_drawdown, result_json, "
                "recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    candidate_id,
                    backtest_id,
                    int(bool(passed)),
                    real_max_drawdown,
                    result_json,
                    recorded_at_utc,
                ),
            )
        return self._get_by_row_id(cursor.lastrowid)

    def get(self, candidate_id: int) -> MonteCarloResultRecord | None:
        """The persisted Monte-Carlo result for `candidate_id` (the
        candidate's INTEGER row id), or `None` if none has been recorded
        yet."""
        row = self._conn.execute(
            f"SELECT {', '.join(_MONTE_CARLO_RESULT_COLUMNS)} FROM monte_carlo_results "
            "WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def _get_by_row_id(self, row_id: int) -> MonteCarloResultRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_MONTE_CARLO_RESULT_COLUMNS)} FROM monte_carlo_results "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> MonteCarloResultRecord:
        (
            id_,
            candidate_id,
            backtest_id,
            passed,
            real_max_drawdown,
            result_json,
            recorded_at_utc,
        ) = row
        return MonteCarloResultRecord(
            id=id_,
            candidate_id=candidate_id,
            backtest_id=backtest_id,
            passed=bool(passed),
            real_max_drawdown=real_max_drawdown,
            result_json=result_json,
            recorded_at_utc=recorded_at_utc,
        )


class MonteCarloVisualizationArtifactRepository:
    """Write-once companion evidence for one Monte Carlo result."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def insert(
        self,
        *,
        candidate_id: int,
        schema_version: int,
        artifact_json: str,
        artifact_sha256: str,
        created_at_utc: str,
    ) -> MonteCarloVisualizationArtifactRecord:
        encoded = artifact_json.encode("utf-8")
        actual_hash = hashlib.sha256(encoded).hexdigest()
        if schema_version != 1:
            raise ValueError(f"unsupported visualization schema version {schema_version!r}")
        if len(encoded) > 2 * 1024 * 1024:
            raise ValueError("visualization artifact exceeds the 2 MiB canonical JSON limit")
        if artifact_sha256 != actual_hash:
            raise ValueError("visualization artifact hash does not match artifact_json")
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO monte_carlo_visualization_artifacts "
                "(candidate_id, schema_version, artifact_json, artifact_sha256, "
                "created_at_utc) VALUES (?, ?, ?, ?, ?)",
                (candidate_id, schema_version, artifact_json, artifact_sha256, created_at_utc),
            )
        record = self.get(candidate_id)
        if record is None:
            raise KeyError(candidate_id)
        return record

    def get(self, candidate_id: int) -> MonteCarloVisualizationArtifactRecord | None:
        row = self._conn.execute(
            f"SELECT {', '.join(_MONTE_CARLO_VISUALIZATION_COLUMNS)} "
            "FROM monte_carlo_visualization_artifacts WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        return MonteCarloVisualizationArtifactRecord(*row) if row is not None else None


class WalkForwardResultRepository:
    """Repository for the additive `walk_forward_results` table
    (migration 005, change `campaign-walk-forward`). Same
    nesting-aware `insert()` shape as `MonteCarloResultRepository` --
    `transaction()` JOINS an already-open outer transaction (the gate's
    own single `with transaction(conn):` block) rather than opening a
    second one, so the candidate-state UPDATE, `transition_log`
    append(s), and this insert all land in ONE atomic unit."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def insert(
        self,
        *,
        candidate_id: int,
        fold_windows_json: str,
        fold_metrics_json: str,
        profitable_fold_fraction: float,
        max_fold_profit_share: float,
        passed: bool,
        recorded_at_utc: str,
        provenance_json: str | None = None,
        provenance_sha256: str | None = None,
    ) -> WalkForwardResultRecord:
        """Insert one walk-forward result row for `candidate_id` (the
        candidate's INTEGER row id). `candidate_id` is `UNIQUE` at the
        schema layer -- a second insert for the same candidate raises
        `sqlite3.IntegrityError`, matching the fact that the sanctioned
        write path (`rtb.campaign.walk_forward_gate.
        evaluate_walk_forward_gate()`) only ever reaches this call once
        per candidate.

        Omitted provenance identifies a legacy write with a fixed sentinel;
        explicit provenance must be canonical JSON with its matching SHA-256.
        The sentinel cannot equal canonical runtime provenance, so opted-in
        screening replay continues to reject it."""
        if provenance_json is None and provenance_sha256 is None:
            provenance_json = _LEGACY_WALK_FORWARD_PROVENANCE_JSON
            provenance_sha256 = _LEGACY_WALK_FORWARD_PROVENANCE_SHA256
        elif provenance_json is None or provenance_sha256 is None:
            raise ValueError("walk-forward provenance and SHA-256 must be supplied together")
        else:
            provenance_json, provenance_sha256 = _normalize_walk_forward_provenance(
                provenance_json, provenance_sha256
            )
        with transaction(self._conn):
            if "provenance_json" in _walk_forward_result_columns(self._conn):
                cursor = self._conn.execute(
                    "INSERT INTO walk_forward_results "
                    "(candidate_id, fold_windows_json, fold_metrics_json, "
                    "profitable_fold_fraction, max_fold_profit_share, passed, provenance_json, "
                    "provenance_sha256, recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        candidate_id,
                        fold_windows_json,
                        fold_metrics_json,
                        profitable_fold_fraction,
                        max_fold_profit_share,
                        int(bool(passed)),
                        provenance_json,
                        provenance_sha256,
                        recorded_at_utc,
                    ),
                )
            else:
                cursor = self._conn.execute(
                    "INSERT INTO walk_forward_results "
                    "(candidate_id, fold_windows_json, fold_metrics_json, "
                    "profitable_fold_fraction, max_fold_profit_share, passed, "
                    "recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        candidate_id,
                        fold_windows_json,
                        fold_metrics_json,
                        profitable_fold_fraction,
                        max_fold_profit_share,
                        int(bool(passed)),
                        recorded_at_utc,
                    ),
                )
        return self._get_by_row_id(cursor.lastrowid)

    def get(self, candidate_id: int) -> WalkForwardResultRecord | None:
        """The persisted walk-forward result for `candidate_id` (the
        candidate's INTEGER row id), or `None` if none has been
        recorded yet."""
        row = self._conn.execute(
            f"SELECT {', '.join(_walk_forward_result_columns(self._conn))} "
            "FROM walk_forward_results WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def _get_by_row_id(self, row_id: int) -> WalkForwardResultRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_walk_forward_result_columns(self._conn))} "
            "FROM walk_forward_results WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> WalkForwardResultRecord:
        if len(row) == len(_WALK_FORWARD_RESULT_COLUMNS):
            (
                id_,
                candidate_id,
                fold_windows_json,
                fold_metrics_json,
                profitable_fold_fraction,
                max_fold_profit_share,
                passed,
                recorded_at_utc,
            ) = row
            provenance_json = None
            provenance_sha256 = None
        else:
            (
                id_,
                candidate_id,
                fold_windows_json,
                fold_metrics_json,
                profitable_fold_fraction,
                max_fold_profit_share,
                passed,
                provenance_json,
                provenance_sha256,
                recorded_at_utc,
            ) = row
        return WalkForwardResultRecord(
            id=id_,
            candidate_id=candidate_id,
            fold_windows_json=fold_windows_json,
            fold_metrics_json=fold_metrics_json,
            profitable_fold_fraction=profitable_fold_fraction,
            max_fold_profit_share=max_fold_profit_share,
            passed=bool(passed),
            provenance_json=provenance_json,
            provenance_sha256=provenance_sha256,
            recorded_at_utc=recorded_at_utc,
        )


class SensitivityResultRepository:
    """Repository for the additive `sensitivity_results` table
    (migration 006, change `campaign-sensitivity`). Same nesting-aware
    `insert()` shape as `WalkForwardResultRepository` -- `transaction()`
    JOINS an already-open outer transaction (the gate's own single
    `with transaction(conn):` block) rather than opening a second one,
    so the candidate-state UPDATE, `transition_log` append(s), and this
    insert all land in ONE atomic unit."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def insert(
        self,
        *,
        candidate_id: int,
        base_params_json: str,
        grid_points_json: str,
        grid_metrics_json: str,
        robust_point_fraction: float,
        baseline_net_profit: float,
        evaluation_from_utc: str,
        evaluation_to_utc: str,
        passed: bool,
        recorded_at_utc: str,
    ) -> SensitivityResultRecord:
        """Insert one sensitivity result row for `candidate_id` (the
        candidate's INTEGER row id). `candidate_id` is `UNIQUE` at the
        schema layer -- a second insert for the same candidate raises
        `sqlite3.IntegrityError`, matching the fact that the sanctioned
        write path (`rtb.campaign.sensitivity_gate.
        evaluate_sensitivity_gate()`) only ever reaches this call once
        per candidate."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO sensitivity_results "
                "(candidate_id, base_params_json, grid_points_json, grid_metrics_json, "
                "robust_point_fraction, baseline_net_profit, evaluation_from_utc, "
                "evaluation_to_utc, passed, recorded_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    candidate_id,
                    base_params_json,
                    grid_points_json,
                    grid_metrics_json,
                    robust_point_fraction,
                    baseline_net_profit,
                    evaluation_from_utc,
                    evaluation_to_utc,
                    int(bool(passed)),
                    recorded_at_utc,
                ),
            )
        return self._get_by_row_id(cursor.lastrowid)

    def insert_or_get_identical(
        self,
        *,
        candidate_id: int,
        base_params_json: str,
        grid_points_json: str,
        grid_metrics_json: str,
        robust_point_fraction: float,
        baseline_net_profit: float,
        evaluation_from_utc: str,
        evaluation_to_utc: str,
        passed: bool,
        recorded_at_utc: str,
    ) -> SensitivityResultRecord:
        """Persist one canonical row, or reuse a byte-identical prior row."""
        expected = (
            candidate_id, base_params_json, grid_points_json, grid_metrics_json,
            robust_point_fraction, baseline_net_profit, evaluation_from_utc,
            evaluation_to_utc, bool(passed), recorded_at_utc,
        )

        def reuse_if_identical(existing: SensitivityResultRecord) -> SensitivityResultRecord:
            if astuple(existing)[1:] != expected:
                raise ValueError(
                    f"sensitivity result for candidate {candidate_id!r} is write-once and "
                    "differs from the existing canonical row"
                )
            return existing

        existing = self.get(candidate_id)
        if existing is not None:
            return reuse_if_identical(existing)
        try:
            return self.insert(
                candidate_id=candidate_id,
                base_params_json=base_params_json,
                grid_points_json=grid_points_json,
                grid_metrics_json=grid_metrics_json,
                robust_point_fraction=robust_point_fraction,
                baseline_net_profit=baseline_net_profit,
                evaluation_from_utc=evaluation_from_utc,
                evaluation_to_utc=evaluation_to_utc,
                passed=passed,
                recorded_at_utc=recorded_at_utc,
            )
        except sqlite3.IntegrityError:
            raced = self.get(candidate_id)
            if raced is None:
                raise
            return reuse_if_identical(raced)

    def get(self, candidate_id: int) -> SensitivityResultRecord | None:
        """The persisted sensitivity result for `candidate_id` (the
        candidate's INTEGER row id), or `None` if none has been recorded
        yet."""
        row = self._conn.execute(
            f"SELECT {', '.join(_SENSITIVITY_RESULT_COLUMNS)} FROM sensitivity_results "
            "WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def _get_by_row_id(self, row_id: int) -> SensitivityResultRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_SENSITIVITY_RESULT_COLUMNS)} FROM sensitivity_results "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> SensitivityResultRecord:
        (
            id_,
            candidate_id,
            base_params_json,
            grid_points_json,
            grid_metrics_json,
            robust_point_fraction,
            baseline_net_profit,
            evaluation_from_utc,
            evaluation_to_utc,
            passed,
            recorded_at_utc,
        ) = row
        return SensitivityResultRecord(
            id=id_,
            candidate_id=candidate_id,
            base_params_json=base_params_json,
            grid_points_json=grid_points_json,
            grid_metrics_json=grid_metrics_json,
            robust_point_fraction=robust_point_fraction,
            baseline_net_profit=baseline_net_profit,
            evaluation_from_utc=evaluation_from_utc,
            evaluation_to_utc=evaluation_to_utc,
            passed=bool(passed),
            recorded_at_utc=recorded_at_utc,
        )


class ApprovedPackageRepository:
    """Repository for the write-once `approved_packages` table
    (migration 007, change `phase-6-approved-package-freezing`).
    Nesting-aware `insert()`, same shape as `WalkForwardResultRepository`/
    `SensitivityResultRepository` -- `transaction()` JOINS an
    already-open outer transaction (the freeze gate's own single `with
    transaction(conn):` block) rather than opening a second one, so the
    `approved_packages` insert and the candidate-state UPDATE that
    follows it land in ONE atomic unit. The freeze gate MUST insert here
    BEFORE issuing that UPDATE -- migration 007's
    `candidates_approved_for_demo_requires_package` trigger requires this
    row to already exist for the candidate at UPDATE time."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def insert(
        self,
        *,
        candidate_id: int,
        manifest_json: str,
        code_sha256: str,
        package_sha256: str,
        recorded_at_utc: str,
    ) -> ApprovedPackageRecord:
        """Insert the ONE `approved_packages` row `candidate_id` will
        ever have. `candidate_id` is `UNIQUE` at the schema layer -- a
        second insert for the same candidate raises
        `sqlite3.IntegrityError`, matching the fact that the sanctioned
        write path (`rtb.campaign.approval_gate.
        freeze_approved_package()`) only ever reaches this call once per
        candidate."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO approved_packages "
                "(candidate_id, manifest_json, code_sha256, package_sha256, "
                "recorded_at_utc) VALUES (?, ?, ?, ?, ?)",
                (candidate_id, manifest_json, code_sha256, package_sha256, recorded_at_utc),
            )
        return self._get_by_row_id(cursor.lastrowid)

    def get(self, candidate_id: int) -> ApprovedPackageRecord | None:
        """The persisted approved package for `candidate_id` (the
        candidate's INTEGER row id), or `None` if none has been recorded
        yet."""
        row = self._conn.execute(
            f"SELECT {', '.join(_APPROVED_PACKAGE_COLUMNS)} FROM approved_packages "
            "WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def exists(self, approved_package_id: int) -> bool:
        """Whether an `approved_packages` row with this OWN `id` exists
        -- distinct from `get()`, which is keyed by `candidate_id`
        instead. Minimal read-only existence check (bugfix,
        `jd-fix-round-1` FIX-5, change `phase-8a-web-api`): lets
        `GET /approved-packages/{id}/audits` distinguish a real package
        with zero audits (200 `[]`) from an unknown package id (404),
        matching how `GET /campaigns/{id}/candidates` already
        distinguishes the same two cases via `CampaignRepository.get()`."""
        row = self._conn.execute(
            "SELECT 1 FROM approved_packages WHERE id = ?", (approved_package_id,)
        ).fetchone()
        return row is not None

    def list_approved_packages(self) -> tuple[ApprovedPackageRecord, ...]:
        """Every persisted approved package, ordered by `id` ascending.
        SELECT-only, additive (change `phase-8a-web-api`, spec
        `storage-list-queries`, requirement "ApprovedPackageRepository.
        list_approved_packages() Enumerates All Approved Packages")."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_APPROVED_PACKAGE_COLUMNS)} FROM approved_packages ORDER BY id ASC"
        ).fetchall()
        return tuple(self._row_to_record(row) for row in rows)

    def _get_by_row_id(self, row_id: int) -> ApprovedPackageRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_APPROVED_PACKAGE_COLUMNS)} FROM approved_packages WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> ApprovedPackageRecord:
        (id_, candidate_id, manifest_json, code_sha256, package_sha256, recorded_at_utc) = row
        return ApprovedPackageRecord(
            id=id_,
            candidate_id=candidate_id,
            manifest_json=manifest_json,
            code_sha256=code_sha256,
            package_sha256=package_sha256,
            recorded_at_utc=recorded_at_utc,
        )


class OptimizationResultRepository:
    """Repository for the additive, MULTI-PASS `optimization_results`
    table (migration 010, change `phase-9b-candidate-optimization`).
    Same nesting-aware `insert()` shape as `SensitivityResultRepository`
    -- `transaction()` JOINS an already-open outer transaction (the
    optimization gate's own single `with transaction(conn):` block)
    rather than opening a second one, so the candidate-state UPDATE,
    `transition_log` append, and this insert all land in ONE atomic
    unit. UNLIKE `SensitivityResultRepository`, `insert()` may be called
    more than once for the SAME `candidate_id` -- once per
    `pass_number` -- because `OPTIMIZED -> OPTIMIZED` is a legitimate
    self-loop edge; the schema's `UNIQUE(candidate_id, pass_number)`
    constraint (plus the `optimization_results_one_per_pass` trigger)
    still refuses re-recording the SAME pass twice."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def insert(
        self,
        *,
        candidate_id: int,
        pass_number: int,
        base_params_json: str,
        grid_points_json: str,
        grid_metrics_json: str,
        scores_json: str,
        objective_name: str,
        best_index: int,
        best_params_json: str,
        best_score: float,
        evaluation_from_utc: str,
        evaluation_to_utc: str,
        passed: bool,
        recorded_at_utc: str,
    ) -> OptimizationResultRecord:
        """Insert one optimization-pass result row for `candidate_id`
        (the candidate's INTEGER row id) and `pass_number`. `(candidate_
        id, pass_number)` is `UNIQUE` at the schema layer -- a second
        insert for the SAME pass raises `sqlite3.IntegrityError`; a
        genuinely NEW `pass_number` for the same candidate is a
        legitimate additional row (multi-pass, unlike every other
        evidence repository in this module)."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO optimization_results "
                "(candidate_id, pass_number, base_params_json, grid_points_json, "
                "grid_metrics_json, scores_json, objective_name, best_index, "
                "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, "
                "passed, recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    candidate_id,
                    pass_number,
                    base_params_json,
                    grid_points_json,
                    grid_metrics_json,
                    scores_json,
                    objective_name,
                    best_index,
                    best_params_json,
                    best_score,
                    evaluation_from_utc,
                    evaluation_to_utc,
                    int(bool(passed)),
                    recorded_at_utc,
                ),
            )
        return self._get_by_row_id(cursor.lastrowid)

    def latest_passed(self, candidate_id: int) -> OptimizationResultRecord | None:
        """The `passed=1` `optimization_results` row for `candidate_id`
        with the HIGHEST `pass_number` -- the row the driver's effective-
        params resolution (`rtb.orchestrator.driver._resolve_effective_
        params()`) reads to decide whether a later pipeline step should
        use this candidate's optimized best params instead of its
        original `params_json`. Returns `None` if no passed row has ever
        been recorded for this candidate."""
        row = self._conn.execute(
            f"SELECT {', '.join(_OPTIMIZATION_RESULT_COLUMNS)} FROM optimization_results "
            "WHERE candidate_id = ? AND passed = 1 ORDER BY pass_number DESC LIMIT 1",
            (candidate_id,),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def list_for_candidate(self, candidate_id: int) -> tuple[OptimizationResultRecord, ...]:
        """Every persisted optimization-pass row for `candidate_id`,
        ordered by `pass_number` ascending."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_OPTIMIZATION_RESULT_COLUMNS)} FROM optimization_results "
            "WHERE candidate_id = ? ORDER BY pass_number ASC",
            (candidate_id,),
        ).fetchall()
        return tuple(self._row_to_record(row) for row in rows)

    def _get_by_row_id(self, row_id: int) -> OptimizationResultRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_OPTIMIZATION_RESULT_COLUMNS)} FROM optimization_results "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> OptimizationResultRecord:
        (
            id_,
            candidate_id,
            pass_number,
            base_params_json,
            grid_points_json,
            grid_metrics_json,
            scores_json,
            objective_name,
            best_index,
            best_params_json,
            best_score,
            evaluation_from_utc,
            evaluation_to_utc,
            passed,
            recorded_at_utc,
        ) = row
        return OptimizationResultRecord(
            id=id_,
            candidate_id=candidate_id,
            pass_number=pass_number,
            base_params_json=base_params_json,
            grid_points_json=grid_points_json,
            grid_metrics_json=grid_metrics_json,
            scores_json=scores_json,
            objective_name=objective_name,
            best_index=best_index,
            best_params_json=best_params_json,
            best_score=best_score,
            evaluation_from_utc=evaluation_from_utc,
            evaluation_to_utc=evaluation_to_utc,
            passed=bool(passed),
            recorded_at_utc=recorded_at_utc,
        )


@dataclass(frozen=True, slots=True)
class CandidateBacktestEvidence:
    backtest_id: int
    inputs_json: str | None
    evaluation_from_utc: str | None
    evaluation_to_utc: str | None


class CandidateBacktestRepository:
    """Which backtest was a candidate's run of a given pipeline stage.

    `backtests` carries neither a candidate nor a pipeline purpose, so
    this write-once association attributes persisted evidence to the
    exact candidate stage that produced it. Migration 025 introduced it
    for in-sample evidence; OOS ingestion also uses it as a durable
    restart marker so a completed locked look is never re-dispatched.
    Migration 027 added canonical inputs and evaluation bounds so each
    `sensitivity:{index}` row identifies the exact execution and can be
    revalidated or reused independently after a partial-grid failure.

    WRITE-ONCE per `(candidate, stage)`, enforced by triggers rather than
    by this class: the pipeline runs each stage exactly once, and a
    second row would mean two different backtests both claiming to be the
    same measurement.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(
        self,
        *,
        candidate_id: int,
        stage: str,
        backtest_id: int,
        recorded_at_utc: str,
        inputs_json: str | None = None,
        evaluation_from_utc: str | None = None,
        evaluation_to_utc: str | None = None,
    ) -> None:
        self._conn.execute(
            "INSERT INTO candidate_backtests "
            "(candidate_id, stage, backtest_id, recorded_at_utc, inputs_json, "
            "evaluation_from_utc, evaluation_to_utc) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                candidate_id,
                stage,
                backtest_id,
                recorded_at_utc,
                inputs_json,
                evaluation_from_utc,
                evaluation_to_utc,
            ),
        )

    def get(self, candidate_id: int, stage: str) -> int | None:
        """The backtest id for one stage, or `None` if never recorded.

        `None` is ordinary rather than an error: every candidate approved
        before migration 025 has no rows here at all, and a reader must
        degrade rather than refuse -- which is what the approved-for-demo
        page does when it cannot draw the in-sample half of its curve.
        """
        row = self._conn.execute(
            "SELECT backtest_id FROM candidate_backtests WHERE candidate_id = ? AND stage = ?",
            (candidate_id, stage),
        ).fetchone()
        return int(row[0]) if row is not None else None

    def get_evidence(self, candidate_id: int, stage: str) -> CandidateBacktestEvidence | None:
        row = self._conn.execute(
            "SELECT backtest_id, inputs_json, evaluation_from_utc, evaluation_to_utc "
            "FROM candidate_backtests WHERE candidate_id = ? AND stage = ?",
            (candidate_id, stage),
        ).fetchone()
        return CandidateBacktestEvidence(*row) if row is not None else None


class CampaignRobustnessConfigRepository:
    """Repository for the additive, write-once `campaign_robustness_
    configs` table (migration 013, Judgment Day round-1 "Residual A"
    closure -- see `CampaignRobustnessConfigRecord`'s own docstring).

    SCOPE OF "MANY CANDIDATES" -- read this before designing a campaign
    (change `campaign-config-bound-at-creation`; previously a silent
    assumption stated nowhere). The `sensitivity` and `optimization`
    sections of this row are keyed by PARAMETER NAME
    (`SensitivityConfig.perturbations[].name`,
    `OptimizationConfig.axes[].name`), and the row is write-once for the
    whole campaign. So a campaign is bound not merely to one config but,
    in practice, to one parameter FAMILY: a campaign whose axes are
    `fast_period`/`slow_period` can drive any number of dual-MA
    candidates, and can NEVER also hold an RSI candidate whose parameters
    are `rsi_period`/`rsi_threshold` -- the second family's drive would
    have to supply a different `optimization`/`sensitivity` section,
    which this row refuses. "The same campaign drives many candidates" is
    therefore true WITHIN one parameter family and false across families.
    Mixing families means a second campaign; that is a modelling
    consequence of the write-once binding, not a bug in it.

    `put_once()` is the sole sanctioned writer, and is deliberately
    idempotent-by-verification rather than a plain `insert()`: the SAME
    campaign drives MANY candidates (in the family-scoped sense above)
    through `rtb.orchestrator.driver.
    run_candidate_pipeline()`, and every one of those calls persists this
    row at pipeline start (before the dispatch loop) -- the FIRST call
    for a campaign inserts the row; every LATER call for the SAME
    campaign must be a pure no-op VERIFICATION that its own canonical
    config JSON still matches what is already persisted, never a second
    INSERT (blocked at the schema layer by `UNIQUE(campaign_id)` and the
    `campaign_robustness_configs_one_per_campaign` trigger) and never a
    silent overwrite (blocked by the `campaign_robustness_configs_no_
    update` trigger). A caller whose own four canonical JSON strings
    disagree with the persisted row on ANY of them raises `rtb.campaign.
    errors.RobustnessConfigMismatchError` -- this can only happen if the
    SAME campaign is driven with a genuinely DIFFERENT `PipelineConfigs`
    across calls, which this repository refuses rather than silently
    letting a later, different config win.

    WHERE THE ROW COMES FROM (change
    `campaign-config-bound-at-creation`). There are now TWO writers, and
    which one runs decides only WHEN the binding happens:

      1. `CampaignRepository.create(robustness_config=...)` -- the
         campaign DECLARES its canonical config up front, and the row is
         inserted in the SAME transaction as the `campaigns` row. This is
         the production path (`POST /campaigns`, `rtb.api.routes.
         campaigns`), where the config is REQUIRED. A later drive's
         `put_once()` then finds the row already present and is the pure
         verify-only no-op described above -- never a second INSERT.
      2. `put_once()` itself, from the first `run_candidate_pipeline()`
         drive, for a campaign created WITHOUT a declared config. This is
         the pre-existing behaviour, kept unchanged for back-compat: every
         campaign already in a database, and every caller that omits
         `robustness_config`, is on this path.

    The historical residual this closes was that path 2 was the ONLY
    path: a virgin campaign's very first drive self-certified its own
    config -- whatever it happened to pass in became canonical purely
    because it arrived first, an invisible side effect nobody declared
    and nobody was told about. Path 1 makes that binding an explicit,
    intentional declaration at the campaign's natural declaration point.

    What path 1 does NOT do, said plainly because it is the obvious wrong
    inference: it does not make a badly-chosen config CORRECTABLE. The
    row is write-once either way. A campaign whose optimization grid
    turns out to sit in a losing neighbourhood still cannot be repaired
    in place -- the recovery is a new campaign. That is deliberate: a
    mid-campaign threshold swap is precisely the integrity failure the
    write-once rule exists to prevent. What changes is that the operator
    now chooses the config knowingly, up front, instead of discovering
    afterwards that a pin happened.

    Residual that REMAINS: path 2 still self-certifies. Nothing forces a
    caller of `CampaignRepository.create()` to supply a config -- the
    parameter is optional, because making it mandatory would break every
    existing caller and every campaign already persisted. The production
    HTTP path requires it; direct in-process callers and out-of-band SQL
    do not.

    `optimization_json` is persisted for forward use, but no gate binds
    against it yet: the three ROBUSTNESS gates this migration's config
    binding actually closes (`montecarlo_gate`, `walk_forward_gate`,
    `sensitivity_gate`) are the ones that read and verify their own
    `*_json` column against this row -- the optimization gate
    (`rtb.campaign.optimization_gate`) does not, and binding it is out of
    Phase-5 scope (see migration 013's own comment for the schema-side
    note)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def put_once(
        self,
        campaign_id: int,
        *,
        walk_forward_json: str,
        sensitivity_json: str,
        monte_carlo_json: str,
        optimization_json: str,
        recorded_at_utc: str,
    ) -> CampaignRobustnessConfigRecord:
        """Insert the canonical robustness config row for `campaign_id`
        (the campaign's INTEGER row id) if none exists yet; otherwise
        read the EXISTING row and require every one of its four `*_json`
        columns to semantically match the corresponding argument here --
        equivalent finite JSON number spellings are accepted, while malformed
        JSON and every other difference refuse -- else raise
        `rtb.campaign.errors.RobustnessConfigMismatchError`
        (imported locally, not at module level: `rtb.campaign` imports
        this module's own `Campaign`/`Candidate`/repository classes at
        package-import time, so a module-level `from rtb.campaign.errors
        import ...` here would be a genuine circular import the first
        time anything imports `rtb.storage.campaigns` before `rtb.
        campaign`; `rtb.campaign.errors` itself has no `rtb.storage`
        dependency, so this import only needs to be deferred until this
        method is actually CALLED, by which point every module involved
        is already fully imported). Always returns the (first-inserted
        or already-persisted) record on success -- never partially
        written.

        TOCTOU-safe (fix, mirrors `CandidateRepository.create()`'s and
        `OOSResultRepository._record()`'s own read-then-insert race
        handling): the initial `self.get(campaign_id) is None` check and
        the INSERT below are two separate statements, so a concurrent
        FIRST writer for the SAME `campaign_id` can win the schema-layer
        `UNIQUE(campaign_id)`/`campaign_robustness_configs_one_per_
        campaign` race in between them. That INSERT's `sqlite3.
        IntegrityError` is caught here and never leaked raw: this
        re-reads the now-persisted row and runs the SAME field-by-field
        verify-equal comparison the already-existing-row branch below
        uses -- an honest concurrent writer that persisted an identical
        config is a silent no-op (returns the persisted record), and a
        genuinely different concurrent config still raises the typed
        `RobustnessConfigMismatchError`, exactly as it would have if
        `self.get()` had observed the row before the INSERT was ever
        attempted."""
        existing = self.get(campaign_id)
        if existing is None:
            try:
                with transaction(self._conn):
                    cursor = self._conn.execute(
                        "INSERT INTO campaign_robustness_configs "
                        "(campaign_id, walk_forward_json, sensitivity_json, monte_carlo_json, "
                        "optimization_json, recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            campaign_id,
                            walk_forward_json,
                            sensitivity_json,
                            monte_carlo_json,
                            optimization_json,
                            recorded_at_utc,
                        ),
                    )
                return self._get_by_row_id(cursor.lastrowid)
            except sqlite3.IntegrityError:
                existing = self.get(campaign_id)
                if existing is None:
                    # Not the UNIQUE/one_per_campaign race this branch
                    # exists to absorb -- some other constraint violation
                    # entirely; re-raise unchanged rather than swallowing it.
                    raise

        from rtb.campaign.errors import RobustnessConfigMismatchError

        mismatches = self._mismatched_fields(
            existing,
            walk_forward_json=walk_forward_json,
            sensitivity_json=sensitivity_json,
            monte_carlo_json=monte_carlo_json,
            optimization_json=optimization_json,
        )
        if mismatches:
            raise RobustnessConfigMismatchError(
                f"campaign row id {campaign_id!r} already has a persisted canonical "
                f"robustness config that disagrees with the newly-supplied one on "
                f"{mismatches!r} -- refusing to silently accept a different config for "
                "an already-bound campaign"
            )
        return existing

    @staticmethod
    def _mismatched_fields(
        existing: CampaignRobustnessConfigRecord,
        *,
        walk_forward_json: str,
        sensitivity_json: str,
        monte_carlo_json: str,
        optimization_json: str,
    ) -> list[str]:
        """Return fields whose supplied JSON differs from the persisted value.

        Equivalent finite numeric spellings agree, while malformed JSON and
        every other difference refuse.
        """
        return [
            field
            for field, supplied in (
                ("walk_forward_json", walk_forward_json),
                ("sensitivity_json", sensitivity_json),
                ("monte_carlo_json", monte_carlo_json),
                ("optimization_json", optimization_json),
            )
            if not canonical_json_matches(getattr(existing, field), supplied)
        ]

    def get(self, campaign_id: int) -> CampaignRobustnessConfigRecord | None:
        """The persisted canonical robustness config for `campaign_id`
        (the campaign's INTEGER row id), or `None` if none has been
        recorded yet."""
        row = self._conn.execute(
            f"SELECT {', '.join(_CAMPAIGN_ROBUSTNESS_CONFIG_COLUMNS)} "
            "FROM campaign_robustness_configs WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def _get_by_row_id(self, row_id: int) -> CampaignRobustnessConfigRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_CAMPAIGN_ROBUSTNESS_CONFIG_COLUMNS)} "
            "FROM campaign_robustness_configs WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> CampaignRobustnessConfigRecord:
        (
            id_,
            campaign_id,
            walk_forward_json,
            sensitivity_json,
            monte_carlo_json,
            optimization_json,
            recorded_at_utc,
            real_tick_admission_policy,
        ) = row
        return CampaignRobustnessConfigRecord(
            id=id_,
            campaign_id=campaign_id,
            walk_forward_json=walk_forward_json,
            sensitivity_json=sensitivity_json,
            monte_carlo_json=monte_carlo_json,
            optimization_json=optimization_json,
            recorded_at_utc=recorded_at_utc,
            real_tick_admission_policy=real_tick_admission_policy,
        )


class CampaignTrueWalkForwardConfigRepository:
    """Write-once canonical true walk-forward configuration per campaign."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def put_once(
        self, campaign_id: int, *, config_json: str, recorded_at_utc: str
    ) -> CampaignTrueWalkForwardConfigRecord:
        existing = self.get(campaign_id)
        if existing is not None:
            if not canonical_json_matches(existing.config_json, config_json):
                raise ValueError("campaign true walk-forward configuration differs")
            return existing
        try:
            with transaction(self._conn):
                self._conn.execute(
                    "INSERT INTO campaign_true_walk_forward_configs "
                    "(campaign_id,config_json,recorded_at_utc) VALUES (?,?,?)",
                    (campaign_id, config_json, recorded_at_utc),
                )
        except sqlite3.IntegrityError:
            existing = self.get(campaign_id)
            if existing is None or not canonical_json_matches(existing.config_json, config_json):
                raise
            return existing
        return self.get_required(campaign_id)

    def get(self, campaign_id: int) -> CampaignTrueWalkForwardConfigRecord | None:
        row = self._conn.execute(
            "SELECT campaign_id,config_json,recorded_at_utc "
            "FROM campaign_true_walk_forward_configs WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        return CampaignTrueWalkForwardConfigRecord(*row) if row is not None else None

    def get_required(self, campaign_id: int) -> CampaignTrueWalkForwardConfigRecord:
        record = self.get(campaign_id)
        if record is None:
            raise KeyError(campaign_id)
        return record


class ExecutionProfileRepository:
    """Write-once canonical tester profiles and per-campaign bindings."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def _has_persisted_field_authority(self, record: ExecutionProfileRecord) -> bool:
        try:
            payload = json.loads(record.profile_json)
            expected = sorted(
                (
                    name,
                    json.dumps(field["value"], separators=(",", ":")),
                    field["source_kind"],
                    field["source_identity"],
                    field["captured_at"],
                    field["verification"],
                )
                for name, field in payload.items()
            )
        except (KeyError, TypeError, json.JSONDecodeError):
            return False
        actual = self._conn.execute(
            "SELECT field_name,value_json,source_kind,source_identity,captured_at_utc,"
            "verification FROM execution_profile_fields WHERE profile_id=? "
            "ORDER BY field_name",
            (record.id,),
        ).fetchall()
        return actual == expected

    def put_once(
        self,
        *,
        profile: CampaignExecutionProfileInput,
        recorded_at_utc: str,
    ) -> ExecutionProfileRecord:
        with transaction(self._conn):
            return self._put_once(profile=profile, recorded_at_utc=recorded_at_utc)

    def _put_once(
        self,
        *,
        profile: CampaignExecutionProfileInput,
        recorded_at_utc: str,
    ) -> ExecutionProfileRecord:
        existing = self.get_by_hash(profile.profile_sha256)
        if existing is not None:
            self._require_same_profile(existing, profile)
            return existing
        try:
            cursor = self._conn.execute(
                "INSERT INTO tester_execution_profiles "
                "(schema_version, model, profile_json, profile_sha256, recorded_at_utc) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    profile.schema_version,
                    profile.model,
                    profile.profile_json,
                    profile.profile_sha256,
                    recorded_at_utc,
                ),
            )
        except sqlite3.IntegrityError:
            # Absorb only the identical concurrent identity race. Any other
            # constraint violation remains a raw structural refusal.
            existing = self.get_by_hash(profile.profile_sha256)
            if existing is None:
                raise
            self._require_same_profile(existing, profile)
            return existing
        return self._get_profile_by_id(cursor.lastrowid)

    def bind_once(
        self,
        campaign_id: int,
        *,
        profile: CampaignExecutionProfileInput,
        recorded_at_utc: str,
    ) -> CampaignExecutionProfileProjection:
        with transaction(self._conn):
            return self._bind_once(campaign_id, profile=profile, recorded_at_utc=recorded_at_utc)

    def _bind_once(
        self,
        campaign_id: int,
        *,
        profile: CampaignExecutionProfileInput,
        recorded_at_utc: str,
    ) -> CampaignExecutionProfileProjection:
        existing = self.project_for_campaign(campaign_id)
        if existing.profile_id is not None:
            if existing.profile_sha256 != profile.profile_sha256:
                raise ValueError(
                    f"campaign row id {campaign_id!r} is already bound to a different "
                    "tester execution profile"
                )
            persisted = self._get_profile_by_id(existing.profile_id)
            self._require_same_profile(persisted, profile)
            return existing

        persisted = self._put_once(profile=profile, recorded_at_utc=recorded_at_utc)
        try:
            self._conn.execute(
                "INSERT INTO campaign_execution_profiles "
                "(campaign_id, profile_id, recorded_at_utc) VALUES (?, ?, ?)",
                (campaign_id, persisted.id, recorded_at_utc),
            )
        except sqlite3.IntegrityError:
            raced = self.project_for_campaign(campaign_id)
            if raced.profile_id is None:
                raise
            if raced.profile_sha256 != profile.profile_sha256:
                raise ValueError(
                    f"campaign row id {campaign_id!r} is already bound to a different "
                    "tester execution profile"
                ) from None
        return self.project_for_campaign(campaign_id)

    def get_by_hash(self, profile_sha256: str) -> ExecutionProfileRecord | None:
        row = self._conn.execute(
            f"SELECT {', '.join(_EXECUTION_PROFILE_COLUMNS)} "
            "FROM tester_execution_profiles WHERE profile_sha256 = ?",
            (profile_sha256,),
        ).fetchone()
        if row is None:
            return None
        record = ExecutionProfileRecord(*row)
        return record if _valid_v2_profile_record(record) else None

    def get_selectable(
        self,
        profile_id: int,
        *,
        symbol: str | None = None,
        period: str | None = None,
        windows: tuple[tuple[str, str], ...] | None = None,
    ) -> ExecutionProfileRecord:
        """Return one current READY profile or fail before campaign creation.

        Stored schema-v1 rows remain readable history, but never carry authority for
        a new campaign.  A schema-v2 row also loses future authority as soon as it is
        named as the old side of an immutable supersession; existing campaign
        bindings continue to project their original profile unchanged.
        """
        try:
            record = self._get_profile_by_id(profile_id)
        except KeyError as exc:
            raise ExecutionProfileSelectionError(
                f"stored profile {profile_id!r} does not exist"
            ) from exc
        except ValueError as exc:
            raise ExecutionProfileSelectionError(
                f"stored profile {profile_id!r} has invalid authority"
            ) from exc
        valid = profile_is_professionally_eligible(
            schema_version=record.schema_version,
            model=record.model,
            profile_json=record.profile_json,
            profile_sha256=record.profile_sha256,
        ) and self._has_persisted_field_authority(record)
        if not valid:
            raise ExecutionProfileSelectionError(
                f"tester execution profile row {profile_id!r} is not a stored READY "
                "schema-v2 Model-4 provenance-valid profile"
            )
        try:
            require_professionally_eligible(
                schema_version=record.schema_version,
                model=record.model,
                profile_json=record.profile_json,
                profile_sha256=record.profile_sha256,
                symbol=symbol,
                period=period,
                windows=windows,
            )
        except (EvaluationDatasetError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ExecutionProfileSelectionError(str(exc)) from exc
        replacements = self._superseding_profile_ids(profile_id)
        if replacements:
            raise ExecutionProfileSelectionError(
                f"tester execution profile row {profile_id!r} was superseded by "
                f"profile(s) {replacements!r}"
            )
        return record

    def list_stored(self) -> tuple[StoredExecutionProfileProjection, ...]:
        rows = self._conn.execute(
            f"SELECT {', '.join(_EXECUTION_PROFILE_COLUMNS)} "
            "FROM tester_execution_profiles ORDER BY id DESC"
        ).fetchall()
        supersessions: dict[int, list[int]] = {}
        for old_profile_id, new_profile_id in self._conn.execute(
            "SELECT old_profile_id, new_profile_id FROM execution_profile_supersessions "
            "ORDER BY old_profile_id, new_profile_id"
        ).fetchall():
            supersessions.setdefault(old_profile_id, []).append(new_profile_id)
        projections = []
        for row in rows:
            record = ExecutionProfileRecord(*row)
            replacements = tuple(supersessions.get(record.id, []))
            valid = (
                profile_is_professionally_eligible(
                    schema_version=record.schema_version,
                    model=record.model,
                    profile_json=record.profile_json,
                    profile_sha256=record.profile_sha256,
                )
                and self._has_persisted_field_authority(record)
                and not replacements
            )
            if replacements:
                replacement_text = ", ".join(str(item) for item in replacements)
                blockers = (
                    f"Profile was superseded by profile {replacement_text}; select the "
                    "corrected profile for new campaigns.",
                )
            elif valid:
                blockers = ()
            else:
                blockers = (
                    "Profile is legacy or malformed; run doctor to capture a complete "
                    "Model-4 profile.",
                )
            try:
                decoded = json.loads(record.profile_json)
                fields = decoded if isinstance(decoded, dict) else {}
            except (TypeError, json.JSONDecodeError):
                fields = {}
            projections.append(
                StoredExecutionProfileProjection(
                record=record,
                fields=fields,
                readiness="READY" if valid else "INCONCLUSIVE",
                blockers=blockers,
                )
            )
        return tuple(projections)

    def _superseding_profile_ids(self, profile_id: int) -> tuple[int, ...]:
        rows = self._conn.execute(
            "SELECT new_profile_id FROM execution_profile_supersessions "
            "WHERE old_profile_id = ? ORDER BY new_profile_id",
            (profile_id,),
        ).fetchall()
        return tuple(row[0] for row in rows)

    def project_for_campaign(self, campaign_id: int) -> CampaignExecutionProfileProjection:
        row = self._conn.execute(
            "SELECT p.id, p.profile_sha256, p.model, p.schema_version, "
            "p.profile_json, p.recorded_at_utc "
            "FROM campaign_execution_profiles AS binding "
            "JOIN tester_execution_profiles AS p ON p.id = binding.profile_id "
            "WHERE binding.campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        if row is None:
            return CampaignExecutionProfileProjection(
                campaign_id=campaign_id,
                profile_id=None,
                profile_sha256=None,
                model=None,
                provenance_status="LEGACY",
                decisive_status="INCONCLUSIVE",
            )
        profile_id, profile_sha256, model, schema_version, profile_json, recorded_at_utc = row
        record = ExecutionProfileRecord(
            profile_id,
            schema_version,
            model,
            profile_json,
            profile_sha256,
            recorded_at_utc,
        )
        current = profile_is_professionally_eligible(
            schema_version=record.schema_version,
            model=record.model,
            profile_json=record.profile_json,
            profile_sha256=record.profile_sha256,
        ) and self._has_persisted_field_authority(record)
        return CampaignExecutionProfileProjection(
            campaign_id=campaign_id,
            profile_id=profile_id,
            profile_sha256=profile_sha256,
            model=model,
            provenance_status="CURRENT" if current else "LEGACY",
            decisive_status="PROFILE_ELIGIBLE" if current and model == 4 else "INCONCLUSIVE",
        )

    def runtime_projection(self, profile_id: int) -> ExecutionProfileProjection:
        from rtb.tester.profile import TesterExecutionProfile

        record = self._get_profile_by_id(profile_id)
        if record.schema_version == 1:
            expected = hashlib.sha256(record.profile_json.encode("utf-8")).hexdigest()
            if expected != record.profile_sha256:
                raise ValueError("schema-v1 runtime profile digest does not match stored bytes")
            try:
                runtime = TesterExecutionProfile.from_json(record.profile_json)
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                raise ValueError("schema-v1 runtime profile is malformed") from exc
            if (
                runtime.canonical_json() != record.profile_json
                or runtime.schema_version != record.schema_version
                or runtime.model != record.model
            ):
                raise ValueError("schema-v1 runtime profile identity drift")
        elif record.schema_version == 2:
            payload = json.loads(record.profile_json)
            values = {name: field["value"] for name, field in payload.items()}
            values["schema_version"] = 1
            canonical = json.dumps(
                values, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
            )
            runtime = TesterExecutionProfile.from_json(canonical)
        else:
            raise ValueError("unsupported execution profile schema_version")
        return ExecutionProfileProjection(
            runtime, record.profile_sha256, runtime.canonical_sha256()
        )

    def _get_profile_by_id(self, profile_id: int) -> ExecutionProfileRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_EXECUTION_PROFILE_COLUMNS)} "
            "FROM tester_execution_profiles WHERE id = ?",
            (profile_id,),
        ).fetchone()
        if row is None:
            raise KeyError(profile_id)
        record = ExecutionProfileRecord(*row)
        if not _valid_v2_profile_record(record):
            raise ValueError(
                f"tester execution profile row {profile_id!r} has invalid v2 authority"
            )
        return record

    @staticmethod
    def _require_same_profile(
        existing: ExecutionProfileRecord, supplied: CampaignExecutionProfileInput
    ) -> None:
        mismatches = [
            name
            for name in ("schema_version", "model", "profile_json", "profile_sha256")
            if getattr(existing, name) != getattr(supplied, name)
        ]
        if mismatches:
            raise ValueError(
                "canonical tester execution profile identity collision/drift on "
                f"fields {mismatches!r}"
            )


class CandidateCausalAuthorityRepository:
    _COLUMNS = (
        "campaign_id,candidate_id,candidate_key,design_sha256,code_sha256,"
                "campaign_profile_sha256,runtime_profile_sha256,server_timezone,"
        "manifest_json,recorded_at_utc,authority_sha256"
    )

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def put_once(self, value: CandidateCausalAuthority) -> CandidateCausalAuthority:
        existing = self.get(value.candidate_id)
        if existing is not None:
            if existing != value:
                raise ValueError("candidate causal authority already exists with different bytes")
            return existing
        owner = self._conn.execute(
            "SELECT campaign_id,candidate_id FROM candidates WHERE id=?", (value.candidate_id,)
        ).fetchone()
        if owner != (value.campaign_id, value.candidate_key):
            raise ValueError("causal authority candidate/campaign identity mismatch")
        self._conn.execute(
            "INSERT INTO candidate_causal_authorities VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                value.candidate_id,
                value.campaign_id,
                value.candidate_key,
                value.design_sha256,
                value.code_sha256,
                value.campaign_profile_sha256,
                value.runtime_profile_sha256,
                value.server_timezone,
                json.dumps(value.manifest, separators=(",", ":")),
                value.authority_sha256,
                value.recorded_at_utc,
            ),
        )
        return self.require(value.candidate_id)

    def get(self, candidate_id: int) -> CandidateCausalAuthority | None:
        row = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM candidate_causal_authorities WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        if row is None:
            return None
        *fields, digest = row
        fields[8] = tuple(tuple(item) for item in json.loads(fields[8]))
        value = CandidateCausalAuthority(*fields)
        if value.authority_sha256 != digest:
            raise ValueError("stored causal authority digest mismatch")
        return value

    def require(self, candidate_id: int) -> CandidateCausalAuthority:
        value = self.get(candidate_id)
        if value is None:
            raise ValueError("candidate causal authority is unavailable")
        return value


class CampaignTickDatasetRepository:
    """Repository for the additive, write-once `campaign_tick_datasets`
    table (migration 020, SDD change `campaign-tick-data-pinning`) --
    structural twin of `CampaignRobustnessConfigRepository` above,
    keyed on `(campaign_id, symbol)` instead of `campaign_id` alone
    (design.md section 3.1: `artifacts.symbol` is a per-CANDIDATE value,
    and nothing else in this schema asserts a campaign is
    single-symbol).

    The `symbol` column holds the CASEFOLDED symbol -- both `get()` and
    `put_once()` casefold their own `symbol` argument structurally
    (Judgment Day round 2 FIX D), rather than merely trusting that every
    caller already passes `rtb.tester.tickdata.TickDatasetSnapshot.
    symbol`'s pre-casefolded value -- so the `UNIQUE(campaign_id,
    symbol)` guard (and the `campaign_tick_datasets_one_per_campaign_
    symbol` trigger) is genuinely one row per dataset: this column uses
    SQLite's default BINARY collation, so `'EURUSD'` and `'eurusd'`
    would otherwise be treated as two distinct keys for what the
    matching-file matcher already treats as the identical dataset. No
    DDL change and no `COLLATE NOCASE` -- migration 020 is unchanged;
    the identity is enforced in this repository layer instead.

    `put_once()` is the sole sanctioned writer, deliberately
    idempotent-by-verification rather than a plain `insert()`, for the
    identical reason `CampaignRobustnessConfigRepository.put_once()` is:
    `rtb.orchestrator.driver.run_candidate_pipeline()`'s required
    `tick_pin_terminal_dir` seam persists this row once per drive,
    immediately after the existing robustness-config binding -- the
    FIRST drive for a `(campaign_id, symbol)` pair inserts the row;
    every LATER drive for the SAME pair must be a pure no-op
    VERIFICATION that its own freshly re-read/re-hashed snapshot still
    matches what is already persisted, never a second INSERT (blocked at
    the schema layer by `UNIQUE(campaign_id, symbol)` and the
    `campaign_tick_datasets_one_per_campaign_symbol` trigger) and never
    a silent overwrite (blocked by the `campaign_tick_datasets_no_
    update` trigger). A caller whose own `snapshot_json`/
    `snapshot_sha256` disagree with the persisted row on either field
    raises `rtb.campaign.errors.TickDatasetMismatchError` -- this can
    only happen if the SAME `(campaign_id, symbol)` pair is driven
    against a genuinely DIFFERENT tick dataset across drives (the
    terminal's own price caches moved between the first pin and a later
    one), which this repository refuses rather than silently letting a
    later, different dataset win.

    Residual (documented, not closed by this repository -- identical in
    shape to `CampaignRobustnessConfigRepository`'s own documented
    residual): the canonical dataset is DEFINED by whichever `put_once()`
    call reaches this row FIRST -- in practice, the campaign's first
    drive's declared `tick_pin_terminal_dir`. There is no
    campaign-creation-time declared terminal-data-directory source
    (`CampaignRepository.create()` persists no such thing today), so a
    virgin `(campaign_id, symbol)` pair's very first pinned drive
    self-certifies its own dataset: whatever it happens to observe
    becomes canonical, purely because it arrived first."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def put_once(
        self,
        campaign_id: int,
        *,
        symbol: str,
        snapshot_json: str,
        snapshot_sha256: str,
        recorded_at_utc: str,
    ) -> CampaignTickDatasetRecord:
        """Insert the canonical tick-dataset pin row for
        `(campaign_id, symbol)` (`campaign_id` is the campaign's INTEGER
        row id) if none exists yet; otherwise read the EXISTING row and
        require both `snapshot_json` and `snapshot_sha256` to exactly
        equal the corresponding argument here -- else raise
        `rtb.campaign.errors.TickDatasetMismatchError` (imported
        locally, not at module level: `rtb.campaign` imports this
        module's own `Campaign`/`Candidate`/repository classes at
        package-import time, so a module-level `from rtb.campaign.errors
        import ...` here would be a genuine circular import the first
        time anything imports `rtb.storage.campaigns` before `rtb.
        campaign`; `rtb.campaign.errors` itself has no `rtb.storage`
        dependency, so this import only needs to be deferred until this
        method is actually CALLED, by which point every module involved
        is already fully imported). Always returns the (first-inserted
        or already-persisted) record on success -- never partially
        written.

        TOCTOU-safe (mirrors `CampaignRobustnessConfigRepository.
        put_once()`'s own read-then-insert race handling): the initial
        `self.get(campaign_id, symbol) is None` check and the INSERT
        below are two separate statements, so a concurrent FIRST writer
        for the SAME `(campaign_id, symbol)` pair can win the
        schema-layer `UNIQUE(campaign_id, symbol)`/`campaign_tick_
        datasets_one_per_campaign_symbol` race in between them. That
        INSERT's `sqlite3.IntegrityError` is caught here and never
        leaked raw: this re-reads the now-persisted row and runs the
        SAME field-by-field verify-equal comparison the
        already-existing-row branch below uses -- an honest concurrent
        writer that persisted an identical dataset is a silent no-op
        (returns the persisted record), and a genuinely different
        concurrent dataset still raises the typed
        `TickDatasetMismatchError`, exactly as it would have if
        `self.get()` had observed the row before the INSERT was ever
        attempted.

        `symbol` is casefolded HERE, structurally, not merely trusted
        from the caller (Judgment Day round 2 FIX D): the pin's identity
        is DEFINED casefolded, because `rtb.tester.tickdata`'s file
        matcher is already case-insensitive, so a `'EURUSD'` and an
        `'eurusd'` pin for the same campaign must collide at this
        layer's `UNIQUE(campaign_id, symbol)` guard rather than silently
        coexisting as two rows. `rtb.orchestrator.driver` already passes
        the pre-casefolded `snapshot.symbol` -- casefolding it again here
        is idempotent -- but this method no longer merely trusts that one
        correct caller: a future caller passing original-case input
        reproduces the SAME casefolded identity instead of silently
        recreating the original dual-row defect."""
        symbol = symbol.casefold()
        existing = self.get(campaign_id, symbol)
        if existing is None:
            try:
                with transaction(self._conn):
                    cursor = self._conn.execute(
                        "INSERT INTO campaign_tick_datasets "
                        "(campaign_id, symbol, snapshot_json, snapshot_sha256, "
                        "recorded_at_utc) VALUES (?, ?, ?, ?, ?)",
                        (campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc),
                    )
                return self._get_by_row_id(cursor.lastrowid)
            except sqlite3.IntegrityError:
                existing = self.get(campaign_id, symbol)
                if existing is None:
                    # Not the UNIQUE/one_per_campaign_symbol race this branch
                    # exists to absorb -- some other constraint violation
                    # entirely; re-raise unchanged rather than swallowing it.
                    raise

        from rtb.campaign.errors import TickDatasetMismatchError

        mismatches = self._mismatched_fields(
            existing,
            snapshot_json=snapshot_json,
            snapshot_sha256=snapshot_sha256,
        )
        if mismatches:
            raise TickDatasetMismatchError(
                f"campaign row id {campaign_id!r} symbol {symbol!r} already has a "
                f"persisted canonical tick-dataset pin that disagrees with the "
                f"newly-observed one on {mismatches!r} -- refusing to silently accept "
                "a different tick dataset for an already-pinned campaign/symbol pair"
            )
        return existing

    @staticmethod
    def _mismatched_fields(
        existing: CampaignTickDatasetRecord,
        *,
        snapshot_json: str,
        snapshot_sha256: str,
    ) -> list[str]:
        """The verify-equal comparison `put_once()` shares between its
        already-existing-row branch and its `sqlite3.IntegrityError`
        race-recovery branch (mirrors `CampaignRobustnessConfigRepository.
        _mismatched_fields()`): every field name (in declared order)
        whose supplied value disagrees with `existing`'s own persisted
        value -- empty if every field agrees."""
        return [
            field
            for field, supplied in (
                ("snapshot_json", snapshot_json),
                ("snapshot_sha256", snapshot_sha256),
            )
            if getattr(existing, field) != supplied
        ]

    def get(self, campaign_id: int, symbol: str) -> CampaignTickDatasetRecord | None:
        """The persisted tick-dataset pin for `(campaign_id, symbol)`
        (`campaign_id` is the campaign's INTEGER row id), or `None` if
        none has been recorded yet.

        `symbol` is casefolded HERE, structurally (Judgment Day round 2
        FIX D): the pin's identity is DEFINED casefolded, because
        `rtb.tester.tickdata`'s file matcher is already
        case-insensitive, so this method's own contract must match
        `put_once()`'s write path regardless of the case a caller
        happens to query with -- a future `get(campaign_id, "EURUSD")`
        must find a row `put_once()` persisted as `"eurusd"`, not
        silently report "not yet pinned"."""
        symbol = symbol.casefold()
        row = self._conn.execute(
            f"SELECT {', '.join(_CAMPAIGN_TICK_DATASET_COLUMNS)} "
            "FROM campaign_tick_datasets WHERE campaign_id = ? AND symbol = ?",
            (campaign_id, symbol),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def _get_by_row_id(self, row_id: int) -> CampaignTickDatasetRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_CAMPAIGN_TICK_DATASET_COLUMNS)} "
            "FROM campaign_tick_datasets WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> CampaignTickDatasetRecord:
        (
            id_,
            campaign_id,
            symbol,
            snapshot_json,
            snapshot_sha256,
            recorded_at_utc,
        ) = row
        return CampaignTickDatasetRecord(
            id=id_,
            campaign_id=campaign_id,
            symbol=symbol,
            snapshot_json=snapshot_json,
            snapshot_sha256=snapshot_sha256,
            recorded_at_utc=recorded_at_utc,
        )
