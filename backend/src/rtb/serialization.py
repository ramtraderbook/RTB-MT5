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
"""

from __future__ import annotations

import math

__all__ = ["sanitize_non_finite"]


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
