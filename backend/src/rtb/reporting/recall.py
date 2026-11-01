"""Rebuild a robustness view from what the campaign already persisted.

The driver emits these three pages as it runs. A campaign that ran BEFORE
those emitters existed -- or one driven by anything that supplied no
`report_sink` -- has the measurements and no pages, and the measurements
are not recoverable by re-running: walk-forward and sensitivity would
spend a fresh set of real backtests, and Monte Carlo resamples the deals
of a write-once out-of-sample look.

So this reads the rows back. `python -m rtb.reporting robustness` is the
composition root; everything here takes an open connection and returns a
view.

## Three rules this module follows, each for a reason that cost something

**THE ENGINE'S OWN AGGREGATOR REBUILDS THE AGGREGATES.** The rows store
the per-fold and per-point metrics AND the derived statistics beside
them. It would be shorter to read the derived ones straight out of their
columns. It would also put a second implementation of `max_fold_profit_
share` in a presentation module, and the whole reason the page's
concentration KPI is trustworthy is that it shares the gate's
denominator. `build_walk_forward_result()` and
`build_sensitivity_result()` are called on the persisted per-item metrics
and the stored aggregates are then used to CHECK the result, never to
supply it.

**A DISAGREEMENT IS REFUSED, NEVER RENDERED.** If the rebuilt aggregate
does not match the stored one, or if the panel's own verdict does not
match the `passed` the gate actually recorded, this raises. A page that
quietly disagrees with the stored verdict is the exact defect two blind
judges found in the live emitters -- and here it would be worse, because
the row is the only record left of what the pipeline decided.

WHAT THE CHECKS COVER. Every stored aggregate is compared against its
rebuilt twin. Not every column: `sensitivity_results` also carries
`evaluation_from_utc`/`evaluation_to_utc`, which nothing here compares
because nothing here renders them -- `_identity()` builds a
`RunIdentity` with no window, so an evaluation span that disagreed with
the points would not reach a page to be wrong on. The
per-item lists are checked by the ENGINE's own builders, which refuse a
pair that disagrees at any position: `build_walk_forward_result()` on
index and both dates, `build_sensitivity_result()` on index, param_name
and offset.

That second one was added FOR this module. Until then it compared only
the two tuples' lengths while its docstring promised they "MUST
correspond point-for-point", and a mis-joined `grid_points_json` would
have drawn every degradation curve against the wrong parameter values
with every scored number on the page still correct -- the live path
cannot produce such a row, but this module rebuilds the two tuples from
two SEPARATE JSON columns, which is precisely how they could come apart.

**THE THRESHOLDS COME FROM THE CAMPAIGN'S OWN PINNED CONFIG**, read as a
MAPPING and never reconstructed into a config dataclass.
`CampaignRobustnessConfigRecord`'s docstring is explicit that those
columns are "never a round-trippable encoding" -- binding is by canonical
STRING equality. Reading declared values out of the mapping is not
round-tripping: `canonical_config_json()` is `dataclasses.asdict()`, so
every declared field is present under its own name. What this module
must never do is hand a rebuilt dataclass to anything that compares
canonical strings, and it does not: the mapping goes to the VIEW, which
reads thresholds by name and renders them.

A threshold the mapping does not carry is REFUSED rather than defaulted.
A missing threshold silently becomes an unscored context row, which
changes the panel's tally and therefore its verdict -- a downgrade the
operator cannot see.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from rtb.reporting.models import RunIdentity
from rtb.reporting.robustness import (
    MonteCarloView,
    SensitivityView,
    WalkForwardView,
    monte_carlo_view,
    sensitivity_view,
    walk_forward_view,
)

__all__ = [
    "STAGES",
    "CandidateNotFound",
    "MalformedRow",
    "RecallError",
    "StageNotRecorded",
    "recall_monte_carlo",
    "recall_sensitivity",
    "recall_view",
    "recall_walk_forward",
]

STAGES = ("walk-forward", "monte-carlo", "sensitivity")
"""The three stages this module can rebuild, in pipeline order."""

_TOLERANCE = 1e-9
"""How far a rebuilt aggregate may sit from its stored twin.

