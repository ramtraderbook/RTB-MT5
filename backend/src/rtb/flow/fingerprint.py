"""Pure structural fingerprint primitive for `rtb.flow` (change
`rtb-flow-generation-front`, Slice 5, design-slice5.md § "The fingerprint
function").

`strategy_fingerprint()` is a TOTAL, deterministic, clock-free,
randomness-free function over any shape-valid `StrategyDesign` (i.e.
anything that survived `StrategyDesign.model_validate`) -- it performs
no validation of its own. Mirrors `rtb.campaign.manifest`'s own
isolated canonical-JSON+sha256 primitive: this module imports only
`rtb.flow.models` and the stdlib (`hashlib`/`json`), never the storage
layer, never a clock.

The fingerprint is a *structural* identity, not a semantic/prose one:
identical structure (same symbol/timeframe/evaluation timing/sizing
mode/capability names/parameter name+type shape) hashes identically
regardless of `behavior`/`signals` prose, `acceptance_examples`,
`assumptions`, `strategy_id`, `declared_directions` (see the direction
note below), or any parameter/risk/execution VALUE
(`default`/`minimum`/`maximum`/`step`/`optimizable`, `risk_per_trade`/
`fixed_lot`/`min_lot`/`max_lot`, `max_positions`) or capability
`tier`/`rationale`. This makes the fingerprint robust to rewording and
range/value tuning while staying conservative for anti-repetition
(design-slice5.md § "Structural inputs").

DEVIATION FROM decision #3, RESOLVED (design-slice5.md § 3.3, resolution
A, confirmed by the user before apply). PREMISE CORRECTED, DECISION
UNCHANGED (feature `reusable-strategy-library`, work unit T4a): the
premise this paragraph originally rested on -- "`StrategyDesign` carries
no structured trade-direction field" -- is no longer literally true.
`StrategyDesign.declared_directions` is exactly such a field now: an
OPTIONAL, immutable declaration of `LONG`/`SHORT` that
`rtb.strategy_library` reads when deciding whether a previously published
version may serve a proposed direction, and the ONLY structured direction
fact a design has ever carried. The DECISION is identical and deliberate:
direction is still OMITTED from the six structural inputs below, keeping
the fingerprint prose-free and requiring no change to the frozen Slice-1
`StrategyDesign` shape. Counting the declaration would split one strategy
family's history in two -- every design registered before the field
existed reads `None`, so a pre-T4a design and its declared-direction twin
would stop matching -- which is precisely the anti-repetition blindness
this function exists to prevent. Reversing that choice is a
`FINGERPRINT_VERSION` bump, never a silent widening of v1's inputs (rows
fingerprinted under different versions simply never cross-match, by
design). Two designs identical in structure therefore still collapse to
the same fingerprint whether their declared directions are opposite,
equal or undeclared -- accepted, because the mechanism is advisory only
(a false "already tried this" is a soft nudge, never a block)."""

from __future__ import annotations

import hashlib
import json

from rtb.flow.models import StrategyDesign

__all__ = ["FINGERPRINT_VERSION", "strategy_fingerprint"]

FINGERPRINT_VERSION = 1
"""A small algorithm-version tag baked into the hashed payload itself
(design-slice5.md § 3.4) -- lets a future fingerprint v2 be distinguished
from v1; rows fingerprinted under different versions simply never
cross-match (a documented, acceptable limitation for an advisory
index)."""


def strategy_fingerprint(design: StrategyDesign) -> str:
    """64-char lowercase sha256 hex of `design`'s STRUCTURAL identity.

    Pure, deterministic, clock-free, randomness-free -- total over any
    shape-valid `StrategyDesign`. Identical structure (same `symbol`,
    `timeframe`, `execution.evaluate_on`, `risk.mode`, sorted required
    capability NAMES, and sorted (parameter name, parameter type) pairs)
    yields an identical fingerprint; reworded prose or changed parameter
    values/ranges do NOT change it (design-slice5.md § 3.2-3.4).

    `declared_directions` is DELIBERATELY absent from that input set,
    even though `StrategyDesign` now carries it (work unit T4a): see the
    module docstring's corrected-premise note for why counting it would
    split one family's history in two, and why reversing that is a
    `FINGERPRINT_VERSION` bump rather than a change to v1's inputs.

    Canonicalization mirrors `rtb.campaign.manifest.
    canonical_manifest_json()`'s recipe verbatim: `json.dumps(payload,
    sort_keys=True, separators=(",", ":"))`, UTF-8 encoded, then sha256
    hex-digested -- key-insertion order is irrelevant and no
    insignificant whitespace enters the hash. Zero parameters/
    capabilities serialize as a real empty JSON array (`[]`), never
    `null` or an omitted key -- deterministic and distinct from a
    populated one. `sorted()` over 2-element `str` lists (`[name,
    type]`) and over capability name strings is total (never raises
    `TypeError`): every element is a plain `str`."""
    payload = {
        "v": FINGERPRINT_VERSION,
        "symbol": design.market.symbol,
        "timeframe": design.market.timeframe,
        "evaluate_on": design.execution.evaluate_on.value,
        "sizing_mode": design.risk.mode.value,
        "capabilities": sorted(capability.name for capability in design.required_capabilities),
        "parameters": sorted(
            [parameter.name, parameter.type.value] for parameter in design.parameters
        ),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
