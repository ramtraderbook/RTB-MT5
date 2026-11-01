"""The strategy attempt memory: what this factory has ALREADY tried,
read back so a session does not spend tokens, terminal time and a
campaign's budget re-walking a family it walked last week (change
`strategy-attempt-memory`).

WHAT IT ANSWERS, AND WHAT IT REFUSES TO ANSWER
==============================================

This module answers exactly one question -- **where have we already
looked** -- and is built so that it CANNOT answer the neighbouring one,
**what did we find there**.

The distinction is the whole design, so it is worth stating plainly.
A memory that reports COVERAGE ("this structure was tried 4 times; the
grid swept `period` over [10, 20] step 2.5") saves the operator and the
model real time and biases nothing: knowing where you have been does not
push you toward any particular cell. A memory that reports RESULTS ("the
best point was `period = 12`, PF 1.4") is a different object entirely --
it conditions the next search on data that search has already seen,
which inflates every metric downstream of it. That is not a matter of
degree or of discipline; it is the mechanism of overfitting, and this
project already spent four migrations building write-once guarantees
that a results-carrying memory would quietly route around.

`rtb.flow.fingerprint.strategy_fingerprint()` makes the coverage claim
meaningful: it hashes a design's STRUCTURE (symbol, timeframe,
evaluation timing, sizing mode, capability names, parameter name+type
pairs) and deliberately ignores every parameter VALUE. So a family
collides with itself under re-tuning, and "we already tried this" names
the neighbourhood rather than one cell. A memory keyed on exact
parameter values would produce the opposite and much worse behaviour --
telling an author "avoid this exact configuration" reliably pushes them
to the ADJACENT configuration, which is guided local search wearing an
anti-repetition costume.

THE RESULT TABLES THIS MODULE MAY NOT READ
==========================================

The queries below name FIVE tables and no others:

    strategy_designs             the attempts themselves + the fingerprint
    campaigns                    the public campaign_id and the DECLARED
                                 in-sample window
    candidates                   the public candidate_id, the state, and the
                                 optimization PASS COUNT (see below --
                                 it counts PASSED gates, not searches run)
    transition_log               which stage a rejection happened at
    campaign_robustness_configs  the DECLARED optimization axes

Every table holding a MEASUREMENT is absent, and absent on purpose:
`oos_results` above all -- the campaign's single write-once holdout look,
whose `metrics_json` reaching an authoring session would leak one
campaign's out-of-sample result into the design of the next, since the
fingerprint lookup spans campaigns by design -- and equally
`optimization_results` (whose `best_params_json` IS the winning cell),
`backtests`, `deals`, `monte_carlo_results`, `walk_forward_results`,
`sensitivity_results`, `approved_packages`, `audit_results`,
`baselines`, `candidate_backtests` and `backtest_openings`.

ONE COLUMN OF A SANCTIONED TABLE IS ALSO OFF LIMITS, AND IT IS THE MOST
IMPORTANT LINE IN THIS FILE
---------------------------------------------------------------------

`candidates.params_json` MUST NOT BE READ HERE. It looks like the
mint-time parameter values -- it is what `rtb.flow.minting` writes -- and
a draft of this module read it in order to report the CENTRE of each
prior search, which would have been genuinely useful coverage.

It is not the mint-time value. `rtb.campaign.optimization_gate`
OVERWRITES it with the optimizer's selected cell on every
`BACKTESTED -> OPTIMIZED` transition:

    new_params_json = _best_params_json(result)          # gate line ~448
    UPDATE candidates SET state = ?, optimization_passes = ?,
                          params_json = ? ...            # gate line ~467

-- the identical string it stores as `optimization_results.
best_params_json`. That module's own docstring states the intent plainly:
"once a candidate is `OPTIMIZED`, its canonical declared parameters
become the selected best point going forward".

The driver order is `BACKTESTED -> OPTIMIZED -> OUT_OF_SAMPLE_PASSED`, so
EVERY attempt that got far enough to be interesting -- everything
rejected at OOS, walk-forward, sensitivity or Monte Carlo -- carries the
winning cell in that column. Reading it would have handed an authoring
session the previous search's answer, across campaigns, under a key
labelled "coverage". Not reading `optimization_results` buys nothing
when the same value is duplicated into a table that is otherwise
legitimate to read.

So the axis coverage below is DECLARED-only: it comes from
`campaign_robustness_configs.optimization_json`, which is write-once, is
pinned before any candidate drives, and holds a search SPECIFICATION
rather than any search result. `DeclaredAxis` reports the axis name, its
step and its step count -- the SHAPE of the sweep, never a point in it.

THE DECLARED BOUNDS ARE NOT REPORTED EITHER, and they were, until a
reviewer showed they were an absolute coordinate in disguise.
`generate_optimization_grid()` REFUSES a grid whose extreme offsets fall
outside `min_value`/`max_value`, so knowing a grid ran proves
`min + n*step <= base <= max - n*step`; with tight bounds that interval
is a single value, and on a second optimization pass the base is the
previous pass's winner. Publishing the bounds beside
`reached_optimization` therefore reconstructed the selected cell from
two fields that are individually harmless. Nothing here now carries an
absolute position.

`test_storage_attempt_memory.py` scans this module's executable source
(comments and docstrings stripped by an AST pass, so this very
explanation does not trip it) for every table name above AND for
`params_json`, and fails if one appears. That check is the reason the
lists are written out in full.

What that scan CANNOT do is notice a measurement arriving through a
sanctioned table under a new column name -- which is exactly how the
`params_json` defect got in, and why the scan is one guard rather than
the guarantee. Before adding any column to these queries, establish
where it is written and by whom; "the repository that creates the row
writes it" is not enough, because the gate that rewrites `params_json`
is not that repository.

WHY THE REASON STRING IS CLASSIFIED, NEVER PASSED THROUGH
=========================================================

Because the SHIPPED DEFAULTS already carry measurements. This paragraph
originally claimed the opposite -- that the defaults were clean verdict
labels and only a caller-supplied `reason=` could smuggle a number in --
and that was wrong in the direction that matters. `rtb.campaign.pipeline`
writes, on `CANDIDATE_REJECTED` transitions:

    smoke:rejected:trades={trades}:min={min_smoke_trades}
    optimization:rejected:all_points_unprofitable:points={n}:min_trades={m}
    backtest:trades={total_trades}:net_profit={total_net_profit}

The first two are written on `CANDIDATE_REJECTED` transitions and ARE
read by this module's subqueries. The third is written on the
`SMOKE_TEST_PASSED -> BACKTESTED` edge, so it never reaches here -- an
earlier version of this paragraph cited it as the proof and was wrong
about which transition carries it. It is kept as the illustration it
is: the project puts net profit in reason strings, so the guard is not
hypothetical. The
caller-supplied override (`reason or "<stage>:<verdict>"` in every gate)
is a second channel on top, not the only one.

So the guard is load-bearing rather than defensive: `rejected_at_stage`
reports the token before the first `:`, and only when that token is in
`_KNOWN_STAGE_TOKENS`. Everything after the first colon is discarded
whatever it holds.


WHY THE TRIAL COUNT IS A COUNT(*), NOT A COLUMN
===============================================

`prior_trial_count` is `SELECT COUNT(*) FROM strategy_designs WHERE
fingerprint = ?`. It is deliberately not a maintained counter anywhere,
because a counter is only as honest as the code that increments it --
the open-source prior art for this problem either asks the CALLER to
supply the trial count (which makes it worthless as a guarantee) or
maintains a counter and then has to argue that nothing resets it.

Derived from the rows, it inherits their protections instead of needing
its own: `strategy_designs` is append-only (`strategy_designs_no_delete`,
migration 015), identity reuse via `INSERT OR REPLACE` is blocked
(`strategy_designs_no_reinsert_existing`), and the `fingerprint` column
itself is write-once against ANY status since migration 018's
`strategy_designs_fingerprint_immutable` -- which exists precisely
because, before it, a raw-SQL actor could rewrite a DRAFTED row's
fingerprint and make it vanish from this lookup.

Once a row exists WITH a fingerprint, nothing can lower the count
without a delete or a re-key the database refuses. What that does NOT
cover: `StrategyDesignRepository.draft()` takes `fingerprint: str | None
= None`, so an in-process caller can create a design that never enters
the count at all. Today the only production caller supplies one, which
is a fact about call sites rather than a structural guarantee, and it is
stated here rather than papered over.

WHAT THE COUNT COUNTS, EXACTLY: registered DESIGNS sharing a structural
fingerprint. It is deliberately NOT what the deflated Sharpe consumes --
`FamilyMemory.deflation_trial_count` sums parameter CONFIGURATIONS
instead, because a design's optimization pass sweeps a whole
cross-product grid and keeps the best cell, so counting the design as
one trial understates the search by the size of the grid. The ceiling on
that grid is 2000 points, so the understatement was not a rounding
error.

Both numbers stay on the object because they answer different
questions. `prior_trial_count` is how many times this STRUCTURE was
registered -- the anti-repetition question an operator asks. The
configuration sum is how many parameter settings were evaluated -- the
multiple-testing question a statistic asks. Neither is a substitute for
the other, and `rtb.analytics.sharpe` documents from its own side which
one it consumes.

The configuration count is recoverable inside the coverage boundary
because `n_steps` is a DECLARATION in the write-once config already read
here: `prod(2 * n_steps + 1)` needs no measurement.

`configuration_count` -- the sum of those grid sizes -- is the value
every statistic in this project reads. `prior_trial_count` stays beside
it as the anti-repetition answer, and nothing statistical consumes it.

READ-ONLY, AND NEVER A GATE
===========================

Every statement here is a `SELECT`. Nothing in this module writes, and
nothing in it blocks: a match is data, exactly as
`prior_attempts_for()` has been since migration 017.

It must also never be wired into a gate, and the reason is a property
this codebase already values rather than a preference. Gates in
`rtb.campaign` are per-candidate and their verdicts are pure functions
of that candidate's own measurements -- `rtb.flow.verification` states
the same principle for itself ("the verdict is a pure function of design
+ observed records, never of ceiling history"). The trial count is
per-FAMILY and spans campaigns, so a gate consuming it would make one
campaign's verdict depend on another campaign's history, and would give
a different answer for the same candidate tomorrow. The correct use is
to FREEZE the count as evidence at the moment of a decision -- a fact
about what was known when the decision was taken.

THERE IS A PRODUCTION CONSUMER NOW, and this paragraph claimed there
was none for one commit after there was. `rtb.orchestrator.driver`
reads `prior_trial_count()` at each of its three backtest emission
points and hands it to `rtb.reporting.search_cost`, which renders the
deflated figure in the operator's terminal block and on the backtest
page. That is the frozen-at-a-moment use this section argues for: the
count is stamped into a report when the measurement is taken, not
queried again afterwards.

Still absent, deliberately: no gate reads it, the index sidecar does not
carry it, and the mandated metric table does not either -- the block
sits beside that table rather than inside it.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass

__all__ = [
    "SATURATION_ATTEMPT_FLOOR",
    "AttemptMemoryRepository",
    "DeclaredAxis",
    "FamilyMemory",
    "PriorAttempt",
]

SATURATION_ATTEMPT_FLOOR = 3
"""Attempts on one family, with none approved, before `FamilyMemory.
is_saturated` turns `True`.

