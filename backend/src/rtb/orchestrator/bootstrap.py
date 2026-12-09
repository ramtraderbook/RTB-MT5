"""Composition-root helpers for `python -m rtb.orchestrator` (change
`system-a-driver-cli`), mirroring `rtb/mcp/__main__.py`'s own
composition-root discipline: pure, fake-testable functions the CLI
entrypoint (`__main__.py`, PR2 of this change) wires together, never the
other way around. This module never touches stdin/stdout/argparse and
never calls `sys.exit()` -- every refusal here is a typed exception,
converted to an operator-facing `SystemExit` only at the CLI boundary
that will exist once `__main__.py` is built.

**PR1a (config loader, design D5/D6)**: `load_pipeline_configs()` turns
an already-JSON-decoded `dict` into a `rtb.orchestrator.models.
PipelineConfigs`; `load_pipeline_config_file()` is the single JSON file
boundary shared by the production launcher and read-only diagnostics; and
`OOS_CRITERION_REGISTRY` resolves the
`oos_criterion` name field to a real callable via a CLOSED name
registry -- never a dotted import path (design D5's own rejected
alternative: an arbitrary-code-execution channel this launcher refuses
to open).

**PR1b (this slice) adds three more pure/read-only halves, still
inert**: identity resolution (`resolve_strategy_identity()`, D3/D4),
artifacts/usage composition (`compose_candidate_artifacts()`/
`compose_campaign_usage()`, design's Data Flow section), and the
outcome->JSON/exit-code mapping (`outcome_to_document()`/
`build_result_document()`, D7/D8/D9). `resolve_strategy_identity()`'s
`magic_number` override and `compose_candidate_artifacts()`'s
`entry_state` mirror `--magic-number`/the candidate's persisted state,
both wired by `__main__.py` in PR2 -- nothing in `rtb/src/rtb` calls
into any of PR1a's or PR1b's functions yet, so this module stays INERT
until PR2 exists.

D9's `retry_hint` is BEST-EFFORT, not a diagnosis. A typed
`PipelineOutcome.terminal_retry_disposition` is authoritative when
present: the driver records whether the actual terminal failure was
`RETRYABLE` or `NONRETRYABLE`, and `outcome_to_document()` maps that
fact to its ordinary retry guidance. Legacy direct constructions leave
the field `None`; only then does the launcher retain the compatible
`attempts >= max_attempts` fallback. Neither path makes the hint
universally authoritative. The remaining limitation is deliberately
broad `BacktestError` taxonomy: `BacktestLaunchError` narrows a launch
fault but remains a `BacktestError`, so it and a genuine no-report
failure still share the driver's `RETRYABLE` classification. The
verbatim `failure` text remains available for operator diagnosis.

D10 (entry-state pre-check) is CLOSED, not a residual, in this change's
design: `__main__.py` (PR2) will import `rtb.orchestrator.driver.
_ENTRY_STATES` directly rather than restating its member list here or
anywhere in this module -- one authority, never a copy that could
silently drift from the driver's own definition. That pre-check itself
is out of `bootstrap.py`'s scope (it needs no config/identity/artifact
composition), so nothing about it lives in this module.

Governing principle (mirrors `rtb/mcp/__main__.py`'s own docstring):
WIRE WHAT EXISTS AND IS TESTED, REFUSE WHAT WAS NEVER WRITTEN.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import fields, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any

from rtb.campaign.errors import CampaignRuntimeOrderingError
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.professional_gates import OOSPromotionPolicy
from rtb.campaign.states import CandidateState
from rtb.fidelity import default_execution_fidelity, parse_execution_fidelity
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.orchestrator.errors import (
    ArtifactMissingError,
    CandidateStagingError,
    IdentityMismatchError,
    MagicNumberAllocationExhaustedError,
    OrchestratorError,
)
from rtb.orchestrator.models import (
    DEFAULT_M1_TESTER_TIMEOUT_SECONDS,
    CandidateArtifacts,
    OutcomeKind,
    PipelineConfigs,
    PipelineOutcome,
    SmokeConfig,
    TerminalRetryDisposition,
    _require_stop_after_in_sample,
    default_oos_criterion,
)
from rtb.orchestrator.preflight import ConfigLoadError, resolve_pipeline_jobs_root
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage.campaigns import Campaign, Candidate, CandidateRepository
from rtb.storage.errors import DuplicateMagicNumberError, DuplicateStrategyVersionError
from rtb.storage.repositories import Strategy, StrategyRepository
from rtb.tester.guard import ApprovedTarget, assert_write_destination_approved
from rtb.tester.report import BacktestMetrics
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode

__all__ = [
    "OOS_CRITERION_REGISTRY",
    "ConfigLoadError",
    "LauncherOutcomeKind",
    "build_result_document",
    "compose_campaign_usage",
    "compose_candidate_artifacts",
    "load_pipeline_config_file",
    "load_pipeline_configs",
    "outcome_to_document",
    "resolve_strategy_identity",
    "resolve_pipeline_jobs_root",
    "stage_candidate_artifacts",
]

# Mirrors `rtb.orchestrator.driver._LOG = logging.getLogger(__name__)` --
# lands under `rtb.orchestrator.bootstrap`, a child of the `rtb.
# orchestrator` logger `__main__.py`'s own `_configure_logging()`
# configures via `logging.basicConfig()` on the root logger, so records
# emitted here still reach the same stderr-only handler.
logger = logging.getLogger(__name__)


# -- Section registry ------------------------------------------------
#
# Top-level JSON key -> the dataclass `load_pipeline_configs()` builds
# it into (design D5's fixed key set: `walk_forward`, `sensitivity`,
# `monte_carlo`, `optimization`, `smoke`). `oos_criterion` is handled
# separately below -- it resolves to a callable via
# `OOS_CRITERION_REGISTRY`, not to a dataclass.
_SECTION_TYPES: Mapping[str, type] = MappingProxyType(
    {
        "walk_forward": WalkForwardConfig,
        "sensitivity": SensitivityConfig,
        "monte_carlo": MonteCarloConfig,
        "optimization": OptimizationConfig,
        "smoke": SmokeConfig,
    }
)

_REQUIRED_TOP_LEVEL_KEYS = frozenset(_SECTION_TYPES)
_OPTIONAL_TOP_LEVEL_KEYS = frozenset(
    {
        "execution_fidelity",
        "m1_tester_timeout_seconds",
        "oos_criterion",
        "oos_promotion_policy",
        "stop_after_in_sample",
        "true_walk_forward",
    }
)
_ALL_TOP_LEVEL_KEYS = _REQUIRED_TOP_LEVEL_KEYS | _OPTIONAL_TOP_LEVEL_KEYS

# Section dataclass -> (its one nested-list field name, the dataclass
# each list ITEM decodes into). Both `SensitivityConfig.perturbations`
# and `OptimizationConfig.axes` carry the identical
# name/step/n_steps/min_value/max_value shape (design D6: "nested
# dicts -> `ParameterPerturbation`/`OptimizationAxis`") -- every other
# section here is flat.
_NESTED_LIST_FIELDS: Mapping[type, tuple[str, type]] = MappingProxyType(
    {
        SensitivityConfig: ("perturbations", ParameterPerturbation),
        OptimizationConfig: ("axes", OptimizationAxis),
    }
)

OOS_CRITERION_REGISTRY: Mapping[str, Callable[[BacktestMetrics], bool]] = MappingProxyType(
    {"default": default_oos_criterion}
)
"""The CLOSED `oos_criterion` name registry (design D5): the ONLY names
`load_pipeline_configs()` will ever resolve a `--config` file's
`oos_criterion` string field against. Deliberately closed, never a
dotted-import-path lookup -- design D5's rejected alternative is an
arbitrary-code-execution channel this launcher refuses to open. Adding a
new named criterion means adding a new entry here, reviewed, not
accepting an arbitrary caller-supplied path."""


def _known_field_names(section_type: type) -> frozenset[str]:
    return frozenset(f.name for f in fields(section_type))


def _build_nested_items(
    *, section_name: str, field_name: str, item_type: type, raw_items: Any
) -> tuple[Any, ...]:
    """Decode one section's nested-list field (`perturbations`/`axes`)
    from raw JSON data into a tuple of `item_type` instances (design D6:
    "lists -> tuples, nested dicts -> `ParameterPerturbation`/
    `OptimizationAxis`"). Every item's own keys are explicit-checked
    against `item_type`'s declared fields first -- an unknown key is a
    `ConfigLoadError` naming the exact section, field, item index, and
    key, never a bare `TypeError`; a KNOWN-key shape error (a missing
    required key) still becomes a `ConfigLoadError` via the
    `TypeError` translation below, but a value that construction
    accepts and the item's own `__post_init__` then rejects (e.g. a
    non-positive `step`) raises that item type's own typed error
    (`SensitivityError`/`OptimizationError`) unchanged."""
    if not isinstance(raw_items, list):
        raise ConfigLoadError(
            f"section {section_name!r} field {field_name!r} must be a JSON array, got "
            f"{type(raw_items).__name__}"
        )
    known_fields = _known_field_names(item_type)
    items: list[Any] = []
    for index, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, Mapping):
            raise ConfigLoadError(
                f"section {section_name!r} field {field_name!r}[{index}] must be a JSON "
                f"object, got {type(raw_item).__name__}"
            )
        unknown = set(raw_item) - known_fields
        if unknown:
            raise ConfigLoadError(
                f"section {section_name!r} field {field_name!r}[{index}] has unknown "
                f"key(s) {sorted(unknown)!r} -- known keys: {sorted(known_fields)!r}"
            )
        try:
            items.append(item_type(**raw_item))
        except TypeError as exc:
            raise ConfigLoadError(
                f"section {section_name!r} field {field_name!r}[{index}] could not be "
                f"built as {item_type.__name__} ({exc}) -- check for a missing required key"
            ) from exc
    return tuple(items)


def _build_section(section_name: str, section_type: type, raw_section: Any) -> Any:
    """Decode one top-level section (`raw_section`, a `dict` value from
    the already-JSON-decoded `--config` document) into `section_type`
    (design D6). Every key present in `raw_section` is explicit-checked
    against `dataclasses.fields(section_type)` BEFORE any construction
    is attempted -- an unknown key raises `ConfigLoadError` naming the
    section and key, never a bare `TypeError`. A JSON array value is
    converted to a `tuple` (matching every `tuple[...]`-typed field this
    config layer declares, e.g. `MonteCarloConfig.methods`) UNLESS the
    field is this section's own nested-list field
    (`_NESTED_LIST_FIELDS`), in which case each array item is itself
    decoded into the declared nested dataclass first.

    A section's own `__post_init__` (e.g. `WalkForwardConfig` rejecting
    `n_folds=0`) still runs at construction and raises that engine's own
    typed error UNCHANGED -- this function does not catch or reinterpret
    it (design D6's own scenario: "bad value rejected by a dataclass
    `__post_init__`")."""
    if not isinstance(raw_section, Mapping):
        raise ConfigLoadError(
            f"section {section_name!r} must be a JSON object, got {type(raw_section).__name__}"
        )
    if "mode" in raw_section and section_name in ("optimization", "sensitivity"):
        from rtb.optimization.profile_config import parse_optimization_config
        from rtb.sensitivity.profile_config import parse_sensitivity_config

        parser = (parse_optimization_config if section_name == "optimization"
                  else parse_sensitivity_config)
        return parser(raw_section)
    known_fields = _known_field_names(section_type)
    unknown = set(raw_section) - known_fields
    if unknown:
        raise ConfigLoadError(
            f"section {section_name!r} has unknown key(s) {sorted(unknown)!r} -- known "
            f"keys: {sorted(known_fields)!r}"
        )

    nested = _NESTED_LIST_FIELDS.get(section_type)
    kwargs: dict[str, Any] = {}
    for key, raw_value in raw_section.items():
        if nested is not None and key == nested[0]:
            field_name, item_type = nested
            kwargs[key] = _build_nested_items(
                section_name=section_name,
                field_name=field_name,
                item_type=item_type,
                raw_items=raw_value,
            )
        elif isinstance(raw_value, list):
            kwargs[key] = tuple(raw_value)
        else:
            kwargs[key] = raw_value

    try:
        return section_type(**kwargs)
    except TypeError as exc:
        raise ConfigLoadError(
            f"section {section_name!r} could not be built as {section_type.__name__} "
            f"({exc}) -- check for a missing required key"
        ) from exc


def _resolve_oos_criterion(name: Any) -> Callable[[BacktestMetrics], bool]:
    """Resolve the `oos_criterion` top-level field (a string, defaulting
    to `"default"` when absent -- design D5) via the CLOSED
    `OOS_CRITERION_REGISTRY`. A non-`str` value or a name absent from
    the registry both raise `ConfigLoadError`, naming the known names so
    the refusal is actionable."""
    if not isinstance(name, str):
        raise ConfigLoadError(f"oos_criterion must be a string, got {type(name).__name__}")
    try:
        return OOS_CRITERION_REGISTRY[name]
    except KeyError as exc:
        raise ConfigLoadError(
            f"oos_criterion {name!r} is not a known criterion -- known names: "
            f"{sorted(OOS_CRITERION_REGISTRY)!r}"
        ) from exc


def _resolve_oos_promotion_policy(name: Any) -> OOSPromotionPolicy | None:
    if name is None:
        return None
    if name != "professional":
        raise ConfigLoadError("oos_promotion_policy must be the fixed name 'professional'")
    return OOSPromotionPolicy.current_professional()


def _resolve_stop_after_in_sample(value: object) -> bool:
    """Accept only an explicit JSON boolean for the IS-only checkpoint.

    The rule is `PipelineConfigs.__post_init__`'s own
    `_require_stop_after_in_sample()` -- the SAME authority a programmatic
    caller meets -- imported rather than reimplemented, so this loader cannot
    drift into a second, laxer parser. Only the exception TYPE is translated:
    every input refusal this loader makes is a `ConfigLoadError`, so a caller
    catching that type does not also need `OrchestratorError` for one key.
    """
    try:
        return _require_stop_after_in_sample(value)
    except OrchestratorError as exc:
        raise ConfigLoadError(str(exc)) from exc


def load_pipeline_configs(data: Mapping[str, Any]) -> PipelineConfigs:
    """Build a `PipelineConfigs` from `data`, an already-JSON-decoded
    `dict` (the `--config` file's parsed body -- `__main__.py`, PR2,
    owns the `json.load()` call itself; this function is pure). Fails
    closed, BEFORE constructing any section, on:

    - `data` not itself a JSON object;
    - an unknown top-level key (the closed set is `_ALL_TOP_LEVEL_KEYS`
      below -- design D5's required sections plus the additive optional
      keys; this docstring deliberately does not re-enumerate them, so a
      new optional key cannot leave a stale copy behind here);
    - a missing required section (every key above except
      `oos_criterion`, which defaults to `"default"`).

    Each present section is then built via `_build_section()` (its own
    unknown-key/shape checks; a bad VALUE still raises that section's
    own engine-typed error, unchanged) and `oos_criterion` is resolved
    via `_resolve_oos_criterion()` against the closed
    `OOS_CRITERION_REGISTRY` (design D5) -- never a dotted-import-path
    lookup."""
    if not isinstance(data, Mapping):
        raise ConfigLoadError(f"config must be a JSON object, got {type(data).__name__}")

    unknown_top_level = set(data) - _ALL_TOP_LEVEL_KEYS
    if unknown_top_level:
        raise ConfigLoadError(
            f"config has unknown top-level key(s) {sorted(unknown_top_level)!r} -- known "
            f"keys: {sorted(_ALL_TOP_LEVEL_KEYS)!r}"
        )
    missing_required = _REQUIRED_TOP_LEVEL_KEYS - set(data)
    if missing_required:
        raise ConfigLoadError(
            f"config is missing required section(s) {sorted(missing_required)!r}"
        )

    sections = {
        name: _build_section(name, section_type, data[name])
        for name, section_type in _SECTION_TYPES.items()
    }
    oos_criterion = _resolve_oos_criterion(data.get("oos_criterion", "default"))
    oos_promotion_policy = _resolve_oos_promotion_policy(
        data.get("oos_promotion_policy")
    )
    stop_after_in_sample = _resolve_stop_after_in_sample(
        data.get("stop_after_in_sample", False)
    )
    professional = None
    if "true_walk_forward" in data:
        raw_professional = data["true_walk_forward"]
        if not isinstance(raw_professional, Mapping):
            raise ConfigLoadError(
                "section 'true_walk_forward' must be a JSON object, got "
                f"{type(raw_professional).__name__}"
            )
        try:
            mode = WalkForwardMode(raw_professional.get("mode"))
        except (TypeError, ValueError) as exc:
            raise ConfigLoadError(
                "section 'true_walk_forward' mode must be ROLLING or ANCHORED"
            ) from exc
        professional = _build_section(
            "true_walk_forward", ProfessionalWalkForwardConfig,
            {**raw_professional, "mode": mode},
        )
    execution_fidelity = (
        parse_execution_fidelity(data["execution_fidelity"])
        if "execution_fidelity" in data else default_execution_fidelity()
    )
    if (
        execution_fidelity is not None
        and sections["optimization"].promotion_shortlist_k
        != execution_fidelity.shortlist_size
    ):
        raise ConfigLoadError(
            "optimization.promotion_shortlist_k must equal the closed "
            "execution_fidelity shortlist_size"
        )

    return PipelineConfigs(
        walk_forward=sections["walk_forward"],
        sensitivity=sections["sensitivity"],
        monte_carlo=sections["monte_carlo"],
        optimization=sections["optimization"],
        smoke=sections["smoke"],
        true_walk_forward=professional,
        oos_criterion=oos_criterion,
        oos_promotion_policy=oos_promotion_policy,
        execution_fidelity=execution_fidelity,
        # Validated by `PipelineConfigs.__post_init__` (the SAME authority a
        # programmatic caller meets), so an invalid value is refused here --
        # before any dispatch -- instead of reaching the tester as a bare
        # `TypeError` from `run_backtest()`. An omitted key keeps the legacy
        # default, so this launcher's ordinary `--config` shape is unchanged.
        m1_tester_timeout_seconds=data.get(
            "m1_tester_timeout_seconds", DEFAULT_M1_TESTER_TIMEOUT_SECONDS
        ),
        stop_after_in_sample=stop_after_in_sample,
    )


def _reject_symlinked_pipeline_ancestry(path: Path) -> None:
    """Refuse a pipeline path whose lexical entry or existing parent is linked."""
    current = path
    while True:
        if current.is_symlink():
            raise ConfigLoadError("pipeline config location is missing or ambiguous")
        parent = current.parent
        if parent == current:
            return
        current = parent


def load_pipeline_config_file(path: str | Path) -> PipelineConfigs:
    """Read and validate the JSON pipeline file used by production drives."""
    supplied = Path(path)
    _reject_symlinked_pipeline_ancestry(supplied)
    data = json.loads(supplied.read_text(encoding="utf-8"))
    return load_pipeline_configs(data)



# -- Identity resolution (design D3/D4, PR1b) -------------------------


def _refuse_if_identity_mismatch(
    existing: Strategy, *, symbol: str, period: str, magic_number: int | None
) -> None:
    """Raise `IdentityMismatchError` if the ALREADY-REGISTERED `existing`
    row disagrees with the caller-supplied `symbol`/`period` (design D4)
    or with an operator-supplied `magic_number` override (spec
    requirement "the launcher MUST verify it equals the persisted value
    or refuse, never silently overriding a persisted identity") -- a
    `None` `magic_number` means no override was supplied, so that field
    is simply not checked. Mirrors `rtb.storage.ingest`'s own
    `_validate_binding_against_registered_strategy()` check shape,
    without reusing its `StrategyBindingMismatchError`: that error is
    scoped to ingest-time bindings, a different layer than identity
    resolution."""
    mismatched = [
        field
        for field, registered_value, requested_value in (
            ("symbol", existing.symbol, symbol),
            ("timeframe", existing.timeframe, period),
            *(
                [("magic_number", existing.magic_number, magic_number)]
                if magic_number is not None
                else []
            ),
        )
        if registered_value != requested_value
    ]
    if mismatched:
        raise IdentityMismatchError(
            f"persisted strategy (strategy_id={existing.strategy_id!r}, "
            f"version={existing.version!r}) disagrees with this invocation on: "
            f"{', '.join(mismatched)}"
        )


def resolve_strategy_identity(
    conn: sqlite3.Connection,
    *,
    strategy_id: str,
    version: int,
    symbol: str,
    period: str,
    now_fn: Callable[[], str],
    magic_number: int | None = None,
    max_attempts: int = 3,
) -> Strategy:
    """Resolve this drive's `strategies` identity row (design D3/D4).

    `StrategyRepository.get(strategy_id, version)` first: FOUND means a
    resume (or a later drive sharing this identity) -- reused verbatim
    after `_refuse_if_identity_mismatch()` (never re-registered). `KeyError`
    means a first drive: `magic_number is not None` (an operator override)
    registers with EXACTLY that value, ONE attempt, no retry -- a
    collision there is `register()`'s own `DuplicateMagicNumberError`,
    left to propagate unchanged (design D3 / spec: "refused immediately,
    never retried"). Otherwise this derives `(StrategyRepository.
    max_magic_number() or 0) + 1` and retries up to `max_attempts` times
    on a fresh `DuplicateMagicNumberError` each time, raising
    `MagicNumberAllocationExhaustedError` only once every attempt has
    collided.

    Either path can also see `DuplicateStrategyVersionError` from
    `register()` -- a CONCURRENT writer registered this exact
    `(strategy_id, version)` between our `get()` miss and this call's own
    `register()` (design D3: "treat as concurrent resume"). Re-`get()`s
    and reuses that row (through the same mismatch check) rather than
    retrying allocation."""
    repo = StrategyRepository(conn)
    try:
        existing = repo.get(strategy_id, version)
    except KeyError:
        pass
    else:
        _refuse_if_identity_mismatch(
            existing, symbol=symbol, period=period, magic_number=magic_number
        )
        return existing

    operator_supplied = magic_number is not None
    attempts = 1 if operator_supplied else max_attempts
    last_collision: DuplicateMagicNumberError | None = None
    for _attempt in range(attempts):
        candidate_magic = magic_number if operator_supplied else (repo.max_magic_number() or 0) + 1
        try:
            return repo.register(
                strategy_id=strategy_id,
                version=version,
                magic_number=candidate_magic,
                symbol=symbol,
                timeframe=period,
                created_at_utc=now_fn(),
            )
        except DuplicateStrategyVersionError:
            existing = repo.get(strategy_id, version)
            _refuse_if_identity_mismatch(
                existing, symbol=symbol, period=period, magic_number=magic_number
            )
            return existing
        except DuplicateMagicNumberError as exc:
            if operator_supplied:
                raise
            last_collision = exc
            continue
    raise MagicNumberAllocationExhaustedError(
        f"could not derive a unique magic_number for (strategy_id={strategy_id!r}, "
        f"version={version!r}) after {max_attempts} attempt(s); last collision: {last_collision}"
    ) from last_collision


# -- Artifacts / usage composition (design Data Flow section, PR1b) ---


def compose_candidate_artifacts(
    *,
    workspace_root: str | Path,
    design_id: str,
    strategy_id: str,
    code_sha256: str,
    entry_state: CandidateState,
    symbol: str,
    period: str,
) -> CandidateArtifacts:
    """Build a `CandidateArtifacts` for this candidate's entry-state
    dispatch: `<workspace_root>/<design_id>/Experts/<strategy_id>.
    {mq5,ex5}` -- the SAME layout `rtb.flow.verification.
    _resolve_artifact_paths()` uses (verification.py:206-217), reproduced
    here as a two-line join rather than imported, since that helper is
    PRIVATE to `rtb.flow.verification` and this join carries none of the
    drift risk a restated enumerable list (e.g. D10's `_ENTRY_STATES`)
    would.

    Existence preflight checks ONLY the artifact this entry state
    actually needs -- `.mq5` at `GENERATED` (the driver compiles it via
    `TesterDeps.compile_ea_fn`), `.ex5` at every later entry state --
    raising `ArtifactMissingError` before `run_candidate_pipeline()` is
    ever called if it is absent. `mq5_path` is always populated with its
    deterministic path regardless of entry state; `CandidateArtifacts`'s
    own docstring already documents it as simply unused past
    `GENERATED`."""
    root = Path(workspace_root)
    mq5_path = root / design_id / "Experts" / f"{strategy_id}.mq5"
    ex5_path = mq5_path.with_suffix(".ex5")
    required_path = mq5_path if entry_state == CandidateState.GENERATED else ex5_path
    if not required_path.is_file():
        raise ArtifactMissingError(
            f"required artifact {required_path} does not exist for entry state "
            f"{entry_state.value!r} (design_id={design_id!r}, strategy_id={strategy_id!r})"
        )
    return CandidateArtifacts(
        ex5_path=ex5_path,
        symbol=symbol,
        period=period,
        code_sha256=code_sha256,
        mq5_path=mq5_path,
        design_id=design_id,
    )


# -- Candidate-artifact staging into the terminal tree (change
# `orchestrator-candidate-staging`) -----------------------------------
#
# The defect this closes: `compose_candidate_artifacts()` above builds a
# WORKSPACE-rooted `mq5_path`/`ex5_path` pair (`rtb.flow.generation`'s
# own home for minted code -- this stays unchanged, deliberately;
# `rtb.flow` minting is not touched by this change). But
# `driver._step_generated()`'s own research-tree confinement guard
# (driver.py:449-464) refuses to compile a `mq5_path` that does not
# resolve under `approved.path`'s own directory tree -- CORRECT and
# load-bearing, never to be weakened (that guard exists because
# `compile_ea()`'s pre-launch cleanup unconditionally unlinks
# `mq5_path.with_suffix(".ex5")` before spawning MetaEditor, so an
# out-of-tree `mq5_path` would delete an arbitrary sibling `.ex5`
# outside the research tree entirely) -- so a workspace path can never
# satisfy it. `stage_candidate_artifacts()` below closes that gap in the
# COMPOSITION ROOT (`__main__.py`), never in the driver: it copies the
# candidate's project directory into the ONE fixed, load-bearing
# location `<terminal_dir>/MQL5/Experts/rtb-generation/<design_id>/`,
# which satisfies BOTH of the driver's own downstream requirements at
# once -- it resolves inside `approved.path`'s own tree (the compile
# guard above), AND it hangs under `MQL5/Experts`, which `rtb.tester.
# backtest.run_backtest()`'s own `_relativize_expert()`
# (backtest.py:166-186) requires for every later backtest step this
# pipeline call reaches (MT5 prepends `Experts\\` to `Expert=` itself,
# so a path rooted anywhere else is never found).

# Mirrors `rtb.flow.adapters._STAGING_SUBDIR` (change
# `rtb-flow-generation-front`, hardened by `rtb-flow-slice2-loop-
# adapters-hardening`) -- the SAME dedicated-subdirectory convention,
# duplicated rather than imported: `rtb.orchestrator` deliberately
# carries no dependency on `rtb.flow` (see this module's own docstring
# and `__main__.py`'s "Two flag decisions" section for the identical
# module-boundary discipline already established elsewhere in this
# package). Reusing the exact same name is deliberate, not incidental:
# a `design_id` colliding with a real terminal folder name (`mql5`,
# `config`, ...) on a case-insensitive filesystem (Windows) must never
# let cleanup delete part of the actual terminal installation instead
# of a throwaway staged copy -- the same reasoning `rtb.flow.adapters`
# documents for its own identical constant.
_STAGING_SUBDIR = "rtb-generation"

# Mirrors `rtb.flow.workspace_paths._RESERVED_WINDOWS_DEVICE_NAMES` /
# `reject_reserved_windows_device_name()` -- duplicated for the same
# module-boundary reason as `_STAGING_SUBDIR` above. `design_id` is
# validated against a lowercase-slug pattern at authoring time
# (`rtb.flow.authoring._DESIGN_ID_PATTERN`), which does not itself
# exclude a reserved device name (`con`, `nul`, ...) -- guarded here
# too, before it is ever used as a staged directory name segment.
_RESERVED_WINDOWS_DEVICE_NAMES = frozenset(
    {"con", "aux", "nul", "prn"}
    | {f"com{digit}" for digit in "123456789"}
    | {f"lpt{digit}" for digit in "123456789"}
)


def _reject_reserved_windows_device_name(name: str) -> None:
    if name.lower() in _RESERVED_WINDOWS_DEVICE_NAMES:
        raise CandidateStagingError(
            f"{name!r} is a Windows reserved device name and cannot be used as a staged "
            "directory name segment; refusing before mkdir() ever raises an untyped "
            "NotADirectoryError"
        )


def _safe_rmtree(path: Path, *, owned_root: Path) -> None:
    """Fail-closed cleanup guard -- mirrors `rtb.flow.adapters.
    _safe_rmtree()` (duplicated, not imported, for the module-boundary
    reason documented above `_STAGING_SUBDIR`): refuses to `shutil.
    rmtree()` any directory that does not resolve under `owned_root` --
    this module's own dedicated `rtb-generation` staging root -- rather
    than silently skipping the removal. The last line of defense before
    an out-of-tree `rmtree()` could ever run, even if a future edit to
    this module computed a staged path incorrectly."""
    resolved_path = Path(os.path.realpath(str(path)))
    if not resolved_path.is_relative_to(owned_root):
        raise CandidateStagingError(
            f"refusing to rmtree {path} -- it does not resolve under this module's own "
            f"dedicated staging root {owned_root}; a design_id must never be able to delete "
            "anything outside its own rtb-generation/<design_id> directory."
        )
    if resolved_path.is_dir():
        shutil.rmtree(resolved_path)
    elif resolved_path.is_file():
        resolved_path.unlink()


def _copy_back_compiled_ex5(*, staged_ex5_path: Path, workspace_ex5_path: Path) -> None:
    """Copy a `.ex5` compiled inside the staged tree back to its
    workspace path, BEFORE the staged tree is removed (bounded fix,
    change `orchestrator-candidate-staging`). Mirrors `rtb.flow.
    adapters.make_real_compile_fn()`'s own copy-back (`shutil.copyfile
    (staged_ex5_path, final_ex5_path)`) -- the one element the original
    staging mirror dropped, which left any candidate that persists an
    entry state past `GENERATED` (`COMPILED`/`SMOKE_TEST_PASSED`/
    `BACKTESTED`) without reaching a terminal outcome permanently
    unresumable: `compose_candidate_artifacts()`'s own `required_path =
    ex5_path` branch for every later entry state raises
    `ArtifactMissingError`, because nothing ever wrote the `.ex5` back to
    the workspace.

    Called from `stage_candidate_artifacts()`'s own `finally` block, so
    it runs on EVERY exit -- success and failure alike. Reaching
    `COMPILED` and then failing on a LATER step is exactly the case that
    needs a resumable workspace artifact, so the copy-back cannot be
    conditioned on the drive having succeeded.

    An absent staged `.ex5` (the drive refused, or failed, before
    compiling) is normal, not an error -- no copy, no complaint. A
    failed copy is logged at ERROR, naming both paths, but never raised:
    it must not mask the pipeline outcome this invocation already
    computed (see `__main__.py`'s own outcome-preserving teardown around
    its `stage_stack.close()` call)."""
    if not staged_ex5_path.is_file():
        return
    try:
        workspace_ex5_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(staged_ex5_path, workspace_ex5_path)
    except OSError:
        logger.error(
            "failed to copy compiled artifact back to the workspace before staged-tree "
            "cleanup (staged=%s, workspace=%s) -- this candidate may be unresumable past "
            "its current entry state",
            staged_ex5_path,
            workspace_ex5_path,
            exc_info=True,
        )


@contextmanager
def stage_candidate_artifacts(
    *, approved: ApprovedTarget, artifacts: CandidateArtifacts
) -> Iterator[CandidateArtifacts]:
    """Stage `artifacts`'s workspace-rooted project directory into
    `approved`'s own research-terminal tree, at the ONE fixed location
    `<terminal_dir>/MQL5/Experts/rtb-generation/<design_id>/` (see the
    module-level comment block above this function for the full
    rationale) -- `__main__.py`'s composition root is this context
    manager's sole caller.

    Fails closed via `CandidateStagingError`, BEFORE any copy, if the
    derived staging root does not itself resolve under `approved.path`'s
    own directory tree (defense in depth -- by construction it is always
    derived FROM that tree, but this mirrors `rtb.flow.adapters.
    make_real_compile_fn()`'s own independent re-check rather than
    trusting the derivation silently), or if `artifacts.mq5_path`'s own
    parent project-directory name is empty, `.`/`..`, or a Windows
    reserved device name.

    Idempotent against an ALREADY in-tree workspace (`artifacts.
    mq5_path` resolving under this SAME staging root already -- e.g. an
    operator pointing `--workspace-root` directly under the terminal's
    own `rtb-generation` subtree): yields `artifacts` UNCHANGED, with no
    copy and no cleanup -- this function did not create it, so it does
    not own removing it either, and never nests a staged copy inside
    itself.

    Otherwise copies the WHOLE project directory (`artifacts.mq5_path.
    parent.parent`, mirroring `make_real_compile_fn()`'s own "stage the
    whole project, not just the one file" convention -- a generated
    strategy may include sibling files a bare `.mq5` copy would leave
    behind) into the staged location, yields a NEW `CandidateArtifacts`
    pointing at the staged `.mq5`/`.ex5` pair, and ALWAYS removes the
    staged copy on the way out -- success or failure alike (mirrors
    `make_real_compile_fn()`'s own `try`/`finally` discipline) -- so
    nothing generated ever lingers inside the real research-terminal
    tree once this context manager exits. BEFORE that removal, a
    compiled staged `.ex5` (if present) is copied back to the workspace
    `.ex5` path (`_copy_back_compiled_ex5()`, bounded fix, change
    `orchestrator-candidate-staging`) -- unlike the removal itself, a
    failed copy-back is logged, not raised, so it can never mask the
    pipeline outcome this context manager's caller already computed. The
    caller (`__main__.py`)
    keeps this context open for the DURATION of the single `python -m
    rtb.orchestrator` invocation's `run_candidate_pipeline()` call, so
    the staged `.ex5` stays resolvable for every backtest step that call
    reaches, not merely the compile step."""
    if artifacts.mq5_path is None:
        # `compose_candidate_artifacts()` always populates `mq5_path`
        # regardless of entry state (its own docstring: "simply unused"
        # past `GENERATED`, never `None`) -- handled here only for
        # type-safety symmetry with `CandidateArtifacts`'s own optional
        # field; unreachable via this module's own composition path.
        yield artifacts
        return

    terminal_dir = Path(os.path.realpath(str(Path(approved.path).parent)))
    staging_root = Path(
        os.path.realpath(str(terminal_dir / "MQL5" / "Experts" / _STAGING_SUBDIR))
    )
    if not staging_root.is_relative_to(terminal_dir):
        raise CandidateStagingError(
            f"derived staging root {staging_root} does not resolve under approved terminal "
            f"{approved.terminal_id!r}'s own directory tree {terminal_dir!r}; refusing to "
            "stage -- an out-of-tree staging root is never trusted just because `approved` "
            "itself is a valid research target."
        )

    project_dir = artifacts.mq5_path.parent.parent
    if not project_dir.name or project_dir.name in {".", ".."}:
        raise CandidateStagingError(
            f"mq5_path {artifacts.mq5_path} yields an empty or non-safe project directory "
            f"name (project_dir={project_dir}); refusing to stage -- such a name would "
            "collapse onto this module's own dedicated staging root itself."
        )
    _reject_reserved_windows_device_name(project_dir.name)

    resolved_project_dir = Path(os.path.realpath(str(project_dir)))
    if resolved_project_dir.is_relative_to(staging_root):
        # Already staged / already in-tree under this SAME dedicated
        # root -- copying it into itself would either collapse onto the
        # owned root or nest a duplicate copy inside itself. Used as-is.
        yield artifacts
        return

    dedicated_root = staging_root / project_dir.name
    resolved_dedicated_root = Path(os.path.realpath(str(dedicated_root)))
    if not resolved_dedicated_root.is_relative_to(staging_root):
        raise CandidateStagingError(
            f"project directory name {project_dir.name!r} would stage outside this module's "
            f"own dedicated root {staging_root}; refusing to stage."
        )

    # Change `tester-write-containment`: the resolved DESTINATION, against
    # the PREFIX. The `is_relative_to(terminal_dir)` checks above are
    # computed from the same terminal directory, so a ROOT junction moves
    # both sides together and they pass while the write lands in a demo or
    # live tree. This is the PRODUCTION orchestrator path, which stages
    # before any spawn guard can refuse.
    #
    # Placed before the `_safe_rmtree` below, not after it. Round-2 review
    # caught that ordering: `_safe_rmtree` is DESTRUCTIVE, and its own
    # containment cannot save it here -- `owned_root=staging_root` is the
    # same redirected path, so it would delete inside the foreign tree and
    # only then reach the refusal. The sibling site in `rtb.flow.adapters`
    # already had this order; this one did not.
    assert_write_destination_approved(staging_root, approved)

    if dedicated_root.exists():
        _safe_rmtree(dedicated_root, owned_root=staging_root)

    staging_root.mkdir(parents=True, exist_ok=True)

    try:
        shutil.copytree(project_dir, dedicated_root)
    except BaseException:
        # A `copytree()` failure partway through (disk full, a
        # permission error on one file among many) must not leave a
        # partial staged copy behind with no cleanup -- mirrors
        # `make_real_compile_fn()`'s own M1a fix for the identical
        # failure mode.
        _safe_rmtree(dedicated_root, owned_root=staging_root)
        raise

    staged_mq5_path = dedicated_root / "Experts" / artifacts.mq5_path.name
    staged_ex5_path = staged_mq5_path.with_suffix(".ex5")
    staged_artifacts = replace(artifacts, mq5_path=staged_mq5_path, ex5_path=staged_ex5_path)
    try:
        yield staged_artifacts
    finally:
        # Copy the compiled `.ex5` back to the workspace BEFORE removing
        # the staged tree -- bounded fix, change
        # `orchestrator-candidate-staging`: the staged copy is this
        # candidate's only source of a compiled artifact, and once
        # `_safe_rmtree()` below runs there is nothing left to copy from.
        # Best-effort (logs, never raises) -- see `_copy_back_compiled_
        # ex5()`'s own docstring.
        _copy_back_compiled_ex5(
            staged_ex5_path=staged_ex5_path, workspace_ex5_path=artifacts.ex5_path
        )
        _safe_rmtree(dedicated_root, owned_root=staging_root)


def _parse_utc_timestamp(field_name: str, text: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp -- mirrors `rtb.campaign.usage.
    _parse_utc_timestamp()`'s own precedent (normalize a trailing `Z`;
    treat a naive parse result as UTC rather than refusing already-
    stored naive rows) rather than importing that private helper across
    a package boundary. Wraps any `ValueError` into `OrchestratorError`,
    naming `field_name`."""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise OrchestratorError(
            f"{field_name} {text!r} is not a parseable ISO-8601 UTC timestamp"
        ) from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def compose_campaign_usage(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    now_fn: Callable[[], str],
) -> CampaignUsage:
    """Build a `CampaignUsage` for an ALREADY-PERSISTED candidate --
    unlike `rtb.campaign.usage.compute_campaign_usage()` (the mint-time
    version, which adds `+1` for a candidate not yet inserted and reads
    `parameter_count`/`generation`/`complexity_score` off a not-yet-
    persisted `StrategyDesign`), every field here is read back from rows
    that already exist: `candidate_count` is `CandidateRepository.
    count_candidates_for_campaign()` verbatim, no `+1`;
    `generation`/`optimization_passes`/`parameter_count`/
    `complexity_score` are `candidate`'s own persisted columns;
    `elapsed_runtime_seconds` is `now_fn() - campaign.created_at_utc`,
    raising `CampaignRuntimeOrderingError` if negative -- the SAME guard
    as the mint-time precedent (clamping to `0` would silently disable
    the runtime ceiling)."""
    candidate_count = CandidateRepository(conn).count_candidates_for_campaign(campaign.id)
    created_at = _parse_utc_timestamp("created_at_utc", campaign.created_at_utc)
    now = _parse_utc_timestamp("now_utc", now_fn())
    elapsed = (now - created_at).total_seconds()
    if elapsed < 0:
        raise CampaignRuntimeOrderingError(
            f"campaign {campaign.campaign_id!r}'s created_at_utc ({campaign.created_at_utc!r}) "
            f"is AFTER the injected now_fn() reading; elapsed_runtime_seconds would be "
            f"{elapsed!r} -- refusing rather than clamping to 0"
        )
    return CampaignUsage(
        candidate_count=candidate_count,
        generation=candidate.generation,
        optimization_passes=candidate.optimization_passes,
        elapsed_runtime_seconds=elapsed,
        parameter_count=candidate.parameter_count,
        complexity_score=candidate.complexity_score,
    )


# -- Outcome -> JSON / exit-code mapping (design D7/D8/D9, PR1b) ------


class LauncherOutcomeKind(StrEnum):
    """The five stdout `kind` values `__main__.py` (PR2) can ever emit
    (design D7/D8) -- WIDER than `rtb.orchestrator.models.OutcomeKind`'s
    own three (`APPROVED`/`REJECTED_BY_GATE`/`INCONCLUSIVE`), which is
    scoped to `run_candidate_pipeline()`'s own return value only.
    `REFUSED`/`FAILED` never come from a `PipelineOutcome`: `REFUSED` is
    every preflight refusal before `run_candidate_pipeline()` is ever
    called; `FAILED` is any exception it propagates outside its own
    retry classification."""

    APPROVED = "APPROVED"
    REJECTED_BY_GATE = "REJECTED_BY_GATE"
    POSITIVE_INCONCLUSIVE = "POSITIVE_INCONCLUSIVE"
    REJECTED_BY_OPERATOR = "REJECTED_BY_OPERATOR"
    OPERATOR_DECISION_REQUIRED = "OPERATOR_DECISION_REQUIRED"
    INCONCLUSIVE = "INCONCLUSIVE"
    REFUSED = "REFUSED"
    FAILED = "FAILED"


_EXIT_CODES: Mapping[LauncherOutcomeKind, int] = MappingProxyType(
    {
        LauncherOutcomeKind.APPROVED: 0,
        LauncherOutcomeKind.FAILED: 1,
        LauncherOutcomeKind.REJECTED_BY_GATE: 3,
        # A gate outcome like rejection: not approved, OOS spent, no retry helps.
        LauncherOutcomeKind.POSITIVE_INCONCLUSIVE: 3,
        LauncherOutcomeKind.REJECTED_BY_OPERATOR: 3,
        LauncherOutcomeKind.OPERATOR_DECISION_REQUIRED: 0,
        LauncherOutcomeKind.INCONCLUSIVE: 4,
        LauncherOutcomeKind.REFUSED: 5,
    }
)
"""Design D7's exit-code taxonomy, keyed by the stdout `kind`. Exit `2`
(argparse usage errors) is deliberately absent -- it is argparse's own
`SystemExit(2)`, raised before any launcher code (or this mapping) ever
runs, and is the ONE outcome class with no stdout JSON (D8)."""


def _strategy_summary(strategy: Strategy | None) -> Mapping[str, object] | None:
    """Narrow a `Strategy` row to exactly `{strategy_id, version,
    magic_number}` (design's own Interfaces section) -- never the whole
    row (which also carries `id`/`symbol`/`timeframe`/`created_at_utc`,
    none of which the stdout contract documents)."""
    if strategy is None:
        return None
    return {
        "strategy_id": strategy.strategy_id,
        "version": strategy.version,
        "magic_number": strategy.magic_number,
    }


def build_result_document(
    kind: LauncherOutcomeKind,
    *,
    candidate_id: str | None,
    campaign_id: str | None,
    final_state: str | None = None,
    stopped_at: str | None = None,
    failure: str | None = None,
    attempts: int | None = None,
    oos_backtest_id: int | None = None,
    divergence_incident_id: int | None = None,
    strategy: Strategy | None = None,
    retry_hint: str | None = None,
    report_binding: dict[str, object] | None = None,
) -> tuple[dict[str, object], int]:
    """Build the launcher's ONE stdout JSON document plus its exit code
    (design D7/D8) for `kind`. `__main__.py` (PR2) is this function's
    sole caller for EVERY reachable outcome class: the three real
    `PipelineOutcome` kinds via `outcome_to_document()` below, and
    `REFUSED`/`FAILED` directly -- a preflight refusal or an
    unclassified exception never produces a `PipelineOutcome` at all.
    `retry_hint` is included ONLY when the caller passes one (tasks.md
    Phase 4.3: "present only when kind == INCONCLUSIVE")."""
    document: dict[str, object] = {
        "kind": kind.value,
        "exit_code": _EXIT_CODES[kind],
        "candidate_id": candidate_id,
        "campaign_id": campaign_id,
        "final_state": final_state,
        "stopped_at": stopped_at,
        "failure": failure,
        "attempts": attempts,
        "oos_backtest_id": oos_backtest_id,
        "divergence_incident_id": divergence_incident_id,
        "strategy": _strategy_summary(strategy),
    }
    if retry_hint is not None:
        document["retry_hint"] = retry_hint
    if report_binding is not None:
        document["report_binding"] = report_binding
    return document, _EXIT_CODES[kind]


def outcome_to_document(
    outcome: PipelineOutcome,
    *,
    candidate_id: str,
    campaign_id: str,
    strategy: Strategy | None,
    max_attempts: int,
) -> tuple[dict[str, object], int]:
    """Map a real `PipelineOutcome` into the launcher's stdout document.

    An operator pause preserves its explicit continuation hint. For an
    `INCONCLUSIVE` outcome, an explicit terminal retry disposition is
    authoritative when present: `RETRYABLE` maps to `"retry-may-help"`
    and `NONRETRYABLE` maps to `"retry-will-not-help"`. Legacy direct
    constructions retain `None` and use the compatible attempt-count
    fallback. The hint remains best-effort rather than universally
    authoritative because `BacktestError` intentionally remains a broad
    retry taxonomy; the verbatim failure is preserved for diagnosis."""
    retry_hint = None
    if outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED:
        retry_hint = outcome.retry_hint
    elif outcome.kind is OutcomeKind.INCONCLUSIVE:
        retry_hint = outcome.retry_hint or (
            "retry-may-help"
                if outcome.terminal_retry_disposition is TerminalRetryDisposition.RETRYABLE
                or (
                    outcome.terminal_retry_disposition is None
                    and outcome.attempts >= max_attempts
                )
                else "retry-will-not-help"
        )
    return build_result_document(
        LauncherOutcomeKind(outcome.kind.value),
        candidate_id=candidate_id,
        campaign_id=campaign_id,
        final_state=outcome.final_state,
        stopped_at=outcome.stopped_at,
        failure=outcome.failure,
        attempts=outcome.attempts,
        oos_backtest_id=outcome.oos_backtest_id,
        divergence_incident_id=outcome.divergence_incident_id,
        strategy=strategy,
        retry_hint=retry_hint,
    )