EFFECTIVELY AN EQUALITY CHECK, and the docstring said otherwise for one
review round: it claimed to absorb float re-association, a case that
cannot arise here. Both sides run the same arithmetic over the same list
in the same order -- the gate summed `positive_profits` left to right and
`build_walk_forward_result` sums the identical JSON array left to right,
and JSON round-trips float64 exactly. The tolerance is kept anyway
because it costs nothing and an equality comparison on floats is a
standing invitation to a future reader; it is not doing work today.
"""


class RecallError(RuntimeError):
    """A persisted row could not be turned into a view, and the reason.

    Always names what was missing or what disagreed. A caller sees this
    instead of a page, deliberately: every alternative here renders
    something the operator would read as a measurement.
    """


class StageNotRecorded(RecallError):
    """This candidate has no row for that stage.

    ORDINARY, and the reason it is its own type: a candidate rejected at
    walk-forward has no sensitivity row and never will, so `--stage all`
    should still write the page it does have and exit clean. Every OTHER
    `RecallError` means a row exists and contradicts itself, which is the
    failure this module exists to surface -- collapsing the two left a
    genuine contradiction exiting 0 whenever some other stage rendered.
    """


class CandidateNotFound(RecallError):
    """No candidate with that public id, or its campaign pinned no config.

    An INPUT error, not a contradiction: a typo'd `--candidate-id` would
    otherwise be reported once per stage and exit with the code that
    means "a persisted row disagrees with itself", which is a different
    and much more alarming statement than "check the id you typed".
    """


class MalformedRow(RecallError):
    """A row exists and cannot be read back into the model it serialises.

    Separate from a bare `RecallError` only so the reconstruction sites
    can convert the engines' own exceptions -- `TypeError` from a
    `**mapping` constructor, `FoldWindowError`, `GridSpecError` -- into
    this module's declared contract. Without it those escape every
    handler and abort the whole run with a traceback, which is the exact
    opposite of the per-stage skip the CLI documents.
    """


@contextlib.contextmanager
def _reconstructing(what: str) -> Iterator[None]:
    """Turn the engines' own construction errors into `MalformedRow`.

    A `**mapping` constructor raises `TypeError` for a missing or extra
    key, and `build_walk_forward_result`/`build_sensitivity_result` raise
    their own `FoldWindowError`/`GridSpecError` for a row that disagrees
    with itself -- an empty tuple, mismatched lengths, a fold whose index
    or dates do not line up with its window. None of those is a
    `RecallError`, so every one of them escaped both this module's
    contract and the CLI's per-stage handler and aborted the whole run
    with a traceback, writing nothing at all -- including for the stages
    that would have rendered perfectly.
    """
    try:
        yield
    except RecallError:
        raise
    except Exception as error:
        raise MalformedRow(f"{what} could not be read back: {error}") from error


# --------------------------------------------------------------------------
# reading the rows
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Row:
    """One candidate's identity, plus the campaign config pinned for it."""

    campaign_id: str
    candidate_id: str
    candidate_row_id: int
    symbol: str | None
    period: str | None
    design_id: str | None
    walk_forward: dict[str, Any]
    sensitivity: dict[str, Any]
    monte_carlo: dict[str, Any]