THREE, and the reasoning is the same shape as `rtb.flow.semantics`'
`MINIMUM_VERIFIED_MATCHING_BARS`: one attempt is a try, two is a
repetition, three is a repetition that survived a deliberate retry. It
is a prompt to think, never a gate -- nothing anywhere refuses work on
the basis of it, and `attempt_count`/`approved_count` are always
available beside it so a reader can form their own view instead of
inheriting this constant's."""

_KNOWN_STAGE_TOKENS = frozenset(
    {
        "approval",
        "backtest",
        "compile",
        "generation",
        "limit",
        "montecarlo",
        "oos",
        "optimization",
        "sensitivity",
        "screening",
        "smoke",
        "walkforward",
        "walk_forward",
        "winner-revalidation",
    }
)
"""The stage tokens `_classify_stage()` will pass through, drawn from the
reason prefixes the gates and the state machine actually write.

A token absent here yields `None` rather than being reported verbatim.
That direction is deliberate: an unrecognised reason is far more likely
to be a caller-supplied free-text string (the only kind that could carry
a measurement) than a stage this set forgot, and losing a label costs a
line of context while passing one through costs the guarantee."""

_POST_OPTIMIZATION_STATES = frozenset(
    {
        "OPTIMIZED",
        "OUT_OF_SAMPLE_PASSED",
        "WALK_FORWARD_PASSED",
        "SENSITIVITY_PASSED",
        "MONTE_CARLO_PASSED",
        "APPROVED_FOR_DEMO",
        "CANDIDATE_POSITIVE_INCONCLUSIVE",
    }
)
"""States a candidate can only hold once its optimization grid actually
ran, so `PriorAttempt.reached_optimization` can separate a DECLARED sweep
from an EXECUTED one.

`CANDIDATE_REJECTED` is deliberately ABSENT even though many rejections
happen after optimization: it is reachable from every state, including
`GENERATED`, so it says nothing on its own. `rejected_from_state` is the
field that answers where a rejected attempt actually got to.

Pinned against `rtb.campaign.states.CandidateState` by the same test as
`_TERMINAL_CANDIDATE_STATES` below, for the same reason."""

