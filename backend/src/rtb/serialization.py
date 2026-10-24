"""Shared JSON-serialization helpers for `rtb`.

A dependency-free LEAF module: it imports nothing from `rtb` itself, so
any layer may import it without introducing a cycle. Today its consumers
span four packages that have no other reason to know about each other --
`rtb.campaign` (`optimization_gate`, `sensitivity_gate`,
`walk_forward_gate`), `rtb.optimization.models`, `rtb.sensitivity.models`
and `rtb.robustness.models` -- which is exactly why the helper lives here
rather than in any one of them.

This module resolves the standing TODO(Judgment Day Phase-9 audit round 2,
item RC2/NICE-optional) that recorded `_sanitize_non_finite` as
byte-identical across those six modules and deferred consolidation. Keep
it dependency-free: the moment it imports from a sibling package, that
cycle-freedom -- the only property that lets every layer share it -- is
gone.

`canonical_config_json()`/`canonical_monte_carlo_json()` moved here from
`rtb.campaign.robustness_config_store` (change
`campaign-config-bound-at-creation`), which now re-exports them so every
existing call site is unchanged. The move is a placement change ONLY --
both bodies are byte-identical to what that module held, so no persisted
canonical string shifts. WHY it was needed: `rtb.api` must canonicalize a
caller-declared robustness config at campaign-creation time, and
importing ANY `rtb.campaign` submodule executes that package's eager
`__init__`, which pulls `rtb.campaign.pipeline` -> `rtb.tester.report` ->
the whole `rtb.tester` process-launch surface into the API process. Spec
`terminal-permissions` requirement "rtb.api Never Imports rtb.tester"
forbids exactly that, and `backend/tests/test_permissions.py::
TestApiModuleCoveredByStructuralScan::
test_importing_rtb_api_app_does_not_load_rtb_tester_at_runtime` pins it
in a fresh subprocess. Both functions were already dependency-free (only
`dataclasses` + `json`), so this leaf is where they always belonged; the
WHY-they-exist prose stays in `robustness_config_store`'s own module
docstring, which remains the place to read about the "Residual A"
closure they implement.
"""

from __future__ import annotations

import dataclasses
import json
import math
from decimal import Decimal, InvalidOperation
from typing import Any

__all__ = [
    "canonical_config_json",
    "canonical_json_matches",
    "canonical_monte_carlo_json",
    "monte_carlo_provenance_json",
    "sanitize_non_finite",
]


