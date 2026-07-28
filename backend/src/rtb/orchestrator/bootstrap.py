"""Composition-root helpers for `python -m rtb.orchestrator` (change
`system-a-driver-cli`), mirroring `rtb/mcp/__main__.py`'s own
composition-root discipline: pure, fake-testable functions the CLI
entrypoint (`__main__.py`, PR2 of this change) wires together, never the
other way around. This module never touches stdin/stdout/argparse and
never calls `sys.exit()` -- every refusal here is a typed exception,
converted to an operator-facing `SystemExit` only at the CLI boundary
that will exist once `__main__.py` is built.

**PR1a scope (this slice): the config loader only** (design D5/D6).
`load_pipeline_configs()` turns an already-JSON-decoded `dict` into a
`rtb.orchestrator.models.PipelineConfigs`, and `OOS_CRITERION_REGISTRY`
resolves the `oos_criterion` name field to a real callable via a CLOSED
name registry -- never a dotted import path (design D5's own rejected
alternative: an arbitrary-code-execution channel this launcher refuses
to open). Reading the `--config` file itself (`json.load()`) is the
CLI's job (`__main__.py`, PR2), not this module's -- everything here is
a pure function of already-parsed Python data, matching the Testing
Strategy table's "Unit | ... | Pure functions, in-memory SQLite" row
for the launcher's own config-loading half.

Identity resolution (D3/D4), artifacts/usage composition, and the
outcome-to-JSON/exit-code mapping (D7/D8/D9) are OUT OF SCOPE for this
slice -- they land in PR1b/PR2 of this same change, in this same module.
Nothing in `rtb/src/rtb` calls `load_pipeline_configs()` yet: this
module is intentionally inert until `__main__.py` (PR2) exists.

Governing principle (mirrors `rtb/mcp/__main__.py`'s own docstring):
WIRE WHAT EXISTS AND IS TESTED, REFUSE WHAT WAS NEVER WRITTEN.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import fields
from types import MappingProxyType
from typing import Any

from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.orchestrator.errors import OrchestratorError
from rtb.orchestrator.models import PipelineConfigs, SmokeConfig, default_oos_criterion
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.tester.report import BacktestMetrics
from rtb.walkforward.config import WalkForwardConfig

__all__ = [
    "OOS_CRITERION_REGISTRY",
    "ConfigLoadError",
    "load_pipeline_configs",
]


class ConfigLoadError(OrchestratorError):
    """Raised by `load_pipeline_configs()` when the caller-supplied
    `--config` JSON fails ANY of the loader's own fail-closed checks --
    an unknown key at the top level or inside a section, a section/item
    that is not a JSON object where one is required, a section that
    could not be constructed from its own declared fields (typically a
    missing required key), or an `oos_criterion` name absent from
    `OOS_CRITERION_REGISTRY`. Every message names the exact section (and
    nested item, where applicable) plus the offending key(s) -- design
    D6's own contract: "the launcher contract is actionable refusals
    naming section + key", never a bare `TypeError` traceback.

    Deliberately does NOT subclass any per-engine config error
    (`WalkForwardError`/`SensitivityError`/`MonteCarloConfig`'s
    `RobustnessError`/`OptimizationError`) -- a VALUE a section's own
    `__post_init__` rejects (e.g. `n_folds=0`) is that engine's own
    typed error, raised unchanged by `load_pipeline_configs()` (design
    D6: "each dataclass's own `__post_init__` validates values"); this
    class exists only for the SHAPE checks this loader itself owns."""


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
_OPTIONAL_TOP_LEVEL_KEYS = frozenset({"oos_criterion"})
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


def load_pipeline_configs(data: Mapping[str, Any]) -> PipelineConfigs:
    """Build a `PipelineConfigs` from `data`, an already-JSON-decoded
    `dict` (the `--config` file's parsed body -- `__main__.py`, PR2,
    owns the `json.load()` call itself; this function is pure). Fails
    closed, BEFORE constructing any section, on:

    - `data` not itself a JSON object;
    - an unknown top-level key (only `walk_forward`, `sensitivity`,
      `monte_carlo`, `optimization`, `smoke`, `oos_criterion` are known
      -- design D5's fixed key set);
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

    return PipelineConfigs(
        walk_forward=sections["walk_forward"],
        sensitivity=sections["sensitivity"],
        monte_carlo=sections["monte_carlo"],
        optimization=sections["optimization"],
        smoke=sections["smoke"],
        oos_criterion=oos_criterion,
    )