_CANDIDATE_STATES = frozenset(
    {
        "IDEA",
        "GENERATED",
        "COMPILED",
        "SMOKE_TEST_PASSED",
        "BACKTESTED",
        "OPTIMIZED",
        "OUT_OF_SAMPLE_PASSED",
        "WALK_FORWARD_PASSED",
        "SENSITIVITY_PASSED",
        "MONTE_CARLO_PASSED",
        "APPROVED_FOR_DEMO",
        "CANDIDATE_REJECTED",
        "CANDIDATE_POSITIVE_INCONCLUSIVE",
    }
)
"""Every candidate state, restated locally so `rejected_from_state` can
be FILTERED rather than echoed.

`transition_log.from_state` is `TEXT NOT NULL` with no CHECK, and
`TransitionLogRepository.append()` takes a plain `str`. No production
writer emits a non-enum value today -- `machine.transition()` passes
`current.value` -- so this is defence in depth rather than a live leak.
It is applied anyway because the sibling column one over (`reason`) is
classified for exactly this reason, and an asymmetry nobody can justify
is how the next unvalidated field gets waved through.

It stopped being merely cosmetic when `reached_optimization` began
reading this value: an unrecognised `from_state` must not silently
answer a question about whether a grid ran.

Pinned against `rtb.campaign.states.CandidateState` by the same test as
the two subsets below."""

_KNOWN_FAILURE_STAGES = frozenset({"structural", "compile", "static", "smoke", "semantic"})
"""The five `rtb.flow.generation.GenerationStage` members, restated for
the same reason and pinned by the same test.

`strategy_designs.failure_stage` is a caller-supplied `str` with no
constraint anywhere, and it reaches the MCP payload. It has NO
production writer today (`record_generation_failure()` is driven from
tests only), which is exactly why an allow-list is cheap now and awkward
later: whatever eventually writes it will be written against whatever
this accepts."""

_POST_OPTIMIZATION_STAGE_TOKENS = frozenset(
    {
        "optimization",
        "oos",
        "walkforward",
        "walk_forward",
        "sensitivity",
        "montecarlo",
        "approval",
        "winner-revalidation",
    }
)
"""Rejection stages a candidate can only reach once its grid has run.

`optimization` is the one that DOES work today: that rejection leaves
from `BACKTESTED`, so the state genuinely cannot answer and the stage
must.

THE OTHER SIX ARE DEFENCE IN DEPTH, and an earlier version of this
docstring oversold them as closing a live under-count. They cannot,
against production data: `rejected_from_state` and the rejection reason
are read from the SAME subquery row, so a missing row nulls both and the
stage rescues nothing, and a non-enum `from_state` has no production
writer (see `_CANDIDATE_STATES`). They are kept because each is
reachable only from a post-grid state, so consulting them can never be
WRONG, and because `_classify_state()` is exactly the kind of filter
that turns a future unrecognised value into a lost answer."""