def sanitize_non_finite(value: object) -> object:
    """Recursively replace any non-finite (NaN/inf) float, anywhere in a
    JSON-serializable value (nested dicts/lists), with `None`.

    Call this before EVERY `json.dumps(..., allow_nan=False)` in this
    codebase, so that flag is a fail-loud tripwire that can never
    actually fire in normal operation, rather than a bare
    `allow_nan=False` on an UN-sanitized payload (which would risk
    converting a correctly-handled outcome into an uncaught crash -- see
    `rtb.analytics.baseline.BaselineComparison.to_json()`'s own docstring
    for the exact caller-contract trap that reasoning avoids).

    The recursive walk is not defensive excess: `params`/`base_params`/
    `best_params`/`offsets` dicts carry CALLER-DECLARED axis names as
    keys, never known ahead of time, so a field-by-field sanitizer (as
    `_grid_metrics_json`/`_scores_json` originally used) cannot cover
    them -- this walk does, uniformly, for every serializer that calls it.

    Provenance: Judgment Day Phase-9 consolidated audit item 8, ROUND 2
    items R3 / P2 / CF2 / CF5, ROUND 2 item RC2 (`params`/`grid_points`/
    `best_params`/`base_params` were the last un-sanitized serializers),
    and ROUND 3 item P2.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: sanitize_non_finite(v) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_non_finite(v) for v in value]
    return value


class _JsonNumber:
    """A finite JSON number retaining its original lexical representation."""

    __slots__ = ("raw", "value")

    def __init__(self, raw: str) -> None:
        value = Decimal(raw)
        if not value.is_finite():
            raise ValueError(f"non-finite JSON number {raw!r}")
        if "." in raw or "e" in raw or "E" in raw:
            if raw != json.dumps(float(raw), allow_nan=False):
                raise ValueError(f"non-canonical JSON number {raw!r}")
        elif raw != str(int(raw)):
            raise ValueError(f"non-canonical JSON number {raw!r}")
        self.raw = raw
        self.value = value


def _decode_finite_json(value: str) -> object:
    """Decode compact, sorted finite JSON while retaining canonical number lexemes."""

    def reject_constant(constant: str) -> object:
        raise ValueError(f"non-standard JSON constant {constant!r}")

    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, item in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON object key {key!r}")
            result[key] = item
        return result

    return json.loads(
        value,
        parse_float=_JsonNumber,
        parse_int=_JsonNumber,
        parse_constant=reject_constant,
        object_pairs_hook=unique_object,
    )


def _canonical_json(value: object) -> str:
    """Serialize a decoded JSON value without normalizing number lexemes."""
    if isinstance(value, _JsonNumber):
        return value.raw
    if isinstance(value, dict):
        return "{" + ",".join(
            f"{json.dumps(key)}:{_canonical_json(item)}" for key, item in sorted(value.items())
        ) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_canonical_json(item) for item in value) + "]"
    return json.dumps(value, allow_nan=False)


def _json_values_match(left: object, right: object) -> bool:
    """Compare JSON values exactly, except for equivalent finite numbers."""
    if isinstance(left, _JsonNumber) and isinstance(right, _JsonNumber):
        return left.value == right.value
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _json_values_match(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _json_values_match(value, right[index]) for index, value in enumerate(left)
        )
    return left == right


def canonical_json_matches(left_json: str, right_json: str) -> bool:
    """Match canonical JSON bytes, allowing only equivalent finite number types.

    Each input must independently be compact, key-sorted JSON with canonical
    finite number spellings.  Duplicate keys, whitespace, reordered keys or
    lists, non-finite values, and any other changed value refuse; only an
    equal integer/float spelling such as ``1`` versus ``1.0`` may differ.
    """
    try:
        left = _decode_finite_json(left_json)
        right = _decode_finite_json(right_json)
        return (
            left_json == _canonical_json(left)
            and right_json == _canonical_json(right)
            and _json_values_match(left, right)
        )
    except (TypeError, ValueError, InvalidOperation, OverflowError):
        return False


def canonical_config_json(config: Any) -> str:
    """The canonical JSON serialization of any frozen-dataclass
    robustness config (`WalkForwardConfig`, `SensitivityConfig`,
    `OptimizationConfig`) -- `dataclasses.asdict()` recurses through
    nested frozen dataclasses/tuples, `sort_keys=True` makes key order
    irrelevant, and the fixed `separators=(",", ":")` makes whitespace
    irrelevant, so two config values built through DIFFERENT
    construction order or keyword-vs-positional call shape still produce
    byte-identical strings.

    CORRECTED CLAIM (fix): the guarantee is byte-identical output for
    STRUCTURALLY identical configs -- same field VALUES *and* the same
    field TYPES/representations -- not for every pair of configs a human
    would call "equal". This serialization is type/representation
    sensitive: an `int` field holding `0` and a `float` field (or the
    same field) holding `0.0` serialize as `0` vs `0.0` respectively
    (`json.dumps` does not normalize numeric type), and IEEE-754
    `-0.0`/`0.0` -- numerically `==` in Python -- also serialize as
    distinct JSON literals (`-0.0` vs `0.0`). This is always safe,
    though: `put_once()`/every gate's config-binding guard compares
    canonical STRINGS, never deserialized values, so a representation
    mismatch always fails CLOSED -- a hard reject, never a false pass --
    it can only ever cause an honest, structurally-equal-by-value config
    to be (correctly, conservatively) treated as different, never the
    reverse. The honest driver's own single-call path
    (`rtb.orchestrator.driver.run_candidate_pipeline()` builds one
    `PipelineConfigs` per campaign drive and forwards the SAME config
    object to both `put_once()` and every gate call) is immune to this
    entirely: the identical Python object at persist-time and at
    gate-time always canonicalizes to the identical string, regardless
    of this function's type sensitivity.

    The type sensitivity above is exactly why `rtb.api`'s
    creation-time binding (change `campaign-config-bound-at-creation`)
    builds the REAL engine dataclasses from its request body and
    canonicalizes THOSE, instead of canonicalizing the decoded JSON
    payload directly: only the dataclass path applies each field's
    declared default and type, so a campaign bound through the API
    canonicalizes identically to the same config loaded from a
    `--config` file by `rtb.orchestrator.bootstrap.
    load_pipeline_configs()`."""
    return json.dumps(dataclasses.asdict(config), sort_keys=True, separators=(",", ":"))


def canonical_monte_carlo_json(config: Any) -> str:
    """The canonical JSON serialization of a `MonteCarloConfig`, with
    `seed` forced to `None` before serializing -- see
    `rtb.campaign.robustness_config_store`'s own module docstring for why
    `seed` is deliberately dropped from the canonical identity (it is a
    per-candidate derived value, never a fixed part of the campaign's own
    declared config)."""
    return json.dumps(
        {**_monte_carlo_document(config), "seed": None}, sort_keys=True, separators=(",", ":")
    )


def monte_carlo_provenance_json(config: Any) -> str:
    """A `MonteCarloConfig`'s provenance serialization, `seed` included.

    Byte-identical to `canonical_config_json(config)`'s legacy bytes for every
    config with no declared `risk_policy` or `cost_stress`, so existing
    visualization provenance and its resume check keep matching; a declared
    policy or cost stress is part of the bytes.
    """
    return json.dumps(_monte_carlo_document(config), sort_keys=True, separators=(",", ":"))


def _monte_carlo_document(config: Any) -> dict[str, Any]:
    """`asdict(config)` minus ONLY absent `risk_policy`/`cost_stress`.

    The field was added after configs were pinned, so its absence is omitted
    rather than serialized as null; every other null field is kept exactly as
    before (never a global exclude-None).
    """
    document = dataclasses.asdict(config)
    # Each optional declaration added after configs were pinned (risk_policy,
    # then T3b's cost_stress) is omitted when absent, never serialized as null.
    for name in ("risk_policy", "cost_stress"):
        if document.get(name, ...) is None:
            del document[name]
    return document