def _mapping(raw: str, what: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise RecallError(f"{what} is not readable JSON: {error}") from error
    if not isinstance(value, dict):
        raise RecallError(f"{what} is {type(value).__name__}, expected an object")
    return value


def _sequence(raw: str, what: str) -> list[Any]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise RecallError(f"{what} is not readable JSON: {error}") from error
    if not isinstance(value, list):
        raise RecallError(f"{what} is {type(value).__name__}, expected an array")
    return value


def _threshold(config: dict[str, Any], key: str, stage: str) -> float:
    """A declared threshold, or a refusal naming it.

    NOT `.get(key)`. An absent threshold makes its criterion an unscored
    context row, which changes how many criteria the panel judges and
    therefore what verdict it reaches -- a silent downgrade on the one
    surface the operator uses to check a stored verdict.
    """
    if key not in config:
        raise RecallError(
            f"the campaign's pinned {stage} config carries no {key!r}, so the page "
            "could not state the line that criterion was measured against -- "
            "refusing rather than rendering it unscored, which would change the "
            "panel's own verdict without saying so"
        )
    value = config[key]
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise RecallError(
            f"the campaign's pinned {stage} config has {key!r} = {value!r}, "
            "which is not a number"
        )
    return float(value)


def _strategy_identity(
    conn: sqlite3.Connection, strategy_id: str | None
) -> tuple[str | None, str | None]:
    """The symbol and timeframe a candidate's lineage declares.

    REFUSES TO GUESS when the lineage is ambiguous. `strategies` is
    `UNIQUE (strategy_id, version)`, so one lineage can carry several
    rows, and registering a new version with a different symbol or
    timeframe is permitted -- `bootstrap._refuse_if_identity_mismatch`
    compares only within one `(strategy_id, version)` pair. `candidates`
    carries no version, so nothing here can say WHICH row a recalled run
    belongs to.

    A bare `SELECT ... LIMIT 1` would therefore label the page with
    whichever row SQLite returned first, reintroducing the exact defect
    this lookup was added to close. When every version agrees the answer
    is unambiguous and is used; when they disagree the fields render as
    dashes, and `RunIdentity`'s own docstring is explicit that a visibly
    missing identity beats a plausible invented one on a report an
    operator judges a strategy by. `--symbol`/`--period` remain, so the
    ambiguous case is still labellable by a caller who knows.
    """
    if not strategy_id:
        return None, None
    rows = conn.execute(
        "SELECT DISTINCT symbol, timeframe FROM strategies WHERE strategy_id = ?",
        (strategy_id,),
    ).fetchall()
    if len(rows) != 1:
        return None, None
    return rows[0][0], rows[0][1]


def _load_row(conn: sqlite3.Connection, candidate_id: str) -> _Row:
    from rtb.storage.campaigns import (
        CampaignRepository,
        CampaignRobustnessConfigRepository,
        CandidateRepository,
    )
    from rtb.storage.strategy_designs import StrategyDesignRepository

    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as error:
        raise CandidateNotFound(
            f"no candidate {candidate_id!r} in this database"
        ) from error
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    config = CampaignRobustnessConfigRepository(conn).get(candidate.campaign_id)
    if config is None:
        raise CandidateNotFound(
            f"campaign {campaign.campaign_id!r} pinned no robustness config, so the "
            "thresholds these pages measure against were never recorded -- no stage "
            "can be rendered for any of its candidates"
        )
    # SYMBOL, PERIOD AND DESIGN ARE ALL REACHABLE, and an earlier draft
    # read all three off `Candidate` with a `getattr` default -- where
    # none of them exists. Every run therefore rendered dashes, and the
    # driver-emitted page for the SAME candidate carried EURUSD/D1, so
    # two rows in one index disagreed about what they were about.
    #
    # INSIDE THE GUARD. Both lookups can raise something that is not a
    # `RecallError`: `get_by_candidate()` raises `StrategyDesignStateError`
    # when a candidate has more than one design row, and a database at a
    # schema version below 015 has no `strategy_designs` table at all --
    # which `_read_only_connection` deliberately admits, since it proves
    # only that `candidates` exists and must not migrate. Unguarded, the
    # FIRST fix round's own failure mode came back on the one path all
    # three stages share: a traceback that writes nothing at all.
    with _reconstructing("this candidate's identity"):
        symbol, period = _strategy_identity(conn, candidate.lineage_strategy_id)
        design = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    return _Row(
        campaign_id=campaign.campaign_id,
        candidate_id=candidate.candidate_id,
        candidate_row_id=candidate.id,
        symbol=symbol,
        period=period,
        design_id=design.design_id if design else None,
        walk_forward=_mapping(config.walk_forward_json, "the pinned walk_forward config"),
        sensitivity=_mapping(config.sensitivity_json, "the pinned sensitivity config"),
        monte_carlo=_mapping(config.monte_carlo_json, "the pinned monte_carlo config"),
    )


def _identity(row: _Row, stage: str, overrides: RunIdentity | None) -> RunIdentity:
    """The report identity, from the persisted rows, with CLI overrides.

    Every field is READ FROM THE DATABASE -- symbol and period from the
    candidate's `strategies` row, the design id from its
    `strategy_designs` row -- so a recalled page carries the same
    identity as the driver-emitted page for the same candidate rather
    than disagreeing with it in the same index.

    The CLI flags remain, and take precedence, because a candidate whose
    strategy or design row is missing would otherwise be unlabelled
    forever. What is never done is INVENTING one: an absent value renders
    as a dash, which `RunIdentity`'s own docstring is explicit is better
    than a plausible guess on a report an operator judges a strategy by.
    """
    supplied = overrides or RunIdentity()
    return RunIdentity(
        symbol=supplied.symbol or row.symbol,
        period=supplied.period or row.period,
        campaign_id=row.campaign_id,
        candidate_id=row.candidate_id,
        design_id=supplied.design_id or row.design_id,
        stage=stage,
    )


# --------------------------------------------------------------------------
# the agreement checks
# --------------------------------------------------------------------------


def _agree(rebuilt: float, stored: float, what: str) -> None:
    if abs(rebuilt - stored) > _TOLERANCE:
        raise RecallError(
            f"{what} rebuilt from the persisted per-item metrics is {rebuilt!r}, but "
            f"the row records {stored!r} -- refusing to draw a page whose numbers "
            "disagree with the row it claims to be about"
        )


def _panel_verdict(view: object) -> bool:
    """The page's own rule: judged criteria only, and all of them passed.

    Mirrors `RTBCriteria.tally()` exactly as
    `test_reporting_gate_agreement.py` does. Kept here rather than
    imported from the test so this module's refusal does not depend on a
    test package being importable.
    """
    judged = [item for item in view.criteria if item.passed is not None]
    return bool(judged) and all(item.passed for item in judged)


def _check_verdict(view: object, stored_passed: bool, stage: str) -> None:
    """The panel must reach the verdict the gate actually recorded.

    This is the live emitters' `test_reporting_gate_agreement.py`
    guarantee, applied to a row instead of to a fresh result -- and here
    it is load-bearing rather than belt-and-braces: for a campaign that
    has already finished, this row is the only surviving record of what
    the pipeline decided, so a page disagreeing with it has no second
    source to be checked against.
    """
    panel = _panel_verdict(view)
    if panel is not stored_passed:
        raise RecallError(
            f"the {stage} panel computes {'cumple' if panel else 'no cumple'} while "
            f"the row records passed={stored_passed} -- the page and the gate "
            "disagree, which means one of the two is wrong and this refuses to "
            "guess which"
        )


# --------------------------------------------------------------------------
# walk-forward
# --------------------------------------------------------------------------


def recall_walk_forward(
    conn: sqlite3.Connection,
    candidate_id: str,
    *,
    identity: RunIdentity | None = None,
) -> WalkForwardView:
    from rtb.storage.campaigns import WalkForwardResultRepository
    from rtb.walkforward.models import FoldResult, FoldWindow, build_walk_forward_result

    row = _load_row(conn, candidate_id)
    record = WalkForwardResultRepository(conn).get(row.candidate_row_id)
    if record is None:
        raise StageNotRecorded(
            f"candidate {candidate_id!r} has no walk_forward_results row -- it never "
            "reached that stage, or the drive stopped before recording it"
        )

    windows_raw = _sequence(record.fold_windows_json, "fold_windows_json")
    metrics_raw = _sequence(record.fold_metrics_json, "fold_metrics_json")
    if not metrics_raw:
        raise MalformedRow("the walk_forward_results row records no fold metrics")
    with _reconstructing("the walk_forward_results row"):
        windows = tuple(FoldWindow(**window) for window in windows_raw)
        metrics = tuple(FoldResult(**metric) for metric in metrics_raw)
        result = build_walk_forward_result(windows, metrics)

    _agree(
        result.profitable_fold_fraction,
        record.profitable_fold_fraction,
        "the profitable-fold fraction",
    )
    _agree(
        result.max_fold_profit_share,
        record.max_fold_profit_share,
        "the largest fold's profit share",
    )

    config = _Thresholds(
        min_profitable_fold_fraction=_threshold(
            row.walk_forward, "min_profitable_fold_fraction", "walk_forward"
        ),
        max_fold_profit_share=_threshold(
            row.walk_forward, "max_fold_profit_share", "walk_forward"
        ),
    )
    view = walk_forward_view(result, config, _identity(row, "walk-forward", identity))
    _check_verdict(view, record.passed, "walk-forward")
    return view


@dataclass(frozen=True, slots=True)
class _Thresholds:
    """The declared lines a view measures against, and nothing else.

    NOT a rebuilt `WalkForwardConfig`/`SensitivityConfig`. Those carry
    dispatch settings this module has no business reconstructing, and
    `canonical_config_json()` is representation-sensitive, so a rebuilt
    dataclass handed to anything that canonicalizes would compare unequal
    to the campaign's own pin over an `int`-versus-`float` difference
    alone. The views read thresholds by name, so a small object carrying
    exactly the declared numbers is all they need -- and it cannot be
    mistaken for a config, because it is not one.
    """

    min_profitable_fold_fraction: float | None = None
    max_fold_profit_share: float | None = None
    min_robust_point_fraction: float | None = None
    ruin_threshold_pct: float | None = None
    criterion: object | None = None
    """The pinned sensitivity distribution criterion, when the campaign declared one."""


# --------------------------------------------------------------------------
# sensitivity
# --------------------------------------------------------------------------


def _pinned_sensitivity_criterion(pinned: dict[str, Any]) -> object | None:
    """The campaign's own distribution criterion, or None for a legacy pin.

    A malformed declaration is a MalformedRow, never a silent legacy reading.
    """
    raw = pinned.get("criterion") if isinstance(pinned, dict) else None
    if raw is None:
        return None
    from rtb.sensitivity.profile_config import DistributionCriterion

    if not isinstance(raw, dict):
        raise MalformedRow("the pinned sensitivity criterion is not an object")
    with _reconstructing("the pinned sensitivity criterion"):
        return DistributionCriterion(**raw)


def recall_sensitivity(
    conn: sqlite3.Connection,
    candidate_id: str,
    *,
    identity: RunIdentity | None = None,
) -> SensitivityView:
    from rtb.sensitivity.models import GridPoint, GridPointResult, build_sensitivity_result
    from rtb.storage.campaigns import SensitivityResultRepository

    row = _load_row(conn, candidate_id)
    record = SensitivityResultRepository(conn).get(row.candidate_row_id)
    if record is None:
        raise StageNotRecorded(
            f"candidate {candidate_id!r} has no sensitivity_results row -- it never "
            "reached that stage, or the drive stopped before recording it"
        )

    band = _threshold(
        row.sensitivity, "max_neighbor_profit_degradation", "sensitivity"
    )
    grid_raw = _sequence(record.grid_points_json, "grid_points_json")
    metrics_raw = _sequence(record.grid_metrics_json, "grid_metrics_json")
    if not metrics_raw:
        raise MalformedRow("the sensitivity_results row records no point metrics")
    with _reconstructing("the sensitivity_results row"):
        result = build_sensitivity_result(
            base_params=_mapping(record.base_params_json, "base_params_json"),
            grid_points=tuple(GridPoint(**point) for point in grid_raw),
            point_results=tuple(GridPointResult(**metric) for metric in metrics_raw),
            max_neighbor_profit_degradation=band,
        )

    _agree(
        result.robust_point_fraction,
        record.robust_point_fraction,
        "the robust-point fraction",
    )
    _agree(
        result.baseline_net_profit,
        record.baseline_net_profit,
        "the baseline's net profit",
    )

    # `max_neighbor_profit_degradation` is NOT on the thresholds object:
    # `sensitivity_view` never reads it, because the gate scores what
    # FRACTION of points stay inside that band and not the worst one, so
    # the criterion built from it carries no threshold. It is still read
    # above -- `build_sensitivity_result` needs it to compute the
    # fraction -- which is the whole distinction.
    config = _Thresholds(
        min_robust_point_fraction=_threshold(
            row.sensitivity, "min_robust_point_fraction", "sensitivity"
        ),
        criterion=_pinned_sensitivity_criterion(row.sensitivity),
    )
    view = sensitivity_view(result, config, _identity(row, "sensitivity", identity))
    _check_verdict(view, record.passed, "sensitivity")
    return view


# --------------------------------------------------------------------------
# monte carlo
# --------------------------------------------------------------------------


def _pinned_monte_carlo_config(pinned: dict[str, Any]) -> object:
    """The campaign's frozen `MonteCarloConfig`, risk policy and cost stress included.

    Any reconstruction failure -- an unknown policy version, a malformed or
    explicitly null policy, a field the dataclass refuses -- is a
    `MalformedRow`, never a fallback to the legacy reading. The rebuilt config
    must canonicalize back to the pinned identity, so nothing the engine
    would normalize differently is rendered as the campaign's own line.
    """
    from rtb.robustness.config import MonteCarloConfig
    from rtb.serialization import canonical_json_matches, canonical_monte_carlo_json

    with _reconstructing("the pinned monte_carlo config"):
        fields = dict(pinned)
        methods = fields.get("methods")
        if not isinstance(methods, list):
            raise MalformedRow(
                f"the pinned monte_carlo config has methods = {methods!r}, expected an array"
            )
        fields["methods"] = tuple(methods)
        config = MonteCarloConfig(**fields)
        for name in ("risk_policy", "cost_stress"):
            if name in pinned and getattr(config, name) is None:
                raise MalformedRow(
                    f"the pinned monte_carlo config carries {name} = null; a config with "
                    "no such declaration omits the key, so this pin is not canonical"
                )
        stored = json.dumps(pinned, sort_keys=True, separators=(",", ":"))
        if not canonical_json_matches(canonical_monte_carlo_json(config), stored):
            raise MalformedRow(
                "the pinned monte_carlo config does not re-canonicalize to its own "
                "identity once rebuilt"
            )
    return config


def recall_monte_carlo(
    conn: sqlite3.Connection,
    candidate_id: str,
    *,
    identity: RunIdentity | None = None,
) -> MonteCarloView:
    from rtb.robustness.models import MonteCarloResult
    from rtb.storage.campaigns import MonteCarloResultRepository

    row = _load_row(conn, candidate_id)
    record = MonteCarloResultRepository(conn).get(row.candidate_row_id)
    if record is None:
        raise StageNotRecorded(
            f"candidate {candidate_id!r} has no monte_carlo_results row -- it never "
            "reached that stage, or the drive stopped before recording it"
        )

    payload = _mapping(record.result_json, "result_json")
    # JSON has no tuple, and `MonteCarloResult` is `slots=True` frozen --
    # a list here builds an object that compares unequal to the one the
    # engine produced and is unhashable where the original was not.
    #
    # THE CONVERSION IS INSIDE THE GUARD, and a bare `tuple()` is not
    # enough: `methods: null` raised a raw `TypeError` past every handler,
    # and `methods: "cost"` silently became four fabricated method names
    # ('c','o','s','t') rendered on the page with no refusal at all.
    with _reconstructing("the monte_carlo_results row"):
        if "methods" in payload:
            methods = payload["methods"]
            # `null` INCLUDED. An earlier revision guarded with
            # `is not None and not isinstance(...)`, which let JSON null
            # through to a `MonteCarloResult(methods=None)` that renders
            # a page stating the simulation used no resampling methods at
            # all -- and `methods: null` is the very case the comment
            # above cites as the reason this guard exists.
            if not isinstance(methods, list):
                raise MalformedRow(
                    f"result_json has methods = {methods!r}, expected an array"
                )
            payload["methods"] = tuple(methods)
        # PRESENT IS NOT OMITTED (T4.2). An older result omits the key and
        # reads as "not recorded"; a stored `null` is a declared value that
        # does not match its contract. The dataclass cannot tell the two
        # apart (callers legitimately pass `distribution=None`), so the
        # persisted boundary refuses it, like a null pinned policy above.
        if "distribution" in payload and payload["distribution"] is None:
            raise MalformedRow(
                "result_json carries distribution = null; a result without a "
                "distribution omits the key"
            )
        result = MonteCarloResult(**payload)

    # `ruin_threshold_pct` is REFUSED like every other declared value,
    # not defaulted. It does not change the panel's verdict -- which is
    # what an earlier draft justified defaulting it on -- but it is
    # RENDERED: the page prints "tocar el {pct} del balance inicial", and
    # an absent key fell through to 0.0, stating that ruin meant touching
    # 0 % of the initial balance. A fabricated number presented as the
    # campaign's own declared line is worse than a refusal, and the
    # module docstring above claims no threshold is ever defaulted.
    config: object = _Thresholds(
        ruin_threshold_pct=_threshold(row.monte_carlo, "ruin_threshold_pct", "monte_carlo"),
    )
    # A DECLARED POLICY IS PART OF THE PIN, and the panel must judge with it:
    # the legacy thresholds object above drops it, so a policy PASS was
    # refused as a contradiction and a policy rejection was rendered on the
    # retired p90 criterion. The pin is rebuilt through the engine's own
    # dataclass and must re-canonicalize to the stored identity. An absent key
    # keeps the legacy object, so a page without a policy is unchanged.
    if "risk_policy" in row.monte_carlo or "cost_stress" in row.monte_carlo:
        config = _pinned_monte_carlo_config(row.monte_carlo)
    # A DECLARED COST STRESS is rendered from the STORED result's own record,
    # never recomputed; it must state exactly the pinned declaration, and a
    # record without a pin (or a pin without a record) is refused.
    pinned_stress = getattr(config, "cost_stress", None)
    recorded_stress = result.cost_stress
    if (pinned_stress is None) != (recorded_stress is None) or (
        pinned_stress is not None
        and (
            not isinstance(recorded_stress, dict)
            or recorded_stress.get("declaration") != pinned_stress.document()
        )
    ):
        raise MalformedRow(
            "the monte_carlo_results row's cost_stress record does not state the "
            "campaign's pinned cost-stress declaration"
        )
    # THE PROFIT BAND'S MARKER TOO, not only the drawdown's. The driver
    # supplies both; supplying one left the recalled page silently
    # showing LESS than the page it claims to reproduce, on one of the
    # three comparisons the Monte Carlo section exists to make.
    #
    # `monte_carlo_results.backtest_id` is the OOS backtest the gate
    # verified, so the net profit is one join away on the connection this
    # function already holds. A row with no backtest id renders without
    # the marker rather than against a fabricated one -- which is what
    # `real_net_profit=None` already means to the view.
    real_net_profit = None
    if record.backtest_id is not None:
        found = conn.execute(
            "SELECT total_net_profit FROM backtests WHERE id = ?", (record.backtest_id,)
        ).fetchone()
        if found is not None:
            real_net_profit = found[0]
    view = monte_carlo_view(
        result,
        config,
        _identity(row, "monte-carlo", identity),
        real_max_drawdown=record.real_max_drawdown,
        real_net_profit=real_net_profit,
    )
    _check_verdict(view, record.passed, "monte-carlo")
    return view


def recall_view(
    conn: sqlite3.Connection,
    candidate_id: str,
    stage: str,
    *,
    identity: RunIdentity | None = None,
) -> object:
    """Dispatch on stage, refusing an unknown one by name."""
    if stage == "walk-forward":
        return recall_walk_forward(conn, candidate_id, identity=identity)
    if stage == "sensitivity":
        return recall_sensitivity(conn, candidate_id, identity=identity)
    if stage == "monte-carlo":
        return recall_monte_carlo(conn, candidate_id, identity=identity)
    raise RecallError(f"unknown stage {stage!r} -- expected one of {', '.join(STAGES)}")