_MEASURED_STATES = frozenset({"BACKTESTED"}) | _POST_OPTIMIZATION_STATES
"""States reachable only once a real in-sample backtest has run.

`BACKTESTED` is the floor and `SMOKE_TEST_PASSED` is deliberately below
it: a smoke run is a liveness check over a handful of bars, not a
measurement of the strategy. Everything past `BACKTESTED` implies it
transitively."""

_TERMINAL_CANDIDATE_STATES = frozenset(
    {"APPROVED_FOR_DEMO", "CANDIDATE_REJECTED", "CANDIDATE_POSITIVE_INCONCLUSIVE"}
)
"""Restated locally rather than imported from `rtb.campaign.states`.

`rtb.storage` may not import `rtb.campaign`: that package's own
`__init__` eagerly re-exports the gates, which reach `rtb.tester`, and
this module is imported by `rtb.flow.authoring` on the MCP path. The
same leaf-safety constraint already shapes `rtb.serialization`,
`rtb.reports_root` and `rtb.identifiers`.

A restatement drifts silently, so it is pinned:
`test_storage_attempt_memory.py` imports BOTH this set and
`CandidateState` and asserts every member here is a real state and that
the two terminal states are exactly these."""


@dataclass(frozen=True)
class DeclaredAxis:
    """One parameter axis a prior attempt's campaign DECLARED it would
    search: the SHAPE of the sweep, never a point in it.

    RELATIVE, deliberately, and this is the correction that matters most
    in this module. An earlier draft also reported the absolute window
    (`centre`/`low`/`high`) by reading the candidate's `params_json` as
    the mint-time centre. `rtb.campaign.optimization_gate` overwrites
    that column with the optimizer's SELECTED cell, so for every attempt
    past `OPTIMIZED` the "centre" was the previous search's answer and
    the window was recoverable as `(low + high) / 2`. The module
    docstring records the whole defect; the remedy is that no absolute
    position appears here at all.

    So an axis says "`fast_period` was swept +/- 2 steps of 2.0" and
    never says where those steps started, nor what bounded them -- the
    declared bounds were removed for the same reason, being absolute
    coordinates that a successful grid pins the base against. That is
    enough to recognise a family whose parameters have already been
    explored, and not enough to aim at anything.

    `step`/`n_steps` come from `OptimizationAxis`; the grid varies each
    axis over offsets `-n_steps..+n_steps` around its base value
    (`rtb.optimization.grid.generate_optimization_grid()`), so the sweep
    spans `2 * n_steps + 1` points per axis.

    DECLARED, not necessarily EXECUTED. The row is pinned per CAMPAIGN
    before any candidate drives, so an attempt that never got past
    `DRAFTED` -- or died at compile or smoke -- still reports its
    campaign's axes. `PriorAttempt.reached_optimization` says whether a
    sweep can actually have happened; read the two together."""

    name: str
    step: float
    n_steps: int


@dataclass(frozen=True)
class PriorAttempt:
    """One earlier design sharing the queried structural fingerprint.

    A superset of `rtb.storage.strategy_designs.PriorAttemptRecord`,
    which stays exactly as it is: it is the Slice-5 contract that
    `register_strategy_design()` and `check_prior_attempts()` have
    returned since migration 017, and widening it in place would change
    a payload shape callers already parse.

    `campaign_id` is the PUBLIC campaign slug, so the attempt is
    identifiable across a database restore (the same
    public-identifier-over-integer-key discipline `rtb.campaign.manifest`
    holds).

    `candidate_state` is the candidate's CURRENT state and is the only
    place an out-of-sample outcome appears -- as a state name, i.e. a
    VERDICT (`OUT_OF_SAMPLE_PASSED`, `CANDIDATE_REJECTED`), never as a
    measurement. That much was already visible through
    `prior_attempts_for()` before this module existed.

    `rejected_at_stage` is a classified token, never a raw reason string
    (module docstring, "why the reason string is classified")."""

    design_id: str
    campaign_id: str
    campaign_train_start_utc: str
    campaign_train_end_utc: str
    generation_outcome: str
    failure_stage: str | None
    candidate_id: str | None
    candidate_state: str | None
    rejected_from_state: str | None
    rejected_at_stage: str | None
    optimization_passes: int
    recorded_at: str
    declared_axes: tuple[DeclaredAxis, ...]

    @property
    def is_terminal(self) -> bool:
        """Whether this attempt reached a terminal candidate state.

        `False` for an attempt that never minted a candidate at all
        (`candidate_state is None`) -- a `DRAFTED` row that was never
        finalized is unfinished, not concluded."""
        return self.candidate_state in _TERMINAL_CANDIDATE_STATES

    @property
    def reached_optimization(self) -> bool | None:
        """Whether this attempt got far enough for its declared axes to
        have actually been swept.

        `DeclaredAxis` describes a campaign-level SPECIFICATION, pinned
        before any candidate drives, so an attempt that died at compile
        reports axes no grid ever visited. Telling an operator "this
        window was already swept" about a search that never ran would
        make them skip work nobody did -- the exact opposite of what
        this memory is for.

        READ `rejected_from_state` FIRST WHEN THE ATTEMPT WAS REJECTED,
        and the reason is a defect a first version of this property had.
        A gate rejection overwrites `candidates.state` with
        `CANDIDATE_REJECTED` whatever the candidate had reached, so
        testing the CURRENT state alone answered `False` for every
        attempt driven to Monte Carlo and turned down there -- which is
        the most-driven, most-informative set this memory holds, and
        precisely the population the module docstring calls interesting.
        That is the same false statement as the one above, inverted and
        just as expensive: the operator is told nothing was swept and
        re-spends a full cross-product grid of real terminal backtests.

        `None`, never `False`, whenever the question cannot be answered
        AND no recorded pass settles it: no candidate was ever minted;
        the attempt is `CANDIDATE_REJECTED` with no usable transition row
        to say where from; or it sits at `BACKTESTED`, where a grid may
        have run and left no trace (see the branch below). The
        qualification matters -- `optimization_passes > 0` is checked
        before the last two, so either can return `True` instead. `False`
        is a positive claim that no sweep happened, and this module does
        not make positive claims it cannot support."""
        if self.candidate_state is None:
            return None
        if self.candidate_state == "CANDIDATE_REJECTED":
            # THE OPTIMIZATION REJECTION LEAVES FROM `BACKTESTED`, and
            # missing that was this property's second wrong answer.
            # `record_optimization_rejection()` fires when EVERY point of
            # a fully measured grid came back unprofitable -- so the most
            # expensive sweep a candidate can run is also the one whose
            # `from_state` sits BEFORE `OPTIMIZED` in the state machine.
            # Reading the state alone therefore reported "never swept"
            # for a candidate that had just spent a hundred real
            # backtests, and the same row said `rejected_at_stage ==
            # 'optimization'` beside it: one object, two contradictory
            # answers. The stage is the authority here precisely because
            # the state cannot be.
            if self.rejected_at_stage in _POST_OPTIMIZATION_STAGE_TOKENS:
                return True
            if self.optimization_passes > 0:
                return True
            if self.rejected_from_state is None:
                return None
            return self.rejected_from_state in _POST_OPTIMIZATION_STATES
        if self.candidate_state in _POST_OPTIMIZATION_STATES:
            return True
        if self.optimization_passes > 0:
            # A recorded pass is proof on its own, whatever the state
            # says. Reaching here means the state is not post-optimization
            # while the column counts a completed one.
            return True
        if self.candidate_state == "BACKTESTED":
            # UNKNOWABLE, and answering `False` here was a positive claim
            # this module cannot support. The driver's INCONCLUSIVE stop
            # -- a `NoSelectablePointError` that is not the
            # all-unprofitable case: degenerate drawdown, too few trades,
            # a non-finite score -- leaves the candidate persisted at
            # `BACKTESTED` with NO transition row, AFTER dispatching the
            # whole grid as real terminal backtests. A candidate that
            # simply has not been driven past its in-sample run sits in
            # exactly the same place. Nothing distinguishes them here, so
            # neither answer is honest and `None` is the truth.
            return None
        return False

    @property
    def spent_measurement(self) -> bool:
        """Whether this attempt ran at least one real in-sample backtest.

        By CURRENT state when it is not a rejection, and by the state the
        rejection CAME FROM otherwise -- `CANDIDATE_REJECTED` overwrites
        the state whatever the candidate reached, the same trap
        `reached_optimization` documents. `reached_optimization` is
        consulted too, because the all-points-unprofitable rejection
        leaves from `BACKTESTED` and is a fully measured grid."""
        if self.reached_optimization:
            return True
        state = (
            self.rejected_from_state
            if self.candidate_state == "CANDIDATE_REJECTED"
            else self.candidate_state
        )
        return state in _MEASURED_STATES

    @property
    def search_breadth(self) -> int:
        """How many parameter configurations this attempt evaluated, for
        multiple-testing purposes: its grid size when a sweep is known to
        have happened, else `1`.

        NEVER ZERO. An attempt that swept nothing still looked at the
        family once -- it chose a structure, ran it and stopped -- and a
        zero would erase it from the count entirely. `FamilyMemory.
        deflation_trial_count` sums this, so a floor of one is what makes
        the sum degrade to the old design count when no grid ever ran
        rather than to nothing at all."""
        return self.declared_grid_points or 1

    @property
    def declared_grid_points(self) -> int | None:
        """How many parameter configurations this attempt's campaign
        DECLARED its grid would visit: `prod(2 * n_steps + 1)` over the
        declared axes, matching
        `rtb.optimization.grid.generate_optimization_grid()`'s own
        cross-product arithmetic.

        A known fixed plan -- no declared axes and a reached optimization
        stage -- reports one point per pass, with the same one-pass floor
        as an all-points-unprofitable grid. `None` when optimization is
        unreached or unknown, because the memory cannot claim a grid ran.

        WHY THIS IS HERE. `prior_trial_count` counts registered DESIGNS,
        and one pass over a grid arrives as `1` under that reading --
        the largest bias the deflated statistic used to carry, since the
        ceiling on a grid is 2000 cells. A draft of that docstring implied the honest
        count was unobtainable inside the coverage boundary. It is
        partly obtainable, and saying otherwise would document a CHOICE
        as a structural limit -- this repository's signature defect,
        pointed inward. `n_steps` is a DECLARATION living in the
        write-once config this module already reads; no measurement is
        involved.

        IT IS NOW FOLDED IN. This paragraph used to say the opposite --
        that exposing it beside the design count was right until a
        production consumer existed to validate the choice. The consumer
        arrived (the operator's report), the choice was made, and
        `FamilyMemory.configuration_count` sums this across the family.
        The property stays public because a per-attempt breadth is worth
        reading on its own; it is no longer an alternative awaiting a
        decision."""
        if not self.reached_optimization:
            return None
        per_pass = 1
        for axis in self.declared_axes:
            per_pass *= 2 * axis.n_steps + 1
        # MULTIPLIED BY THE PASS COUNT, because `CandidateState` permits
        # `OPTIMIZED -> OPTIMIZED` and a campaign's `max_optimization_
        # passes` limit exists precisely to bound how many times that
        # self-edge is taken. Reporting one pass's worth for an attempt
        # that ran three understates the search by a factor of three --
        # in the flattering direction, which is the one this whole
        # property exists to correct.
        #
        # WHAT THAT COLUMN ACTUALLY COUNTS, stated precisely because a
        # first version of this comment called it "a count of searches"
        # and it is not: `optimization_gate.py`'s single writer sits in
        # the PASSING path, so it counts optimization gates that PASSED.
        # A grid that ran and was rejected outright contributes zero --
        # which is why the floor below exists rather than being caution.
        #
        # It is still coverage rather than a result, and the reason is
        # that the pass/fail distinction is ALREADY in this payload:
        # `rejected_at_stage == "optimization"` says every measured point
        # was unprofitable, and `candidate_state` says so for every
        # attempt that was not rejected. The count adds how many times,
        # never how well.
        #
        # `max(1, ...)` covers the attempt that never reached `OPTIMIZED`
        # at all: `record_optimization_rejection()` drives
        # `BACKTESTED -> CANDIDATE_REJECTED` and increments nothing, so a
        # fully measured grid sits at 0. Not "past OPTIMIZED with the
        # column at 0", which an earlier version of this comment said and
        # which cannot happen -- the gate writes the state and the count
        # in one UPDATE. One pass is the floor because we only reach here
        # when `reached_optimization` is already true.
        return per_pass * max(1, self.optimization_passes)


@dataclass(frozen=True)
class FamilyMemory:
    """Everything known about one structural family, as one object.

    `prior_trial_count` counts `strategy_designs` rows and is derived
    independently of `attempts`, so no filter on that list can narrow
    it.

    `configuration_count` NO LONGER HAS THAT PROPERTY, and the sentence
    here used to claim it for both. It sums over `attempts`, which comes
    from a query that INNER-JOINs `campaigns` -- so a design row whose
    campaign row does not resolve is counted by `prior_trial_count` and
    absent from the sum. The two can therefore disagree, and the
    disagreement runs in the FLATTERING direction: fewer configurations
    means a lower selection bar. Nothing in production produces that
    state (a design's `campaign_id` is a foreign key set at draft time),
    but a future filter on `attempts` would silently lower a statistic's
    bar, which is exactly what the independence property existed to
    prevent."""

    fingerprint: str
    prior_trial_count: int
    attempts: tuple[PriorAttempt, ...]

    @property
    def configuration_count(self) -> int:
        """Every parameter configuration this family has already
        evaluated -- each attempt's grid size, or 1 where it swept
        nothing.

        THE BARE SUM, with no allowance for the run being assessed. It
        stands to `deflation_trial_count` exactly as `prior_trial_count`
        stands to it, and for the same reason: whether the current run
        is already IN the attempts list depends on WHEN you ask.

        `rtb.flow.authoring` reads the memory BEFORE drafting its row,
        so nothing represents the design being registered and
        `deflation_trial_count` adds it back. `rtb.orchestrator.driver`
        reads it at REPORT time, when the row exists and its breadth is
        already inside this sum -- so it must use THIS property, and
        adding one there would charge the same design twice."""
        return sum(attempt.search_breadth for attempt in self.attempts)

    @property
    def deflation_trial_count(self) -> int:
        """The `trial_count` to hand
        `rtb.analytics.sharpe.deflated_sharpe_ratio()`: every parameter
        CONFIGURATION this family has evaluated, plus the run being
        assessed.

        COUNTS CONFIGURATIONS, NOT DESIGNS, and that change is the whole
        point of this property. A design's optimization pass sweeps a
        full cross-product grid and keeps the best cell, so counting the
        design as one trial is counting a hundred hands of cards as one
        visit to the casino. The deflated figure was documented as
        under-correcting for exactly this reason, and the gap grows with
        the grid: at the old 100-point ceiling it understated the search
        a hundredfold, and the ceiling is now 2000.

        Each prior attempt contributes `declared_grid_points` when its
        grid is known to have run, and `1` otherwise -- a design drafted,
        or compiled and abandoned, is still one look at the family even
        though it swept nothing. `declared_grid_points` is `None` both
        when no grid ran AND when whether one ran is unknowable, and both
        collapse to 1 here. That is the EVIDENTIAL reading, not the
        conservative one, and calling it conservative -- as a first
        draft did -- gets the direction backwards: for a selection BAR,
        counting fewer configurations LOWERS the bar, which flatters the
        run. The justification is about evidence rather than caution:
        deflating against configurations nobody can show were evaluated
        would charge a search that may never have happened. The cost is
        real and is disclosed here rather than dressed as prudence --
        the unknowable case is precisely the one this module documents
        as a possibly-fully-dispatched grid that left no transition
        row.

        The `+ 1` for the run being assessed survives unchanged, and the
        reason it is a property rather than each call site's arithmetic
        also survives: the off-by-one is silent and always flatters.
        Deflating a first-ever run against `0` returns `None` (there is
        no maximum over an empty search), and the run being measured is
        itself a draw.

        STILL AN UNDERCOUNT, disclosed rather than claimed closed. The
        run being assessed contributes 1 even when it is itself the
        selected point of a grid that has just been swept, because at
        report time its own pass is not yet recorded. `rtb.analytics.
        sharpe` documents the remaining biases and their mixed sign."""
        return self.configuration_count + 1

    @property
    def attempt_count(self) -> int:
        """Prior attempts this lookup could describe in full."""
        return len(self.attempts)

    @property
    def approved_count(self) -> int:
        """Prior attempts that reached `APPROVED_FOR_DEMO`."""
        return sum(1 for attempt in self.attempts if attempt.candidate_state == "APPROVED_FOR_DEMO")

    @property
    def rejected_count(self) -> int:
        """Prior attempts that reached `CANDIDATE_REJECTED`."""
        return sum(
            1 for attempt in self.attempts if attempt.candidate_state == "CANDIDATE_REJECTED"
        )

    @property
    def generation_failed_count(self) -> int:
        """Prior attempts that never produced a candidate because
        generation itself failed -- a fact about the CODE, carrying no
        market information at all, and the single most directly reusable
        thing in this whole object."""
        return sum(
            1 for attempt in self.attempts if attempt.generation_outcome == "GENERATION_FAILED"
        )

    @property
    def unfinished_count(self) -> int:
        """Prior attempts that neither failed generation nor reached a
        terminal candidate state -- drafted or minted and then left."""
        return sum(
            1
            for attempt in self.attempts
            if attempt.generation_outcome != "GENERATION_FAILED" and not attempt.is_terminal
        )

    @property
    def is_saturated(self) -> bool:
        """Advisory: at least `SATURATION_ATTEMPT_FLOOR` prior attempts
        and none approved. Never consulted by any gate."""
        return self.attempt_count >= SATURATION_ATTEMPT_FLOOR and self.approved_count == 0

    @property
    def measured_count(self) -> int:
        """Prior attempts that SPENT REAL BACKTESTS on this family.

        The predicate the operator protocol's stop rule reads, and it
        exists because the two obvious ones are wrong in opposite
        directions. `prior_trial_count` counts every registered design,
        including one that never compiled -- stopping on that interrupts
        the operator over the session's own failed retry.
        `approved_count + rejected_count` count TERMINAL states only, so
        they miss an attempt parked at `OUT_OF_SAMPLE_PASSED` or
        `MONTE_CARLO_PASSED`, which has already spent its campaign's
        write-once holdout look and a full optimization grid and is the
        most expensive thing this memory can report.

        `BACKTESTED` is the floor: that is the first state reachable only
        by running a real in-sample backtest."""
        return sum(1 for attempt in self.attempts if attempt.spent_measurement)

    @property
    def declared_axis_names(self) -> tuple[str, ...]:
        """Every distinct parameter name any prior attempt's campaign
        declared it would search, sorted.

        DECLARED across all attempts, including ones that never ran a
        grid. For the narrower "actually swept" reading, see
        `swept_axis_names` below -- the two are separate because a
        campaign pins its axes before any candidate drives."""
        return tuple(
            sorted({axis.name for attempt in self.attempts for axis in attempt.declared_axes})
        )

    @property
    def swept_axis_names(self) -> tuple[str, ...]:
        """Every distinct parameter name that an attempt which actually
        REACHED optimization declared, sorted.

        This is the one to quote at an operator. Telling someone an axis
        "was already swept" when the only attempt naming it died at
        compile would make them skip work nobody did."""
        return tuple(
            sorted(
                {
                    axis.name
                    for attempt in self.attempts
                    if attempt.reached_optimization
                    for axis in attempt.declared_axes
                }
            )
        )


def _classify_stage(reason: str | None) -> str | None:
    """The stage token of an audit `reason`, or `None`.

    Splits on the FIRST `:` and passes the prefix through only if it is
    in `_KNOWN_STAGE_TOKENS`. A reason with no `:` is tested whole, so a
    bare `oos` classifies while a sentence does not."""
    if reason is None:
        return None
    token = reason.split(":", 1)[0].strip().lower()
    if token == "operator" and reason.split(":", 2)[1:2] == ["screening-rejected"]:
        return "screening"
    return token if token in _KNOWN_STAGE_TOKENS else None


def _classify_state(state: str | None) -> str | None:
    """`state` when it is a real candidate state, else `None`.

    The same allow-list discipline `_classify_stage()` applies to
    `reason`, and now load-bearing rather than tidy:
    `reached_optimization` reads `rejected_from_state`, so an
    unrecognised value must not be able to answer whether a grid ran."""
    return state if state in _CANDIDATE_STATES else None


def _classify_failure_stage(stage: str | None) -> str | None:
    """`stage` when it is a known generation stage, else `None`.

    Closes the asymmetry the module docstring argued for `reason` alone.
    A free-text field beside a classified one on the same payload is the
    gap the next writer walks through."""
    if stage is None:
        return None
    normalized = stage.strip().lower()
    # The NORMALIZED value is returned, not the original. `_classify_stage()`
    # one function up already does this, and returning the original here
    # would let `" SMOKE "` pass the allow-list and then be published as a
    # value that is not a member of it -- two guards added for one stated
    # reason behaving differently.
    return normalized if normalized in _KNOWN_FAILURE_STAGES else None


def _coerce_number(value: object) -> float | None:
    """`value` as a float when it is a real, finite number.

    `bool` is refused explicitly: it is a subclass of `int` in Python, so
    a JSON `true` would otherwise silently become a `1.0` step.

    Still used for `step` alone now that the declared bounds are no
    longer reported; kept rather than inlined because the guards below
    are the ones a future field would need.

    `float()` is guarded rather than trusted. A Python `int` has no
    magnitude bound and JSON carries arbitrary-precision integers, so
    `float(10**400)` raises `OverflowError` -- which derives from
    `ArithmeticError` and would escape every `except` clause on the MCP
    authoring boundary, crossing a tool surface documented never to leak
    a raw exception. `rtb.optimization.config._is_finite_number` already
    guards the identical hazard; this mirrors it."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _declared_axes(optimization_json: str | None) -> tuple[DeclaredAxis, ...]:
    """Build the declared-axis shape for one attempt's campaign.

    Takes ONLY the campaign's write-once config. It deliberately does not
    take the candidate's parameters -- see `DeclaredAxis` and the module
    docstring for why that argument was removed rather than guarded.

    An absent or malformed config yields `()` rather than raising. That
    is the right failure mode for an advisory read: a campaign that
    pinned no robustness config, or a config written by a future shape
    this parser does not know, should cost the caller a line of context,
    never an exception on a path whose whole purpose is to save time."""
    if not optimization_json:
        return ()
    try:
        config = json.loads(optimization_json)
    except (TypeError, ValueError):
        return ()
    if not isinstance(config, dict):
        return ()
    declared = config.get("axes")
    if not isinstance(declared, list):
        return ()

    axes: list[DeclaredAxis] = []
    for entry in declared:
        if not isinstance(entry, dict):
            return ()
        name = entry.get("name")
        step = _coerce_number(entry.get("step"))
        n_steps = entry.get("n_steps")
        if not isinstance(name, str) or step is None:
            return ()
        if isinstance(n_steps, bool) or not isinstance(n_steps, int) or n_steps < 1:
            # A SKIPPED ENTRY POISONS THE WHOLE SET, never just itself.
            # `declared_grid_points` multiplies over the survivors, so a
            # two-axis config with one unparseable entry would publish a
            # confident 5 where the real grid was 15 -- a wrong number,
            # which is worse than the absent one this parser promises
            # everywhere else.
            return ()
        axes.append(DeclaredAxis(name=name, step=step, n_steps=n_steps))
    return tuple(axes)


class AttemptMemoryRepository:
    """Read-only reader over the five tables named in the module
    docstring. Holds a connection, issues `SELECT`s, writes nothing."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def prior_trial_count(self, fingerprint: str | None) -> int:
        """How many `strategy_designs` rows already carry `fingerprint`.

        `0` for `None` without querying -- a design with no fingerprint
        matches nothing, and SQL `NULL` semantics would give the same
        answer, so this is belt-and-braces exactly as
        `StrategyDesignRepository.prior_attempts_for()` does it."""
        if fingerprint is None:
            return 0
        row = self._conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE fingerprint = ?",
            (fingerprint,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def family_memory(self, fingerprint: str | None) -> FamilyMemory:
        """Everything this module knows about `fingerprint`, oldest
        attempt first (`ORDER BY sd.id`, matching
        `prior_attempts_for()`'s own ordering so the two lists line up
        row for row).

        A `None` fingerprint yields an EMPTY memory rather than raising:
        pre-migration-017 rows carry no fingerprint, and a design drafted
        without one is invisible to anti-repetition by construction.

        `LEFT JOIN` throughout. An attempt that never minted a candidate,
        a campaign that never pinned a robustness config, and a
        rejection with no matching audit row each come back with `None`
        in the corresponding field instead of dropping the attempt --
        the incomplete rows are exactly the ones a reader most needs to
        see, since they are what an interrupted earlier session left
        behind."""
        if fingerprint is None:
            return FamilyMemory(fingerprint="", prior_trial_count=0, attempts=())

        rows = self._conn.execute(
            "SELECT sd.design_id, cam.campaign_id, cam.train_start_utc, cam.train_end_utc, "
            "       sd.status, sd.failure_stage, "
            "       c.candidate_id, c.state, c.optimization_passes, sd.created_at_utc, "
            "       crc.optimization_json, "
            "       (SELECT tl.from_state FROM transition_log AS tl "
            "         WHERE tl.candidate_id = c.id AND tl.to_state = 'CANDIDATE_REJECTED' "
            "         ORDER BY tl.id DESC LIMIT 1), "
            "       (SELECT tl.reason FROM transition_log AS tl "
            "         WHERE tl.candidate_id = c.id AND tl.to_state = 'CANDIDATE_REJECTED' "
            "         ORDER BY tl.id DESC LIMIT 1) "
            "FROM strategy_designs AS sd "
            "JOIN campaigns AS cam ON sd.campaign_id = cam.id "
            "LEFT JOIN candidates AS c ON sd.candidate_id = c.id "
            "LEFT JOIN campaign_robustness_configs AS crc ON crc.campaign_id = cam.id "
            "WHERE sd.fingerprint = ? "
            "ORDER BY sd.id",
            (fingerprint,),
        ).fetchall()

        attempts = tuple(
            PriorAttempt(
                design_id=design_id,
                campaign_id=campaign_id,
                campaign_train_start_utc=train_start_utc,
                campaign_train_end_utc=train_end_utc,
                generation_outcome=status,
                failure_stage=_classify_failure_stage(failure_stage),
                candidate_id=candidate_id,
                candidate_state=candidate_state,
                rejected_from_state=_classify_state(rejected_from_state),
                rejected_at_stage=_classify_stage(rejection_reason),
                optimization_passes=optimization_passes or 0,
                recorded_at=created_at_utc,
                declared_axes=_declared_axes(optimization_json),
            )
            for (
                design_id,
                campaign_id,
                train_start_utc,
                train_end_utc,
                status,
                failure_stage,
                candidate_id,
                candidate_state,
                optimization_passes,
                created_at_utc,
                optimization_json,
                rejected_from_state,
                rejection_reason,
            ) in rows
        )
        return FamilyMemory(
            fingerprint=fingerprint,
            prior_trial_count=self.prior_trial_count(fingerprint),
            attempts=attempts,
        )
